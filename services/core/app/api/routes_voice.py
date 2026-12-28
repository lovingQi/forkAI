"""语音文本路由（run_utterance 主流程 1:1 对齐 index.ts 144-208 行）。

cabin 通道先匹配唤醒词 → arm_wake + TTS wake_ack(target=vehicle) + broadcast tts/wake_armed
→ 若剥离唤醒词后为空则只应声不执行意图；否则 parse_intent → executor.handle
→ render 话术 → resolve_target → speak → broadcast intent + tts → 返回结果。
/api/voice/stop 等价于以 ptt 通道跑 run_utterance("停止")。
"""
import asyncio
import json
import re
import time

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response

from ..asr.cloud import (
    ASRError,
    asr_display_name,
    cloud_asr_enabled,
    current_asr_model,
    list_asr_models,
    load_probe_wav,
    probe_asr_model,
    transcribe,
)
from ..asr.kws import AdaptiveSpeechVad, StandbySilenceGate, sanitize_wake_word
from ..asr.pcm_wav import pcm16_stats, pcm16_to_wav
from ..config import now_ms, save_runtime_models
from ..hmi.point_profiles import resolve_active_map_entry
from ..nlu.llm import LLM_CATALOG, LLM_CATALOG_IDS, current_llm_model
from ..nlu.router import LLM_FAIL, clamp_max_intents, has_negation, parse_intent
from ..trace_labels import SENT_INTENTS, fmt_intents, intent_step
from ..nlu.rules import correct_asr, match_wake_word, parse_intent_rule, wake_word_pattern
from ..speak import render, resolve_target
from ..g2a import G2A_TTS_VOICES, is_g2a_tts
from ..tts.cloud import current_tts_model, current_tts_voice, list_tts_models, list_tts_voices, tts_display_name
from ..tts.cache import cache_clear, cache_stats
from ..tts.prewarm import start_prewarm, stop_prewarm
from ..tts.service import synthesize
from .deps import auth, read_body

router = APIRouter()

# 唤醒词剥离：对齐 index.ts 169 行，但按同音字等价组匹配（见 nlu.rules）。
_WAKE_STRIP_BASE = wake_word_pattern("玖物，玖物") + "|" + wake_word_pattern("九物九物")


def _strip_wake_words(text: str, wake_words: list) -> str:
    patterns = [_WAKE_STRIP_BASE] + [wake_word_pattern(str(w)) for w in wake_words]
    stripped = re.sub("|".join(patterns), "", text)
    return re.sub(r"^[\s，,。\.!！？?、；;：:]+|[\s，,。\.!！？?、；;：:]+$", "", stripped)


def _wire_intent(intent: dict) -> dict:
    """内部 dict(name/slots/raw_text) → 线格式 ParsedIntent(name/slots/rawText)。"""
    return {
        "name": intent["name"],
        "slots": intent.get("slots", {}),
        "rawText": intent.get("raw_text", ""),
    }


_MOVE_NAMES = frozenset({"MOVE_FWD", "MOVE_BACK"})
_TURN_NAMES = frozenset({"TURN_LEFT", "TURN_RIGHT"})


def coalesce_drive_intents(intents: list) -> list:
    """相邻的前进/后退 + 左转/右转合成一条 DRIVE_COMBINED（真车单条 drive）。"""
    if not intents:
        return intents
    out: list = []
    i = 0
    while i < len(intents):
        a = intents[i]
        b = intents[i + 1] if i + 1 < len(intents) else None
        an = a.get("name")
        bn = b.get("name") if b else None
        if b and (
            (an in _MOVE_NAMES and bn in _TURN_NAMES)
            or (an in _TURN_NAMES and bn in _MOVE_NAMES)
        ):
            move = a if an in _MOVE_NAMES else b
            turn = a if an in _TURN_NAMES else b
            out.append(
                {
                    "name": "DRIVE_COMBINED",
                    "slots": {"move": move["name"], "turn": turn["name"]},
                    "raw_text": (a.get("raw_text") or "") or (b.get("raw_text") or ""),
                }
            )
            i += 2
            continue
        out.append(a)
        i += 1
    return out


def _emit_nlu(tracer, trace_id, meta, intent_list, cfg) -> None:
    via = (meta or {}).get("via")
    ms = (meta or {}).get("ms")
    if ms is None:
        ms = (meta or {}).get("dur_ms")
    model = (meta or {}).get("model") or current_llm_model(cfg)
    preview = {
        "contentPreview": (meta or {}).get("contentPreview"),
        "reasoningPreview": (meta or {}).get("reasoningPreview"),
    }
    shown = [i for i in (intent_list or []) if i.get("name") != LLM_FAIL]
    if via == "rule":
        _emit(
            tracer,
            "NLU",
            f"规则快路径：{fmt_intents(shown)}",
            status="ok",
            dur_ms=ms,
            trace_id=trace_id,
            data={"metric": {"kind": "rules", "where": "local", "ok": True, "ms": ms}},
        )
    elif via == "llm":
        _emit(
            tracer,
            "NLU",
            f"LLM {model} 理解为：{fmt_intents(shown)}",
            status="ok",
            dur_ms=ms,
            trace_id=trace_id,
            data={
                "metric": {"kind": "llm", "model": model, "where": "cloud", "ok": True, "ms": ms},
                **preview,
            },
        )
    elif via == "llm_empty":
        _emit(
            tracer,
            "NLU",
            "LLM 判定无可执行指令（静默）",
            status="warn",
            dur_ms=ms,
            trace_id=trace_id,
            data={
                "metric": {"kind": "llm", "model": model, "where": "cloud", "ok": False, "ms": ms},
                **preview,
            },
        )
    elif via == "llm_fail":
        err = (meta or {}).get("error") or "失败"
        _emit(
            tracer,
            "NLU",
            f"LLM 失败（{err}）· 整句不执行",
            status="fail",
            dur_ms=ms,
            trace_id=trace_id,
            data={
                "metric": {"kind": "llm", "model": model, "where": "cloud", "ok": False, "ms": ms},
                **preview,
            },
        )


def _tracer_of(obj):
    app = getattr(obj, "app", None)
    if app is None:
        return None
    return getattr(app.state, "tracer", None)


def _emit(tracer, *args, **kwargs) -> None:
    if tracer is None:
        return
    try:
        tracer.emit(*args, **kwargs)
    except Exception:
        pass


def _emit_tts(tracer, spoken: dict, *, trace_id=None) -> None:
    engine = str((spoken or {}).get("engine") or "")
    if engine in ("cloud", "cloud-cache"):
        where = "cloud"
    elif engine == "piper":
        where = "local"
    else:
        where = "browser"
    raw_ms = (spoken or {}).get("ms")
    tts_ms = (
        int(raw_ms)
        if isinstance(raw_ms, (int, float)) and not isinstance(raw_ms, bool)
        else None
    )
    metric = {"kind": "tts", "engine": engine, "where": where, "ok": True}
    if tts_ms is not None:
        metric["ms"] = tts_ms
    _emit(
        tracer,
        "SAY",
        str((spoken or {}).get("text") or ""),
        status="ok",
        dur_ms=tts_ms,
        trace_id=trace_id,
        data={"metric": metric},
    )


def _mission(tracer, name, *args, **kwargs) -> None:
    if tracer is None:
        return
    try:
        getattr(tracer, name)(*args, **kwargs)
    except Exception:
        pass


async def _build_map_context(request: Request, cfg: dict) -> dict | None:
    """读取当前地图点位、别名、充电桩与已保存任务流名称（含可选 standby_point），供 LLM 对齐站点名与任务流名。"""
    jarvis = getattr(request.app.state, "jarvis", None)
    flow_store = getattr(request.app.state, "flow_store", None)
    point_profiles = getattr(request.app.state, "point_profiles", None)
    vehicle_maps = getattr(request.app.state, "vehicle_maps", None)
    points: list[str] = []
    docks: list[str] = []
    flows: list[str] = []
    point_aliases: dict[str, list[str]] = {}
    if jarvis is not None:
        try:
            points = list(await jarvis.path_point_names() or [])
        except Exception:
            points = []
        try:
            docks = list(await jarvis.dock_names() or [])
        except Exception:
            docks = []
    if point_profiles is not None:
        try:
            cached_st = getattr(jarvis, "_state_cache", None) if jarvis is not None else None
            st_map = str((cached_st or {}).get("map_name") or "") if isinstance(cached_st, dict) else ""
            map_entry = resolve_active_map_entry(vehicle_maps, st_map)
            if map_entry:
                point_aliases = point_profiles.get_aliases(map_entry)
        except Exception:
            point_aliases = {}
    if flow_store is not None:
        try:
            seen_flows: set[str] = set()
            for item in await flow_store.list() or []:
                fname = str((item or {}).get("name") or "").strip()
                if fname and fname not in seen_flows:
                    seen_flows.add(fname)
                    flows.append(fname)
        except Exception:
            flows = []
    standby = str((cfg.get("nlu") or {}).get("standby_point") or "").strip()
    if not points and not docks and not standby and not flows and not point_aliases:
        return None
    return {
        "points": points,
        "docks": docks,
        "standby_point": standby,
        "flows": flows,
        "point_aliases": point_aliases,
    }


def _audit_of(req):
    return getattr(req.app.state, "voice_audit", None)


def _compact_context(map_ctx: dict | None, req) -> dict | None:
    jarvis = getattr(req.app.state, "jarvis", None)
    cached_st = getattr(jarvis, "_state_cache", None) if jarvis is not None else None
    map_name = str((cached_st or {}).get("map_name") or "").strip() if isinstance(cached_st, dict) else ""
    if not map_ctx and not map_name:
        return None
    mc = map_ctx or {}
    pts = list(mc.get("points") or [])
    return {
        "mapName": map_name or None,
        "pointsCount": len(pts),
        "points": pts[:60],
        "pointAliases": mc.get("point_aliases") or {},
        "flows": list(mc.get("flows") or [])[:40],
        "standbyPoint": mc.get("standby_point") or None,
    }


def _record_utterance_audit(
    req,
    *,
    trace_id: str | None,
    client_id: str,
    channel: str,
    raw_input: str,
    after_wake: str,
    corrected: str,
    dlg_before: str | None,
    asr_info: dict | None,
    map_ctx: dict | None,
    nlu_meta: dict,
    wire_intents: list,
    compiled_as_compound: bool,
    plan_segments: int | None,
    plan_nodes: list | None,
    out: dict,
    awaiting: bool,
    t_start: float,
) -> None:
    audit = _audit_of(req)
    if audit is None:
        return
    via = nlu_meta.get("via") or nlu_meta.get("source") or "unknown"
    first_name = (wire_intents[0].get("name") if wire_intents else None) or (out.get("intent") or {}).get("name")
    user_decision = None
    reply_to = None
    if dlg_before == "confirm" and first_name in ("CONFIRM", "CANCEL"):
        user_decision = "confirmed" if first_name == "CONFIRM" else "cancelled"
        reply_to = audit.pop_pending(client_id)
    elif awaiting:
        audit.mark_awaiting(client_id, trace_id, corrected, str(out.get("utterance") or ""))
    elif dlg_before == "confirm":
        # 用户在待确认期间直接改说新指令，清掉旧待确认记录
        audit.clear_pending(client_id)

    entry: dict = {
        "traceId": trace_id,
        "clientId": client_id,
        "channel": channel,
        "dialogStageBefore": dlg_before,
        "rawInput": raw_input,
        "afterWakeStrip": after_wake,
        "correctedText": corrected,
        "asrChanged": corrected != after_wake,
        "asr": asr_info or {"source": "text", "rawText": raw_input},
        "context": _compact_context(map_ctx, req),
        "nlu": {
            "via": via,
            "ruleMatched": nlu_meta.get("ruleMatched"),
            "ruleCandidate": nlu_meta.get("ruleCandidate"),
            "ruleFallbackReason": nlu_meta.get("ruleFallbackReason"),
            "ruleFallbackMiss": nlu_meta.get("ruleFallbackMiss"),
            "model": nlu_meta.get("model"),
            "ms": nlu_meta.get("ms") if nlu_meta.get("ms") is not None else nlu_meta.get("dur_ms"),
            "thinking": nlu_meta.get("thinking"),
            "finish": nlu_meta.get("finish"),
            "error": nlu_meta.get("error"),
            "rawContent": nlu_meta.get("rawContent"),
            "reasoningPreview": nlu_meta.get("reasoningPreview"),
            "rawExtracted": nlu_meta.get("rawExtracted"),
            "droppedIntents": nlu_meta.get("droppedIntents") or [],
            "finalIntents": wire_intents,
        },
        "plan": {
            "compiledAsCompound": compiled_as_compound,
            "segments": plan_segments,
            "nodeCount": len(plan_nodes) if isinstance(plan_nodes, list) else 0,
            "nodes": plan_nodes or [],
        },
        "result": {
            "succeed": bool(out.get("succeed", False)),
            "awaiting": bool(awaiting),
            "errorCode": out.get("errorCode"),
            "utterance": str(out.get("utterance") or ""),
            "totalMs": int((time.perf_counter() - t_start) * 1000),
        },
    }
    if user_decision:
        entry["userDecision"] = user_decision
    if isinstance(reply_to, dict):
        entry["replyToTraceId"] = reply_to.get("traceId")
        entry["replyToText"] = reply_to.get("text")
        entry["replyToUtterance"] = reply_to.get("utterance")
    audit.record(entry)


async def run_utterance(
    request: Request,
    client_id: str,
    channel: str,
    text: str,
    trace_id: str | None = None,
    *,
    force_rule: bool = False,
    asr_info: dict | None = None,
) -> dict:
    t_start = time.perf_counter()
    raw_input_text = text
    cfg = request.app.state.cfg
    sessions = request.app.state.sessions
    bus = request.app.state.bus
    executor = request.app.state.executor
    tracer = _tracer_of(request)
    if tracer is not None:
        if trace_id:
            tracer.bind(trace_id)
        else:
            trace_id = tracer.begin("utterance", text)
            _emit(tracer, "HEAR", f"文本输入：{text}（{channel}）", status="ok", trace_id=trace_id)

    wake_ok = False
    if channel == "cabin" and match_wake_word(text, cfg["wakeWords"]):
        sessions.arm_wake(client_id)
        wake_ok = True
        _emit(tracer, "HEAR", f"唤醒词：{text}", status="ok", trace_id=trace_id)
        wake_text = render("wake_ack")
        spoken = await synthesize(wake_text, "wake", cfg)
        bus.broadcast(
            "tts",
            {
                "text": spoken["text"],
                "style": "wake",
                "target": "vehicle",
                "audioBase64": spoken["audio_base64"],
                "ttsEngine": spoken["engine"],
                "ttsMs": spoken.get("ms"),
                "clientId": client_id,
            },
        )
        bus.broadcast(
            "wake_armed", {"clientId": client_id, "until": now_ms() + cfg["wakeArmMs"]}
        )
        # if utterance is ONLY wake word, stop here
        stripped = _strip_wake_words(text, cfg["wakeWords"]).strip()
        if not stripped:
            return {"succeed": True, "intent": {"name": "WAKE"}, "utterance": wake_text}
        text = stripped
    elif match_wake_word(text, cfg["wakeWords"]):
        # ptt 通道唤醒词短路：纯唤醒词只应声，不进 NLU/LLM
        # （否则 0.5B 会把"玖物玖物"硬映射成 QUERY_FORK_HEIGHT 等错误意图）；
        # 混合指令剥离唤醒词后继续解析
        stripped = _strip_wake_words(text, cfg["wakeWords"]).strip()
        if not stripped:
            _emit(tracer, "HEAR", f"唤醒词：{text}", status="ok", trace_id=trace_id)
            wake_text = render("wake_ack")
            spoken = await synthesize(wake_text, "wake", cfg)
            bus.broadcast(
                "tts",
                {
                    "text": spoken["text"],
                    "style": "wake",
                    "target": "device",
                    "audioBase64": spoken["audio_base64"],
                    "ttsEngine": spoken["engine"],
                    "ttsMs": spoken.get("ms"),
                    "clientId": client_id,
                },
            )
            return {"succeed": True, "intent": {"name": "WAKE"}, "utterance": wake_text}
        text = stripped

    corrected = correct_asr(text)
    if corrected != text:
        _emit(tracer, "NLU", f"纠偏：{text} → {corrected}", status="info", trace_id=trace_id)
    nlu_meta: dict = {}

    def _on_llm_start() -> None:
        model = current_llm_model(cfg)
        _emit(
            tracer,
            "NLU",
            f"调用 LLM {model} 理解",
            status="running",
            trace_id=trace_id,
            data={"metric": {"kind": "llm", "model": model, "where": "cloud", "ok": False}},
        )

    # 离线 KWS 快捷指令：直接走本地规则（0ms，不走云端 LLM）
    # 用 peek 避免在 executor.handle 的 check_timeout 前提前清除过期会话，保证超时后说「确认」准确播报 timeout_cancel
    dlg_session = executor._dialogue.peek(client_id)
    dlg_before = dlg_session.get("stage") if isinstance(dlg_session, dict) else None
    map_ctx: dict | None = None
    if force_rule:
        t_rule = time.perf_counter()
        hit = parse_intent_rule(corrected)
        rule_ms = int((time.perf_counter() - t_rule) * 1000)
        intent_list = [hit] if hit.get("name") != "UNKNOWN" else []
        nlu_meta = {"via": "rule", "source": "rule", "ruleMatched": hit.get("name"), "ms": rule_ms, "dur_ms": rule_ms}
    # 多轮追问/确认挂起期：追问续答与确认/取消/停止直达本地规则，不走云端 LLM
    # （避免关规则快路径时 LLM 对「95」「要」「不要」「p1点」返回空数组 [] 导致续答被吞，同时消除每轮等待延迟）
    elif dlg_session is not None and dlg_session.get("stage") == "collect":
        t_rule = time.perf_counter()
        hit = parse_intent_rule(corrected)
        rule_ms = int((time.perf_counter() - t_rule) * 1000)
        if hit.get("name") in ("STOP", "CANCEL", "FLOW_CANCEL", "CONFIRM"):
            intent_list = [hit]
        else:
            intent_list = [{"name": "UNKNOWN", "slots": {}, "raw_text": corrected}]
        nlu_meta = {"via": "rule", "source": "rule", "ruleMatched": intent_list[0].get("name"), "ms": rule_ms, "dur_ms": rule_ms}
    elif dlg_session is not None and dlg_session.get("stage") == "confirm":
        t_rule = time.perf_counter()
        hit = parse_intent_rule(corrected)
        rule_ms = int((time.perf_counter() - t_rule) * 1000)
        if hit.get("name") in ("STOP", "CANCEL", "FLOW_CANCEL", "CONFIRM"):
            intent_list = [hit]
            nlu_meta = {"via": "rule", "source": "rule", "ruleMatched": hit.get("name"), "ms": rule_ms, "dur_ms": rule_ms}
        else:
            map_ctx = await _build_map_context(request, cfg)
            intent_list = await parse_intent(
                corrected,
                getattr(request.app.state, "llm", None),
                cfg,
                nlu_meta,
                _on_llm_start,
                map_context=map_ctx,
            )
    else:
        map_ctx = await _build_map_context(request, cfg)
        intent_list = await parse_intent(
            corrected,
            getattr(request.app.state, "llm", None),
            cfg,
            nlu_meta,
            _on_llm_start,
            map_context=map_ctx,
        )
    intent_list = coalesce_drive_intents(intent_list)
    _emit_nlu(tracer, trace_id, nlu_meta, intent_list, cfg)
    ctx = {
        "client_id": client_id,
        "channel": channel,
        "wake_ok": wake_ok,
        "text": corrected,
        "auto_localize": getattr(request.app.state, "auto_localize", None),
    }

    if not intent_list:
        unknown = {"name": "UNKNOWN", "slots": {}, "raw_text": corrected}
        # PTT 主动按键说话且非否定句时给出轻提示，避免操作员误以为系统卡死或 LLM 失败；
        # 否定句（如「不要前进」）与 cabin 通道保持静默，防背景人声误报。
        if channel == "ptt" and not has_negation(corrected):
            utterance = render("fail_ununderstood")
            spoken = await synthesize(utterance, "fail", cfg)
            bus.broadcast(
                "intent",
                {
                    "clientId": client_id,
                    "channel": channel,
                    "intent": _wire_intent(unknown),
                    "ok": False,
                    "errorCode": "ununderstood",
                    "utterance": utterance,
                },
            )
            bus.broadcast(
                "tts",
                {
                    "text": spoken["text"],
                    "style": "fail",
                    "target": "device",
                    "audioBase64": spoken["audio_base64"],
                    "ttsEngine": spoken["engine"],
                    "clientId": client_id,
                },
            )
            out_empty = {
                "succeed": False,
                "intent": _wire_intent(unknown),
                "errorCode": "ununderstood",
                "utterance": utterance,
                "intents": [],
                "target": "device",
            }
            if spoken["audio_base64"] is not None:
                out_empty["audioBase64"] = spoken["audio_base64"]
            if spoken["engine"]:
                out_empty["ttsEngine"] = spoken["engine"]
        else:
            out_empty = {
                "succeed": True,
                "intent": _wire_intent(unknown),
                "utterance": "",
                "intents": [],
            }
        _record_utterance_audit(
            request,
            trace_id=trace_id,
            client_id=client_id,
            channel=channel,
            raw_input=raw_input_text,
            after_wake=text,
            corrected=corrected,
            dlg_before=dlg_before,
            asr_info=asr_info,
            map_ctx=map_ctx,
            nlu_meta=nlu_meta,
            wire_intents=[],
            compiled_as_compound=False,
            plan_segments=None,
            plan_nodes=None,
            out=out_empty,
            awaiting=False,
            t_start=t_start,
        )
        return out_empty

    if intent_list[0]["name"] == LLM_FAIL:
        utterance = render("fail_nlu")
        spoken = await synthesize(utterance, "fail", cfg)
        unknown = {"name": "UNKNOWN", "slots": {}, "raw_text": corrected}
        bus.broadcast(
            "intent",
            {
                "clientId": client_id,
                "channel": channel,
                "intent": _wire_intent(unknown),
                "ok": False,
                "errorCode": "nlu_fail",
                "utterance": utterance,
            },
        )
        bus.broadcast(
            "tts",
            {
                "text": spoken["text"],
                "style": "fail",
                "target": "device",
                "audioBase64": spoken["audio_base64"],
                "ttsEngine": spoken["engine"],
                "ttsMs": spoken.get("ms"),
                "clientId": client_id,
            },
        )
        out = {
            "succeed": False,
            "intent": _wire_intent(unknown),
            "errorCode": "nlu_fail",
            "utterance": utterance,
            "intents": [],
        }
        if spoken["audio_base64"] is not None:
            out["audioBase64"] = spoken["audio_base64"]
        if spoken["engine"]:
            out["ttsEngine"] = spoken["engine"]
        out["target"] = "device"
        _record_utterance_audit(
            request,
            trace_id=trace_id,
            client_id=client_id,
            channel=channel,
            raw_input=raw_input_text,
            after_wake=text,
            corrected=corrected,
            dlg_before=dlg_before,
            asr_info=asr_info,
            map_ctx=map_ctx,
            nlu_meta=nlu_meta,
            wire_intents=[],
            compiled_as_compound=False,
            plan_segments=None,
            plan_nodes=None,
            out=out,
            awaiting=False,
            t_start=t_start,
        )
        return out

    wire_intents = [_wire_intent(i) for i in intent_list]
    out: dict | None = None
    steps = [intent_step(it, i) for i, it in enumerate(intent_list)]
    _mission(tracer, "mission_begin", trace_id, "voice", corrected, steps)
    calls = " → ".join(s["call"] for s in steps)
    _emit(tracer, "PLAN", f"拆解为 {len(steps)} 步：{calls}", status="ok", trace_id=trace_id)

    # 多步可入流长耗时复合指令：编译为一次性内联任务流并整链汇总确认一次，
    # 确认后交给 FlowEngine 串行等待每步真正完成（替代原逐条火发/中途丢步）
    if executor.can_compile_compound_plan(intent_list):
        result = await executor.handle_compound_plan(intent_list, ctx)
        utterance = result.get("speak_text") or render(
            result.get("utterance_key") or "", result.get("utterance_params") or {}
        )
        target = resolve_target(channel, result["speak_kind"], cfg)
        spoken = await synthesize(utterance, result["speak_style"], cfg)
        intent_evt = {
            "clientId": client_id,
            "channel": channel,
            "intent": wire_intents[0],
            "intents": wire_intents,
            "ok": result["ok"],
            "errorCode": result.get("error_code"),
            "utterance": utterance,
        }
        if result.get("plan_nodes"):
            intent_evt["planNodes"] = result["plan_nodes"]
        bus.broadcast("intent", intent_evt)
        bus.broadcast(
            "tts",
            {
                "text": spoken["text"],
                "style": result["speak_style"],
                "target": target,
                "audioBase64": spoken["audio_base64"],
                "ttsEngine": spoken["engine"],
                "ttsMs": spoken.get("ms"),
                "clientId": client_id,
            },
        )
        out = {
            "succeed": result["ok"],
            "intent": wire_intents[0],
            "errorCode": result.get("error_code"),
            "utterance": utterance,
            "audioBase64": spoken["audio_base64"],
            "ttsEngine": spoken["engine"],
            "target": target,
        }
        if out["errorCode"] is None:
            del out["errorCode"]
        if out["audioBase64"] is None:
            del out["audioBase64"]
        if result.get("plan_nodes"):
            out["planNodes"] = result["plan_nodes"]
        utterance_text = utterance or ""
        if result.get("awaiting"):
            _mission(tracer, "mission_step", trace_id, "s0", "waiting", utterance_text)
            _emit(tracer, "ASK", utterance_text or "等待确认", status="warn", trace_id=trace_id)
            _mission(tracer, "mission_status", trace_id, "waiting")
        elif not result["ok"]:
            _mission(tracer, "mission_step", trace_id, "s0", "failed", utterance_text)
            code = result.get("error_code")
            if code == "no_site":
                _emit(tracer, "GUARD", "未持有现场锁，拒绝多步任务", status="fail", trace_id=trace_id)
            elif code == "flow_running":
                _emit(tracer, "GUARD", "任务流执行中，拒绝多步任务", status="fail", trace_id=trace_id)
            elif code == "not_armed":
                _emit(tracer, "GUARD", "未唤醒，拒绝多步任务", status="fail", trace_id=trace_id)
            elif code == "auto_localize_busy":
                _emit(tracer, "GUARD", "自动定位校准中，拒绝多步任务", status="fail", trace_id=trace_id)
            elif code == "manual_mode":
                _emit(tracer, "GUARD", "手动模式，拒绝多步任务", status="fail", trace_id=trace_id)
            elif code == "point_profile_missing":
                _emit(tracer, "GUARD", f"点位未配置工艺参数：{utterance_text}", status="fail", trace_id=trace_id)
            else:
                _emit(tracer, "TASK", f"多步任务编排失败：{utterance_text}", status="fail", trace_id=trace_id)
            for j in range(1, len(intent_list)):
                _mission(tracer, "mission_step", trace_id, f"s{j}", "skipped")
            _mission(tracer, "mission_status", trace_id, "failed")
        else:
            for j in range(len(intent_list)):
                _mission(tracer, "mission_step", trace_id, f"s{j}", "sent")
            _mission(tracer, "mission_status", trace_id, "succeeded")
        if channel == "cabin" and out.get("succeed"):
            sessions.arm_wake(client_id)
            bus.broadcast(
                "wake_armed", {"clientId": client_id, "until": now_ms() + cfg["wakeArmMs"]}
            )
        out["intents"] = wire_intents
        _record_utterance_audit(
            request,
            trace_id=trace_id,
            client_id=client_id,
            channel=channel,
            raw_input=raw_input_text,
            after_wake=text,
            corrected=corrected,
            dlg_before=dlg_before,
            asr_info=asr_info,
            map_ctx=map_ctx,
            nlu_meta=nlu_meta,
            wire_intents=wire_intents,
            compiled_as_compound=True,
            plan_segments=result.get("plan_segments"),
            plan_nodes=result.get("plan_nodes"),
            out=out,
            awaiting=bool(result.get("awaiting")),
            t_start=t_start,
        )
        return out

    # 复合指令（非全可入流组合，如查询+动作、或单步指令）：按顺序逐个执行，任一失败即中断并播报该失败；
    # 遇到 awaiting（追问/待确认挂起）也中断，等用户下一轮应答；
    # 每个意图的 TTS 话术依次广播（保持原 broadcast 节奏）
    finished = True
    any_awaiting = False
    last_plan_nodes = None
    for idx, intent in enumerate(intent_list):
        _mission(tracer, "mission_step", trace_id, f"s{idx}", "running")
        result = await executor.handle(intent, ctx)
        # speak_text 为动态话术（参数追问等，不进 utterances 模板）
        utterance = result.get("speak_text") or render(
            result.get("utterance_key") or "", result.get("utterance_params") or {}
        )
        target = resolve_target(channel, result["speak_kind"], cfg)
        spoken = await synthesize(utterance, result["speak_style"], cfg)
        bus.broadcast(
            "intent",
            {
                "clientId": client_id,
                "channel": channel,
                "intent": _wire_intent(intent),
                "ok": result["ok"],
                "errorCode": result.get("error_code"),
                "utterance": utterance,
            },
        )
        bus.broadcast(
            "tts",
            {
                "text": spoken["text"],
                "style": result["speak_style"],
                "target": target,
                "audioBase64": spoken["audio_base64"],
                "ttsEngine": spoken["engine"],
                "ttsMs": spoken.get("ms"),
                "clientId": client_id,
            },
        )
        out = {
            "succeed": result["ok"],
            "intent": _wire_intent(intent),
            "errorCode": result.get("error_code"),
            "utterance": utterance,
            "audioBase64": spoken["audio_base64"],
            "ttsEngine": spoken["engine"],
            "target": target,
        }
        if out["errorCode"] is None:
            del out["errorCode"]
        if out["audioBase64"] is None:
            del out["audioBase64"]
        if result.get("plan_nodes"):
            out["planNodes"] = result["plan_nodes"]
            last_plan_nodes = result["plan_nodes"]
        utterance_text = utterance or ""
        if result.get("awaiting"):
            finished = False
            any_awaiting = True
            _mission(tracer, "mission_step", trace_id, f"s{idx}", "waiting", utterance_text)
            _emit(tracer, "ASK", utterance_text or "等待确认", status="warn", trace_id=trace_id)
            for j in range(idx + 1, len(intent_list)):
                _mission(tracer, "mission_step", trace_id, f"s{j}", "skipped")
            _mission(tracer, "mission_status", trace_id, "waiting")
            break
        if not result["ok"]:
            finished = False
            _mission(tracer, "mission_step", trace_id, f"s{idx}", "failed", utterance_text)
            code = result.get("error_code")
            if code == "no_site":
                _emit(tracer, "GUARD", "未持有现场锁，拒绝运动指令", status="fail", trace_id=trace_id)
            elif code == "flow_running":
                _emit(tracer, "GUARD", "任务流执行中，拒绝运动指令", status="fail", trace_id=trace_id)
            elif code == "not_armed":
                _emit(tracer, "GUARD", "未唤醒，拒绝运动指令", status="fail", trace_id=trace_id)
            elif code == "timeout":
                _emit(tracer, "GUARD", "等待应答超时，已放弃", status="fail", trace_id=trace_id)
            else:
                _emit(tracer, "TASK", f"执行失败：{utterance_text}", status="fail", trace_id=trace_id)
            for j in range(idx + 1, len(intent_list)):
                _mission(tracer, "mission_step", trace_id, f"s{j}", "skipped")
            _mission(tracer, "mission_status", trace_id, "failed")
            break
        step_status = "sent" if intent["name"] in SENT_INTENTS else "done"
        _mission(tracer, "mission_step", trace_id, f"s{idx}", step_status)
    if finished:
        _mission(tracer, "mission_status", trace_id, "succeeded")
    if out is None:
        out = {"succeed": False, "intent": {"name": "UNKNOWN", "slots": {}, "rawText": text}}
    # 连续对话 30s 免唤醒（步骤33）：cabin 通道成功处理非纯唤醒意图后滚动续期
    # （纯唤醒词分支已在前面 return；wakeArmMs 已调为 30000）
    if channel == "cabin" and out.get("succeed"):
        sessions.arm_wake(client_id)
        bus.broadcast(
            "wake_armed", {"clientId": client_id, "until": now_ms() + cfg["wakeArmMs"]}
        )
    out["intents"] = wire_intents
    _record_utterance_audit(
        request,
        trace_id=trace_id,
        client_id=client_id,
        channel=channel,
        raw_input=raw_input_text,
        after_wake=text,
        corrected=corrected,
        dlg_before=dlg_before,
        asr_info=asr_info,
        map_ctx=map_ctx,
        nlu_meta=nlu_meta,
        wire_intents=wire_intents,
        compiled_as_compound=False,
        plan_segments=None,
        plan_nodes=last_plan_nodes,
        out=out,
        awaiting=any_awaiting,
        t_start=t_start,
    )
    return out


@router.get("/api/voice/audit")
async def voice_audit_query(
    request: Request,
    date: str | None = None,
    limit: int = 200,
    onlyProblems: bool = False,
    _client_id: str = Depends(auth),
):
    audit = _audit_of(request)
    if audit is None:
        return JSONResponse(status_code=503, content={"succeed": False, "error": "audit_unavailable"})
    try:
        data = await asyncio.to_thread(audit.query, day=date, limit=limit, only_problems=onlyProblems)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_date", "message": str(exc)})
    return {"succeed": True, **data}


@router.get("/api/voice/audit/export")
async def voice_audit_export(
    request: Request,
    date: str | None = None,
    _client_id: str = Depends(auth),
):
    audit = _audit_of(request)
    if audit is None:
        return JSONResponse(status_code=503, content={"succeed": False, "error": "audit_unavailable"})
    try:
        path = audit.file_for_day(date)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_date", "message": str(exc)})
    content = path.read_bytes() if path.is_file() else b""
    filename = f"voice_audit_{path.stem}.jsonl"
    return Response(
        content=content,
        media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/api/voice/text")
async def voice_text(request: Request, client_id: str = Depends(auth)):
    try:
        body = await read_body(request)
        channel = "cabin" if body.get("channel") == "cabin" else "ptt"
        text = str(body.get("text") or "").strip()
        if not text:
            return JSONResponse(status_code=400, content={"succeed": False, "error": "empty"})
        return await run_utterance(request, client_id, channel, text)
    except Exception as e:
        return JSONResponse(status_code=500, content={"succeed": False, "error": str(e)})


@router.post("/api/voice/stop")
async def voice_stop(request: Request, client_id: str = Depends(auth)):
    try:
        return await run_utterance(request, client_id, "ptt", "停止")
    except Exception as e:
        return JSONResponse(status_code=500, content={"succeed": False, "error": str(e)})


# ---- 模型菜单：GET 列表/探测，PUT 记住所选 ----


@router.get("/api/voice/providers")
async def voice_providers(request: Request, client_id: str = Depends(auth)):
    cfg = request.app.state.cfg
    probe = str(request.query_params.get("probe") or "") in ("1", "true", "yes")
    asr_selected = current_asr_model(cfg)
    tts_selected = current_tts_model(cfg)
    tts_voice_selected = current_tts_voice(cfg)
    llm_selected = current_llm_model(cfg)
    asr_items: list[dict] = []
    try:
        asr_ids = await list_asr_models(cfg)
    except ASRError:
        asr_ids = [asr_selected] if asr_selected else []
    if probe:
        wav = load_probe_wav()
        tasks = [probe_asr_model(cfg, mid, wav) for mid in asr_ids]
        asr_items = list(await asyncio.gather(*tasks)) if tasks else []
    else:
        asr_items = [
            {"id": mid, "name": asr_display_name(mid), "latencyMs": None, "error": None}
            for mid in asr_ids
        ]
    tts_items = [
        {"id": mid, "name": tts_display_name(mid), "latencyMs": None, "error": None}
        for mid in list_tts_models(cfg)
    ]
    tts_voice_items = [
        {"id": it["id"], "name": it["name"], "latencyMs": None, "error": None}
        for it in list_tts_voices(cfg)
    ]
    llm = getattr(request.app.state, "llm", None)
    if probe and llm is not None:
        llm_items = list(
            await asyncio.gather(*(llm.probe_model(item["id"]) for item in LLM_CATALOG))
        )
    else:
        llm_items = [
            {"id": item["id"], "name": item["name"], "latencyMs": None, "error": None}
            for item in LLM_CATALOG
        ]
    nlu = cfg.get("nlu") or {}
    llm_cfg = cfg.get("llm") or {}
    return {
        "asr": {"selected": asr_selected, "items": asr_items},
        "tts": {"selected": tts_selected, "items": tts_items},
        "ttsVoice": {"selected": tts_voice_selected, "items": tts_voice_items},
        "llm": {"selected": llm_selected, "items": llm_items},
        "nluRulesEnabled": bool(nlu.get("rules_enabled", True)),
        "nluMaxIntents": clamp_max_intents(nlu.get("max_intents", 5)),
        "llmThinkingEnabled": bool(llm_cfg.get("thinking_enabled", False)),
    }


@router.put("/api/voice/providers")
async def voice_providers_put(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    cfg = request.app.state.cfg
    asr_model = str(body.get("asrModel") or current_asr_model(cfg)).strip()
    tts_model = str(body.get("ttsModel") or current_tts_model(cfg)).strip()
    llm_model = str(body.get("llmModel") or current_llm_model(cfg)).strip()
    if not asr_model:
        return JSONResponse(status_code=400, content={"succeed": False, "error": "empty_asr"})
    allowed_tts = set(list_tts_models(cfg))
    if tts_model not in allowed_tts:
        return JSONResponse(status_code=400, content={"succeed": False, "error": "bad_tts"})
    if llm_model not in LLM_CATALOG_IDS:
        return JSONResponse(status_code=400, content={"succeed": False, "error": "bad_llm"})
    cfg.setdefault("asr", {}).setdefault("cloud", {})["model"] = asr_model
    tts_cfg = cfg.setdefault("tts", {})
    tts_cfg["model"] = tts_model
    tts_voice = current_tts_voice(cfg)
    if is_g2a_tts(tts_model):
        allowed_voices = {oid for oid, _ in G2A_TTS_VOICES}
        requested = str(body.get("ttsVoice") or tts_voice or "").strip().lower()
        tts_voice = requested if requested in allowed_voices else "eve"
        tts_cfg["voice"] = tts_voice
    cfg.setdefault("llm", {})["model"] = llm_model
    nlu = cfg.setdefault("nlu", {})
    if "nluRulesEnabled" in body:
        nlu["rules_enabled"] = bool(body["nluRulesEnabled"])
    if "nluMaxIntents" in body:
        nlu["max_intents"] = clamp_max_intents(body["nluMaxIntents"])
    nlu.setdefault("rules_enabled", True)
    nlu.setdefault("max_intents", 5)
    nlu["max_intents"] = clamp_max_intents(nlu.get("max_intents", 5))
    llm_cfg = cfg.setdefault("llm", {})
    if "llmThinkingEnabled" in body:
        llm_cfg["thinking_enabled"] = bool(body["llmThinkingEnabled"])
    llm_cfg.setdefault("thinking_enabled", False)
    save_runtime_models(cfg)
    payload = {
        "succeed": True,
        "asrModel": asr_model,
        "ttsModel": tts_model,
        "ttsVoice": current_tts_voice(cfg),
        "llmModel": llm_model,
        "nluRulesEnabled": bool(nlu.get("rules_enabled", True)),
        "nluMaxIntents": clamp_max_intents(nlu.get("max_intents", 5)),
        "llmThinkingEnabled": bool(llm_cfg.get("thinking_enabled", False)),
    }
    bus = getattr(request.app.state, "bus", None)
    if bus is not None:
        bus.broadcast("providers_changed", payload)
    return payload


def _tts_cache_payload(request: Request) -> dict:
    cfg = request.app.state.cfg
    st = cache_stats(cfg)
    pw = getattr(request.app.state, "prewarm_stats", None) or {}
    task = getattr(request.app.state, "prewarm_task", None)
    running = bool(pw.get("running")) or (task is not None and not task.done())
    return {
        "files": st["files"],
        "bytes": st["bytes"],
        "model": current_tts_model(cfg),
        "voice": current_tts_voice(cfg),
        "prewarm": {
            "running": running,
            "total": int(pw.get("total") or 0),
            "hit": int(pw.get("hit") or 0),
            "synthesized": int(pw.get("synthesized") or 0),
            "failed": int(pw.get("failed") or 0),
        },
    }


@router.get("/api/voice/tts-cache")
async def tts_cache_get(request: Request, client_id: str = Depends(auth)):
    return _tts_cache_payload(request)


@router.post("/api/voice/tts-cache/clear")
async def tts_cache_clear(request: Request, client_id: str = Depends(auth)):
    await stop_prewarm(request.app)
    cleared = cache_clear(request.app.state.cfg)
    out = _tts_cache_payload(request)
    out["succeed"] = True
    out["removed"] = cleared["removed"]
    print(
        f"[forkai-core] TTS cache cleared removed={cleared['removed']} "
        f"filesBefore={cleared['filesBefore']}",
        flush=True,
    )
    return out


@router.post("/api/voice/tts-cache/prewarm")
async def tts_cache_prewarm(request: Request, client_id: str = Depends(auth)):
    if not start_prewarm(request.app):
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": "prewarm_running", **_tts_cache_payload(request)},
        )
    out = _tts_cache_payload(request)
    out["succeed"] = True
    return out


# ---- WS /ws/audio：二进制 PCM16 16kHz mono 缓冲 → 云端整句 ASR → run_utterance ----


async def _ws_send_json(ws: WebSocket, obj: dict) -> None:
    await ws.send_text(json.dumps(obj, ensure_ascii=False))


@router.websocket("/ws/audio")
async def ws_audio(ws: WebSocket):
    await ws.accept()
    # 第一条消息必须为 JSON：{"pairToken": "...", "channel": "ptt"|"cabin"|"dictate"}
    try:
        raw_hello = await asyncio.wait_for(ws.receive_text(), timeout=10)
        hello = json.loads(raw_hello)
    except Exception:
        await ws.close(code=4401)
        return
    if not isinstance(hello, dict):
        await ws.close(code=4401)
        return
    rec = ws.app.state.sessions.resolve_token(str(hello.get("pairToken") or ""))
    if not rec:
        await ws.close(code=4401)
        return
    client_id = rec["clientId"]
    raw_channel = str(hello.get("channel") or "ptt").strip().lower()
    is_dictate = raw_channel == "dictate"
    channel = "dictate" if is_dictate else "ptt"
    cfg = ws.app.state.cfg
    bus = ws.app.state.bus
    pcm_buf = bytearray()

    async def skip_empty_asr(reason: str) -> None:
        print(
            f"[forkai-core] ASR skip reason={reason} model={current_asr_model(cfg)}",
            flush=True,
        )
        await _ws_send_json(
            ws,
            {"type": "final", "text": "", "succeed": False, "errorCode": "asr_empty"},
        )

    async def speak_asr_fail() -> dict:
        utterance = render("fail_asr")
        spoken = await synthesize(utterance, "fail", cfg)
        bus.broadcast(
            "tts",
            {
                "text": spoken["text"],
                "style": "fail",
                "target": "device",
                "audioBase64": spoken["audio_base64"],
                "ttsEngine": spoken["engine"],
                "ttsMs": spoken.get("ms"),
                "clientId": client_id,
            },
        )
        out = {
            "succeed": False,
            "intent": {"name": "UNKNOWN", "slots": {}, "rawText": ""},
            "errorCode": "asr_failed",
            "utterance": utterance,
            "audioBase64": spoken["audio_base64"],
            "ttsEngine": spoken["engine"],
            "target": "device",
        }
        if out["audioBase64"] is None:
            del out["audioBase64"]
        return out

    async def run_final(text: str, trace_id: str | None, asr_meta: dict | None = None) -> None:
        text = text.strip()
        if not text:
            await skip_empty_asr("empty_transcription")
            return
        bus.broadcast(
            "asr_final", {"clientId": client_id, "channel": channel, "text": text}
        )
        out = await run_utterance(ws, client_id, channel, text, trace_id, asr_info=asr_meta)
        await _ws_send_json(ws, {"type": "final", "text": text, **out})

    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            data_bytes = msg.get("bytes")
            if data_bytes is not None:
                pcm_buf.extend(data_bytes)
                continue
            raw_text = msg.get("text")
            if not raw_text:
                continue
            try:
                data = json.loads(raw_text)
            except Exception:
                continue
            if not (isinstance(data, dict) and data.get("event") == "end"):
                continue
            sr = int((cfg.get("asr") or {}).get("sample_rate", 16000))
            pcm = bytes(pcm_buf)
            pcm_buf.clear()
            stats = pcm16_stats(pcm, sr)
            model = current_asr_model(cfg)
            tr = _tracer_of(ws)
            tid = tr.begin("utterance", "语音输入") if tr is not None else None
            t_asr = time.perf_counter()
            _emit(
                tr,
                "HEAR",
                f"提交识别 {stats['ms']}ms 音频（{model}）",
                status="running",
                trace_id=tid,
                data={"metric": {"kind": "asr", "model": model, "where": "cloud", "ok": False}},
            )
            print(
                f"[forkai-core] ASR submit model={model} pcm_ms={stats['ms']} "
                f"pcm_bytes={stats['bytes']} peak={stats['peak']}",
                flush=True,
            )
            wav = pcm16_to_wav(pcm, sr)
            if stats["bytes"] == 0:
                _emit(tr, "HEAR", "识别结果为空", status="warn", trace_id=tid,
                      dur_ms=int((time.perf_counter() - t_asr) * 1000))
                await skip_empty_asr("empty_audio")
                continue
            if not cloud_asr_enabled(cfg):
                print("[forkai-core] ASR fail reason=disabled_or_no_key", flush=True)
                asr_ms = int((time.perf_counter() - t_asr) * 1000)
                _emit(
                    tr,
                    "HEAR",
                    "识别失败：disabled_or_no_key",
                    status="fail",
                    trace_id=tid,
                    dur_ms=asr_ms,
                    data={"metric": {"kind": "asr", "model": model, "where": "cloud", "ok": False, "ms": asr_ms}},
                )
                if is_dictate:
                    await _ws_send_json(
                        ws,
                        {
                            "type": "final",
                            "text": "",
                            "succeed": False,
                            "errorCode": "asr_disabled",
                            "message": "未配置云端语音识别，请使用离线拼音输入",
                        },
                    )
                    continue
                out = await speak_asr_fail()
                await _ws_send_json(ws, {"type": "final", "text": "", **out})
                continue
            try:
                text = await transcribe(cfg, wav)
            except ASRError as e:
                reason = str(e)
                asr_ms = int((time.perf_counter() - t_asr) * 1000)
                if reason in ("empty_audio", "empty_transcription"):
                    metric_data = (
                        {"metric": {"kind": "asr", "model": model, "where": "cloud", "ok": False, "ms": asr_ms}}
                        if reason == "empty_transcription"
                        else None
                    )
                    _emit(
                        tr,
                        "HEAR",
                        "识别结果为空",
                        status="warn",
                        trace_id=tid,
                        dur_ms=asr_ms,
                        data=metric_data,
                    )
                    await skip_empty_asr(reason)
                    continue
                print(
                    f"[forkai-core] ASR fail reason={reason} model={model} "
                    f"pcm_ms={stats['ms']} peak={stats['peak']}",
                    flush=True,
                )
                _emit(
                    tr,
                    "HEAR",
                    f"识别失败：{reason}",
                    status="fail",
                    trace_id=tid,
                    dur_ms=asr_ms,
                    data={"metric": {"kind": "asr", "model": model, "where": "cloud", "ok": False, "ms": asr_ms}},
                )
                if is_dictate:
                    await _ws_send_json(
                        ws,
                        {
                            "type": "final",
                            "text": "",
                            "succeed": False,
                            "errorCode": "asr_failed",
                            "message": f"语音识别失败（{reason}），请改用离线拼音",
                        },
                    )
                    continue
                out = await speak_asr_fail()
                audit = _audit_of(ws)
                if audit is not None:
                    audit.record({
                        "traceId": tid,
                        "clientId": client_id,
                        "channel": channel,
                        "rawInput": "",
                        "afterWakeStrip": "",
                        "correctedText": "",
                        "asrChanged": False,
                        "asr": {
                            "source": "asr",
                            "model": model,
                            "ms": asr_ms,
                            "audioMs": stats["ms"],
                            "peak": stats["peak"],
                            "rawText": "",
                            "error": reason,
                        },
                        "nlu": {"via": "skipped"},
                        "plan": {"compiledAsCompound": False, "nodeCount": 0, "nodes": []},
                        "result": {"succeed": False, "awaiting": False, "errorCode": "asr_failed", "utterance": out.get("utterance", "")},
                    })
                await _ws_send_json(ws, {"type": "final", "text": "", **out})
                continue
            heard = (text or "").strip()
            asr_ms = int((time.perf_counter() - t_asr) * 1000)
            if not heard:
                _emit(
                    tr,
                    "HEAR",
                    "识别结果为空",
                    status="warn",
                    trace_id=tid,
                    dur_ms=asr_ms,
                    data={"metric": {"kind": "asr", "model": model, "where": "cloud", "ok": False, "ms": asr_ms}},
                )
            else:
                _emit(
                    tr,
                    "HEAR",
                    f"识别：{heard}",
                    status="ok",
                    trace_id=tid,
                    dur_ms=asr_ms,
                    data={"metric": {"kind": "asr", "model": model, "where": "cloud", "ok": True, "ms": asr_ms}},
                )
            if is_dictate:
                if not heard:
                    await skip_empty_asr("empty_transcription")
                else:
                    await _ws_send_json(ws, {"type": "final", "text": heard, "succeed": True})
                continue
            await run_final(
                text,
                tid,
                {
                    "source": "asr",
                    "model": model,
                    "ms": asr_ms,
                    "audioMs": stats["ms"],
                    "peak": stats["peak"],
                    "rawText": heard,
                    "error": None,
                },
            )
    except WebSocketDisconnect:
        pass
    except RuntimeError:
        pass


_SLEEP_PHRASES = {
    "退出",
    "退出对话",
    "退出语音",
    "退出唤醒",
    "退出聆听",
    "回到待命",
    "待命",
    "退下",
    "休眠",
    "不用了",
    "没事了",
    "关闭语音",
    "结束",
    "结束对话",
    "好了",
    "先这样",
    "再见",
    "拜拜",
}


def is_wake_sleep_phrase(text: str) -> bool:
    cleaned = sanitize_wake_word(text)
    if not cleaned:
        return False
    if cleaned in _SLEEP_PHRASES:
        return True
    trimmed = cleaned.rstrip("吧啊呀嘛呢哈哦啦")
    return bool(trimmed and trimmed in _SLEEP_PHRASES)


@router.get("/api/voice/wake-status")
async def wake_status(request: Request, _client_id: str = Depends(auth)):
    kws = getattr(request.app.state, "kws", None)
    if kws is None:
        return {"available": False, "enabled": False, "error": "kws_not_initialized"}
    return kws.status()


@router.websocket("/ws/wake")
async def ws_wake(ws: WebSocket):
    """离线语音唤醒 + 自动端点收尾 + 连续对话 WebSocket。

    协议：
    - 客户端首帧文本 JSON：{"pairToken": "..."}
    - 客户端后续二进制帧：16kHz mono PCM16（100ms/块）
    - 客户端控制文本帧：
      - {"event":"tts_state","speaking":true|false}
      - {"event":"tts_done"}
      - {"event":"pause"} / {"event":"resume"}
      - {"event":"sleep"}
    - 服务端消息：
      - {"type":"wake_ready","status":{...}}
      - {"type":"wake_detected","keyword":"...","utterance":"好的，我在","audioBase64":...}
      - {"type":"wake_state","state":"standby"|"listening"|"recognizing"|"replying","timeoutMs":...,"hint":...,"reason":...}
      - {"type":"wake_vad","speaking":true}
      - {"type":"wake_result","text":"...","utterance":"...","succeed":true|false}
    """
    await ws.accept()
    sessions = ws.app.state.sessions
    cfg = ws.app.state.cfg
    bus = ws.app.state.bus
    kws = getattr(ws.app.state, "kws", None)
    hmi_store = getattr(ws.app.state, "hmi_store", None)

    try:
        first_raw = await asyncio.wait_for(ws.receive_text(), timeout=5.0)
        first = json.loads(first_raw)
    except Exception:
        await ws.close(code=4401)
        return

    rec = sessions.resolve_token(first.get("pairToken"))
    if not rec:
        await ws.close(code=4401)
        return
    client_id = rec["clientId"]

    if kws is None or not kws.available:
        await _ws_send_json(
            ws,
            {
                "type": "wake_ready",
                "status": kws.status() if kws is not None else {"available": False, "enabled": False},
            },
        )
        await ws.close(code=4404)
        return

    def _wake_settings() -> tuple[bool, int]:
        if hmi_store is not None:
            pub = hmi_store.get_public()
            return bool(pub.get("wakeEnabled", True)), int(pub.get("wakeContinuousSeconds", 15))
        kws_cfg = cfg.get("kws") or {}
        return bool(kws_cfg.get("enabled", True)), int(kws_cfg.get("continuous_timeout_s", 15))

    kws_cfg = cfg.get("kws") or {}
    sr = int((cfg.get("asr") or {}).get("sample_rate", 16000))
    vad = AdaptiveSpeechVad(
        sample_rate=sr,
        timeout_s=float(kws_cfg.get("continuous_timeout_s", 15)),
        silence_end_s=float(kws_cfg.get("silence_end_s", 0.8)),
        max_utterance_s=float(kws_cfg.get("max_utterance_s", 12.0)),
        min_speech_rms=float(kws_cfg.get("min_speech_rms", 350.0)),
    )
    silence_gate = StandbySilenceGate(
        sample_rate=sr,
        min_rms=float(kws_cfg.get("gate_rms", 120.0)),
        hangover_s=float(kws_cfg.get("gate_hangover_s", 1.5)),
        preroll_s=float(kws_cfg.get("gate_preroll_s", 0.4)),
    )

    kws_ver, spotter, kws_stream = kws.create_stream()
    cmd_ver, cmd_spotter, cmd_stream = kws.create_command_stream()
    state = "standby"  # standby | wait_tts | listening | recognizing
    next_after_tts = "listening"
    wait_tts_deadline = 0.0
    paused = False
    tts_speaking = False
    empty_streak = 0

    def _ensure_kws_stream() -> None:
        nonlocal kws_ver, spotter, kws_stream, cmd_ver, cmd_spotter, cmd_stream
        if kws.version != kws_ver or kws_stream is None:
            kws_ver, spotter, kws_stream = kws.create_stream()
        if kws.version != cmd_ver:
            cmd_ver, cmd_spotter, cmd_stream = kws.create_command_stream()

    def _reset_kws_streams() -> None:
        if spotter is not None and kws_stream is not None:
            spotter.reset_stream(kws_stream)
        if cmd_spotter is not None and cmd_stream is not None:
            cmd_spotter.reset_stream(cmd_stream)

    def _arm_for_dialog(timeout_s: int) -> None:
        sessions.arm_wake(client_id)
        # 保证唤醒武装覆盖连续对话窗口与识别时间
        min_until = now_ms() + max(int(cfg.get("wakeArmMs", 30000)), (timeout_s + 15) * 1000)
        if getattr(sessions, "_wake_armed_until", 0) < min_until:
            sessions._wake_armed_until = min_until

    async def _enter_listening(hint: str = "") -> None:
        nonlocal state
        _, cont_s = _wake_settings()
        timeout_s = cont_s if cont_s > 0 else 10
        vad.reset(timeout_s=float(timeout_s))
        _reset_kws_streams()
        _arm_for_dialog(timeout_s)
        state = "listening"
        payload: dict = {"type": "wake_state", "state": "listening", "timeoutMs": timeout_s * 1000}
        if hint:
            payload["hint"] = hint
        await _ws_send_json(ws, payload)

    async def _trigger_offline_stop(hit: str) -> None:
        """离线 KWS 命中免唤醒急停词：跳过句尾静音与云端 ASR，本地立即触发 STOP。"""
        nonlocal state, next_after_tts, wait_tts_deadline, empty_streak
        empty_streak = 0
        vad.reset()
        silence_gate.reset()
        _reset_kws_streams()
        tr = _tracer_of(ws)
        tid = tr.begin("utterance", f"离线急停：{hit}") if tr is not None else None
        _emit(tr, "HEAR", f"离线急停词（免唤醒）：{hit}", status="warn", trace_id=tid)
        bus.broadcast("asr_final", {"clientId": client_id, "channel": "cabin", "text": hit})
        out = await run_utterance(ws, client_id, "cabin", hit, tid, force_rule=True)
        await _ws_send_json(
            ws,
            {
                "type": "wake_result",
                "text": hit,
                "utterance": str(out.get("utterance") or ""),
                "succeed": bool(out.get("succeed", True)),
                "offlineStop": True,
            },
        )
        state = "wait_tts"
        next_after_tts = "standby"
        wait_tts_deadline = time.monotonic() + 8.0

    async def _trigger_offline_quick_command(hit: str, cont_s: int) -> None:
        """聆听态离线 KWS 命中快捷短指令（只读查询/交互/流程控）：跳过静音与云端 ASR 本地直达。"""
        nonlocal state, next_after_tts, wait_tts_deadline, empty_streak
        empty_streak = 0
        vad.reset()
        silence_gate.reset()
        _reset_kws_streams()
        tr = _tracer_of(ws)
        tid = tr.begin("utterance", f"离线快捷指令：{hit}") if tr is not None else None
        _emit(tr, "HEAR", f"离线快捷指令：{hit}", status="ok", trace_id=tid)
        bus.broadcast("asr_final", {"clientId": client_id, "channel": "cabin", "text": hit})
        _arm_for_dialog(cont_s if cont_s > 0 else 10)
        out = await run_utterance(ws, client_id, "cabin", hit, tid, force_rule=True)
        await _ws_send_json(
            ws,
            {
                "type": "wake_result",
                "text": hit,
                "utterance": str(out.get("utterance") or ""),
                "succeed": bool(out.get("succeed", True)),
                "offlineQuick": True,
            },
        )
        next_after_tts = "listening" if cont_s > 0 else "standby"
        if out.get("utterance"):
            state = "wait_tts"
            wait_tts_deadline = time.monotonic() + 12.0
        elif next_after_tts == "listening":
            await _enter_listening()
        else:
            await _enter_standby("done")

    async def _enter_standby(reason: str = "") -> None:
        nonlocal state, empty_streak
        empty_streak = 0
        vad.reset()
        silence_gate.reset()
        _reset_kws_streams()
        state = "standby"
        payload: dict = {"type": "wake_state", "state": "standby"}
        if reason:
            payload["reason"] = reason
        await _ws_send_json(ws, payload)

    await _ws_send_json(ws, {"type": "wake_ready", "status": kws.status()})
    await _ws_send_json(ws, {"type": "wake_state", "state": "standby"})

    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break

            raw_text = msg.get("text")
            if raw_text:
                try:
                    ev = json.loads(raw_text)
                except Exception:
                    continue
                if not isinstance(ev, dict):
                    continue
                kind = ev.get("event")
                if kind == "pause":
                    paused = True
                    vad.reset()
                    silence_gate.reset()
                    _reset_kws_streams()
                elif kind == "resume":
                    paused = False
                    silence_gate.reset()
                    if state == "listening":
                        _, cont_s = _wake_settings()
                        vad.reset(timeout_s=float(cont_s if cont_s > 0 else 10))
                elif kind == "tts_state":
                    tts_speaking = bool(ev.get("speaking"))
                    if not tts_speaking:
                        silence_gate.reset()
                        _reset_kws_streams()
                elif kind == "tts_done":
                    tts_speaking = False
                    if state == "wait_tts":
                        if next_after_tts == "listening":
                            await _enter_listening()
                        else:
                            await _enter_standby("done")
                elif kind == "sleep":
                    await _enter_standby("sleep")
                continue

            data_bytes = msg.get("bytes")
            if not data_bytes:
                continue

            enabled, cont_s = _wake_settings()
            if not enabled or paused:
                continue

            # 等待 TTS 播完的超时兜底，防止前端未回传 tts_done 卡死
            if state == "wait_tts":
                if time.monotonic() >= wait_tts_deadline:
                    if next_after_tts == "listening":
                        await _enter_listening()
                    else:
                        await _enter_standby("done")
                continue

            if tts_speaking:
                continue

            if state == "standby":
                _ensure_kws_stream()
                feed_pcm, went_idle = silence_gate.filter(data_bytes)
                if went_idle and spotter is not None and kws_stream is not None:
                    spotter.reset_stream(kws_stream)
                if not feed_pcm:
                    continue
                hit = await asyncio.to_thread(kws.feed, spotter, kws_stream, feed_pcm, sr)
                if hit:
                    if kws.is_stop_keyword(hit):
                        await _trigger_offline_stop(hit)
                        continue
                    silence_gate.reset()
                    _arm_for_dialog(cont_s if cont_s > 0 else 10)
                    wake_text = render("wake_ack")
                    spoken = await synthesize(wake_text, "wake", cfg)
                    tr = _tracer_of(ws)
                    tid = tr.begin("utterance", f"唤醒：{hit}") if tr is not None else None
                    _emit(tr, "HEAR", f"离线唤醒词：{hit}", status="ok", trace_id=tid)
                    _emit_tts(tr, spoken, trace_id=tid)
                    bus.broadcast(
                        "wake_armed",
                        {"clientId": client_id, "until": getattr(sessions, "_wake_armed_until", now_ms() + cfg["wakeArmMs"])},
                    )
                    state = "wait_tts"
                    next_after_tts = "listening"
                    wait_tts_deadline = time.monotonic() + 8.0
                    await _ws_send_json(
                        ws,
                        {
                            "type": "wake_detected",
                            "keyword": hit,
                            "utterance": spoken["text"],
                            "audioBase64": spoken["audio_base64"],
                            "ttsEngine": spoken["engine"],
                        },
                    )
                continue

            if state == "listening":
                # 聆听态并行跑离线急停词检测（最高优先）：命中立刻停，不等静音与云端 ASR
                _ensure_kws_stream()
                stop_hit = await asyncio.to_thread(kws.feed, spotter, kws_stream, data_bytes, sr)
                if stop_hit and kws.is_stop_keyword(stop_hit):
                    await _trigger_offline_stop(stop_hit)
                    continue
                # 聆听态离线快捷指令（仅无挂起追问/确认时启用，仅含只读查询与交互/流程控制，零运动风险）
                if cmd_spotter is not None and cmd_stream is not None:
                    executor = ws.app.state.executor
                    if executor._dialogue.peek(client_id) is None:
                        cmd_hit = await asyncio.to_thread(kws.feed, cmd_spotter, cmd_stream, data_bytes, sr)
                        if cmd_hit:
                            await _trigger_offline_quick_command(cmd_hit, cont_s)
                            continue
                vad_ev, pcm = vad.feed(data_bytes)
                if vad_ev == "speech_start":
                    await _ws_send_json(ws, {"type": "wake_vad", "speaking": True})
                    continue
                if vad_ev == "timeout":
                    await _enter_standby("timeout")
                    continue
                if vad_ev != "speech_end":
                    continue

                # 说话结束 → 提交云端高精度 ASR + NLU/LLM
                state = "recognizing"
                await _ws_send_json(ws, {"type": "wake_state", "state": "recognizing"})
                stats = pcm16_stats(pcm, sr)
                model = current_asr_model(cfg)
                tr = _tracer_of(ws)
                tid = tr.begin("utterance", "语音唤醒指令") if tr is not None else None
                t_asr = time.perf_counter()
                print(
                    f"[forkai-core] wake ASR submit model={model} pcm_ms={stats['ms']} "
                    f"pcm_bytes={stats['bytes']} peak={stats['peak']}",
                    flush=True,
                )
                wav = pcm16_to_wav(pcm, sr)
                heard = ""
                asr_called = False
                asr_err = ""
                if stats["bytes"] > 0 and cloud_asr_enabled(cfg):
                    asr_called = True
                    try:
                        heard = (await transcribe(cfg, wav) or "").strip()
                    except ASRError as e:
                        asr_err = str(e)
                        print(f"[forkai-core] wake ASR fail reason={asr_err}", flush=True)
                        heard = ""

                if not heard:
                    asr_ms = int((time.perf_counter() - t_asr) * 1000)
                    is_fail = bool(asr_err and asr_err not in ("empty_audio", "empty_transcription"))
                    _emit(
                        tr,
                        "HEAR",
                        f"识别失败（唤醒聆听）：{asr_err}" if is_fail else "识别结果为空（唤醒聆听）",
                        status="fail" if is_fail else "warn",
                        dur_ms=asr_ms,
                        trace_id=tid,
                        data=(
                            {"metric": {"kind": "asr", "model": model, "where": "cloud", "ok": False, "ms": asr_ms}}
                            if asr_called
                            else None
                        ),
                    )
                    empty_streak += 1
                    if empty_streak >= 2:
                        await _enter_standby("timeout")
                        continue
                    # 单次短噪/空识别继续等待，连续 2 次空识别自动回待命防止一直卡在聆听
                    await _enter_listening(hint="没听清，请继续说，或说「退出」回到待命")
                    continue

                asr_ms = int((time.perf_counter() - t_asr) * 1000)
                _emit(
                    tr,
                    "HEAR",
                    f"语音识别：{heard}",
                    status="ok",
                    dur_ms=asr_ms,
                    trace_id=tid,
                    data={"metric": {"kind": "asr", "model": model, "where": "cloud", "ok": True, "ms": asr_ms}},
                )
                empty_streak = 0
                if is_wake_sleep_phrase(heard):
                    bye_spoken = await synthesize("好的，有需要随时叫我", "ok", cfg)
                    _emit_tts(tr, bye_spoken, trace_id=tid)
                    state = "wait_tts"
                    next_after_tts = "standby"
                    wait_tts_deadline = time.monotonic() + 8.0
                    await _ws_send_json(
                        ws,
                        {
                            "type": "wake_sleep_ack",
                            "text": heard,
                            "utterance": bye_spoken["text"],
                            "audioBase64": bye_spoken["audio_base64"],
                            "ttsEngine": bye_spoken["engine"],
                        },
                    )
                    continue

                bus.broadcast("asr_final", {"clientId": client_id, "channel": "cabin", "text": heard})
                _arm_for_dialog(cont_s if cont_s > 0 else 10)
                out = await run_utterance(
                    ws,
                    client_id,
                    "cabin",
                    heard,
                    tid,
                    asr_info={
                        "source": "asr_wake",
                        "model": model,
                        "ms": asr_ms,
                        "audioMs": stats["ms"],
                        "peak": stats["peak"],
                        "rawText": heard,
                        "error": None,
                    },
                )
                await _ws_send_json(
                    ws,
                    {
                        "type": "wake_result",
                        "text": heard,
                        "utterance": str(out.get("utterance") or ""),
                        "succeed": bool(out.get("succeed", True)),
                    },
                )
                next_after_tts = "listening" if cont_s > 0 else "standby"
                if out.get("utterance"):
                    state = "wait_tts"
                    wait_tts_deadline = time.monotonic() + 12.0
                elif next_after_tts == "listening":
                    await _enter_listening()
                else:
                    await _enter_standby("done")
    except WebSocketDisconnect:
        pass
    except RuntimeError:
        pass
