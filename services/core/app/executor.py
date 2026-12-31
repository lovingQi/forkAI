"""IntentExecutor：意图执行 1:1 迁移 executor.ts + 货叉升降（步骤18-20）+ TASK_* 任务（步骤27-30）。

返回 dict：{"ok", "error_code", "utterance_key", "utterance_params", "speak_kind", "speak_style"}
特殊键：speak_text（动态话术，不进 utterances 模板）、awaiting（多轮对话挂起中，
run_utterance 遇到应中断复合指令链）。
- STOP 直达并清唤醒武装
- 运动/货叉/TASK_* 意图查现场锁；cabin 通道另查唤醒武装
- MOTION 走 watchdog；IDLE/DOCK/GOTO 走 jarvis control；QUERY 走 get_state
- 货叉/TASK_* 走 jarvis 内联路线（/api/control/scheduler）
- ParamDialogue 统一管：TASK_* 缺参追问 → 集齐汇总确认；货叉超阈值安全确认
"""
import copy
import math
import re
import time

from .config import now_ms
from .faults import explain_current_faults, summarize_alarm_text
from .help_center import answer_help_question, build_live_help_context
from .hmi.point_profiles import resolve_active_map_entry
from .jarvis.auto_mode import check_manual_mode, is_manual_mode
from .jarvis.fork_limits import (
    clamp_get_pallet_heights,
    resolve_fork_extend_limits,
    resolve_fork_lift_limits,
)
from .jarvis.route_nav import autodrive_mission, voice_task_mission
from .jarvis.routes_builder import build_fork_extend_route, build_fork_route, build_route
from .jarvis.station_names import (
    find_dock_name,
    find_path_point_name,
    resolve_goal_point_name,
)
from .nlu.rules import FORK_INTENTS, MOTION_INTENTS, TASK_INTENTS
from .taskflow.engine import FlowBusyError, FlowManualModeError
from .taskflow.matcher import match_flow_name
from .taskflow.schema import (
    build_units,
    has_cycle as flow_has_cycle,
    resolve_entry_unit,
    validate as validate_flow,
)
from .tasks.dialogue import ParamDialogue
from .tasks.schemas import TASK_SCHEMAS, summary_for, utterance_params_for

# 单步也必须经由内联任务流展开的点位工艺意图
POINT_WORKFLOW_INTENTS = frozenset({"PICK_AT", "PLACE_AT"})

# 可编译为一次性内联任务流（FlowEngine.start_inline）的长耗时动作意图集合
FLOW_ELIGIBLE_INTENTS = frozenset({
    "GOTO_GOAL",
    "PICK_AT",
    "PLACE_AT",
    "FLOW_START",
    "TASK_GET_PALLET",
    "TASK_FOLLOW_BACK",
    "TASK_HEAD",
    "TASK_CHARGE",
    "FORK_LIFT_UP",
    "FORK_LIFT_DOWN",
    "FORK_LIFT_TO",
    "FORK_LIFT_DELTA",
    "FORK_EXTEND_OUT",
    "FORK_EXTEND_IN",
    "FORK_EXTEND_TO",
    "FORK_EXTEND_DELTA",
})

_ALARM_MAP = {"normal": "正常", "estop": "急停", "lost": "定位丢失", "stuck": "受困"}

# 供 tts/prewarm.py 预热常用告警解释话术（与 app/faults.py 保持一致）
_ALARM_EXPLAIN = {
    "normal": "当前没有告警，车辆正常",
    "estop": "检测到急停触发，请确认现场安全后旋出物理急停按钮并按复位键恢复",
    "lost": "定位丢失，建议核对地图后在后台执行重定位",
    "stuck": "车辆安全避障触发，周围路径被阻挡，请清除障碍物",
}

# QUERY_MODE：真车 JMode 名 → 中文话术（依据各 JMode 构造函数名）
_MODE_MAP = {
    "Idle": "空闲",
    "Stop": "停止",
    "Stopped": "停止",
    "Wait": "等待",
    "ModeWait": "等待",
    "ModeFocklift": "货叉任务",
    "ModeFockExtend": "货叉伸缩",
    "ModeResetTask": "任务复位",
    "ModeHead": "原地旋转",
    "ModeFollowBack": "点到点任务",
    "ModeAutoGetPallet": "栈板取货",
    "ModeCharge": "充电",
    "ModeFltCharge": "自动充电",
    "ModeGoto": "前往目标",
    "ModeAutoDrive": "自动导航",
    "ModeRouteNav": "自由导航",
    "ModeDrive": "行驶",
}

_INTERNAL_TASK_LABELS = (
    ("focklift", "货叉升降"),
    ("forkextend", "货叉伸缩"),
    ("follow_back", "点到点任务"),
    ("get_pallet", "栈板取货"),
    ("reset_task", "任务复位"),
    ("auto_drive", "自动导航"),
    ("charge", "自动充电"),
    ("head", "原地旋转"),
    ("wait", "等待"),
)


def _active_task_display(state: dict) -> tuple[str | None, str]:
    """返回 (中文任务名或 None, 状态串)。停止/空闲态的 ActiveMode 视作无任务。"""
    current = state.get("current_routes") or {}
    if not isinstance(current, dict):
        return None, ""
    routes_name = str(current.get("routes") or "").strip()
    if not routes_name or routes_name == "TEMP_DEFAULT":
        return None, ""
    mode_raw = str(state.get("mode") or "").strip()
    status = str(current.get("status") or "running").strip()
    if routes_name == "ActiveMode":
        if mode_raw in ("", "Stop", "Idle", "Stopped"):
            return None, ""
        return _MODE_MAP.get(mode_raw, mode_raw), status
    if routes_name.startswith(("voice_", "console_")):
        low = routes_name.lower()
        for key, zh in _INTERNAL_TASK_LABELS:
            if key in low:
                return zh, status
    return routes_name, status


def _ok(key: str, kind: str) -> dict:
    return {"ok": True, "utterance_key": key, "speak_kind": kind, "speak_style": "ok"}


def _speak(text: str) -> dict:
    """动态话术结果（追问等，不进 utterances 模板）；awaiting 标记挂起中。"""
    return {"ok": True, "speak_text": text, "speak_kind": "move", "speak_style": "ok", "awaiting": True}


def _fail(code: str, key: str) -> dict:
    return {
        "ok": False,
        "error_code": code,
        "utterance_key": key,
        "speak_kind": "fail",
        "speak_style": "fail",
    }


def _fail_reason(reason: str) -> dict:
    return {
        "ok": False,
        "utterance_key": "fail_generic",
        "utterance_params": {"reason": reason},
        "speak_kind": "fail",
        "speak_style": "fail",
    }


def _natural_sort_key(text: str):
    return [int(tok) if tok.isdigit() else tok for tok in re.split(r"(\d+)", str(text).casefold())]


def _js_round(v: float) -> int:
    # JS Math.round：向 +inf 半进一
    return int(math.floor(v + 0.5))


def _finite_number(val):
    """返回有限浮点数，非法类型（含 bool/NaN/inf）返回 None。"""
    if isinstance(val, bool) or val is None or val == "":
        return None
    try:
        v = float(val)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _safe_int_slot(val, default: int) -> int | None:
    """可选整数槽位：None/空串返回 default；非法值返回 None。"""
    if val is None or val == "":
        return default
    num = _finite_number(val)
    if num is None:
        return None
    return int(round(num))


class IntentExecutor:
    def __init__(self, cfg: dict, sessions, jarvis, watchdog):
        self._cfg = cfg
        self._sessions = sessions
        self._jarvis = jarvis
        self._watchdog = watchdog
        # 多轮对话挂起态：TASK_* 参数追问/汇总确认 + 货叉安全确认（原 PendingStore 迁入）
        self._dialogue = ParamDialogue()
        # 任务流引擎（main 注入）：running|paused 时运动级指令分级锁定
        self._flow_engine = None
        # 任务流存储（main 注入）：FLOW_START 按名查找
        self._flow_store = None
        self._tracer = None
        self._bus = None
        self._history = None
        self._point_profiles = None
        self._vehicle_maps = None
        self._console = None

    def set_console(self, console) -> None:
        self._console = console

    def set_flow_engine(self, engine) -> None:
        self._flow_engine = engine

    def set_flow_store(self, store) -> None:
        self._flow_store = store

    def set_tracer(self, tracer) -> None:
        self._tracer = tracer

    def set_bus(self, bus) -> None:
        self._bus = bus

    def set_history(self, history) -> None:
        self._history = history

    def set_point_profiles(self, store) -> None:
        self._point_profiles = store

    def set_vehicle_maps(self, vehicle_maps) -> None:
        self._vehicle_maps = vehicle_maps

    def _cached_vehicle_ctx(self) -> tuple[str | None, float | None]:
        st = getattr(self._jarvis, "_state_cache", None)
        if not isinstance(st, dict):
            return None, None
        mname = str(st.get("map_name") or "").strip() or None
        bat = st.get("battery")
        bat_f = float(bat) if isinstance(bat, (int, float)) and not isinstance(bat, bool) else None
        return mname, bat_f

    def _cancel_route_overlay(self, status: str = "cancelled") -> None:
        """语音 STOP 后立刻收口仍在跑的路线/外部任务，避免 HMI 等 TEMP_DEFAULT。"""
        if self._tracer is None:
            return
        try:
            mission = self._tracer.current_mission()
        except Exception:
            return
        if not mission or mission.get("status") not in ("running", "paused"):
            return
        if mission.get("source") not in ("route", "external"):
            return
        tid = mission.get("traceId")
        if not tid:
            return
        for step in mission.get("steps") or []:
            if step.get("status") in ("running", "paused", "pending"):
                sid = step.get("id")
                if sid:
                    self._tracer.mission_step(tid, sid, "skipped")
        self._tracer.mission_status(tid, status)
        if self._history is not None and mission.get("source") == "route":
            ended_ts = now_ms()
            started_ts = int(mission.get("startedTs") or ended_ts)
            meta = mission.get("meta") if isinstance(mission.get("meta"), dict) else {}
            end_map, end_bat = self._cached_vehicle_ctx()
            steps_out = []
            for s in mission.get("steps") or []:
                if isinstance(s, dict):
                    steps_out.append({
                        "id": s.get("id") or "route",
                        "type": meta.get("stepType") or "route",
                        "label": s.get("label") or mission.get("title") or "地图导航",
                        "call": s.get("call") or "",
                        "status": "cancelled",
                        "startedTs": started_ts,
                        "endedTs": ended_ts,
                        "durMs": max(0, ended_ts - started_ts),
                    })
            tids = [t for t in (meta.get("parentTraceId"), tid) if t]
            cap = getattr(self._history, "trace_snapshot_cap", 60)
            snap = self._tracer.snapshot_for(tids, started_ts=started_ts, ended_ts=ended_ts, limit=cap) or []
            try:
                self._history.append({
                    "flowId": f"route:{tid}",
                    "flowName": str(mission.get("title") or "地图导航"),
                    "source": meta.get("origin") or "voice",
                    "category": meta.get("category"),
                    "startedTs": started_ts,
                    "endedTs": ended_ts,
                    "durMs": max(0, ended_ts - started_ts),
                    "status": "cancelled",
                    "cancelReason": "voice_stop",
                    "mapName": meta.get("mapName") or end_map,
                    "batteryStart": meta.get("batteryStart"),
                    "batteryEnd": end_bat,
                    "steps": steps_out,
                    "failedNodeId": None,
                    "traceId": tid,
                    "traceSnapshot": snap,
                })
            except Exception:
                pass

    def _act(self, msg: str, data: dict, t0: float, ok: bool) -> None:
        if self._tracer is None:
            return
        try:
            self._tracer.emit(
                "ACT",
                msg,
                status="ok" if ok else "fail",
                dur_ms=int((time.perf_counter() - t0) * 1000),
                data=data,
            )
        except Exception:
            pass

    async def handle(self, intent: dict, ctx: dict) -> dict:
        name = intent["name"]
        client_id = ctx["client_id"]

        # 30s 无应答惰性超时：晚到的 CONFIRM/CANCEL 回 timeout_cancel
        if self._dialogue.check_timeout(client_id) and name in ("CONFIRM", "CANCEL"):
            return _fail("timeout", "timeout_cancel")

        # 有挂起对话：优先喂给对话（计划步骤30"后续输入优先喂给 dialogue 续答"）；
        # 注意必须在 UNKNOWN 早退之前——collect 阶段的参数回答（如"A点"）大多
        # 解析为 UNKNOWN，应作为参数值消费而不是报错
        session = self._dialogue.current(client_id)
        if session is not None:
            raw_reply = ctx.get("text") or intent.get("raw_text") or ""
            pending_bool = (
                session["stage"] == "collect"
                and bool(session.get("missing"))
                and (session["schema"]["params"].get(session["missing"][0]) or {}).get("type") == "bool"
            )
            # bool 追问期间，「不要/不需要/不用了/不抬/不缩」作否（False），仅明确「取消/算了/停止确认/放弃」整单取消
            hard_cancel = name == "CANCEL" and (
                not pending_bool or bool(re.search(r"(取消|算了|停止确认|不做了|放弃)", raw_reply))
            )
            if hard_cancel or name == "FLOW_CANCEL":
                self._dialogue.cancel(client_id)
                return _ok("cancel_ok", "move")
            if name == "STOP":
                # 安全优先：放弃对话并继续走 STOP 流程
                self._dialogue.cancel(client_id)
            elif session["stage"] == "confirm":
                if name == "CONFIRM":
                    done = self._dialogue.pop(client_id)
                    return await self._dispatch_exec(done["exec"], ctx)
                # confirm 阶段收到新指令：放弃旧确认，按新指令处理（注释说明：
                # 避免"说好却执行了上一条任务"的歧义）
                self._dialogue.cancel(client_id)
            else:  # collect：当前输入视为参数答案
                if name == "CONFIRM" and not pending_bool:
                    # 非 bool 参数没收齐时说"确认"→ 重问当前参数
                    spec = session["schema"]["params"][session["missing"][0]]
                    return _speak(spec["ask"])
                pending_param = session["missing"][0]
                feed = self._dialogue.feed_collect(client_id, raw_reply)
                if feed["action"] in ("ask", "reask"):
                    if (
                        session.get("intent") == "TASK_FOLLOW_BACK"
                        and feed["action"] == "ask"
                        and pending_param in ("start_name", "target_name")
                    ):
                        raw_val = str(session["slots"].get(pending_param) or "").strip()
                        matched = find_path_point_name(
                            raw_val, await self._jarvis.path_point_names(), aliases=self._active_point_aliases()
                        )
                        if not matched:
                            self._dialogue.cancel(client_id)
                            self._act(
                                f"未找到点位 {raw_val}",
                                {"cmd": "follow_back", "params": {pending_param: raw_val}, "reason": "point_not_found"},
                                time.perf_counter(),
                                False,
                            )
                            return _fail("point_not_found", "fail_point_not_found")
                        session["slots"][pending_param] = matched
                    return _speak(feed["prompt"])
                if session.get("intent") == "TASK_FOLLOW_BACK":
                    map_names = await self._jarvis.path_point_names()
                    pt_aliases = self._active_point_aliases()
                    for k in ("start_name", "target_name"):
                        raw_val = str(session["slots"].get(k) or "").strip()
                        matched = find_path_point_name(raw_val, map_names, aliases=pt_aliases)
                        if not matched:
                            self._dialogue.cancel(client_id)
                            self._act(
                                f"未找到点位 {raw_val}",
                                {"cmd": "follow_back", "params": {k: raw_val}, "reason": "point_not_found"},
                                time.perf_counter(),
                                False,
                            )
                            return _fail("point_not_found", "fail_point_not_found")
                        session["slots"][k] = matched
                    session["exec"]["slots"] = dict(session["slots"])
                    summary = summary_for(session["intent"], session["slots"])
                    session["summary"] = summary
                    feed["summary"] = summary
                elif session.get("intent") == "TASK_GET_PALLET":
                    info = await self._latest_fork_info()
                    session["slots"] = clamp_get_pallet_heights(session["slots"], self._cfg, info)
                    session["exec"]["slots"] = dict(session["slots"])
                    summary = summary_for(session["intent"], session["slots"])
                    session["summary"] = summary
                    feed["summary"] = summary
                return {
                    "ok": True,
                    "utterance_key": "confirm_task",
                    "utterance_params": {"summary": feed["summary"]},
                    "speak_kind": "move",
                    "speak_style": "ok",
                    "awaiting": True,
                }

        if name == "UNKNOWN":
            return _fail("unknown", "fail_unknown")
        if name == "CONFIRM":
            return _fail("unknown", "fail_unknown")
        if name == "CANCEL":
            return _ok("cancel_none", "query")

        if name == "STOP":
            t0 = time.perf_counter()
            cal = ctx.get("calibration")
            if cal is not None and getattr(cal, "is_busy", False):
                try:
                    await cal.stop("voice_stop")
                except Exception:
                    pass
            engine = self._flow_engine
            if engine is not None and engine.is_busy():
                try:
                    await engine.cancel(reason="voice_stop")
                except Exception:
                    pass
            try:
                await self._watchdog.stop(False)
                self._act("control stop", {"cmd": "stop", "params": {}}, t0, True)
            except Exception:
                # still acknowledge stop
                self._act("control stop", {"cmd": "stop", "params": {}}, t0, False)
            self._cancel_route_overlay("cancelled")
            self._sessions.clear_wake_arm()
            return _ok("stop", "move")

        # FLOW_* 流控意图：不参与分级锁定（它们就是流控本身），也不要求现场锁
        # （与 /api/flows/{id}/start 的 API 语义一致——任务流与点动分级，见 routes_flows.py 注释）
        if name == "FLOW_START":
            return await self._handle_flow_start(intent, ctx)
        if name == "FLOW_PAUSE":
            return await self._handle_flow_ctl("pause")
        if name == "FLOW_RESUME":
            return await self._handle_flow_ctl("resume")
        if name == "FLOW_CANCEL":
            return await self._handle_flow_ctl("cancel")
        if name == "ACK_FAILURE":
            return self._handle_ack_failure()
        if name == "SITE_UNLOCK":
            return await self._handle_site_unlock(ctx)
        if name == "SITE_LOCK":
            return await self._handle_site_lock(ctx)
        if name == "QUERY_HELP":
            return await self._handle_help_query(intent, ctx)

        # 兼容历史 DOCK 意图：统一收口到 TASK_CHARGE（cmd="charge"，弃用 /api/control/dock）
        if name == "DOCK":
            name = "TASK_CHARGE"
            intent = {**intent, "name": "TASK_CHARGE", "slots": {}}

        if name in POINT_WORKFLOW_INTENTS:
            return await self.handle_compound_plan([intent], ctx)

        needs_site = name in MOTION_INTENTS or name in FORK_INTENTS or name in TASK_INTENTS
        if needs_site:
            # 分级锁定（步骤39）：任务流执行/暂停中或自动标定运行中，运动级指令拒绝；
            # STOP/QUERY_*/CONFIRM/CANCEL/对话续答 不受影响
            cal = ctx.get("calibration")
            if cal is not None and getattr(cal, "is_busy", False):
                return _fail_reason("自动标定运行中，禁止执行运动或任务指令")
            engine = self._flow_engine
            if engine is not None and engine.is_busy():
                return _fail("flow_running", "fail_flow_running")
            if not self._sessions.has_site(ctx["client_id"]):
                return _fail("no_site", "fail_no_site")
            if (
                ctx["channel"] == "cabin"
                and not ctx.get("wake_ok")
                and not self._sessions.is_wake_armed(ctx["client_id"])
            ):
                wake_list = self._cfg.get("wakeWords") or []
                wake_label = str(wake_list[0]) if wake_list else "你好玖物"
                return {
                    "ok": False,
                    "error_code": "not_armed",
                    "utterance_key": "fail_generic",
                    "utterance_params": {"reason": f"请先说{wake_label}"},
                    "speak_kind": "fail",
                    "speak_style": "fail",
                }
            if await check_manual_mode(self._jarvis):
                return _fail("manual_mode", "fail_manual_mode")

        if name == "DRIVE_COMBINED":
            # 复合点动：前进/后退 + 左转/右转 → 单条 drive（真车口径）
            slots = intent.get("slots") or {}
            move = slots.get("move")
            turn = slots.get("turn")
            mag = int(self._watchdog.speed)
            rm = int(self._watchdog.rot_mag)
            if move == "MOVE_FWD":
                trans = mag
                key = "move_fwd"
            elif move == "MOVE_BACK":
                trans = -mag
                key = "move_back"
            else:
                trans = 0
                key = "turn_left" if turn == "TURN_LEFT" else "turn_right"
            # 前进：左+ / 右-；后退：左- / 右+（真车实测）
            if turn == "TURN_LEFT":
                rot = -rm if move == "MOVE_BACK" else rm
            elif turn == "TURN_RIGHT":
                rot = rm if move == "MOVE_BACK" else -rm
            else:
                rot = 0
            return await self._drive(trans, rot, key)
        if name == "MOVE_FWD":
            return await self._drive(self._watchdog.speed, 0, "move_fwd")
        if name == "MOVE_BACK":
            return await self._drive(-self._watchdog.speed, 0, "move_back")
        if name == "TURN_LEFT":
            return await self._drive(0, self._watchdog.rot_mag, "turn_left")
        if name == "TURN_RIGHT":
            return await self._drive(0, -self._watchdog.rot_mag, "turn_right")

        if name in FORK_INTENTS:
            return await self._handle_fork(intent, ctx)

        if name in TASK_INTENTS:
            return await self._handle_task(intent, ctx)

        if name == "SPEED_UP":
            # 调 trans 幅度（mm/s），非 jarvis body.speed
            self._watchdog.bump_speed(self._cfg["speed"]["step"])
            return _ok("speed_up", "move")
        if name == "SPEED_DOWN":
            self._watchdog.bump_speed(-self._cfg["speed"]["step"])
            return _ok("speed_down", "move")
        if name == "SPEED_SET":
            self._watchdog.set_speed(intent["slots"].get("n") or self._watchdog.speed)
            return {
                "ok": True,
                "utterance_key": "speed_set",
                "utterance_params": {"n": self._watchdog.speed},
                "speak_kind": "move",
                "speak_style": "ok",
            }

        if name == "IDLE":
            t0 = time.perf_counter()
            try:
                await self._jarvis.control("idle")
            except Exception:
                self._act("control idle", {"cmd": "idle", "params": {}}, t0, False)
                raise
            self._act("control idle", {"cmd": "idle", "params": {}}, t0, True)
            return _ok("idle", "move")
        if name == "GOTO_GOAL":
            engine = self._flow_engine
            if engine is not None and engine.is_busy():
                return _fail("flow_running", "fail_flow_running")
            if await check_manual_mode(self._jarvis):
                return _fail("manual_mode", "fail_manual_mode")
            raw_goal = str(intent["slots"].get("goal") or "").strip()
            if not raw_goal:
                return _fail("goto", "fail_goto")
            map_names = await self._jarvis.path_point_names()
            goal = resolve_goal_point_name(
                raw_goal, map_names, self._standby_point(), aliases=self._active_point_aliases()
            )
            if not goal:
                self._act(
                    f"未找到点位 {raw_goal}",
                    {"cmd": "autodrive", "params": {"goal_name": raw_goal}, "reason": "point_not_found"},
                    time.perf_counter(),
                    False,
                )
                return _fail("point_not_found", "fail_point_not_found")
            t0 = time.perf_counter()
            try:
                res = await self._jarvis.control("autodrive", {"goal_name": goal})
            except Exception:
                self._act("control autodrive", {"cmd": "autodrive", "params": {"goal_name": goal}}, t0, False)
                raise
            if res and res.get("succeed") is False:
                self._act("control autodrive", {"cmd": "autodrive", "params": {"goal_name": goal}}, t0, False)
                return _fail("goto", "fail_goto")
            self._act("control autodrive", {"cmd": "autodrive", "params": {"goal_name": goal}}, t0, True)
            if self._tracer is not None:
                spec = autodrive_mission(goal)
                if spec is not None:
                    voice_tid = self._tracer.current_id()
                    mname, bat = self._cached_vehicle_ctx()
                    route_tid = self._tracer.begin("route", spec["title"], bind=False)
                    self._tracer.mission_begin(
                        route_tid,
                        spec["source"],
                        spec["title"],
                        spec["steps"],
                        meta={
                            "origin": "voice",
                            "category": "nav",
                            "stepType": "auto_drive",
                            "parentTraceId": voice_tid,
                            "mapName": mname,
                            "batteryStart": bat,
                        },
                    )
            return {
                "ok": True,
                "utterance_key": "goto",
                "utterance_params": {"goal": goal},
                "speak_kind": "move",
                "speak_style": "ok",
            }

        return await self._handle_query(name)

    async def _drive(self, trans: int, rot: int, key: str) -> dict:
        params = {"trans": int(trans), "rot": int(rot)}
        t0 = time.perf_counter()
        try:
            await self._watchdog.drive(trans, rot)
        except Exception as e:
            self._act("control drive", {"cmd": "drive", "params": params}, t0, False)
            return _fail_reason(str(e) or "车端不可达")
        self._act("control drive", {"cmd": "drive", "params": params}, t0, True)
        return _ok(key, "move")

    # ---- 货叉升降（步骤18-20）----

    def _fork_cfg(self, fork_info: dict | None = None) -> dict:
        c = self._cfg.get("fork", {}) or {}
        info = fork_info if isinstance(fork_info, dict) else getattr(self._jarvis, "last_fork_info", None)
        lo, hi = resolve_fork_lift_limits(self._cfg, info)
        return {
            "min_pos": lo,
            "max_pos": hi,
            "wait": int(c.get("wait", 20)),
            "tolerance": int(c.get("tolerance", 20)),
            "confirm_threshold": int(c.get("confirm_threshold", 100)),
        }

    async def _current_fork_height(self):
        """读当前叉高（mm）；失败返回 None。"""
        try:
            state = await self._jarvis.get_state()
        except Exception:
            return None
        fork_info = state.get("fork_info") if isinstance(state, dict) else None
        h = (fork_info or {}).get("fork_height")
        return h if isinstance(h, (int, float)) else None

    def _fork_extend_cfg(self, fork_info: dict | None = None) -> dict:
        c = self._cfg.get("fork", {}) or {}
        ext = ((self._cfg.get("console") or {}).get("forkExtend")) or {}
        info = fork_info if isinstance(fork_info, dict) else getattr(self._jarvis, "last_fork_info", None)
        lo, hi = resolve_fork_extend_limits(self._cfg, info)
        return {
            "min_pos": lo,
            "max_pos": hi,
            "wait": int(ext.get("wait", c.get("wait", 20))),
            "tolerance": int(ext.get("tolerance", 5)),
            "confirm_threshold": int(c.get("confirm_threshold", 100)),
        }

    async def _current_fork_extend_dis(self):
        """读当前叉尺前移距离（mm）；失败返回 None。"""
        try:
            state = await self._jarvis.get_state()
        except Exception:
            return None
        fork_info = state.get("fork_info") if isinstance(state, dict) else None
        d = (fork_info or {}).get("fork_cur_dis")
        return d if isinstance(d, (int, float)) else None

    async def _handle_fork(self, intent: dict, ctx: dict) -> dict:
        name = intent["name"]
        if name in ("FORK_EXTEND_OUT", "FORK_EXTEND_IN", "FORK_EXTEND_TO", "FORK_EXTEND_DELTA"):
            return await self._handle_fork_extend(intent, ctx)
        current = await self._current_fork_height()
        cfg = self._fork_cfg()
        if name == "FORK_LIFT_UP":
            pos, key, direction = cfg["max_pos"], "fork_up", "升"
        elif name == "FORK_LIFT_DOWN":
            pos, key, direction = cfg["min_pos"], "fork_down", "降"
        elif name == "FORK_LIFT_DELTA":
            if current is None:
                return _fail_reason("无法读取当前叉高")
            delta = int(round(intent["slots"].get("delta", 50)))
            pos = max(cfg["min_pos"], min(cfg["max_pos"], int(round(current)) + delta))
            key = "fork_to"
            direction = "升" if pos >= current else "降"
        else:  # FORK_LIFT_TO
            n = intent["slots"].get("n", cfg["min_pos"])
            pos = max(cfg["min_pos"], min(cfg["max_pos"], int(n)))
            key, direction = "fork_to", "调"

        # 安全确认：|目标-当前叉高| > confirm_threshold 时挂起待确认（ParamDialogue 接管）
        if current is not None and abs(pos - current) > cfg["confirm_threshold"]:
            self._dialogue.start_fork_confirm(ctx["client_id"], pos, key)
            return {
                "ok": True,
                "utterance_key": "confirm_fork",
                "utterance_params": {"direction": direction, "n": pos, "current": current},
                "speak_kind": "move",
                "speak_style": "ok",
                "awaiting": True,
            }
        return await self._exec_fork(pos, key)

    async def _handle_fork_extend(self, intent: dict, ctx: dict) -> dict:
        current = await self._current_fork_extend_dis()
        cfg = self._fork_extend_cfg()
        name = intent["name"]
        if name == "FORK_EXTEND_OUT":
            pos, key, direction = cfg["max_pos"], "fork_extend_out", "伸出"
        elif name == "FORK_EXTEND_IN":
            pos, key, direction = cfg["min_pos"], "fork_extend_in", "收回"
        elif name == "FORK_EXTEND_DELTA":
            if current is None:
                return _fail_reason("无法读取当前叉尺位置")
            delta = int(round(intent["slots"].get("delta", 50)))
            pos = max(cfg["min_pos"], min(cfg["max_pos"], int(round(current)) + delta))
            key = "fork_extend_to"
            direction = "伸出" if pos >= current else "收回"
        else:  # FORK_EXTEND_TO
            n = intent["slots"].get("n", cfg["min_pos"])
            pos = max(cfg["min_pos"], min(cfg["max_pos"], int(n)))
            key, direction = "fork_extend_to", "调"

        if current is not None and abs(pos - current) > cfg["confirm_threshold"]:
            self._dialogue.start_fork_extend_confirm(ctx["client_id"], pos, key)
            return {
                "ok": True,
                "utterance_key": "confirm_fork_extend",
                "utterance_params": {"direction": direction, "n": pos, "current": current},
                "speak_kind": "move",
                "speak_style": "ok",
                "awaiting": True,
            }
        return await self._exec_fork_extend(pos, key)

    async def _exec_fork_extend(self, pos: int, key: str) -> dict:
        cfg = self._fork_extend_cfg()
        route = build_fork_extend_route(pos, cfg["wait"], cfg["tolerance"], prefix="voice")
        t0 = time.perf_counter()
        try:
            res = await self._jarvis.start_route(route)
        except Exception as e:
            self._act(
                f"start_route forkextend pos={pos}",
                {"cmd": "forkextend", "params": {"pos": pos}},
                t0,
                False,
            )
            return _fail_reason(str(e) or "车端不可达")
        if res and res.get("succeed") is False:
            self._act(
                f"start_route forkextend pos={pos}",
                {"cmd": "forkextend", "params": {"pos": pos}},
                t0,
                False,
            )
            return _fail_reason("路线下发失败")
        self._act(
            f"start_route forkextend pos={pos}",
            {"cmd": "forkextend", "params": {"pos": pos}},
            t0,
            True,
        )
        result = _ok(key, "move")
        if key == "fork_extend_to":
            result["utterance_params"] = {"n": pos}
        return result

    async def _exec_fork(self, pos: int, key: str) -> dict:
        cfg = self._fork_cfg()
        route = build_fork_route(pos, cfg["wait"], cfg["tolerance"])
        t0 = time.perf_counter()
        try:
            res = await self._jarvis.start_route(route)
        except Exception as e:
            self._act(
                f"start_route focklift pos={pos}",
                {"cmd": "focklift", "params": {"pos": pos}},
                t0,
                False,
            )
            return _fail_reason(str(e) or "车端不可达")
        if res and res.get("succeed") is False:
            self._act(
                f"start_route focklift pos={pos}",
                {"cmd": "focklift", "params": {"pos": pos}},
                t0,
                False,
            )
            return _fail_reason("路线下发失败")
        self._act(
            f"start_route focklift pos={pos}",
            {"cmd": "focklift", "params": {"pos": pos}},
            t0,
            True,
        )
        result = _ok(key, "move")
        if key == "fork_to":
            result["utterance_params"] = {"n": pos}
        return result

    # ---- TASK_* 任务（步骤27-30）----

    async def _validate_follow_back_points(self, params: dict) -> tuple[dict | None, dict | None]:
        """严格校验 follow_back 已提供的 start_name/target_name 是否存在于地图 PathPoint。"""
        out = dict(params or {})
        check_keys = [k for k in ("start_name", "target_name") if out.get(k) is not None and str(out.get(k)).strip()]
        if not check_keys:
            return out, None
        map_names = await self._jarvis.path_point_names()
        pt_aliases = self._active_point_aliases()
        for k in check_keys:
            raw = str(out[k]).strip()
            matched = find_path_point_name(raw, map_names, aliases=pt_aliases)
            if not matched:
                self._act(
                    f"未找到点位 {raw}",
                    {"cmd": "follow_back", "params": {k: raw}, "reason": "point_not_found"},
                    time.perf_counter(),
                    False,
                )
                return None, _fail("point_not_found", "fail_point_not_found")
            out[k] = matched
        return out, None

    async def _validate_charge_dock(self, params: dict) -> tuple[dict | None, dict | None]:
        """严格校验地图是否存在 Dock（充电桩）；指定桩名时须严格匹配地图 Dock 名。"""
        out = dict(params or {})
        goal = str(out.get("goal") or "auto").strip() or "auto"
        dock_names = await self._jarvis.dock_names()
        if goal == "auto":
            if not dock_names:
                self._act(
                    "未找到充电桩",
                    {"cmd": "charge", "params": {"goal": "auto"}, "reason": "dock_not_found"},
                    time.perf_counter(),
                    False,
                )
                return None, _fail("dock_not_found", "fail_dock_not_found")
            out["goal"] = "auto"
            return out, None
        matched = find_dock_name(goal, dock_names)
        if not matched:
            self._act(
                f"未找到充电桩 {goal}",
                {"cmd": "charge", "params": {"goal": goal}, "reason": "dock_not_found"},
                time.perf_counter(),
                False,
            )
            return None, _fail("dock_not_found", "fail_dock_not_found")
        out["goal"] = matched
        return out, None

    async def _latest_fork_info(self) -> dict | None:
        info = getattr(self._jarvis, "last_fork_info", None)
        if isinstance(info, dict):
            return info
        try:
            st = await self._jarvis.get_state()
            if isinstance(st, dict) and isinstance(st.get("fork_info"), dict):
                return st["fork_info"]
        except Exception:
            pass
        return None

    async def _handle_task(self, intent: dict, ctx: dict) -> dict:
        name = intent["name"]
        schema = TASK_SCHEMAS[name]
        slots = dict(intent.get("slots") or {})
        if name == "TASK_FOLLOW_BACK":
            slots, err = await self._validate_follow_back_points(slots)
            if err is not None:
                return err
        # 参数装配：用户槽位优先；voice_required 项不自动填默认（须逐项追问）；其余支持配置覆盖再回退 schema 默认
        gp_cfg = (self._cfg.get("get_pallet") or {}) if name == "TASK_GET_PALLET" else {}
        params = {}
        for pname, spec in schema["params"].items():
            if slots.get(pname) is not None:
                params[pname] = slots[pname]
            elif spec.get("voice_required"):
                continue
            elif pname in gp_cfg and gp_cfg[pname] is not None:
                params[pname] = gp_cfg[pname]
            elif "default" in spec:
                params[pname] = spec["default"]
        missing = []
        for pname, spec in schema["params"].items():
            if not (spec.get("required") or spec.get("voice_required")):
                continue
            if params.get(pname) is not None:
                continue
            cond = spec.get("when")
            if cond and cond[0] in params and params[cond[0]] != cond[1]:
                continue
            missing.append(pname)
        if missing:
            # 缺 safety/required 参数 → 启动追问（ParamDialogue collect 阶段）
            self._dialogue.start_task_collect(ctx["client_id"], name, params, missing, schema)
            return _speak(schema["params"][missing[0]]["ask"])
        if name == "TASK_GET_PALLET":
            params = clamp_get_pallet_heights(params, self._cfg, await self._latest_fork_info())
        if schema.get("confirm"):
            # 参数齐但属安全关键任务 → 汇总确认后执行
            summary = summary_for(name, params)
            self._dialogue.start_task_confirm(ctx["client_id"], name, params, summary)
            return {
                "ok": True,
                "utterance_key": "confirm_task",
                "utterance_params": {"summary": summary},
                "speak_kind": "move",
                "speak_style": "ok",
                "awaiting": True,
            }
        # head/charge/reset：参数齐直接执行（confirm=False 策略，见 schemas 注释）
        return await self._exec_task(name, params)

    async def _exec_task(self, intent_name: str, params: dict) -> dict:
        schema = TASK_SCHEMAS[intent_name]
        cmd = schema["route_cmd"]
        if cmd == "follow_back":
            params, err = await self._validate_follow_back_points(params)
            if err is not None:
                return err
        elif cmd == "charge":
            params, err = await self._validate_charge_dock(params)
            if err is not None:
                return err
        elif cmd == "get_pallet":
            params = clamp_get_pallet_heights(params, self._cfg, await self._latest_fork_info())
            post_lift = bool(params.get("post_lift")) and params.get("post_lift_height") is not None
            post_retract = bool(params.get("post_retract"))
            gp_params = {
                k: v for k, v in params.items() if k not in ("post_lift", "post_lift_height", "post_retract")
            }
            if post_lift or post_retract:
                engine = self._flow_engine
                if engine is None:
                    return _fail_reason("任务流引擎未就绪")
                if engine.is_busy():
                    return _fail("flow_running", "fail_flow_running")
                nodes = [{"id": "n1", "type": "get_pallet", "params": gp_params}]
                edges = []
                prev_id = "n1"
                if post_lift:
                    fcfg = self._cfg.get("fork") or {}
                    nodes.append(
                        {
                            "id": "n2",
                            "type": "focklift",
                            "params": {
                                "pos": int(params["post_lift_height"]),
                                "wait": int(fcfg.get("wait", 20)),
                                "tolerance": int(fcfg.get("tolerance", 20)),
                            },
                        }
                    )
                    edges.append({"from": prev_id, "to": "n2", "on": "success"})
                    prev_id = "n2"
                if post_retract:
                    ecfg = ((self._cfg.get("console") or {}).get("forkExtend")) or {}
                    rid = "n3" if post_lift else "n2"
                    nodes.append(
                        {
                            "id": rid,
                            "type": "forkextend",
                            "params": {
                                "pos": 0,
                                "wait": int(ecfg.get("wait", 20)),
                                "tolerance": int(ecfg.get("tolerance", 5)),
                            },
                        }
                    )
                    edges.append({"from": prev_id, "to": rid, "on": "success"})
                voice_tid = self._tracer.current_id() if self._tracer is not None else None
                inline_flow = {
                    "id": f"voice_get_pallet_{now_ms()}",
                    "name": summary_for(intent_name, params),
                    "meta": {"source": "voice", "parentTraceId": voice_tid},
                    "nodes": nodes,
                    "edges": edges,
                }
                t0 = time.perf_counter()
                try:
                    await engine.start_inline(inline_flow)
                except FlowBusyError:
                    self._act("start_inline get_pallet", {"cmd": "get_pallet", "nodes": len(nodes)}, t0, False)
                    return _fail("flow_running", "fail_flow_running")
                except FlowManualModeError:
                    self._act("start_inline get_pallet", {"cmd": "get_pallet", "nodes": len(nodes)}, t0, False)
                    return _fail("manual_mode", "fail_manual_mode")
                except Exception as e:
                    self._act("start_inline get_pallet", {"cmd": "get_pallet", "nodes": len(nodes)}, t0, False)
                    return _fail_reason(str(e) or "组合取货启动失败")
                self._act("start_inline get_pallet", {"cmd": "get_pallet", "nodes": len(nodes)}, t0, True)
                result = _ok(schema["utterance"], "move")
                result["utterance_params"] = utterance_params_for(intent_name, params)
                return result
            params = gp_params
        try:
            route = build_route(cmd, params)
        except ValueError as e:
            return _fail_reason(str(e))
        t0 = time.perf_counter()
        try:
            res = await self._jarvis.start_route(route)
        except Exception as e:
            self._act(f"start_route {cmd}", {"cmd": cmd, "params": params}, t0, False)
            return _fail_reason(str(e) or "车端不可达")
        if res and res.get("succeed") is False:
            self._act(f"start_route {cmd}", {"cmd": cmd, "params": params}, t0, False)
            return _fail_reason("路线下发失败")
        self._act(f"start_route {cmd}", {"cmd": cmd, "params": params}, t0, True)
        if self._tracer is not None:
            spec = voice_task_mission(intent_name, params)
            if spec is not None:
                voice_tid = self._tracer.current_id()
                mname, bat = self._cached_vehicle_ctx()
                cat_map = {
                    "TASK_FOLLOW_BACK": "pallet",
                    "TASK_GET_PALLET": "pallet",
                    "TASK_CHARGE": "charge",
                    "TASK_HEAD": "assist",
                    "TASK_RESET": "assist",
                }
                route_tid = self._tracer.begin("route", spec["title"], bind=False)
                self._tracer.mission_begin(
                    route_tid,
                    spec["source"],
                    spec["title"],
                    spec["steps"],
                    meta={
                        "origin": "voice",
                        "category": cat_map.get(intent_name, "workflow"),
                        "stepType": cmd,
                        "parentTraceId": voice_tid,
                        "mapName": mname,
                        "batteryStart": bat,
                    },
                )
        result = _ok(schema["utterance"], "move")
        result["utterance_params"] = utterance_params_for(intent_name, params)
        return result

    def _standby_point(self) -> str:
        return str(((self._cfg or {}).get("nlu") or {}).get("standby_point") or "").strip()

    @staticmethod
    def can_compile_compound_plan(intent_list: list) -> bool:
        """判断是否应作为内联任务流编译（≥2 步可入流动作，或单步 PICK_AT/PLACE_AT 点位工艺）。"""
        if not isinstance(intent_list, list) or not intent_list:
            return False
        if not all((it or {}).get("name") in FLOW_ELIGIBLE_INTENTS for it in intent_list):
            return False
        if len(intent_list) >= 2:
            return True
        return (intent_list[0] or {}).get("name") in POINT_WORKFLOW_INTENTS

    def _resolve_point_profile(self, point_name: str, state_now: dict) -> dict | None:
        if self._point_profiles is None or not point_name:
            return None
        map_entry = resolve_active_map_entry(self._vehicle_maps, str(state_now.get("map_name") or ""))
        if not map_entry:
            return None
        return self._point_profiles.get_point(map_entry, point_name)

    def _active_point_aliases(self, state_now: dict | None = None) -> dict[str, list[str]]:
        if self._point_profiles is None:
            return {}
        st = state_now if isinstance(state_now, dict) else getattr(self._jarvis, "_state_cache", None)
        st_map = str((st or {}).get("map_name") or "") if isinstance(st, dict) else ""
        map_entry = resolve_active_map_entry(self._vehicle_maps, st_map)
        if not map_entry:
            return {}
        return self._point_profiles.get_aliases(map_entry)

    @staticmethod
    def _supports_fork_extend(fork_info: dict | None) -> bool:
        if isinstance(fork_info, dict) and fork_info:
            return ("fork_cur_dis" in fork_info) or ("fork_max_dis" in fork_info)
        return True

    @staticmethod
    def _check_lift_in_range(val: int, label: str, point: str, fcfg: dict) -> str | None:
        lo, hi = int(fcfg["min_pos"]), int(fcfg["max_pos"])
        if val < lo or val > hi:
            return f"点位{point}的{label}({val}毫米)超出当前车型升降量程({lo}至{hi}毫米)"
        return None

    @staticmethod
    def _check_extend_in_range(val: int, label: str, point: str, ecfg: dict) -> str | None:
        lo, hi = int(ecfg["min_pos"]), int(ecfg["max_pos"])
        if val < lo or val > hi:
            return f"点位{point}的{label}({val}毫米)超出当前车型伸叉量程({lo}至{hi}毫米)"
        return None

    def _fail_point_unconfigured(self, point: str, kind: str) -> dict:
        key = "fail_point_pick_unconfigured" if kind == "pick" else "fail_point_place_unconfigured"
        return {
            "ok": False,
            "error_code": "point_profile_missing",
            "utterance_key": key,
            "utterance_params": {"point": point},
            "speak_kind": "fail",
            "speak_style": "fail",
        }

    def _fail_point_named(self, raw_point: str, cmd: str, field: str = "goal_name") -> dict:
        point = str(raw_point or "").strip() or "未知"
        self._act(
            f"未找到点位 {point}",
            {"cmd": cmd, "params": {field: point}, "reason": "point_not_found"},
            time.perf_counter(),
            False,
        )
        return {
            "ok": False,
            "error_code": "point_not_found",
            "utterance_key": "fail_point_not_found_named",
            "utterance_params": {"point": point},
            "speak_kind": "fail",
            "speak_style": "fail",
        }

    async def handle_compound_plan(self, intent_list: list, ctx: dict) -> dict:
        """多步复杂语音指令 → 全量安全预检 + 编译内联 FlowJSON + 整链一次语音汇总确认。"""
        client_id = ctx["client_id"]
        # 新多步计划覆盖任何未完成的旧确认会话
        self._dialogue.cancel(client_id)

        engine = self._flow_engine
        if engine is None:
            return _fail_reason("任务流引擎未就绪")
        cal = ctx.get("calibration")
        if cal is not None and getattr(cal, "is_busy", False):
            return _fail_reason("自动标定运行中，禁止执行语音多步任务")
        if engine.is_busy():
            return _fail("flow_running", "fail_flow_running")
        aloc = ctx.get("auto_localize")
        if aloc is not None and getattr(aloc, "is_busy", False):
            return _fail("auto_localize_busy", "fail_auto_localize_busy")
        if not self._sessions.has_site(client_id):
            return _fail("no_site", "fail_no_site")
        unarmed = self._check_cabin_armed(ctx)
        if unarmed is not None:
            return unarmed

        # 实时拉取一次车况：同时完成离线、急停、手动模式校验，并给货叉/取货提供新鲜 fork_info（禁止用陈旧缓存算增量）
        try:
            state_now = await self._jarvis.get_state()
        except Exception:
            return _fail_reason("车端不可达，无法规划多步任务")
        if not isinstance(state_now, dict):
            state_now = {}
        if state_now.get("alarm") == "estop":
            return _fail_reason("车辆处于急停状态，禁止执行任务")
        if is_manual_mode(state_now):
            return _fail("manual_mode", "fail_manual_mode")

        names_in_plan = {it.get("name") for it in intent_list}
        need_map = bool(names_in_plan & {"GOTO_GOAL", "TASK_FOLLOW_BACK", "PICK_AT", "PLACE_AT"})

        map_names = await self._jarvis.path_point_names() if need_map else []
        point_aliases = self._active_point_aliases(state_now) if need_map else {}
        raw_fi = state_now.get("fork_info")
        fork_info = dict(raw_fi) if isinstance(raw_fi, dict) else None
        standby_cfg = self._standby_point()

        cur_lift: float | None = None
        cur_extend: float | None = None
        extend_unknown_after_pallet = False
        # 计划内部虚拟载货状态（None=初始未知，True=计划内已取货，False=计划内已放货）：
        # 用于拦截物理上不可能的连续放货（PICK→PLACE→PLACE / PLACE→PLACE）与连续取货（PICK→PICK）
        sim_loaded: bool | None = None
        last_place_goal: str | None = None
        if isinstance(fork_info, dict):
            h = fork_info.get("fork_height")
            if isinstance(h, (int, float)) and not isinstance(h, bool) and math.isfinite(float(h)):
                cur_lift = float(h)
            d = fork_info.get("fork_cur_dis")
            if isinstance(d, (int, float)) and not isinstance(d, bool) and math.isfinite(float(d)):
                cur_extend = float(d)

        compiled_nodes: list[dict] = []
        compiled_edges: list[dict] = []
        compiled_groups: list[list[str]] = []
        prev_exit_id: str | None = None
        auto_seq = 0
        step_labels: list[str] = []

        def _attach_linear(specs: list[dict]) -> None:
            nonlocal prev_exit_id, auto_seq
            for spec in specs:
                auto_seq += 1
                nid = f"n{auto_seq}"
                compiled_nodes.append({"id": nid, **spec})
                if prev_exit_id is not None:
                    compiled_edges.append({"from": prev_exit_id, "to": nid, "on": "success"})
                prev_exit_id = nid

        for step_idx, intent in enumerate(intent_list):
            iname = intent["name"]
            slots = dict(intent.get("slots") or {})
            node_specs: list[dict] = []

            if iname == "GOTO_GOAL":
                raw_goal = str(slots.get("goal") or "").strip()
                if not raw_goal:
                    return _fail("goto", "fail_goto")
                goal = resolve_goal_point_name(raw_goal, map_names, standby_cfg, aliases=point_aliases)
                if not goal:
                    return self._fail_point_named(raw_goal, "auto_drive", "goal_name")
                node_specs.append({"type": "auto_drive", "params": {"goal_name": goal}})
                step_labels.append(f"前往{goal}")

            elif iname == "PICK_AT":
                raw_goal = str(slots.get("goal") or "").strip()
                if not raw_goal:
                    return _fail("goto", "fail_goto")
                goal = resolve_goal_point_name(raw_goal, map_names, standby_cfg, aliases=point_aliases)
                if not goal:
                    return self._fail_point_named(raw_goal, "pick_at", "goal_name")
                if sim_loaded is True:
                    return _fail_reason(
                        f"多步任务中存在连续取货（取货后未放货又在{goal}取货），单车一次只能承载一托货物，请确认指令"
                    )
                profile = self._resolve_point_profile(goal, state_now)
                pick = (profile or {}).get("pick") if isinstance(profile, dict) else None
                if not isinstance(pick, dict) or not pick.get("enabled"):
                    return self._fail_point_unconfigured(goal, "pick")

                cfg_mode = str(pick.get("mode") or "").strip().lower()
                spoken_mode = str(slots.get("mode") or "").strip().lower()
                mode = spoken_mode if spoken_mode in ("blind", "vision") else cfg_mode
                if mode not in ("blind", "vision"):
                    return _fail_reason(f"点位{goal}取货方式配置无效")

                fcfg = self._fork_cfg(fork_info)
                ecfg = self._fork_extend_cfg(fork_info)
                supports_extend = self._supports_fork_extend(fork_info)

                entry_num = _finite_number(pick.get("entry_height"))
                lift_num = _finite_number(pick.get("post_lift_height"))
                if entry_num is None or lift_num is None:
                    return self._fail_point_unconfigured(goal, "pick")
                entry_h = int(round(entry_num))
                post_lift_h = int(round(lift_num))
                if post_lift_h < entry_h:
                    return _fail_reason(f"点位{goal}取后抬升高度({post_lift_h}毫米)不能低于入叉高度({entry_h}毫米)")
                for val, lbl in ((entry_h, "入叉高度"), (post_lift_h, "取后抬升高度")):
                    err_msg = self._check_lift_in_range(val, lbl, goal, fcfg)
                    if err_msg:
                        return _fail_reason(err_msg)

                ext_pos = ecfg["max_pos"]
                if supports_extend:
                    raw_ext = pick.get("extend_pos")
                    if raw_ext is not None and raw_ext != "":
                        ext_num = _finite_number(raw_ext)
                        if ext_num is None:
                            return _fail_reason(f"点位{goal}的取货伸出距离配置无效")
                        ext_pos = int(round(ext_num))
                        err_msg = self._check_extend_in_range(ext_pos, "取货伸出距离", goal, ecfg)
                        if err_msg:
                            return _fail_reason(err_msg)

                if mode == "blind":
                    raw_ap = str(pick.get("approach_point") or "").strip()
                    if not raw_ap:
                        return _fail_reason(f"点位{goal}盲叉取货未配置前置点，请先在地图点位中配置")
                    ap = resolve_goal_point_name(raw_ap, map_names, standby_cfg)
                    if not ap:
                        return self._fail_point_named(raw_ap, "follow_back", "start_name")
                    if ap.lower() == goal.lower():
                        return _fail_reason(f"点位{goal}盲叉前置点不能与目标点相同")

                    node_specs.append({"type": "auto_drive", "params": {"goal_name": ap}})
                    node_specs.append({
                        "type": "focklift",
                        "params": {"pos": entry_h, "wait": fcfg["wait"], "tolerance": fcfg["tolerance"]},
                    })
                    if supports_extend:
                        node_specs.append({
                            "type": "forkextend",
                            "params": {"pos": ext_pos, "wait": ecfg["wait"], "tolerance": ecfg["tolerance"]},
                        })
                    node_specs.append({
                        "type": "follow_back",
                        "params": {"start_name": ap, "target_name": goal, "get_pallet": True},
                    })
                    node_specs.append({
                        "type": "focklift",
                        "params": {"pos": post_lift_h, "wait": fcfg["wait"], "tolerance": fcfg["tolerance"]},
                    })
                    if supports_extend:
                        node_specs.append({
                            "type": "forkextend",
                            "params": {"pos": 0, "wait": ecfg["wait"], "tolerance": ecfg["tolerance"]},
                        })
                    details = [f"前置点{ap}", f"入叉{entry_h}毫米", f"抬升{post_lift_h}毫米"]
                    if supports_extend:
                        details.append("缩回")
                    step_labels.append(f"在{goal}盲叉取货（{'，'.join(details)}）")
                else:
                    obs_num = _finite_number(pick.get("observe_height"))
                    if obs_num is None:
                        return _fail_reason(f"点位{goal}栈板识别取货未配置观察高度，请先在地图点位中配置")
                    obs_h = int(round(obs_num))
                    err_msg = self._check_lift_in_range(obs_h, "观察高度", goal, fcfg)
                    if err_msg:
                        return _fail_reason(err_msg)

                    raw_ap = str(pick.get("approach_point") or "").strip()
                    if not raw_ap:
                        return _fail_reason(f"点位{goal}栈板识别取货未配置前置点，请先在地图点位中配置")
                    nav_target = resolve_goal_point_name(raw_ap, map_names, standby_cfg)
                    if not nav_target:
                        return self._fail_point_named(raw_ap, "auto_drive", "goal_name")
                    if nav_target.lower() == goal.lower():
                        return _fail_reason(f"点位{goal}取货前置点不能与目标点相同")

                    schema = TASK_SCHEMAS["TASK_GET_PALLET"]
                    gp_cfg = self._cfg.get("get_pallet") or {}
                    gp_params: dict = {}
                    for pname, spec in schema["params"].items():
                        if spec.get("voice_only"):
                            continue
                        if pname in gp_cfg and gp_cfg[pname] is not None:
                            gp_params[pname] = gp_cfg[pname]
                        elif "default" in spec:
                            gp_params[pname] = spec["default"]
                    gp_params["observe_height"] = obs_h
                    gp_params["get_pallet_height"] = entry_h
                    gp_params["lift_height"] = entry_h
                    gp_params["need_extend"] = bool(gp_params.get("need_extend", True)) and supports_extend

                    node_specs.append({"type": "auto_drive", "params": {"goal_name": nav_target}})
                    node_specs.append({"type": "get_pallet", "params": gp_params})
                    node_specs.append({
                        "type": "focklift",
                        "params": {"pos": post_lift_h, "wait": fcfg["wait"], "tolerance": fcfg["tolerance"]},
                    })
                    if supports_extend:
                        node_specs.append({
                            "type": "forkextend",
                            "params": {"pos": 0, "wait": ecfg["wait"], "tolerance": ecfg["tolerance"]},
                        })
                    details = [f"前置点{nav_target}", f"观察{obs_h}毫米", f"入叉{entry_h}毫米", f"抬升{post_lift_h}毫米"]
                    if supports_extend:
                        details.append("缩回")
                    step_labels.append(f"在{goal}栈板识别取货（{'，'.join(details)}）")

                cur_lift = float(post_lift_h)
                if supports_extend:
                    cur_extend = 0.0
                    extend_unknown_after_pallet = False
                sim_loaded = True

            elif iname == "PLACE_AT":
                raw_goal = str(slots.get("goal") or "").strip()
                if not raw_goal:
                    return _fail("goto", "fail_goto")
                goal = resolve_goal_point_name(raw_goal, map_names, standby_cfg, aliases=point_aliases)
                if not goal:
                    return self._fail_point_named(raw_goal, "place_at", "goal_name")
                if sim_loaded is False:
                    prev_hint = f"在{last_place_goal}放货后" if last_place_goal else "放货后"
                    return _fail_reason(
                        f"多步任务中存在连续放货（{prev_hint}未再次取货又要在{goal}放货），若前一点只是途经请说前往或经过"
                    )
                profile = self._resolve_point_profile(goal, state_now)
                place = (profile or {}).get("place") if isinstance(profile, dict) else None
                if not isinstance(place, dict) or not place.get("enabled"):
                    return self._fail_point_unconfigured(goal, "place")

                fcfg = self._fork_cfg(fork_info)
                ecfg = self._fork_extend_cfg(fork_info)
                supports_extend = self._supports_fork_extend(fork_info)

                pre_drop_num = _finite_number(place.get("pre_drop_height"))
                drop_num = _finite_number(place.get("drop_height"))
                if pre_drop_num is None or drop_num is None:
                    return self._fail_point_unconfigured(goal, "place")
                pre_drop_h = int(round(pre_drop_num))
                drop_h = int(round(drop_num))
                if pre_drop_h < drop_h:
                    return _fail_reason(f"点位{goal}放货前对位高度({pre_drop_h}毫米)不能低于放货高度({drop_h}毫米)")
                for val, lbl in ((pre_drop_h, "放货前对位高度"), (drop_h, "放货高度")):
                    err_msg = self._check_lift_in_range(val, lbl, goal, fcfg)
                    if err_msg:
                        return _fail_reason(err_msg)

                ext_pos = ecfg["max_pos"]
                if supports_extend:
                    raw_ext = place.get("extend_pos")
                    if raw_ext is not None and raw_ext != "":
                        ext_num = _finite_number(raw_ext)
                        if ext_num is None:
                            return _fail_reason(f"点位{goal}的放货伸出距离配置无效")
                        ext_pos = int(round(ext_num))
                        err_msg = self._check_extend_in_range(ext_pos, "放货伸出距离", goal, ecfg)
                        if err_msg:
                            return _fail_reason(err_msg)

                raw_ap = str(place.get("approach_point") or "").strip()
                if not raw_ap:
                    return _fail_reason(f"点位{goal}放货未配置前置点，请先在地图点位中配置")
                nav_target = resolve_goal_point_name(raw_ap, map_names, standby_cfg)
                if not nav_target:
                    return self._fail_point_named(raw_ap, "auto_drive", "goal_name")
                if nav_target.lower() == goal.lower():
                    return _fail_reason(f"点位{goal}放货前置点不能与目标点相同")

                node_specs.append({"type": "auto_drive", "params": {"goal_name": nav_target}})
                node_specs.append({
                    "type": "focklift",
                    "params": {"pos": pre_drop_h, "wait": fcfg["wait"], "tolerance": fcfg["tolerance"]},
                })
                if supports_extend:
                    node_specs.append({
                        "type": "forkextend",
                        "params": {"pos": ext_pos, "wait": ecfg["wait"], "tolerance": ecfg["tolerance"]},
                    })
                node_specs.append({
                    "type": "focklift",
                    "params": {"pos": drop_h, "wait": fcfg["wait"], "tolerance": fcfg["tolerance"]},
                })
                if supports_extend:
                    node_specs.append({
                        "type": "forkextend",
                        "params": {"pos": 0, "wait": ecfg["wait"], "tolerance": ecfg["tolerance"]},
                    })
                details = [f"前置点{nav_target}", f"对位{pre_drop_h}毫米", f"放货{drop_h}毫米"]
                if supports_extend:
                    details.append("缩回")
                step_labels.append(f"运回{goal}放货（{'，'.join(details)}）")

                cur_lift = float(drop_h)
                if supports_extend:
                    cur_extend = 0.0
                    extend_unknown_after_pallet = False
                sim_loaded = False
                last_place_goal = goal

            elif iname == "TASK_GET_PALLET":
                if sim_loaded is True:
                    return _fail_reason(
                        "多步任务中存在连续取货（取货后未放货又执行栈板识别取货），单车一次只能承载一托货物，请确认指令"
                    )
                # 复合指令中不再静默填充 95mm 默认值：缺观察/取货高度时拦截提示先配置点位或单步语音执行
                raw_obs = slots.get("observe_height")
                raw_get = slots.get("get_pallet_height")
                obs_num = _finite_number(raw_obs)
                get_num = _finite_number(raw_get)
                if obs_num is None or get_num is None:
                    return _fail_reason(
                        "多步指令中的栈板识别取货缺少观察高度或取货高度，请先在地图点位配置取货参数，或单独语音执行栈板识别取货"
                    )
                fcfg = self._fork_cfg(fork_info)
                obs_h = int(round(obs_num))
                get_h = int(round(get_num))
                for val, lbl in ((obs_h, "观察高度"), (get_h, "取货高度")):
                    if val < int(fcfg["min_pos"]) or val > int(fcfg["max_pos"]):
                        return _fail_reason(
                            f"栈板识别{lbl}({val}毫米)超出当前车型升降量程({fcfg['min_pos']}至{fcfg['max_pos']}毫米)"
                        )
                schema = TASK_SCHEMAS["TASK_GET_PALLET"]
                gp_cfg = self._cfg.get("get_pallet") or {}
                params: dict = {}
                for pname, spec in schema["params"].items():
                    if slots.get(pname) is not None:
                        params[pname] = slots[pname]
                    elif spec.get("voice_only"):
                        continue
                    elif pname in gp_cfg and gp_cfg[pname] is not None:
                        params[pname] = gp_cfg[pname]
                    elif "default" in spec:
                        params[pname] = spec["default"]
                # 显式校验口述 post_lift / post_lift_height，防止静默丢步或非法值
                raw_pl_h = params.get("post_lift_height")
                pl_h_num = None
                if raw_pl_h is not None and raw_pl_h != "":
                    pl_h_num = _finite_number(raw_pl_h)
                    if pl_h_num is None:
                        return _fail_reason("取货抬升高度参数无效")
                want_post_lift = bool(params.get("post_lift")) or (pl_h_num is not None)
                if want_post_lift and pl_h_num is None:
                    return _fail_reason("请明确取货后抬升到多少毫米")
                post_retract = bool(params.get("post_retract"))
                if post_retract and isinstance(fork_info, dict) and fork_info and "fork_cur_dis" not in fork_info:
                    return _fail_reason("当前车型不支持叉尺伸缩")

                params["observe_height"] = obs_h
                params["get_pallet_height"] = get_h
                params["lift_height"] = get_h
                gp_params = {
                    k: v for k, v in params.items() if k not in ("post_lift", "post_lift_height", "post_retract")
                }
                node_specs.append({"type": "get_pallet", "params": gp_params})
                step_parts = [f"观察{obs_h}毫米", f"入叉{get_h}毫米"]
                # 更新取货后的虚拟叉高/叉尺基准：防止后续相对增量基于旧基准产生错位或反向缩叉
                cur_lift = float(get_h)
                if gp_params.get("need_extend"):
                    cur_extend = None
                    extend_unknown_after_pallet = True
                if want_post_lift and pl_h_num is not None:
                    pos = int(round(pl_h_num))
                    if pos < int(fcfg["min_pos"]) or pos > int(fcfg["max_pos"]):
                        return _fail_reason(
                            f"取货后抬升高度({pos}毫米)超出当前车型升降量程({fcfg['min_pos']}至{fcfg['max_pos']}毫米)"
                        )
                    node_specs.append({
                        "type": "focklift",
                        "params": {"pos": pos, "wait": fcfg["wait"], "tolerance": fcfg["tolerance"]},
                    })
                    step_parts.append(f"抬升{pos}毫米")
                    cur_lift = float(pos)
                if post_retract:
                    ecfg = self._fork_extend_cfg(fork_info)
                    node_specs.append({
                        "type": "forkextend",
                        "params": {"pos": 0, "wait": ecfg["wait"], "tolerance": ecfg["tolerance"]},
                    })
                    step_parts.append("缩回")
                    cur_extend = 0.0
                    extend_unknown_after_pallet = False
                step_labels.append(f"栈板识别取货（{'，'.join(step_parts)}）")
                sim_loaded = True

            elif iname == "TASK_FOLLOW_BACK":
                raw_s = str(slots.get("start_name") or "").strip()
                raw_t = str(slots.get("target_name") or "").strip()
                if not raw_s or not raw_t:
                    return _fail_reason("点到点任务缺少起点或终点")
                start_pt = resolve_goal_point_name(raw_s, map_names, standby_cfg, aliases=point_aliases)
                if not start_pt:
                    return self._fail_point_named(raw_s, "follow_back", "start_name")
                target_pt = resolve_goal_point_name(raw_t, map_names, standby_cfg, aliases=point_aliases)
                if not target_pt:
                    return self._fail_point_named(raw_t, "follow_back", "target_name")
                gp = bool(slots.get("get_pallet", False))
                if gp and sim_loaded is True:
                    return _fail_reason(
                        f"多步任务中存在连续取货（取货后未放货又从{start_pt}到{target_pt}取货），单车一次只能承载一托货物，请确认指令"
                    )
                node_specs.append({
                    "type": "follow_back",
                    "params": {"start_name": start_pt, "target_name": target_pt, "get_pallet": gp},
                })
                step_labels.append(f"从{start_pt}到{target_pt}并取货" if gp else f"从{start_pt}到{target_pt}")
                if gp:
                    sim_loaded = True

            elif iname == "TASK_HEAD":
                angle_num = _finite_number(slots.get("angle"))
                if angle_num is None:
                    return _fail_reason("原地旋转缺少有效角度")
                angle = int(angle_num) if angle_num == int(angle_num) else angle_num
                raw_spd = slots.get("speed")
                if raw_spd is None or raw_spd == "":
                    speed = 30
                else:
                    spd_num = _finite_number(raw_spd)
                    if spd_num is None or spd_num <= 0:
                        return _fail_reason("原地旋转速度参数无效")
                    speed = int(spd_num) if spd_num == int(spd_num) else spd_num
                node_specs.append({"type": "head", "params": {"angle": angle, "speed": speed}})
                step_labels.append(f"原地转{angle}度")

            elif iname == "TASK_CHARGE":
                validated, err = await self._validate_charge_dock(slots)
                if err is not None:
                    return err
                goal = validated["goal"]
                side = _safe_int_slot(slots.get("side"), 0)
                c_angle = _safe_int_slot(slots.get("angle"), 5)
                wait_t = _safe_int_slot(slots.get("waitTime"), 10)
                if side is None or c_angle is None or wait_t is None or wait_t < 0:
                    return _fail_reason("充电任务参数无效")
                node_specs.append({
                    "type": "charge",
                    "params": {
                        "goal": goal,
                        "side": side,
                        "angle": c_angle,
                        "waitTime": wait_t,
                    },
                })
                g_zh = "最近充电桩" if not goal or goal == "auto" else goal
                step_labels.append(f"前往{g_zh}充电")

            elif iname in ("FORK_LIFT_UP", "FORK_LIFT_DOWN", "FORK_LIFT_TO", "FORK_LIFT_DELTA"):
                fcfg = self._fork_cfg(fork_info)
                if iname == "FORK_LIFT_UP":
                    pos = fcfg["max_pos"]
                    lbl = f"升起货叉到{pos}毫米"
                elif iname == "FORK_LIFT_DOWN":
                    pos = fcfg["min_pos"]
                    lbl = f"放下货叉到{pos}毫米"
                elif iname == "FORK_LIFT_DELTA":
                    if cur_lift is None:
                        return _fail_reason("无法读取当前叉高")
                    delta_num = _finite_number(slots.get("delta", 50))
                    if delta_num is None:
                        return _fail_reason("货叉升降增量参数无效")
                    pos = max(fcfg["min_pos"], min(fcfg["max_pos"], int(round(cur_lift)) + int(round(delta_num))))
                    lbl = f"货叉调到{pos}毫米"
                else:
                    n_num = _finite_number(slots.get("n", fcfg["min_pos"]))
                    if n_num is None:
                        return _fail_reason("货叉目标高度参数无效")
                    pos = max(fcfg["min_pos"], min(fcfg["max_pos"], int(round(n_num))))
                    lbl = f"货叉调到{pos}毫米"
                cur_lift = float(pos)
                node_specs.append({
                    "type": "focklift",
                    "params": {"pos": pos, "wait": fcfg["wait"], "tolerance": fcfg["tolerance"]},
                })
                step_labels.append(lbl)

            elif iname in ("FORK_EXTEND_OUT", "FORK_EXTEND_IN", "FORK_EXTEND_TO", "FORK_EXTEND_DELTA"):
                if isinstance(fork_info, dict) and fork_info and "fork_cur_dis" not in fork_info:
                    return _fail_reason("当前车型不支持叉尺伸缩")
                ecfg = self._fork_extend_cfg(fork_info)
                if iname == "FORK_EXTEND_OUT":
                    pos = ecfg["max_pos"]
                    lbl = f"伸出货叉到{pos}毫米"
                elif iname == "FORK_EXTEND_IN":
                    pos = ecfg["min_pos"]
                    lbl = f"收回货叉到{pos}毫米"
                elif iname == "FORK_EXTEND_DELTA":
                    if extend_unknown_after_pallet:
                        return _fail_reason("取货后叉尺位置不定，请指定绝对伸缩距离或先收回货叉")
                    if cur_extend is None:
                        return _fail_reason("无法读取当前叉尺位置")
                    delta_num = _finite_number(slots.get("delta", 50))
                    if delta_num is None:
                        return _fail_reason("叉尺伸缩增量参数无效")
                    pos = max(ecfg["min_pos"], min(ecfg["max_pos"], int(round(cur_extend)) + int(round(delta_num))))
                    lbl = f"货叉伸缩到{pos}毫米"
                else:
                    n_num = _finite_number(slots.get("n", ecfg["min_pos"]))
                    if n_num is None:
                        return _fail_reason("叉尺目标位置参数无效")
                    pos = max(ecfg["min_pos"], min(ecfg["max_pos"], int(round(n_num))))
                    lbl = f"货叉伸缩到{pos}毫米"
                cur_extend = float(pos)
                extend_unknown_after_pallet = False
                node_specs.append({
                    "type": "forkextend",
                    "params": {"pos": pos, "wait": ecfg["wait"], "tolerance": ecfg["tolerance"]},
                })
                step_labels.append(lbl)

            elif iname == "FLOW_START":
                store = self._flow_store
                if store is None:
                    return _fail_reason("任务流存储未就绪")
                raw_fname = str(slots.get("name") or "").strip()
                if not raw_fname:
                    return _fail_reason("缺少任务流名称")
                flow_doc = await store.find_by_name(raw_fname)
                if flow_doc is None:
                    best, candidates = match_flow_name(raw_fname, await store.list())
                    if best is None:
                        return {
                            "ok": False,
                            "error_code": "flow_not_found",
                            "utterance_key": "fail_flow_not_found",
                            "utterance_params": {"name": raw_fname},
                            "speak_kind": "fail",
                            "speak_style": "fail",
                        }
                    if len(candidates) >= 2 and candidates[0]["score"] - candidates[1]["score"] < 0.15:
                        return {
                            "ok": False,
                            "error_code": "flow_ambiguous",
                            "utterance_key": "fail_flow_ambiguous",
                            "utterance_params": {
                                "a": candidates[0]["name"],
                                "b": candidates[1]["name"],
                            },
                            "speak_kind": "fail",
                            "speak_style": "fail",
                        }
                    flow_doc = await store.get(best["id"])
                    if flow_doc is None:
                        return {
                            "ok": False,
                            "error_code": "flow_not_found",
                            "utterance_key": "fail_flow_not_found",
                            "utterance_params": {"name": raw_fname},
                            "speak_kind": "fail",
                            "speak_style": "fail",
                        }

                matched_name = str(flow_doc.get("name") or raw_fname)
                sub_errs = validate_flow(flow_doc)
                if sub_errs:
                    return _fail_reason(f"任务流「{matched_name}」校验失败：" + "；".join(sub_errs))

                sub_nodes = flow_doc.get("nodes") or []
                sub_edges = flow_doc.get("edges") or []
                sub_groups = flow_doc.get("parallel_groups") or []
                sub_ids = [n["id"] for n in sub_nodes]
                member_of = {m: gi for gi, g in enumerate(sub_groups) for m in g}
                units, adj, members, entries = build_units(sub_ids, sub_edges, member_of)
                if flow_has_cycle(units, adj):
                    return _fail_reason(f"任务流「{matched_name}」为循环流程，请单独执行，暂不支持语音串联组合")

                is_last_step = step_idx == len(intent_list) - 1
                if not is_last_step:
                    for sn in sub_nodes:
                        if sn.get("type") == "wait" and (sn.get("params") or {}).get("time") == -1:
                            return _fail_reason(f"任务流「{matched_name}」包含无限等待节点，不能串联后续任务")

                entry_u = resolve_entry_unit(flow_doc, units, member_of, entries, has_cycles=False)
                if entry_u is None or entry_u not in members or not members[entry_u]:
                    return _fail_reason(f"任务流「{matched_name}」缺少有效入口节点")

                # 沿主成功路径（success 边）找到正常完成出口单元，保留各分支内部 fail 边
                exit_u = entry_u
                seen_u = {exit_u}
                while adj.get(exit_u, {}).get("success") is not None:
                    nxt_u = adj[exit_u]["success"]
                    if nxt_u in seen_u:
                        return _fail_reason(f"任务流「{matched_name}」存在循环，暂不支持语音串联组合")
                    seen_u.add(nxt_u)
                    exit_u = nxt_u

                id_map: dict[str, str] = {}
                for sn in sub_nodes:
                    auto_seq += 1
                    new_id = f"n{auto_seq}"
                    id_map[sn["id"]] = new_id
                    compiled_nodes.append({
                        "id": new_id,
                        "type": sn["type"],
                        "params": copy.deepcopy(sn.get("params") or {}),
                    })
                for se in sub_edges:
                    compiled_edges.append({
                        "from": id_map[se["from"]],
                        "to": id_map[se["to"]],
                        "on": se["on"],
                    })
                for sg in sub_groups:
                    compiled_groups.append([id_map[m] for m in sg])

                sub_entry_nid = id_map[members[entry_u][0]]
                sub_exit_nid = id_map[members[exit_u][0]]
                if prev_exit_id is not None:
                    compiled_edges.append({"from": prev_exit_id, "to": sub_entry_nid, "on": "success"})
                prev_exit_id = sub_exit_nid

                cur_lift = None
                cur_extend = None
                extend_unknown_after_pallet = True
                sim_loaded = None
                last_place_goal = None
                step_labels.append(f"执行任务流{matched_name}")

            else:
                return _fail_reason(f"不支持多步编排的指令：{iname}")

            if node_specs:
                _attach_linear(node_specs)

        nodes = compiled_nodes
        edges = compiled_edges
        if len(step_labels) == 1:
            summary = step_labels[0]
            confirm_key = "confirm_task"
            confirm_params = {"summary": summary}
            tts_confirm_key = None
            tts_confirm_params = None
        else:
            summary = "，".join(f"第{i + 1}步{lbl}" for i, lbl in enumerate(step_labels))
            confirm_key = "confirm_plan"
            confirm_params = {"count": len(step_labels), "summary": summary}
            tts_confirm_key = "confirm_plan_tts"
            tts_confirm_params = {"count": len(step_labels)}
        title = " → ".join(step_labels)
        voice_tid = self._tracer.current_id() if self._tracer is not None else None
        flow = {
            "id": f"voice_plan_{now_ms()}",
            "name": title[:80],
            "meta": {"source": "voice", "parentTraceId": voice_tid},
            "nodes": nodes,
            "edges": edges,
        }
        if compiled_groups:
            flow["parallel_groups"] = compiled_groups
        errs = validate_flow(flow)
        if errs:
            return _fail_reason("任务编排无效：" + "；".join(errs))

        self._dialogue.start_inline_flow_confirm(client_id, flow, summary, len(step_labels))
        res = {
            "ok": True,
            "utterance_key": confirm_key,
            "utterance_params": confirm_params,
            "speak_kind": "move",
            "speak_style": "ok",
            "awaiting": True,
            "plan_steps": len(nodes),
            "plan_segments": len(step_labels),
            "plan_nodes": nodes,
        }
        if tts_confirm_key:
            res["tts_utterance_key"] = tts_confirm_key
            res["tts_utterance_params"] = tts_confirm_params
        return res

    async def _dispatch_exec(self, exec_payload: dict, ctx: dict) -> dict:
        """CONFIRM 后统一执行入口；fork/fork_extend/task/inline_flow 执行时仍要求持有现场锁（运动级约束）。
        已保存的 flow 启动与 API 一致不要求现场锁（任务流与点动分级）。"""
        if exec_payload["kind"] == "flow":
            cal = ctx.get("calibration")
            if cal is not None and getattr(cal, "is_busy", False):
                return _fail_reason("自动标定运行中，禁止启动任务流")
            aloc = ctx.get("auto_localize")
            if aloc is not None and getattr(aloc, "is_busy", False):
                return _fail("auto_localize_busy", "fail_auto_localize_busy")
            try:
                voice_tid = self._tracer.current_id() if self._tracer is not None else None
                await self._flow_engine.start(
                    exec_payload["flow_id"],
                    source_override="voice",
                    parent_trace_id=voice_tid,
                )
            except FlowBusyError:
                return _fail("flow_running", "fail_flow_running")
            except FlowManualModeError:
                return _fail("manual_mode", "fail_manual_mode")
            except KeyError:
                return _fail_reason("任务流不存在")
            return {
                "ok": True,
                "utterance_key": "flow_started",
                "utterance_params": {"name": exec_payload.get("name", "")},
                "speak_kind": "move",
                "speak_style": "ok",
            }
        if not self._sessions.has_site(ctx["client_id"]):
            return _fail("no_site", "fail_no_site")
        cal = ctx.get("calibration")
        if cal is not None and getattr(cal, "is_busy", False):
            return _fail_reason("自动标定运行中，禁止执行运动或任务指令")
        aloc = ctx.get("auto_localize")
        if aloc is not None and getattr(aloc, "is_busy", False):
            return _fail("auto_localize_busy", "fail_auto_localize_busy")
        if exec_payload["kind"] == "inline_flow":
            engine = self._flow_engine
            if engine is None:
                return _fail_reason("任务流引擎未就绪")
            try:
                st_now = await self._jarvis.get_state()
            except Exception:
                return _fail_reason("车端不可达，多步任务已取消")
            if isinstance(st_now, dict) and st_now.get("alarm") == "estop":
                return _fail_reason("车辆处于急停状态，禁止执行任务")
            if is_manual_mode(st_now):
                return _fail("manual_mode", "fail_manual_mode")
            flow = exec_payload["flow"]
            voice_tid = self._tracer.current_id() if self._tracer is not None else None
            t0 = time.perf_counter()
            try:
                await engine.start_inline(
                    flow,
                    source_override="voice",
                    parent_trace_id=voice_tid,
                )
            except FlowBusyError:
                self._act("start_inline voice_plan", {"nodes": len(flow.get("nodes") or [])}, t0, False)
                return _fail("flow_running", "fail_flow_running")
            except FlowManualModeError:
                self._act("start_inline voice_plan", {"nodes": len(flow.get("nodes") or [])}, t0, False)
                return _fail("manual_mode", "fail_manual_mode")
            except Exception as e:
                self._act("start_inline voice_plan", {"nodes": len(flow.get("nodes") or [])}, t0, False)
                return _fail_reason(str(e) or "多步任务启动失败")
            self._act("start_inline voice_plan", {"nodes": len(flow.get("nodes") or [])}, t0, True)
            return {
                "ok": True,
                "utterance_key": "plan_started",
                "utterance_params": {
                    "count": exec_payload.get("step_count") or len(flow.get("nodes") or []),
                },
                "speak_kind": "move",
                "speak_style": "ok",
            }
        if await check_manual_mode(self._jarvis):
            return _fail("manual_mode", "fail_manual_mode")
        if exec_payload["kind"] == "fork":
            return await self._exec_fork(exec_payload["pos"], exec_payload["key"])
        if exec_payload["kind"] == "fork_extend":
            return await self._exec_fork_extend(exec_payload["pos"], exec_payload["key"])
        return await self._exec_task(exec_payload["intent"], exec_payload["slots"])

    # ---- 语音触发任务流（步骤48）----

    async def _handle_flow_start(self, intent: dict, ctx: dict) -> dict:
        name = (intent.get("slots") or {}).get("name") or ""
        engine = self._flow_engine
        store = self._flow_store
        if engine is None or store is None:
            return _fail_reason("任务流引擎未就绪")
        if engine.is_busy():
            return _fail("flow_running", "fail_flow_running")
        if await check_manual_mode(self._jarvis):
            return _fail("manual_mode", "fail_manual_mode")
        # 精确匹配优先，其次模糊匹配
        flow = await store.find_by_name(name)
        best = None
        if flow:
            best = {"id": flow["id"], "name": flow.get("name", "")}
        else:
            best, candidates = match_flow_name(name, await store.list())
            if best is None:
                return {
                    "ok": False,
                    "error_code": "flow_not_found",
                    "utterance_key": "fail_flow_not_found",
                    "utterance_params": {"name": name},
                    "speak_kind": "fail",
                    "speak_style": "fail",
                }
            if len(candidates) >= 2 and candidates[0]["score"] - candidates[1]["score"] < 0.15:
                return {
                    "ok": False,
                    "error_code": "flow_ambiguous",
                    "utterance_key": "fail_flow_ambiguous",
                    "utterance_params": {
                        "a": candidates[0]["name"],
                        "b": candidates[1]["name"],
                    },
                    "speak_kind": "fail",
                    "speak_style": "fail",
                }
        # 单候选 → 走 ParamDialogue 确认（复用 confirm 阶段机制）
        self._dialogue.start_flow_confirm(ctx["client_id"], best["id"], best["name"])
        return {
            "ok": True,
            "utterance_key": "confirm_flow",
            "utterance_params": {"name": best["name"]},
            "speak_kind": "move",
            "speak_style": "ok",
            "awaiting": True,
        }

    async def _handle_flow_ctl(self, action: str) -> dict:
        engine = self._flow_engine
        if engine is None:
            return _fail_reason("任务流引擎未就绪")
        if action == "pause":
            ok = await engine.pause()
        elif action == "resume":
            try:
                ok = await engine.resume()
            except FlowManualModeError:
                return _fail("manual_mode", "fail_manual_mode")
        else:
            ok = await engine.cancel(reason="voice_stop")
        if not ok:
            return _fail("flow_not_running", "flow_not_running")
        return _ok(f"flow_{action}d" if action != "cancel" else "flow_cancelled", "move")

    def _check_cabin_armed(self, ctx: dict):
        if (
            ctx["channel"] == "cabin"
            and not ctx.get("wake_ok")
            and not self._sessions.is_wake_armed(ctx["client_id"])
        ):
            wake_list = self._cfg.get("wakeWords") or []
            wake_label = str(wake_list[0]) if wake_list else "你好玖物"
            return {
                "ok": False,
                "error_code": "not_armed",
                "utterance_key": "fail_generic",
                "utterance_params": {"reason": f"请先说{wake_label}"},
                "speak_kind": "fail",
                "speak_style": "fail",
            }
        return None

    async def _handle_site_unlock(self, ctx: dict) -> dict:
        """车前语音解锁：仅车端本机 Kiosk 客户端免现场码直接获取控制权，等同点击车载屏「获取控制权」。"""
        unarmed = self._check_cabin_armed(ctx)
        if unarmed is not None:
            return unarmed
        cid = ctx["client_id"]
        is_local = bool(getattr(self._sessions, "is_local", lambda _c: False)(cid))
        t0 = time.perf_counter()
        if not is_local:
            self._act("site unlock denied (not_local)", {"cmd": "site_unlock", "reason": "not_local"}, t0, False)
            return _fail("not_local", "fail_site_unlock_remote")
        result = self._sessions.unlock_site(cid, force=True, bypass_code=True)
        if not result.get("ok"):
            self._act("site unlock failed", {"cmd": "site_unlock", "error": result.get("error")}, t0, False)
            return _fail(str(result.get("error") or "site_unlock"), "fail_no_site")
        sess = result["session"]
        if result.get("stolen") and self._console is not None:
            try:
                await self._console.on_site_lost("voice_stolen")
            except Exception:
                pass
        now = now_ms()
        remaining_ms = max(0, int(sess["expiresAt"]) - now)
        if self._bus is not None:
            self._bus.broadcast(
                "site_changed",
                {
                    "holderClientId": sess["holderClientId"],
                    "expiresAt": sess["expiresAt"],
                    "remainingMs": remaining_ms,
                    "serverNow": now,
                    "stolen": bool(result.get("stolen")),
                },
            )
        self._act("site unlock local", {"cmd": "site_unlock", "stolen": bool(result.get("stolen"))}, t0, True)
        return _ok("site_unlock_ok", "move")

    async def _handle_site_lock(self, ctx: dict) -> dict:
        """语音释放控制权：先停点动再释放现场锁，仅当前持有者或车端本机可释放。"""
        unarmed = self._check_cabin_armed(ctx)
        if unarmed is not None:
            return unarmed
        cid = ctx["client_id"]
        has_any = bool(getattr(self._sessions, "has_any_site", lambda: self._sessions.has_site(cid))())
        if not has_any:
            return _ok("site_lock_none", "move")
        is_local = bool(getattr(self._sessions, "is_local", lambda _c: False)(cid))
        is_holder = bool(self._sessions.has_site(cid))
        t0 = time.perf_counter()
        if not (is_holder or is_local):
            self._act("site lock denied (not_holder)", {"cmd": "site_lock", "reason": "not_holder"}, t0, False)
            return _fail("not_holder", "fail_site_lock_not_holder")
        try:
            await self._watchdog.stop(False)
        except Exception:
            pass
        ok = self._sessions.end_site(cid, force=is_local)
        if not ok:
            self._act("site lock denied (not_holder)", {"cmd": "site_lock", "reason": "not_holder"}, t0, False)
            return _fail("not_holder", "fail_site_lock_not_holder")
        if self._bus is not None:
            self._bus.broadcast("site_changed", {"holderClientId": None})
        self._act("site lock", {"cmd": "site_lock", "force": is_local}, t0, True)
        return _ok("site_lock_ok", "move")

    def _handle_ack_failure(self) -> dict:
        engine = self._flow_engine
        if engine is None:
            return _ok("ack_failure_none", "query")
        had_unacked = engine.last_failure() is not None and not engine.is_failure_acked()
        acked = engine.ack_failure()
        if had_unacked and acked:
            return _ok("ack_failure_ok", "query")
        return _ok("ack_failure_none", "query")

    async def _handle_help_query(self, intent: dict, ctx: dict) -> dict:
        slots = intent.get("slots") or {}
        topic = str(slots.get("topic") or "").strip()
        question = str(intent.get("raw_text") or ctx.get("text") or topic or "这台车怎么用").strip()
        live_ctx = await build_live_help_context(
            self._cfg,
            self._sessions,
            self._jarvis,
            self._flow_store,
            str(ctx.get("client_id") or ""),
        )
        ans = await answer_help_question(
            question,
            topic,
            cfg=self._cfg,
            llm=ctx.get("llm"),
            live_ctx=live_ctx,
        )
        return {
            "ok": True,
            "speak_text": ans["detail"],
            "tts_text": ans["tts"],
            "speak_kind": "query",
            "speak_style": "ok",
            "help_cards": ans.get("card_ids") or [],
            "help_guide": ans.get("guide"),
        }

    async def _handle_query(self, name: str) -> dict:
        if name == "QUERY_MAP_POINTS":
            pts = sorted(await self._jarvis.path_point_names(), key=_natural_sort_key)
            if not pts:
                return _ok("query_points_none", "query")
            pt_aliases = self._active_point_aliases()
            alias_low = {k.lower(): v for k, v in pt_aliases.items() if v}

            def _fmt_pt(pt: str) -> str:
                al = alias_low.get(pt.lower())
                return f"{pt}（{al[0]}）" if al else pt

            shown_list = [_fmt_pt(p) for p in (pts if len(pts) <= 10 else pts[:8])]
            shown = "、".join(shown_list) + ("" if len(pts) <= 10 else "等")
            return {
                "ok": True,
                "utterance_key": "query_points",
                "utterance_params": {"count": len(pts), "points": shown},
                "speak_kind": "query",
                "speak_style": "ok",
            }
        try:
            state = await self._jarvis.get_state()
        except Exception:
            return _fail_reason("无法读取车况")
        if not isinstance(state, dict):
            state = {}

        if name == "QUERY_BATTERY":
            return {
                "ok": True,
                "utterance_key": "query_battery",
                "utterance_params": {"n": state.get("battery", 0) if state.get("battery") is not None else 0},
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_CHARGE_DURATION":
            bat = state.get("battery")
            bat_val = bat if bat is not None else 0
            is_charging = bool(state.get("charing")) if "charing" in state else bool(state.get("charging"))
            if not is_charging:
                if hasattr(self._jarvis, "observe_charging_state"):
                    self._jarvis.observe_charging_state(state)
                return {
                    "ok": True,
                    "utterance_key": "query_charge_not_charging",
                    "utterance_params": {"n": bat_val},
                    "speak_kind": "query",
                    "speak_style": "ok",
                }
            dur_ms = (
                self._jarvis.charging_duration_ms(state)
                if hasattr(self._jarvis, "charging_duration_ms")
                else 0
            )
            return {
                "ok": True,
                "utterance_key": "query_charge_duration",
                "utterance_params": {
                    "duration": _format_charge_duration(int(dur_ms or 0)),
                    "n": bat_val,
                },
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_MODE":
            # 真车 mode 为 JMode 名（Idle/ModeFocklift...），status 为 "mode,子状态" 组合串
            # （JWebService.cpp:137,154）——播 Mode 名的中文映射
            mode_raw = state.get("mode") or "未知"
            return {
                "ok": True,
                "utterance_key": "query_mode",
                "utterance_params": {"mode": _MODE_MAP.get(mode_raw, mode_raw)},
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_POSE":
            pose = str(state.get("pose") or "0,0,0").split(",")
            return {
                "ok": True,
                "utterance_key": "query_pose",
                "utterance_params": {
                    "x": _js_round(_num(pose[0] if len(pose) > 0 else 0)),
                    "y": _js_round(_num(pose[1] if len(pose) > 1 else 0)),
                },
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_FORK_HEIGHT":
            fork_info = state.get("fork_info") or {}
            n = fork_info.get("fork_height")
            return {
                "ok": True,
                "utterance_key": "query_fork",
                "utterance_params": {"n": n if n is not None else 0},
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_FORK_EXTEND":
            fork_info = state.get("fork_info") or {}
            n = fork_info.get("fork_cur_dis")
            return {
                "ok": True,
                "utterance_key": "query_fork_extend",
                "utterance_params": {"n": _js_round(float(n)) if isinstance(n, (int, float)) else 0},
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_LOCALIZATION":
            loc_mode = str(state.get("localization_mode") or "").strip().upper()
            status = "已丢失" if state.get("alarm") == "lost" else "正常"
            score = state.get("score")
            if isinstance(score, (int, float)) and not isinstance(score, bool):
                return {
                    "ok": True,
                    "utterance_key": "query_localization",
                    "utterance_params": {
                        "mode": loc_mode,
                        "status": status,
                        "score": _js_round(float(score)),
                    },
                    "speak_kind": "query",
                    "speak_style": "ok",
                }
            return {
                "ok": True,
                "utterance_key": "query_localization_noscore",
                "utterance_params": {"mode": loc_mode, "status": status},
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_MOTOR":
            return {
                "ok": True,
                "utterance_key": "query_motor",
                "utterance_params": {"state": "已使能" if state.get("motor") else "已断开"},
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_ALARM":
            return {
                "ok": True,
                "utterance_key": "query_alarm",
                "utterance_params": {"alarm": summarize_alarm_text(state, _ALARM_MAP)},
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_SPEED":
            # state.speed（百分比）优先；缺失时退 vel 首项（m/s，一位小数）用另一条话术
            speed = state.get("speed")
            if isinstance(speed, (int, float)):
                return {
                    "ok": True,
                    "utterance_key": "query_speed",
                    "utterance_params": {"n": speed},
                    "speak_kind": "query",
                    "speak_style": "ok",
                }
            vel = str(state.get("vel") or "0").split(",")
            v_ms = round(_num(vel[0] if vel else 0), 1)
            return {
                "ok": True,
                "utterance_key": "query_speed_ms",
                "utterance_params": {"n": v_ms},
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_TASK":
            task_name, task_status = _active_task_display(state)
            if task_name:
                return {
                    "ok": True,
                    "utterance_key": "query_task",
                    "utterance_params": {
                        "routes": task_name,
                        "status": task_status or "unknown",
                    },
                    "speak_kind": "query",
                    "speak_style": "ok",
                }
            return _ok("query_task_none", "query")
        if name == "QUERY_ALARM_EXPLAIN":
            last_fail = self._flow_engine.last_failure() if self._flow_engine is not None else None
            acked = self._flow_engine.is_failure_acked() if self._flow_engine is not None else False
            explain = explain_current_faults(state, last_fail, failure_acked=acked)
            return {
                "ok": True,
                "utterance_key": "query_alarm_explain",
                "utterance_params": {"explain": explain},
                "speak_kind": "query",
                "speak_style": "ok",
            }
        if name == "QUERY_STATUS":
            # 车况聚合：电量 + 模式 + 当前任务 + 告警（task 文本在此预组，模板直接引用）
            battery = state.get("battery")
            mode_raw = state.get("mode") or "未知"
            task_name, _ = _active_task_display(state)
            task = f"正在执行{task_name}" if task_name else "当前没有任务"
            return {
                "ok": True,
                "utterance_key": "query_status",
                "utterance_params": {
                    "n": battery if battery is not None else 0,
                    "mode": _MODE_MAP.get(mode_raw, mode_raw),
                    "task": task,
                    "alarm": summarize_alarm_text(state, _ALARM_MAP),
                },
                "speak_kind": "query",
                "speak_style": "ok",
            }
        return _fail("unknown", "fail_unknown")


def _format_charge_duration(dur_ms: int) -> str:
    """将连续充电毫秒数格式化为自然口语中文时长。"""
    sec = max(0, int(dur_ms) // 1000)
    if sec < 60:
        return "不足1分钟" if sec == 0 else f"{sec}秒"
    mins = sec // 60
    if mins < 60:
        return f"{mins}分钟"
    hours = mins // 60
    rem_mins = mins % 60
    return f"{hours}小时{rem_mins}分钟" if rem_mins > 0 else f"{hours}小时"


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0
