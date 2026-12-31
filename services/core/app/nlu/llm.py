"""LLMClient：云端 OpenAI 兼容接口做意图抽取（官方 DeepSeek + 公司中转站动态发现与自动互备）。

设计要点：
- 仅保留官方 DeepSeek（deepseek）与公司中转站（company）两大渠道，不再在 LLM 下拉展示 SiliconFlow 模型。
- 模型 ID 规范：
  - 官方 DeepSeek：裸模型名（如 deepseek-flash / deepseek-chat，兼容历史 runtime_models.yaml）或 deepseek:<model>
  - 公司中转站：company:<model>（如 company:deepseek-chat / company:gpt-4o-mini）
- 动态模型发现：并发拉取官方与公司中转站 /v1/models（短超时 + 缓存），以后上新模型零发版自动出现；
  未测速时 DeepSeek 系列靠前、中转站其他模型全展示；probe=1 测速后严格按实测延迟从低到高排序。
- 参数考究：Keep-Alive 连接池复用 + trust_env=False 防代理劫持 + 细粒度连接/读超时 + 直出模式
  低 max_tokens 与 json_object 结构化输出 + 非 DeepSeek 中转模型跳过非标 thinking 字段 + 400 自动降级记忆。
- 自动互备：官方 ↔ 公司中转站任一通道超时/限流/不可达时，自动无缝切换另一通道重试。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time

import httpx

from .prompts import system_prompt

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)
_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,127}$")
_NON_CHAT_MODEL_RE = re.compile(
    r"(embed|embedding|rerank|whisper|transcrib|tts|speech|audio|dall-e|image|midjourney|flux|stable-diffusion|moderation|bge-|jina-)",
    re.IGNORECASE,
)
_REPLY_MD_RE = re.compile(r"[*_`#~>|]+")
_REPLY_EMOJI_RE = re.compile(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f\u200d]")
_REPLY_WS_RE = re.compile(r"\s+")
_CHITCHAT_MAX_CHARS = 50


def sanitize_chitchat_reply(raw: object, max_chars: int = _CHITCHAT_MAX_CHARS) -> str:
    """清洗 LLM 返回的闲聊只读回复：去 Markdown/emoji/换行并做安全长度截断。"""
    if not isinstance(raw, str):
        return ""
    s = _REPLY_EMOJI_RE.sub("", raw)
    s = _REPLY_MD_RE.sub("", s)
    s = _REPLY_WS_RE.sub(" ", s).strip().strip("\"'“”‘’「」")
    if not s:
        return ""
    limit = max(8, int(max_chars))
    if len(s) <= limit:
        return s
    cut = s[:limit]
    for sep in ("。", "！", "？", "，", "；"):
        idx = cut.rfind(sep)
        if idx >= limit // 2:
            return cut[: idx + 1]
    return cut.rstrip("，,、；;：: ")

# 兜底默认目录（离线或 /v1/models 不可达时使用；真实列表优先来自实时 /v1/models）
DEFAULT_OFFICIAL_MODELS: tuple[str, ...] = (
    "deepseek-flash",
    "deepseek-chat",
    "deepseek-v4-pro",
)
DEFAULT_COMPANY_MODELS: tuple[str, ...] = (
    "deepseek-flash",
    "deepseek-chat",
)

LLM_CATALOG = [
    {"id": "deepseek-flash", "name": "deepseek-flash（官方）", "provider": "deepseek"},
    {"id": "deepseek-chat", "name": "deepseek-chat（官方）", "provider": "deepseek"},
    {"id": "deepseek-v4-pro", "name": "deepseek-v4-pro（官方）", "provider": "deepseek"},
    {"id": "company:deepseek-flash", "name": "deepseek-flash（公司中转）", "provider": "company"},
    {"id": "company:deepseek-chat", "name": "deepseek-chat（公司中转）", "provider": "company"},
]

LLM_CATALOG_IDS = {item["id"] for item in LLM_CATALOG}

_MODELS_CACHE_TTL_S = 120.0
_FAILOVER_ERRORS = frozenset({"超时", "失败", "key无效", "空content"})


def parse_llm_model_id(model_id: str) -> tuple[str, str]:
    """解析模型 ID 为 (provider, upstream_model_name)。"""
    raw = str(model_id or "").strip()
    if raw.startswith("company:"):
        return "company", raw[len("company:") :].strip()
    if raw.startswith("deepseek:"):
        return "deepseek", raw[len("deepseek:") :].strip()
    return "deepseek", raw


def format_llm_model_id(provider: str, upstream_model: str) -> str:
    m = str(upstream_model or "").strip()
    if provider == "company":
        return f"company:{m}"
    return m


def is_valid_llm_model_id(model_id: str) -> bool:
    provider, upstream = parse_llm_model_id(model_id)
    if provider not in ("deepseek", "company") or not upstream:
        return False
    return bool(_MODEL_ID_RE.match(upstream))


def is_deepseek_model(model_id: str) -> bool:
    _, upstream = parse_llm_model_id(model_id)
    return "deepseek" in upstream.lower()


def llm_display_name(model_id: str) -> str:
    provider, upstream = parse_llm_model_id(model_id)
    if not upstream:
        return str(model_id or "")
    tag = "公司中转" if provider == "company" else "官方"
    return f"{upstream}（{tag}）"


def current_llm_model(cfg: dict) -> str:
    raw = str((cfg.get("llm") or {}).get("model") or "deepseek-flash").strip()
    return raw or "deepseek-flash"


def catalog_item(model_id: str) -> dict | None:
    if not is_valid_llm_model_id(model_id):
        return None
    provider, upstream = parse_llm_model_id(model_id)
    return {
        "id": format_llm_model_id(provider, upstream),
        "name": llm_display_name(model_id),
        "provider": provider,
    }


def _provider_endpoint(cfg: dict, provider: str) -> tuple[str, str] | None:
    llm_cfg = cfg.get("llm") or {}
    if provider == "company":
        sub = llm_cfg.get("company") or {}
        if sub.get("enabled") is False:
            return None
        env_name = str(sub.get("api_key_env") or "FORKAI_COMPANY_LLM_API_KEY")
        key = os.environ.get(env_name, "").strip()
        url = str(sub.get("base_url") or "").strip().rstrip("/")
    elif provider == "deepseek":
        sub = llm_cfg.get("deepseek") or {}
        if sub.get("enabled") is False:
            return None
        env_name = str(sub.get("api_key_env") or "FORKAI_DEEPSEEK_API_KEY")
        key = os.environ.get(env_name, "").strip()
        url = str(sub.get("base_url") or "https://api.deepseek.com/v1").strip().rstrip("/")
    else:
        return None
    if not key or not url:
        return None
    return url, key


def resolve_llm(cfg: dict, model_id: str | None = None) -> tuple[str, str, str] | None:
    """返回 (base_url, api_key, upstream_model)；缺 key 或非法模型返回 None。"""
    mid = model_id or current_llm_model(cfg)
    if not is_valid_llm_model_id(mid):
        return None
    provider, upstream = parse_llm_model_id(mid)
    ep = _provider_endpoint(cfg, provider)
    if ep is None:
        return None
    url, key = ep
    return url, key, upstream


def _static_sort_key(item: dict) -> tuple:
    """静态列表排序：DeepSeek 始终靠前（flash/chat 优先于慢速 reasoner/r1），非 DeepSeek 随后按名称排。"""
    mid = str(item.get("id") or "")
    provider, upstream = parse_llm_model_id(mid)
    low = upstream.lower()
    is_ds = "deepseek" in low
    if is_ds:
        if "flash" in low:
            ds_tier = 0
        elif "chat" in low:
            ds_tier = 1
        elif "reasoner" in low or "r1" in low:
            ds_tier = 3
        else:
            ds_tier = 2
        prov_tier = 0 if provider == "deepseek" else 1
        return (0, ds_tier, prov_tier, low)
    return (1, 0, 1 if provider == "company" else 0, low)


def sort_llm_items_by_latency(items: list[dict]) -> list[dict]:
    """测延迟排序：可用模型严格按 latencyMs 升序置顶 → 未测速居中（DeepSeek 优先）→ 失败沉底。"""

    def _key(it: dict) -> tuple:
        lat = it.get("latencyMs")
        err = it.get("error")
        base = _static_sort_key(it)
        if isinstance(lat, (int, float)) and not isinstance(lat, bool) and not err:
            return (0, float(lat), base)
        if not err:
            return (1, 0.0, base)
        return (2, 0.0, base)

    return sorted(items, key=_key)


def _should_failover(err: str | None) -> bool:
    if not err:
        return False
    if err in _FAILOVER_ERRORS:
        return True
    if err.startswith("HTTP"):
        try:
            code = int(err[4:])
            return code in (401, 403, 404, 408, 429) or code >= 500
        except ValueError:
            return True
    return False


class LLMClient:
    def __init__(self, cfg: dict):
        llm_cfg = cfg.get("llm", {}) or {}
        self._cfg = cfg
        self._timeout = float(llm_cfg.get("timeout_s", 6.0))
        self.enabled = bool(llm_cfg.get("enabled", False))
        # Keep-Alive 连接复用 + trust_env=False 防止本机代理变量劫持内网中转站或官方直连
        self._client = httpx.AsyncClient(
            limits=httpx.Limits(
                max_keepalive_connections=16,
                max_connections=32,
                keepalive_expiry=60.0,
            ),
            trust_env=False,
        )
        self._warned_unreachable = False
        # 记忆不支持 thinking/response_format 扩展参数的中转模型，避免每次请求重复 400 降级
        self._plain_models: set[str] = set()
        # 缓存最近拉取的动态模型列表（供界面展示与互备选型复用）
        self._models_cache: list[dict] = []
        self._models_cache_ts: float = 0.0

    def _max_intents(self) -> int:
        try:
            n = int((self._cfg.get("nlu") or {}).get("max_intents", 5))
        except (TypeError, ValueError):
            n = 5
        return max(1, min(8, n))

    def _chitchat_enabled(self) -> bool:
        return bool((self._cfg.get("nlu") or {}).get("chitchat_enabled", True))

    def _thinking_enabled(self) -> bool:
        return bool((self._cfg.get("llm") or {}).get("thinking_enabled", False))

    def _fallback_enabled(self) -> bool:
        return bool((self._cfg.get("llm") or {}).get("fallback_enabled", True))

    def _max_tokens(self, thinking: bool) -> int:
        llm = self._cfg.get("llm") or {}
        key = "thinking_max_tokens" if thinking else "max_tokens"
        default = 4096 if thinking else 256
        try:
            n = int(llm.get(key, default))
        except (TypeError, ValueError):
            n = default
        return max(64, n)

    def _timeout_s(self, thinking: bool) -> float:
        if thinking:
            return max(self._timeout, 30.0)
        return self._timeout

    def _httpx_timeout(self, read_s: float) -> httpx.Timeout:
        conn_s = min(3.0, max(1.5, read_s))
        return httpx.Timeout(connect=conn_s, read=read_s, write=3.0, pool=2.0)

    # ---- 动态模型发现与测速排序 ----

    async def _fetch_provider_models(self, provider: str) -> list[str]:
        ep = _provider_endpoint(self._cfg, provider)
        if ep is None:
            return []
        base_url, api_key = ep
        try:
            res = await self._client.get(
                f"{base_url}/models",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=self._httpx_timeout(3.5),
            )
        except httpx.HTTPError:
            return []
        if not 200 <= res.status_code < 300:
            return []
        try:
            data = res.json().get("data") or []
        except ValueError:
            return []
        out: list[str] = []
        for item in data:
            mid = item.get("id") if isinstance(item, dict) else None
            if not isinstance(mid, str):
                continue
            mid = mid.strip()
            if not mid or not _MODEL_ID_RE.match(mid):
                continue
            if _NON_CHAT_MODEL_RE.search(mid):
                continue
            if mid not in out:
                out.append(mid)
        return out

    async def list_models(self, *, force_refresh: bool = False) -> list[dict]:
        """并发拉取官方 DeepSeek 与公司中转站最新模型列表；DeepSeek 排序靠前，中转站全展示。"""
        now_m = time.monotonic()
        if not force_refresh and self._models_cache and (now_m - self._models_cache_ts) < _MODELS_CACHE_TTL_S:
            return [dict(it) for it in self._models_cache]

        has_official = _provider_endpoint(self._cfg, "deepseek") is not None
        has_company = _provider_endpoint(self._cfg, "company") is not None
        official_live, company_live = await asyncio.gather(
            self._fetch_provider_models("deepseek") if has_official else asyncio.sleep(0, result=[]),
            self._fetch_provider_models("company") if has_company else asyncio.sleep(0, result=[]),
        )

        items: list[dict] = []
        seen: set[str] = set()

        def _add(provider: str, upstream: str) -> None:
            full_id = format_llm_model_id(provider, upstream)
            if not is_valid_llm_model_id(full_id) or full_id in seen:
                return
            seen.add(full_id)
            items.append(
                {
                    "id": full_id,
                    "name": llm_display_name(full_id),
                    "provider": provider,
                    "latencyMs": None,
                    "error": None,
                }
            )

        # 官方 DeepSeek：合并实时返回与内置兜底（保证如 deepseek-flash 这类别名模型不丢）
        official_models = list(official_live or [])
        if has_official or not has_company:
            for d in DEFAULT_OFFICIAL_MODELS:
                if d not in official_models:
                    official_models.append(d)
            for m in official_models:
                _add("deepseek", m)

        # 公司中转站：全部展示（含 DeepSeek 与 GPT/Claude/Qwen 等），不可达时回退默认项
        company_models = list(company_live or [])
        if has_company:
            if not company_models:
                company_models = list(DEFAULT_COMPANY_MODELS)
                cfg_cm = str(((self._cfg.get("llm") or {}).get("company") or {}).get("model") or "").strip()
                if cfg_cm and cfg_cm not in company_models:
                    company_models.insert(0, cfg_cm)
            for m in company_models:
                _add("company", m)

        # 确保当前选中模型一定出现在列表里
        sel = current_llm_model(self._cfg)
        if sel and is_valid_llm_model_id(sel):
            sp, su = parse_llm_model_id(sel)
            _add(sp, su)

        items.sort(key=_static_sort_key)
        self._models_cache = [dict(it) for it in items]
        self._models_cache_ts = now_m
        return items

    async def probe_all_models(
        self,
        items: list[dict],
        *,
        selected: str = "",
        max_probe: int = 24,
        concurrency: int = 6,
    ) -> list[dict]:
        """并发测延迟并严格按延迟从低到高排序（失败沉底）。"""
        if not items:
            return []
        # 优先探测：当前已选 + 所有 DeepSeek + 其余列表前项，避免挂几十个模型时打爆中转站
        ordered_ids: list[str] = []
        if selected and any(it["id"] == selected for it in items):
            ordered_ids.append(selected)
        for it in items:
            if it["id"] not in ordered_ids:
                ordered_ids.append(it["id"])
        to_probe = set(ordered_ids[: max(1, int(max_probe))])

        sem = asyncio.Semaphore(max(1, int(concurrency)))

        async def _probe_one(it: dict) -> dict:
            if it["id"] not in to_probe:
                return dict(it)
            async with sem:
                res = await self.probe_model(it["id"])
                return {**it, "latencyMs": res.get("latencyMs"), "error": res.get("error")}

        probed = list(await asyncio.gather(*(_probe_one(it) for it in items)))
        return sort_llm_items_by_latency(probed)

    # ---- 意图抽取与双通道互备 ----

    async def extract(
        self,
        text: str,
        map_context: dict | None = None,
        chitchat_context: dict | None = None,
    ) -> list | None:
        """返回 [{"intent": str, "slots": dict}, ...]（≤max_intents）；失败/不可用返回 None。"""
        parsed, _info = await self.extract_detailed(
            text, map_context=map_context, chitchat_context=chitchat_context
        )
        return parsed

    async def extract_detailed(
        self,
        text: str,
        map_context: dict | None = None,
        chitchat_context: dict | None = None,
    ) -> tuple[list | None, dict]:
        """同 extract，并返回 {model, ms, error, finish, thinking, contentPreview, reasoningPreview}。"""
        if not self.enabled:
            return None, {"model": None, "ms": None, "error": "disabled"}
        content, err, info = await self._chat_with_failover(
            text, map_context=map_context, chitchat_context=chitchat_context
        )
        info = dict(info or {})
        info["error"] = err
        if content is None:
            return None, info
        parsed, reply = self._parse_payload(content)
        if parsed is None:
            info["error"] = info.get("error") or "非JSON"
            return None, info
        info["error"] = None
        info["reply"] = reply if (reply and not parsed and self._chitchat_enabled()) else ""
        return parsed, info

    def _fallback_candidates(self, primary_model_id: str) -> list[str]:
        """生成对端通道的互备候选模型列表（官方 ↔ 公司中转站）。"""
        provider, upstream = parse_llm_model_id(primary_model_id)
        target_provider = "company" if provider == "deepseek" else "deepseek"
        if _provider_endpoint(self._cfg, target_provider) is None:
            return []

        cands: list[str] = []

        def _push(m: str) -> None:
            if not m:
                return
            fid = format_llm_model_id(target_provider, m)
            if fid != primary_model_id and is_valid_llm_model_id(fid) and fid not in cands:
                cands.append(fid)

        # 1) 如果缓存的动态模型列表里对端正好有同名模型，优先用同名模型
        cached_target = [
            parse_llm_model_id(it["id"])[1]
            for it in self._models_cache
            if it.get("provider") == target_provider
        ]
        if upstream and (target_provider == "company" or "deepseek" in upstream.lower()):
            if not cached_target or upstream in cached_target:
                _push(upstream)

        # 2) 配置的默认模型
        sub = (self._cfg.get("llm") or {}).get(target_provider) or {}
        _push(str(sub.get("model") or "").strip())

        # 3) 对端缓存中最快/最靠前的 DeepSeek 模型，或兜底默认
        for m in cached_target:
            if "deepseek" in m.lower() and "reasoner" not in m.lower() and "r1" not in m.lower():
                _push(m)
                break
        for d in (DEFAULT_COMPANY_MODELS if target_provider == "company" else DEFAULT_OFFICIAL_MODELS):
            _push(d)
        return cands[:2]

    async def _chat_with_failover(
        self,
        text: str,
        model_id: str | None = None,
        *,
        thinking: bool | None = None,
        max_tokens: int | None = None,
        map_context: dict | None = None,
        chitchat_context: dict | None = None,
        allow_fallback: bool = True,
        messages_override: list[dict] | None = None,
    ) -> tuple[str | None, str | None, dict]:
        primary = model_id or current_llm_model(self._cfg)
        content, err, info = await self._chat(
            text,
            primary,
            thinking=thinking,
            max_tokens=max_tokens,
            map_context=map_context,
            chitchat_context=chitchat_context,
            messages_override=messages_override,
        )
        if content is not None or not allow_fallback or not self._fallback_enabled():
            return content, err, info
        if not _should_failover(err):
            return content, err, info

        candidates = self._fallback_candidates(primary)
        if not candidates:
            return content, err, info

        last_err, last_info = err, info
        for fb_model in candidates:
            print(
                f"[forkai-core] llm 主通道 {primary} 失败（{err}），自动互备切换 {fb_model}",
                flush=True,
            )
            fb_content, fb_err, fb_info = await self._chat(
                text,
                fb_model,
                thinking=thinking,
                max_tokens=max_tokens,
                map_context=map_context,
                chitchat_context=chitchat_context,
                messages_override=messages_override,
            )
            if fb_content is not None:
                fb_info = dict(fb_info or {})
                fb_info["fallbackFrom"] = primary
                return fb_content, None, fb_info
            last_err, last_info = fb_err, fb_info
            # 仅当 404/模型不存在时继续尝试第二个候选，避免多次重复超时拖慢
            if fb_err not in ("HTTP404", "HTTP400"):
                break
        return None, last_err, last_info

    def _build_request_body(
        self,
        *,
        model_id: str,
        upstream_model: str,
        text: str,
        use_thinking: bool,
        tokens: int,
        map_context: dict | None,
        plain_compat: bool,
        chitchat_context: dict | None = None,
        messages_override: list[dict] | None = None,
    ) -> dict:
        messages = (
            messages_override
            if messages_override is not None
            else [
                {
                    "role": "system",
                    "content": system_prompt(
                        self._max_intents(),
                        map_context=map_context,
                        chitchat_enabled=self._chitchat_enabled(),
                        chitchat_context=chitchat_context,
                    ),
                },
                {"role": "user", "content": text},
            ]
        )
        body: dict = {
            "model": upstream_model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": tokens,
            "stream": False,
        }
        if plain_compat:
            return body
        # 非思考模式下开启 JSON 模式，消除 Markdown 包裹并减少无效 token 提速
        if not use_thinking:
            body["response_format"] = {"type": "json_object"}
        # 仅对 DeepSeek 模型发送 DeepSeek 专属 thinking 参数，避免中转站 GPT/Claude/Gemini 报 400
        if is_deepseek_model(model_id):
            body["thinking"] = {"type": "enabled" if use_thinking else "disabled"}
        return body

    async def _chat(
        self,
        text: str,
        model_id: str | None = None,
        *,
        thinking: bool | None = None,
        max_tokens: int | None = None,
        allow_length_retry: bool = True,
        map_context: dict | None = None,
        chitchat_context: dict | None = None,
        timeout_override: float | None = None,
        plain_compat: bool | None = None,
        messages_override: list[dict] | None = None,
    ) -> tuple[str | None, str | None, dict]:
        full_mid = model_id or current_llm_model(self._cfg)
        ep = resolve_llm(self._cfg, full_mid)
        if ep is None:
            self._warn_once(f"[forkai-core] llm {full_mid} 未配置 key，整句不执行")
            return None, "未配置key", {"model": full_mid, "error": "未配置key"}
        base_url, api_key, upstream_model = ep
        t0 = time.perf_counter()
        use_thinking = self._thinking_enabled() if thinking is None else thinking
        tokens = max_tokens if max_tokens is not None else self._max_tokens(use_thinking)
        use_plain = (full_mid in self._plain_models) if plain_compat is None else plain_compat
        body = self._build_request_body(
            model_id=full_mid,
            upstream_model=upstream_model,
            text=text,
            use_thinking=use_thinking,
            tokens=tokens,
            map_context=map_context,
            chitchat_context=chitchat_context,
            plain_compat=use_plain,
            messages_override=messages_override,
        )
        read_s = timeout_override if timeout_override is not None else self._timeout_s(use_thinking)
        try:
            res = await self._client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=body,
                timeout=self._httpx_timeout(read_s),
            )
        except httpx.TimeoutException:
            self._warn_once(f"[forkai-core] llm {full_mid} 超时，整句不执行")
            return None, "超时", self._llm_info(full_mid, use_thinking, t0)
        except httpx.HTTPError as e:
            self._warn_once(f"[forkai-core] llm {full_mid} 不可达，整句不执行: {e}")
            return None, "失败", self._llm_info(full_mid, use_thinking, t0)

        # 中转站小众模型若不兼容 thinking / response_format 返回 400/422，自动降级为纯净参数重试并记住
        if res.status_code in (400, 422) and not use_plain:
            self._plain_models.add(full_mid)
            return await self._chat(
                text,
                full_mid,
                thinking=use_thinking,
                max_tokens=tokens,
                allow_length_retry=allow_length_retry,
                map_context=map_context,
                chitchat_context=chitchat_context,
                timeout_override=timeout_override,
                plain_compat=True,
                messages_override=messages_override,
            )

        if res.status_code == 401:
            self._warn_once(f"[forkai-core] llm {full_mid} 401，key 无效")
            return None, "key无效", self._llm_info(full_mid, use_thinking, t0)
        if not 200 <= res.status_code < 300:
            self._warn_once(f"[forkai-core] llm {full_mid} HTTP {res.status_code}")
            return None, f"HTTP{res.status_code}", self._llm_info(full_mid, use_thinking, t0)
        try:
            payload = res.json()
            choice = payload["choices"][0]
            msg = choice.get("message") or {}
            content = msg.get("content")
            if content is None:
                content = ""
            reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
            finish = str(choice.get("finish_reason") or "")
        except (KeyError, IndexError, TypeError, ValueError) as e:
            self._warn_once(f"[forkai-core] llm 输出无法解析: {e}")
            return None, "失败", self._llm_info(full_mid, use_thinking, t0)
        print(
            f"[forkai-core] llm model={full_mid} thinking={'on' if use_thinking else 'off'} "
            f"finish={finish or '?'} content_len={len(content)} "
            f"reasoning_len={len(reasoning)} max_tokens={tokens}",
            flush=True,
        )
        if use_thinking and not str(content).strip() and finish == "length" and allow_length_retry:
            bigger = min(max(tokens * 2, tokens + 1024), 8192)
            if bigger > tokens:
                print(
                    f"[forkai-core] llm 思考占满额度，重试 max_tokens={bigger}",
                    flush=True,
                )
                return await self._chat(
                    text,
                    full_mid,
                    thinking=use_thinking,
                    max_tokens=bigger,
                    allow_length_retry=False,
                    map_context=map_context,
                    timeout_override=timeout_override,
                    plain_compat=use_plain,
                )
        info = self._llm_info(full_mid, use_thinking, t0, finish=finish, content=content, reasoning=reasoning)
        if not str(content).strip():
            return None, "空content", info
        return content, None, info

    def _llm_info(self, model, thinking, t0, finish="", content="", reasoning="") -> dict:
        text_content = str(content or "")
        return {
            "model": model,
            "ms": int((time.perf_counter() - t0) * 1000),
            "finish": finish or None,
            "thinking": bool(thinking),
            "contentPreview": text_content[:200],
            "rawContent": text_content[:4000],
            "reasoningPreview": str(reasoning or "")[:200],
        }

    async def probe_model(self, model_id: str) -> dict:
        """单模型真实测速（严禁触发互备，短超时 4.5s + 最小生成额度）。"""
        t0 = time.perf_counter()
        content, err, _info = await self._chat(
            "前进",
            model_id,
            thinking=False,
            max_tokens=64,
            allow_length_retry=False,
            timeout_override=4.5,
        )
        if content is None:
            return {
                "id": model_id,
                "name": llm_display_name(model_id),
                "latencyMs": None,
                "error": err or "失败",
            }
        ms = int((time.perf_counter() - t0) * 1000)
        return {
            "id": model_id,
            "name": llm_display_name(model_id),
            "latencyMs": ms,
            "error": None,
        }

    async def answer_help(
        self,
        question: str,
        cards: list[dict],
        live_ctx: dict | None = None,
    ) -> tuple[dict | None, dict]:
        """基于本地召回的使用手册卡片与实时车况，生成严格无幻觉的口语播报 + 屏幕详卡 JSON。"""
        if not self.enabled or not cards:
            return None, {"model": None, "ms": None, "error": "disabled"}

        card_blocks: list[str] = []
        for idx, c in enumerate(cards[:3], 1):
            steps_txt = "\n".join(f"  {s}" for s in (c.get("steps") or []))
            ex_txt = "、".join(str(e) for e in (c.get("examples") or [])[:4])
            card_blocks.append(
                f"[手册{idx}] {c.get('title', '')}\n"
                f"摘要：{c.get('summary_tts', '')}\n"
                f"步骤：\n{steps_txt}"
                + (f"\n示例口令：{ex_txt}" if ex_txt else "")
            )

        ctx_lines: list[str] = []
        if isinstance(live_ctx, dict):
            wakes = live_ctx.get("wakeWords") or []
            if wakes:
                ctx_lines.append(f"- 唤醒词：{'、'.join(wakes[:2])}")
            stops = live_ctx.get("stopWords") or []
            if stops:
                ctx_lines.append(f"- 免唤醒急停词：{'、'.join(stops[:4])}")
            if live_ctx.get("manualMode") is True:
                ctx_lines.append("- 当前车辆处于手动模式（执行语音移动/任务前需先在车身切自动模式）")
            elif live_ctx.get("manualMode") is False:
                ctx_lines.append("- 当前车辆处于自动模式")
            ctx_lines.append(
                "- 当前现场控制权：" + ("已解锁" if live_ctx.get("siteUnlocked") else "未解锁（动车前需解锁现场）")
            )
            pts_n = live_ctx.get("pointsCount") or 0
            if pts_n > 0:
                sp = "、".join(live_ctx.get("samplePoints") or [])
                ctx_lines.append(f"- 当前地图共有 {pts_n} 个点位（如 {sp}）")
            fl_n = live_ctx.get("flowsCount") or 0
            if fl_n > 0:
                sf = "、".join(live_ctx.get("sampleFlows") or [])
                ctx_lines.append(f"- 当前已保存 {fl_n} 个任务流（如 {sf}）")

        sys_msg = (
            "你是玖物智能叉车的随车使用教练。请严格根据下方提供的【系统手册卡片】与【当前实时状态】回答新手操作员的使用问题。\n"
            "只输出 JSON，格式：{\"tts\": \"语音口语精简版\", \"detail\": \"屏幕完整分步版\"}\n"
            "硬约束：\n"
            "1. 严禁编造手册中不存在的菜单名称、按键、功能或语音指令；手册没写到的就如实说明。\n"
            "2. tts 用于语音播报：自然温和、口语化、2~3 句说清最关键步骤，严格 ≤ 60 字，不要编号、Markdown、引号或表情符号。\n"
            "3. detail 用于屏幕展示：可带 1. 2. 3. 简明步骤与示例口令，≤ 220 字，不要 Markdown 星号。\n"
            "4. 仅当用户询问的是动车、取放货、建图、标定或运行任务流等需要驱动车辆的操作时，才在当前处于手动模式或未解锁时顺口提醒一句；若用户问的是界面设置（如音量/唤醒词/待机点/密码/别名/WiFi）、查询方法、记录查看或概念机制说明，严禁在 tts 中追加手动模式或未解锁提醒。\n"
            "5. 严禁声称「我这就帮你执行/已经为你解锁」——你只负责讲解怎么用，不执行任何动作。"
        )
        user_msg = (
            f"用户提问：{question}\n\n"
            f"【当前实时状态】\n" + ("\n".join(ctx_lines) if ctx_lines else "（暂无实时状态）") + "\n\n"
            f"【系统手册卡片】\n" + "\n\n".join(card_blocks)
        )
        messages = [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ]
        content, err, info = await self._chat_with_failover(
            question,
            thinking=False,
            max_tokens=384,
            messages_override=messages,
        )
        info = dict(info or {})
        info["error"] = err
        if content is None:
            return None, info
        parsed = self._parse_help_json(content)
        if parsed is None:
            info["error"] = "非JSON"
            return None, info
        info["error"] = None
        return parsed, info

    def _parse_help_json(self, content: str) -> dict | None:
        s = content.strip()
        m = _FENCE_RE.search(s)
        if m:
            s = m.group(1).strip()
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            i, j = s.find("{"), s.rfind("}")
            if i < 0 or j <= i:
                return None
            try:
                obj = json.loads(s[i : j + 1])
            except json.JSONDecodeError:
                return None
        if not isinstance(obj, dict):
            return None
        tts = sanitize_chitchat_reply(obj.get("tts"), max_chars=85)
        raw_detail = obj.get("detail")
        if isinstance(raw_detail, str):
            detail = _REPLY_EMOJI_RE.sub("", raw_detail)
            detail = _REPLY_MD_RE.sub("", detail).strip()
            if len(detail) > 320:
                detail = detail[:320].rstrip()
        else:
            detail = ""
        if not tts and not detail:
            return None
        return {"tts": tts or sanitize_chitchat_reply(detail, max_chars=85), "detail": detail or tts}

    async def raw_content(
        self,
        text: str,
        model_id: str | None = None,
        map_context: dict | None = None,
        chitchat_context: dict | None = None,
    ) -> str | None:
        content, _err, _info = await self._chat_with_failover(
            text, model_id, map_context=map_context, chitchat_context=chitchat_context
        )
        return content

    def _warn_once(self, msg: str) -> None:
        if not self._warned_unreachable:
            print(msg, flush=True)
            self._warned_unreachable = True

    def reset_warn(self) -> None:
        self._warned_unreachable = False

    async def close(self) -> None:
        await self._client.aclose()

    def _parse(self, content: str) -> list | None:
        intents, _reply = self._parse_payload(content)
        return intents

    def _parse_payload(self, content: str) -> tuple[list | None, str]:
        s = content.strip()
        m = _FENCE_RE.search(s)
        if m:
            s = m.group(1).strip()
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            i, j = s.find("{"), s.rfind("}")
            if i < 0 or j <= i:
                return None, ""
            try:
                obj = json.loads(s[i : j + 1])
            except json.JSONDecodeError:
                return None, ""
        if not isinstance(obj, dict):
            return None, ""
        intents = obj.get("intents")
        if not isinstance(intents, list):
            return None, ""
        valid_raw = [x for x in intents if isinstance(x, dict) and isinstance(x.get("intent"), str)]
        reply = sanitize_chitchat_reply(obj.get("reply")) if not valid_raw else ""
        return valid_raw, reply
