"""新手语音使用帮助中心：本地结构化手册检索 + 车端实时状态注入 + 轻量 LLM 精答（离线兜底）。

设计原则：
- 零向量库/外部依赖，RK3588 毫秒级本地召回 Top-3 卡片。
- 严格基于 help_catalog.zh-CN.json 与车端真实配置/状态作答，严禁编造菜单、按钮或动作。
- 双输出：tts（≤65 字精简口语播报）与 detail（屏幕完整分步指南）。
- 云端 LLM 不可达或超时时，无缝降级为 Top-1 卡片的离线模板，保证 100% 可用。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .config import CORE_ROOT
from .jarvis.auto_mode import is_manual_mode
from .nlu.rules import parse_intent_rule

_CATALOG_PATH = CORE_ROOT / "config" / "help_catalog.zh-CN.json"
_CATALOG_CACHE: list[dict[str, Any]] | None = None

_ONBOARDING_RE = re.compile(
    r"怎么用|如何使用|使用方法|第一次用|新手|入门|怎么开始|怎么操作|有什么功能|能干(?:啥|什么)|能做(?:啥|什么)|介绍一下|使用指南|功能介绍"
)
_CLEAN_RE = re.compile(r"[^\w\u4e00-\u9fff]+")


def load_help_catalog(path: Path | None = None) -> list[dict[str, Any]]:
    global _CATALOG_CACHE
    if path is None and _CATALOG_CACHE is not None:
        return _CATALOG_CACHE
    target = path or _CATALOG_PATH
    with open(target, "r", encoding="utf-8") as f:
        data = json.load(f)
    cards = [c for c in data if isinstance(c, dict) and c.get("id")]
    if path is None:
        _CATALOG_CACHE = cards
    return cards


def _bigrams(text: str) -> set[str]:
    s = _CLEAN_RE.sub("", str(text or "").lower())
    if len(s) < 2:
        return {s} if s else set()
    return {s[i : i + 2] for i in range(len(s) - 1)}


def search_help_cards(
    question: str,
    topic: str = "",
    *,
    top_k: int = 3,
    catalog: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """本地轻量召回最相关的 Top-K 帮助卡片。"""
    cards = catalog if catalog is not None else load_help_catalog()
    if not cards:
        return []
    q_raw = str(question or "").strip()
    t_raw = str(topic or "").strip()
    q_low = q_raw.lower()
    t_low = t_raw.lower()
    combined = f"{t_raw} {q_raw}".strip()
    q_bi = _bigrams(combined)
    # 泛化总览问句（未提具体子模块时优先 quickstart）
    is_broad = bool(_ONBOARDING_RE.search(combined))

    scored: list[tuple[float, int, dict[str, Any]]] = []
    for idx, card in enumerate(cards):
        cid = str(card.get("id") or "")
        title = str(card.get("title") or "")
        kws = [str(k).strip() for k in (card.get("keywords") or []) if str(k).strip()]
        summary = str(card.get("summary_tts") or "")

        score = 0.0
        specific_kw_hit = False
        for kw in kws:
            kw_low = kw.lower()
            w = 2.0 + min(3.0, len(kw_low) * 0.6)
            if t_low and (kw_low == t_low or kw_low in t_low or t_low in kw_low):
                score += w * 2.2
                if cid != "quickstart":
                    specific_kw_hit = True
            if kw_low in q_low:
                score += w * 1.4
                if cid != "quickstart":
                    specific_kw_hit = True

        if t_low and t_low in title.lower():
            score += 6.0
            if cid != "quickstart":
                specific_kw_hit = True

        card_bi = _bigrams(f"{title} {' '.join(kws)} {summary}")
        if q_bi and card_bi:
            overlap = len(q_bi & card_bi)
            score += overlap * 0.8

        # 仅当问的是宽泛上手问题且没有命中更具体的专项模块时，强推 quickstart
        if cid == "quickstart" and is_broad:
            score += 4.5
        if specific_kw_hit and cid != "quickstart":
            score += 2.0

        scored.append((score, -idx, card))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    # 若最高分太低，保证 quickstart 兜底在第一位
    if scored and scored[0][0] <= 0.5:
        qs = next((c for c in cards if c.get("id") == "quickstart"), None)
        if qs is not None:
            rest = [c for _, _, c in scored if c.get("id") != "quickstart"]
            return [qs, *rest][: max(1, int(top_k))]
    return [c for _, _, c in scored[: max(1, int(top_k))]]


async def build_live_help_context(
    cfg: dict[str, Any] | None,
    sessions,
    jarvis,
    flow_store,
    client_id: str,
) -> dict[str, Any]:
    """采集当前车端实时配置与状态，用于帮助回答动态贴合现场实况。"""
    c = cfg or {}
    wake_words = [str(w).strip() for w in (c.get("wakeWords") or []) if str(w).strip()][:3]
    stop_words = [str(w).strip() for w in ((c.get("kws") or {}).get("stop_words") or []) if str(w).strip()][:4]
    standby = str((c.get("nlu") or {}).get("standby_point") or "").strip()

    site_unlocked = False
    try:
        if sessions is not None and client_id:
            site_unlocked = bool(sessions.has_site(client_id))
    except Exception:
        site_unlocked = False

    manual_mode: bool | None = None
    battery: int | None = None
    map_name = ""
    points: list[str] = []
    if jarvis is not None:
        try:
            st = await jarvis.get_state()
            if isinstance(st, dict):
                manual_mode = is_manual_mode(st)
                bat = st.get("battery")
                if isinstance(bat, (int, float)) and not isinstance(bat, bool):
                    battery = int(round(bat))
                map_name = str(st.get("map_name") or "").strip()
        except Exception:
            pass
        try:
            points = [str(p).strip() for p in (await jarvis.path_point_names() or []) if str(p).strip()]
        except Exception:
            points = []

    flows: list[str] = []
    if flow_store is not None:
        try:
            for item in await flow_store.list() or []:
                fname = str((item or {}).get("name") or "").strip()
                if fname and fname not in flows:
                    flows.append(fname)
        except Exception:
            flows = []

    return {
        "wakeWords": wake_words or ["你好玖物", "玖物玖物"],
        "stopWords": stop_words or ["停止", "急停", "停下"],
        "siteUnlocked": site_unlocked,
        "manualMode": manual_mode,
        "battery": battery,
        "mapName": map_name or None,
        "pointsCount": len(points),
        "samplePoints": points[:4],
        "flowsCount": len(flows),
        "sampleFlows": flows[:3],
        "standbyPoint": standby or None,
    }


def _live_state_tip(card_id: str, live_ctx: dict[str, Any] | None) -> str:
    """在离线兜底模式下按需拼一句简短实时状态提示。"""
    if not isinstance(live_ctx, dict):
        return ""
    if card_id in ("quickstart", "site_lock", "auto_manual_mode", "motion_speed", "nav_pick_place"):
        if live_ctx.get("manualMode") is True:
            return "当前车在手动模式，需先在车身切回自动模式。"
        if live_ctx.get("siteUnlocked") is False and card_id in ("quickstart", "motion_speed", "nav_pick_place"):
            return "当前尚未解锁现场，动车前请先说解锁现场。"
    return ""


def _is_safe_clickable_example(phrase: str) -> bool:
    """仅允许 100% 只读查询口令作为引导卡的一键点击试问按钮，严禁放行任何动作/解锁指令。"""
    s = str(phrase or "").strip()
    if not s:
        return False
    hit = parse_intent_rule(s)
    return str(hit.get("name") or "").startswith("QUERY_")


def _extract_steps(detail: str, fallback_steps: list[str]) -> list[str]:
    """从精答详卡文本中提取清晰的分步列表，避免空行或标题重复。"""
    lines = [ln.strip() for ln in str(detail or "").splitlines() if ln.strip()]
    steps: list[str] = []
    for ln in lines:
        if ln.startswith("【") and ln.endswith("】"):
            continue
        if ln.startswith(("试试说：", "当前提示：")):
            continue
        steps.append(ln)
    if len(steps) >= 2:
        return steps[:6]
    cleaned_fb = [str(s).strip() for s in (fallback_steps or []) if str(s).strip()]
    return cleaned_fb[:6] if cleaned_fb else steps[:6]


def _build_guide_payload(
    *,
    question: str,
    cards: list[dict[str, Any]],
    tts: str,
    detail: str,
    live_ctx: dict[str, Any] | None,
    used_llm: bool,
) -> dict[str, Any]:
    top = cards[0] if cards else {}
    cid = str(top.get("id") or "quickstart")
    title = str(top.get("title") or "使用帮助")
    raw_examples = [str(e).strip() for e in (top.get("examples") or []) if str(e).strip()]
    safe_examples: list[str] = []
    voice_examples: list[str] = []
    for ex in raw_examples:
        if _is_safe_clickable_example(ex):
            if ex not in safe_examples:
                safe_examples.append(ex)
        else:
            if ex not in voice_examples:
                voice_examples.append(ex)
    # 保证卡片始终有至少 2 个零风险可点击试问口令
    for default_q in ("电量多少", "车况怎么样", "有哪些点位"):
        if len(safe_examples) >= 3:
            break
        if default_q not in safe_examples:
            safe_examples.append(default_q)

    related: list[dict[str, str]] = []
    seen_ids = {cid}
    for c in cards[1:3]:
        rcid = str(c.get("id") or "")
        rtitle = str(c.get("title") or "").strip()
        if rcid and rtitle and rcid not in seen_ids:
            seen_ids.add(rcid)
            related.append({"id": rcid, "label": rtitle, "prompt": f"怎么使用{rtitle}"})

    # 若关联主题不足 3 个，补常用核心主题方便新手继续探索
    all_cards = load_help_catalog()
    for fallback_id in ("quickstart", "nav_pick_place", "taskflow", "mapping", "calibration", "estop_safety"):
        if len(related) >= 3:
            break
        if fallback_id in seen_ids:
            continue
        fc = next((c for c in all_cards if c.get("id") == fallback_id), None)
        if fc:
            seen_ids.add(fallback_id)
            ftitle = str(fc.get("title") or "")
            related.append({"id": fallback_id, "label": ftitle, "prompt": f"怎么使用{ftitle}"})

    return {
        "id": cid,
        "title": title,
        "question": str(question or "").strip(),
        "summary": tts,
        "steps": _extract_steps(detail, list(top.get("steps") or [])),
        "liveTip": _live_state_tip(cid, live_ctx),
        "safeExamples": safe_examples[:4],
        "voiceExamples": voice_examples[:4],
        "relatedTopics": related[:3],
        "usedLlm": bool(used_llm),
    }


def list_help_topics() -> list[dict[str, str]]:
    """供前端「使用帮助」入口渲染的全部功能主题目录（只读）。"""
    out: list[dict[str, str]] = []
    for c in load_help_catalog():
        cid = str(c.get("id") or "").strip()
        title = str(c.get("title") or "").strip()
        if cid and title:
            out.append({
                "id": cid,
                "title": title,
                "summary": str(c.get("summary_tts") or "").strip(),
                "prompt": "第一次用这台车怎么开始" if cid == "quickstart" else f"怎么使用{title}",
            })
    return out


def format_offline_help(
    cards: list[dict[str, Any]],
    live_ctx: dict[str, Any] | None = None,
    question: str = "",
) -> dict[str, Any]:
    """无云端 LLM 时的本地直答模板（100% 离线可用）。"""
    if not cards:
        msg = "你可以唤醒我说电量多少、有哪些点位，或解锁现场后下发导航取放货与任务流；紧急情况直接喊停止或急停。"
        return {
            "tts": msg,
            "detail": msg,
            "card_ids": [],
            "used_llm": False,
            "guide": _build_guide_payload(
                question=question, cards=[], tts=msg, detail=msg, live_ctx=live_ctx, used_llm=False
            ),
        }
    top = cards[0]
    cid = str(top.get("id") or "")
    title = str(top.get("title") or "使用帮助")
    summary = str(top.get("summary_tts") or "").strip()
    tip = _live_state_tip(cid, live_ctx)
    tts = f"{tip}{summary}" if tip and tip not in summary else summary
    steps = [str(s).strip() for s in (top.get("steps") or []) if str(s).strip()]
    examples = [str(e).strip() for e in (top.get("examples") or []) if str(e).strip()]

    detail_lines = [f"【{title}】"]
    if tip:
        detail_lines.append(f"当前提示：{tip}")
    detail_lines.extend(steps or ([summary] if summary else []))
    if examples:
        detail_lines.append("试试说：" + " / ".join(f"「{e}」" for e in examples[:4]))
    detail = "\n".join(detail_lines)
    final_tts = tts or detail[:75]
    return {
        "tts": final_tts,
        "detail": detail,
        "card_ids": [str(c.get("id") or "") for c in cards],
        "used_llm": False,
        "guide": _build_guide_payload(
            question=question, cards=cards, tts=final_tts, detail=detail, live_ctx=live_ctx, used_llm=False
        ),
    }


async def answer_help_question(
    question: str,
    topic: str = "",
    *,
    cfg: dict[str, Any] | None = None,
    llm=None,
    live_ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """检索本地手册卡片并结合实时状态生成口语播报 + 屏幕详卡；LLM 不可用时自动降级离线模板。"""
    cards = search_help_cards(question, topic, top_k=3)
    if llm is not None and getattr(llm, "enabled", True) and hasattr(llm, "answer_help"):
        try:
            ans, _info = await llm.answer_help(question, cards, live_ctx=live_ctx)
            if isinstance(ans, dict) and ans.get("tts"):
                tts = str(ans["tts"]).strip()
                detail = str(ans.get("detail") or tts).strip()
                return {
                    "tts": tts,
                    "detail": detail,
                    "card_ids": [str(c.get("id") or "") for c in cards],
                    "used_llm": True,
                    "guide": _build_guide_payload(
                        question=question, cards=cards, tts=tts, detail=detail, live_ctx=live_ctx, used_llm=True
                    ),
                }
        except Exception:
            pass
    return format_offline_help(cards, live_ctx, question=question)
