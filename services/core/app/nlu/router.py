"""混合 NLU 路由：规则快路径（可关）→ 云端 LLM；失败不回落规则首命中。

parse_intent(text, llm, cfg) -> list[dict]：
- 无否定的 STOP（停/停止/急停/停下/停车）永远走规则立刻停车
- nlu.rules_enabled 为 true 时，同时满足才跳过 LLM：
  ① 整句只命中一个规则意图
  ② 去掉语气词/连接词后无剩余实词
  ③ 无否定/纠正（不、别、不要、不是、改成、还是）
- 关规则快路径时，非 STOP 句全走 LLM
- LLM 成功则只返回其白名单列表（可为空 []，静默不执行）
- LLM 超时/挂掉/非 JSON → [{"name": "LLM_FAIL", ...}]，整句不执行
"""
import inspect
import re
import time

from ..jarvis.fork_limits import resolve_fork_extend_limits, resolve_fork_lift_limits
from ..jarvis.station_names import resolve_goal_point_name, resolve_station_name
from ..taskflow.matcher import match_flow_name
from .llm import LLMClient, sanitize_chitchat_reply
from .prompts import INTENT_NAMES
from .rules import norm, parse_intent_rule

LLM_FAIL = "LLM_FAIL"

_CONNECTOR_RE = re.compile(r"然后|接着|随后|之后|并且|而且|顺便|先|再|又|就|，|,")
_FILLER_RE = re.compile(r"啊+|吧+|呀+|哦+|呃+|嗯+|哎+|一下")
_NEGATION_RE = re.compile(r"不要|不是|(?<![识分特区级])别|不|改成|还是")
# 「A不A」正反问（如 想不想/贵不贵/能不能/是不是）用于从否定动作守卫中剔除，避免误吞正常闲聊
_POLAR_QUESTION_RE = re.compile(
    r"([\u4e00-\u9fff])不\1|是不是|能不能|要不要|会不会|行不行|好不好|对不对|可不可以|愿不愿意"
)
_EXPLICIT_CMD_NEG_RE = re.compile(r"不要|别|不用|不必|算了|取消|不准|不得|不许|不")
# 「不要控制权/不需要控制权/不用控制权」属于正向释放控制权表达，不被否定门限拦截
_SITE_LOCK_NEG_IDIOM_RE = re.compile(r"^(?:请|帮我|给我)?(?:不要|不需要|不用)(?:现场)?控制权$")
# 分句标点（须夹在有效字符之间，避免 ASR 句尾孤立逗号误伤单句）或明确多步连接词：命中即交 LLM 拆解
_COMPOUND_CLAUSE_RE = re.compile(
    r"(?<=[\w\u4e00-\u9fff])[，,、；;](?=[\w\u4e00-\u9fff])|然后|接着|随后|之后|并且|而且|顺便"
)
# 贪婪站点捕获规则（GOTO_GOAL/TASK_FOLLOW_BACK）槽位中不应出现的动作词/复合衔接词
_GREEDY_SLOT_ACTION_RE = re.compile(
    r"取货|叉货|拿料|上料|下料|搬运|转运|送货|送到|送回|运回|运到|放货|放到|卸货|卸到|叉取|栈板|盲叉|充电|回充|复位|旋转|掉头|"
    r"左转|右转|前进|后退|倒车|升起|放下|升叉|降叉|升到|降到|伸出|收回|伸叉|收叉|"
    r"前往|回到|再去|再回|再送|再取|再升|再降|再伸|再缩|先去|先到|任务流|流程"
)
_GREEDY_STATION_INTENTS = frozenset({"GOTO_GOAL", "TASK_FOLLOW_BACK"})
# 明确询问「急停怎么用/怎么解除急停」等教学问题时不触发立即急停，交由 LLM 识别为 QUERY_HELP；
# 其余任意含 停/急停/停下/停车 的句子仍 100% 毫秒级直达 STOP。
_HELP_ESTOP_QUESTION_RE = re.compile(
    r"(?:怎么|如何|怎样)(?:用|使用|触发|解除|恢复|复位)?急停|急停(?:之?后)?(?:怎么用|如何使用|使用方法|怎么解除|怎么恢复|怎么复位|怎么办|教程|说明)"
)
# 含明显使用教程/问路式疑问词的句子禁止命中非查询类动作规则（如「去哪建图」误命中 GOTO_GOAL），交由 LLM 理解
_HELP_ACTION_BLOCK_RE = re.compile(
    r"怎么|如何|怎样|哪儿|哪里|去哪|教我|教学|教程|手册|说明|指南|使用方法|怎么用|新手|入门"
)
# FLOW_START 流程名允许包含「取货/回充/充电」等业务词，仅拦截明显跨步衔接词
_FLOW_CHAIN_RE = re.compile(r"再执行|再运行|再开始|再从|再帮|再去|再回|再送|再取|再升|再降|再伸|再缩")

_SLOT_REQUIRED = {
    "TASK_HEAD": {"angle": (int, float)},
    "FORK_LIFT_TO": {"n": (int, float)},
    "FORK_LIFT_DELTA": {"delta": (int, float)},
    "FORK_EXTEND_TO": {"n": (int, float)},
    "FORK_EXTEND_DELTA": {"delta": (int, float)},
    "SPEED_SET": {"n": (int, float)},
    "GOTO_GOAL": {"goal": str},
    "PICK_AT": {"goal": str},
    "PLACE_AT": {"goal": str},
    "FLOW_START": {"name": str},
}


def clamp_max_intents(n) -> int:
    try:
        v = int(n)
    except (TypeError, ValueError):
        v = 5
    return max(1, min(8, v))


def _slots_sane(name: str, slots: dict) -> bool:
    required = _SLOT_REQUIRED.get(name)
    if not required:
        return True
    for key, types in required.items():
        v = slots.get(key)
        if isinstance(v, bool) or not isinstance(v, types):
            return False
        if isinstance(v, str) and not v.strip():
            return False
    return True


def has_negation(text: str) -> bool:
    return bool(_NEGATION_RE.search(norm(text)))


def _strip_fillers(text: str) -> str:
    return _FILLER_RE.sub("", _CONNECTOR_RE.sub("", text)).strip()


def residual_after_first(text: str, first: dict) -> str:
    """去掉首个规则命中区间、语气词与连接词后的残余。"""
    normed = norm(text)
    s, e = first.get("span", (0, 0))
    return _strip_fillers(normed[:s] + normed[e:])


def leftover_needs_llm(text: str, first: dict) -> bool:
    """残余为空，或残余仍只是同一意图，则不需要因残余走 LLM。"""
    residual = residual_after_first(text, first)
    if not residual:
        return False
    nxt = parse_intent_rule(residual)
    if nxt["name"] == first["name"]:
        ns, ne = nxt.get("span", (0, 0))
        rest = _strip_fillers(residual[:ns] + residual[ne:])
        return bool(rest)
    return True


def is_immediate_stop(text: str) -> bool:
    if has_negation(text):
        return False
    normed = norm(text)
    if _HELP_ESTOP_QUESTION_RE.search(normed):
        return False
    return parse_intent_rule(text)["name"] == "STOP"


def rules_enabled(cfg: dict | None) -> bool:
    nlu = (cfg or {}).get("nlu") or {}
    return bool(nlu.get("rules_enabled", True))


def chitchat_enabled(cfg: dict | None) -> bool:
    nlu = (cfg or {}).get("nlu") or {}
    return bool(nlu.get("chitchat_enabled", True))


def _is_negated_action_command(text: str, rule_first: dict | None) -> bool:
    """判定句子是否为明确否定的控制/动作指令（如「不要前进」「算了别去p1」），避免误吞正反问闲聊。"""
    if not isinstance(rule_first, dict):
        return False
    iname = str(rule_first.get("name") or "")
    if not iname or iname == "UNKNOWN" or iname.startswith("QUERY_"):
        return False
    normed = norm(text)
    s, _e = rule_first.get("span", (0, 0))
    prefix = normed[: max(0, int(s))]
    cleaned_prefix = _POLAR_QUESTION_RE.sub("", prefix)
    return bool(_EXPLICIT_CMD_NEG_RE.search(cleaned_prefix))


def _greedy_slot_polluted(first: dict) -> bool:
    """检查贪婪捕获类规则是否把后续动作/连接词一并吞入站点或流程名槽位。"""
    iname = first.get("name")
    slots = first.get("slots") or {}
    if iname in _GREEDY_STATION_INTENTS:
        for key in ("goal", "start_name", "target_name"):
            v = slots.get(key)
            if isinstance(v, str) and _GREEDY_SLOT_ACTION_RE.search(v):
                return True
        return False
    if iname == "FLOW_START":
        v = slots.get("name")
        return isinstance(v, str) and bool(_FLOW_CHAIN_RE.search(v))
    return False


def _accepts_kwarg(fn, name: str) -> bool:
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(
        p.name == name or p.kind == inspect.Parameter.VAR_KEYWORD
        for p in params
    )


def _accepts_map_context(fn) -> bool:
    return _accepts_kwarg(fn, "map_context")


def rule_route(text: str, cfg: dict | None = None) -> tuple[str, list]:
    """规则门限。返回 (via, intents)，via ∈ rule | need_llm。"""
    first = parse_intent_rule(text)
    if is_immediate_stop(text):
        return "rule", [first]
    if not rules_enabled(cfg):
        return "need_llm", [first]
    neg_blocked = has_negation(text) and not (
        first["name"] == "SITE_LOCK" and bool(_SITE_LOCK_NEG_IDIOM_RE.fullmatch(norm(text)))
    )
    help_blocked = (
        not str(first.get("name") or "").startswith("QUERY_")
        and bool(_HELP_ACTION_BLOCK_RE.search(norm(text)))
    )
    if (
        first["name"] == "UNKNOWN"
        or not _slots_sane(first["name"], first.get("slots") or {})
        or neg_blocked
        or help_blocked
        or bool(_COMPOUND_CLAUSE_RE.search(text or ""))
        or _greedy_slot_polluted(first)
        or leftover_needs_llm(text, first)
    ):
        return "need_llm", [first]
    return "rule", [first]


def _rule_needs_context_fallback(
    first: dict,
    cfg: dict | None,
    map_context: dict | None,
) -> str | None:
    """规则命中 GOTO_GOAL/FLOW_START 但上下文查无目标时，返回回退原因以交由 LLM 结合上下文纠偏。"""
    if not isinstance(map_context, dict):
        return None
    iname = first.get("name")
    slots = first.get("slots") or {}
    if iname == "GOTO_GOAL":
        pts = map_context.get("points") or []
        if not pts:
            return None
        goal = str(slots.get("goal") or "").strip()
        standby = str(
            map_context.get("standby_point") or ((cfg or {}).get("nlu") or {}).get("standby_point") or ""
        ).strip()
        aliases = map_context.get("point_aliases") if isinstance(map_context.get("point_aliases"), dict) else None
        if resolve_goal_point_name(goal, pts, standby, aliases=aliases) is None:
            return "point_not_found"
    elif iname == "FLOW_START":
        flows = [str(f).strip() for f in (map_context.get("flows") or []) if str(f or "").strip()]
        if not flows:
            return None
        fname = str(slots.get("name") or "").strip()
        if not fname:
            return "flow_not_found"
        if any(f.lower() == fname.lower() for f in flows):
            return None
        best, cands = match_flow_name(fname, [{"id": f, "name": f} for f in flows])
        if best is None or (len(cands) >= 2 and cands[0]["score"] - cands[1]["score"] < 0.15):
            return "flow_not_found"
    return None


def sanitize_slots(
    name: str,
    slots: dict,
    cfg: dict | None,
    map_names: list[str] | None = None,
    point_aliases: dict[str, list[str]] | None = None,
) -> dict:
    """LLM 事后校正：高度/速度夹紧；站点名优先对齐地图，否则剥「点」并 ASCII 小写。不改入参。"""
    out = dict(slots or {})
    cfg = cfg or {}
    if name == "FORK_LIFT_TO":
        n = out.get("n")
        if isinstance(n, bool) or not isinstance(n, (int, float)):
            return out
        if n <= 10:
            n = n * 1000
        n = int(round(n))
        lo, hi = resolve_fork_lift_limits(cfg)
        out["n"] = max(lo, min(hi, n))
    elif name == "FORK_EXTEND_TO":
        n = out.get("n")
        if isinstance(n, bool) or not isinstance(n, (int, float)):
            return out
        n = int(round(n))
        lo, hi = resolve_fork_extend_limits(cfg)
        out["n"] = max(lo, min(hi, n))
    elif name in ("FORK_LIFT_DELTA", "FORK_EXTEND_DELTA"):
        d = out.get("delta")
        if isinstance(d, bool) or not isinstance(d, (int, float)):
            return out
        out["delta"] = int(round(d))
    elif name == "SPEED_SET":
        n = out.get("n")
        if isinstance(n, bool) or not isinstance(n, (int, float)):
            return out
        n = int(round(n))
        sp = cfg.get("speed") or {}
        hi = int(sp.get("max", 1000))
        lo = int(sp.get("step", 100))
        out["n"] = max(lo, min(hi, n))
    elif name == "PICK_AT":
        raw_mode = out.get("mode")
        if raw_mode is not None:
            m = str(raw_mode).strip().lower()
            if m in ("blind", "vision"):
                out["mode"] = m
            else:
                out.pop("mode", None)
    elif name == "QUERY_HELP":
        raw_topic = out.get("topic")
        if isinstance(raw_topic, str) and raw_topic.strip():
            out["topic"] = raw_topic.strip()[:40]
        else:
            out.pop("topic", None)
    for key in ("start_name", "target_name", "goal"):
        v = out.get(key)
        if isinstance(v, str) and v.strip() and v != "auto":
            out[key] = resolve_station_name(v, map_names, aliases=point_aliases)
    return out


def _fail(text: str) -> list:
    return [{"name": LLM_FAIL, "slots": {}, "raw_text": text}]


def _log(via: str, text: str, names: list[str]) -> None:
    preview = text if len(text) <= 40 else text[:40] + "…"
    print(f"[forkai-core] nlu via={via} text={preview!r} intents={names}", flush=True)


def _fill_meta(meta: dict | None, **fields) -> None:
    if meta is None:
        return
    meta.clear()
    meta.update(fields)


async def parse_intent(
    text: str,
    llm: LLMClient | None,
    cfg: dict | None = None,
    meta: dict | None = None,
    on_llm_start=None,
    map_context: dict | None = None,
    chitchat_context: dict | None = None,
) -> list:
    cfg = cfg if cfg is not None else (getattr(llm, "_cfg", None) if llm is not None else {})
    t_rule = time.perf_counter()
    via, intents = rule_route(text, cfg)
    rule_first = intents[0] if intents else None
    rule_candidate = rule_first["name"] if rule_first else None
    rule_fallback_reason: str | None = None
    rule_fallback_intents: list | None = None
    if via == "rule":
        fb_reason = (
            _rule_needs_context_fallback(intents[0], cfg, map_context)
            if len(intents) == 1
            else None
        )
        if fb_reason and llm is not None and getattr(llm, "enabled", True):
            rule_fallback_reason = fb_reason
            rule_fallback_intents = intents
        else:
            rule_ms = int((time.perf_counter() - t_rule) * 1000)
            _fill_meta(
                meta,
                via="rule",
                ruleMatched=rule_candidate,
                model=None,
                ms=rule_ms,
                error=None,
                rawContent=None,
                rawExtracted=None,
                droppedIntents=[],
            )
            _log("rule", text, [i["name"] for i in intents])
            return intents

    if llm is None:
        _fill_meta(meta, via="llm_fail", model=None, ms=0, error="no_llm")
        _log("llm_fail", text, [LLM_FAIL])
        return _fail(text)

    if on_llm_start is not None:
        try:
            on_llm_start()
        except Exception:
            pass

    t0 = time.perf_counter()
    info: dict = {}
    if meta is not None and hasattr(llm, "extract_detailed"):
        fn = llm.extract_detailed
        kwargs: dict = {}
        if _accepts_map_context(fn):
            kwargs["map_context"] = map_context
        if chitchat_context is not None and _accepts_kwarg(fn, "chitchat_context"):
            kwargs["chitchat_context"] = chitchat_context
        extracted, info = await fn(text, **kwargs)
    else:
        fn = llm.extract
        kwargs = {}
        if _accepts_map_context(fn):
            kwargs["map_context"] = map_context
        if chitchat_context is not None and _accepts_kwarg(fn, "chitchat_context"):
            kwargs["chitchat_context"] = chitchat_context
        extracted = await fn(text, **kwargs)
    elapsed = int((time.perf_counter() - t0) * 1000)
    info = info or {}
    if extracted is None:
        if rule_fallback_intents is not None:
            _fill_meta(
                meta,
                via="rule",
                ruleMatched=rule_candidate,
                ruleFallbackReason=rule_fallback_reason,
                ruleFallbackMiss=True,
                model=info.get("model"),
                ms=info.get("ms", elapsed),
                error=info.get("error") or "失败",
                rawContent=info.get("rawContent"),
                rawExtracted=None,
                droppedIntents=[],
            )
            _log("rule", text, [i["name"] for i in rule_fallback_intents])
            return rule_fallback_intents
        _fill_meta(
            meta,
            via="llm_fail",
            ruleCandidate=rule_candidate,
            model=info.get("model"),
            ms=info.get("ms", elapsed),
            error=info.get("error") or "失败",
            finish=info.get("finish"),
            thinking=info.get("thinking"),
            contentPreview=info.get("contentPreview"),
            rawContent=info.get("rawContent"),
            reasoningPreview=info.get("reasoningPreview"),
            rawExtracted=None,
            droppedIntents=[],
        )
        _log("llm_fail", text, [LLM_FAIL])
        return _fail(text)

    max_n = clamp_max_intents((cfg or {}).get("nlu", {}).get("max_intents", 5))
    map_names = (map_context or {}).get("points") if isinstance(map_context, dict) else None
    point_aliases = (map_context or {}).get("point_aliases") if isinstance(map_context, dict) else None
    valid = []
    dropped = []
    for e in extracted:
        name = e.get("intent")
        slots = e.get("slots") if isinstance(e.get("slots"), dict) else {}
        if name not in INTENT_NAMES or name == LLM_FAIL:
            dropped.append({"intent": name, "slots": slots, "reason": "unknown_intent"})
            continue
        if not _slots_sane(name, slots):
            dropped.append({"intent": name, "slots": slots, "reason": "invalid_slots"})
            continue
        if len(valid) >= max_n:
            dropped.append({"intent": name, "slots": slots, "reason": "exceeds_max_intents"})
            continue
        valid.append({
            "name": name,
            "slots": sanitize_slots(name, slots, cfg, map_names=map_names, point_aliases=point_aliases),
            "raw_text": text,
        })

    common = {
        "ruleCandidate": rule_candidate,
        "ruleFallbackReason": rule_fallback_reason,
        "model": info.get("model"),
        "fallbackFrom": info.get("fallbackFrom"),
        "ms": info.get("ms", elapsed),
        "finish": info.get("finish"),
        "thinking": info.get("thinking"),
        "contentPreview": info.get("contentPreview"),
        "rawContent": info.get("rawContent"),
        "reasoningPreview": info.get("reasoningPreview"),
        "rawExtracted": extracted,
        "droppedIntents": dropped,
    }
    if not valid:
        if rule_fallback_intents is not None:
            _fill_meta(
                meta,
                via="rule",
                ruleMatched=rule_candidate,
                ruleFallbackMiss=True,
                error=None,
                **common,
            )
            _log("rule", text, [i["name"] for i in rule_fallback_intents])
            return rule_fallback_intents
        # 仅在纯空意图（无丢弃的非法/缺槽指令）、非明确否定的动作指令且开关启用时采纳只读闲聊回复
        negated_command = _is_negated_action_command(text, rule_first)
        chitchat_reply = (
            sanitize_chitchat_reply(info.get("reply"))
            if (chitchat_enabled(cfg) and not dropped and not negated_command)
            else ""
        )
        if chitchat_reply:
            _fill_meta(
                meta,
                via="llm_chitchat",
                chitchatReply=chitchat_reply,
                error=None,
                **common,
            )
            _log("llm_chitchat", text, [])
            return []
        _fill_meta(meta, via="llm_empty", error=None, **common)
        _log("llm_empty", text, [])
        return []
    _fill_meta(meta, via="llm", error=None, **common)
    _log("llm", text, [i["name"] for i in valid])
    return valid
