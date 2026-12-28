"""车况差量观察：按配置间隔读 get_state，记录状态变化并追踪外部调度路线（如 7273）。"""
import asyncio
from collections import deque
import math
import uuid

from .config import now_ms
from .executor import _ALARM_MAP, _MODE_MAP
from .faults import describe_code, extract_faults

_IDLE_ROUTES = ("", "TEMP_DEFAULT", None)
_INTERNAL_ROUTE_PREFIXES = ("voice_", "console_")
_TERMINAL_ROUTE_STATUS = {"idle", "done", "succeeded", "failed", "cancelled", "stopped"}
_PALLET_LOAD_ACTIVE_CODES = {"ERROR0702", "ERROR0703", "ERROR0704"}
_EXT_STEP_CAP = 8

_EXT_MODE_MAP = {
    **_MODE_MAP,
    "Wait": "等待",
    "ModeWait": "等待",
    "ModeAutoDrive": "自动导航",
    "ModeFltCharge": "自动充电",
    "ModeRouteNav": "自由导航",
}


def _is_external_route_name(route: str | None) -> bool:
    name = str(route or "").strip()
    if not name or name in ("TEMP_DEFAULT", "ActiveMode"):
        return False
    return not name.startswith(_INTERNAL_ROUTE_PREFIXES)


def _format_ext_step(key: str, mode: str, raw_status: str) -> tuple[str, str]:
    k = str(key or "").strip()
    m = str(mode or "").strip()
    s = str(raw_status or "").strip()
    if k and m:
        call = f"key={k} · {m}"
    elif k:
        call = f"key={k}"
    elif m:
        call = m
    else:
        call = "external"

    mode_zh = _EXT_MODE_MAP.get(m, m)
    detail = ""
    if s:
        if m and s.startswith(f"{m},"):
            detail = s[len(m) + 1 :].strip()
        elif s != m:
            detail = s
    if mode_zh and detail:
        label = f"{mode_zh} · {detail}"
    elif mode_zh:
        label = mode_zh
    elif detail:
        label = detail
    elif k:
        label = f"执行步骤 {k}"
    else:
        label = "正在执行外部路线"
    return call, label


def _ext_title(route_name: str, route_id: str) -> str:
    rid = str(route_id or "").strip()
    return f"{route_name} #{rid}" if rid else route_name


class StateObserver:
    def __init__(self, cfg: dict, jarvis, tracer, history=None, flow_engine=None, pallet_camera=None):
        self._jarvis = jarvis
        self._tracer = tracer
        self._history = history
        self._flow_engine = flow_engine
        self._pallet_camera = pallet_camera
        tf = (cfg or {}).get("trace") or {}
        try:
            self._poll_ms = int(tf.get("observe_poll_ms", 1000) or 0)
        except (TypeError, ValueError):
            self._poll_ms = 1000
        self._task: asyncio.Task | None = None
        self._baseline = True
        self._prev: dict = {}
        self._fail_streak = 0
        self._lost = False
        self._ext: dict | None = None
        self._route_track: dict | None = None
        self._pallet_stage_log: deque[dict] = deque(maxlen=80)
        self._last_pallet_ctx: dict | None = None
        self._last_pallet_active: bool = False

    def set_pallet_camera(self, pallet_camera) -> None:
        self._pallet_camera = pallet_camera

    @staticmethod
    def _parse_robot_pose(raw_pose) -> tuple[float, float, float] | None:
        if isinstance(raw_pose, (list, tuple)) and len(raw_pose) >= 3:
            try:
                return float(raw_pose[0]), float(raw_pose[1]), float(raw_pose[2])
            except (TypeError, ValueError):
                return None
        if isinstance(raw_pose, str):
            parts = raw_pose.split(",")
            if len(parts) >= 3:
                try:
                    return float(parts[0]), float(parts[1]), float(parts[2])
                except (TypeError, ValueError):
                    return None
        return None

    @staticmethod
    def _compute_alignment(robot_pose: tuple[float, float, float] | None, target_pose: dict | None) -> dict | None:
        if robot_pose is None or not isinstance(target_pose, dict):
            return None
        try:
            px = float(target_pose["x"])
            py = float(target_pose["y"])
            pth = float(target_pose["th"])
        except (KeyError, TypeError, ValueError):
            return None
        rad = math.radians(pth)
        ux, uy = math.cos(rad), math.sin(rad)
        vx, vy = -uy, ux
        dx = robot_pose[0] - px
        dy = robot_pose[1] - py
        hdg = robot_pose[2] - pth
        while hdg > 180.0:
            hdg -= 360.0
        while hdg < -180.0:
            hdg += 360.0
        return {
            "longitudinalMm": round(dx * ux + dy * uy, 1),
            "lateralMm": round(dx * vx + dy * vy, 1),
            "headingDeg": round(hdg, 2),
        }

    def observe_pallet_state(self, state: dict) -> bool:
        """记录栈板识别小阶段轨迹与最新上下文；返回当前是否处于活跃栈板识别态。"""
        pd = state.get("pallet_detect") if isinstance(state.get("pallet_detect"), dict) else None
        mode = str(state.get("mode") or "").strip()
        active = bool((pd and pd.get("active")) or mode in ("ModeAutoGetPallet", "ModeFollowBack"))
        ts_now = now_ms()
        if pd is not None:
            stage = str(pd.get("stage") or "").strip()
            ver = int(pd.get("version") or 0)
            sc = int(pd.get("sample_count") or 0)
            nf = int(pd.get("need_frames") or 10)
            rpose = self._parse_robot_pose(state.get("pose"))
            self._last_pallet_ctx = {
                "ts": ts_now,
                "pd": dict(pd),
                "robotPose": rpose,
            }
            if stage:
                prev = self._pallet_stage_log[-1] if self._pallet_stage_log else None
                if (
                    prev is None
                    or prev.get("stage") != stage
                    or prev.get("version") != ver
                    or prev.get("active") != bool(pd.get("active"))
                ):
                    self._pallet_stage_log.append(
                        {
                            "stage": stage,
                            "ts": ts_now,
                            "active": bool(pd.get("active")),
                            "version": ver,
                            "sampleCount": sc,
                            "needFrames": nf,
                        }
                    )
        return active

    def build_pallet_diag(self, started_ts: int, ended_ts: int) -> dict | None:
        """汇总本次栈板识别任务的小阶段轨迹、失败前活跃阶段与末次观测偏差。"""
        win_start = max(0, (started_ts or 0) - 3000)
        win_end = (ended_ts or now_ms()) + 5000
        stages: list[dict] = []
        last_active_stage = ""
        for entry in list(self._pallet_stage_log):
            ets = int(entry.get("ts") or 0)
            if started_ts > 0 and not (win_start <= ets <= win_end):
                continue
            st = str(entry.get("stage") or "")
            if not st:
                continue
            if not stages or stages[-1]["stage"] != st:
                stages.append(
                    {
                        "stage": st,
                        "ts": ets,
                        "sampleCount": int(entry.get("sampleCount") or 0),
                        "needFrames": int(entry.get("needFrames") or 10),
                    }
                )
            if st not in ("Succeed", "Failed", "Stopped"):
                last_active_stage = st

        ctx = self._last_pallet_ctx
        pd = None
        rpose = None
        if ctx is not None and (started_ts <= 0 or win_start <= int(ctx.get("ts") or 0) <= win_end):
            pd = ctx.get("pd")
            rpose = ctx.get("robotPose")
        elif hasattr(self._jarvis, "cached_state"):
            try:
                cs = self._jarvis.cached_state() or {}
                if isinstance(cs.get("pallet_detect"), dict):
                    pd_cand = cs["pallet_detect"]
                    upd = int(pd_cand.get("updated_ms") or 0)
                    if started_ts <= 0 or upd == 0 or (win_start <= upd <= win_end):
                        pd = pd_cand
                        rpose = self._parse_robot_pose(cs.get("pose"))
            except Exception:
                pass

        if pd is None and not stages:
            return None

        final_stage = str((pd or {}).get("stage") or (stages[-1]["stage"] if stages else ""))
        if not last_active_stage and final_stage and final_stage not in ("Succeed", "Failed", "Stopped"):
            last_active_stage = final_stage
        target_pose = (pd or {}).get("pose") or (pd or {}).get("raw_pose")
        raw_local = (pd or {}).get("raw_local") if isinstance((pd or {}).get("raw_local"), dict) else None
        out: dict = {
            "source": str((pd or {}).get("source") or "get_pallet"),
            "finalStage": final_stage,
            "lastActiveStage": last_active_stage or final_stage,
            "stageHistory": stages[-20:],
            "filtered": bool((pd or {}).get("filtered")),
            "sampleCount": int((pd or {}).get("sample_count") or 0),
            "needFrames": int((pd or {}).get("need_frames") or 10),
            "palletWidth": float((pd or {}).get("pallet_width") or 0),
            "palletLength": float((pd or {}).get("pallet_length") or 0),
        }
        if raw_local is not None:
            try:
                out["rawLocal"] = {
                    "x": round(float(raw_local["x"]), 1),
                    "y": round(float(raw_local["y"]), 1),
                    "th": round(float(raw_local["th"]), 2),
                }
            except (KeyError, TypeError, ValueError):
                pass
        ts_raw = (pd or {}).get("time_sync")
        if not isinstance(ts_raw, dict):
            ts_raw = (pd or {}).get("timeSync")
        if isinstance(ts_raw, dict):
            try:
                out["timeSync"] = {
                    "poseDiffMs": int(round(float(ts_raw.get("pose_diff_ms", ts_raw.get("poseDiffMs", 0))))),
                    "maxAbsPoseDiffMs": int(round(float(ts_raw.get("max_abs_pose_diff_ms", ts_raw.get("maxAbsPoseDiffMs", 0))))),
                    "camAgeMs": int(round(float(ts_raw.get("cam_age_ms", ts_raw.get("camAgeMs", 0))))),
                    "syncRejectCount": int(ts_raw.get("sync_reject_count", ts_raw.get("syncRejectCount", 0)) or 0),
                    "syncOk": bool(ts_raw.get("sync_ok", ts_raw.get("syncOk", True))),
                    "thresholdMs": int(round(float(ts_raw.get("threshold_ms", ts_raw.get("thresholdMs", 300)) or 300))),
                }
            except (TypeError, ValueError):
                pass
        al = self._compute_alignment(rpose, target_pose)
        if al is not None:
            out["alignment"] = al
        return out

    async def start(self) -> None:
        if self._poll_ms <= 0 or self._tracer is None:
            return
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def _snap(self, state: dict) -> dict:
        cr = state.get("current_routes") or {}
        routes = cr.get("routes") if isinstance(cr, dict) else None
        route_id = str(cr.get("id") or "").strip() if isinstance(cr, dict) else ""
        route_key = str(cr.get("key") or "").strip() if isinstance(cr, dict) else ""
        route_status = str(cr.get("status") or "").strip() if isinstance(cr, dict) else ""
        faults = extract_faults(state)
        te = faults["task_error"]
        lr = faults["last_route_result"]
        return {
            "mode": state.get("mode"),
            "raw_status": str(state.get("status") or "").strip(),
            "routes": routes,
            "route_id": route_id,
            "route_key": route_key,
            "route_status": route_status,
            "alarm": state.get("alarm") or "normal",
            "battery": state.get("battery"),
            "charing": state.get("charing"),
            "task_err_seq": te.get("seq") if isinstance(te, dict) else None,
            "task_err_sig": (str(te.get("code") or ""), str(te.get("ts") or "")) if isinstance(te, dict) else ("", ""),
            "route_res_seq": lr.get("seq") if isinstance(lr, dict) else None,
            "route_res_sig": (
                (str(lr.get("routes") or ""), str(lr.get("state") or ""), str(lr.get("ts") or ""))
                if isinstance(lr, dict)
                else None
            ),
        }

    def _emit(self, cat, msg, status="info", *, data=None, dur_ms=None, trace_id=None) -> None:
        if self._tracer is None:
            return
        try:
            self._tracer.emit(
                cat,
                msg,
                status=status,
                data=data,
                dur_ms=dur_ms,
                trace_id=trace_id,
            )
        except Exception as e:
            print(f"[forkai-core] trace 异常: {e}", flush=True)

    def _is_forkai_busy(self) -> bool:
        if self._flow_engine is not None:
            try:
                if self._flow_engine.is_busy():
                    return True
            except Exception:
                pass
        if self._tracer is not None:
            mission = self._tracer.current_mission()
            if (
                mission
                and mission.get("source") in ("flow", "route")
                and mission.get("status") in ("running", "paused")
            ):
                return True
        return False

    @staticmethod
    def _detect_ext_new_task_error(state: dict, ext: dict) -> dict | None:
        faults = extract_faults(state)
        te = faults["task_error"]
        if not te:
            return None
        base_seq = ext.get("base_task_err_seq")
        seq = te.get("seq")
        if base_seq is not None and isinstance(seq, (int, float)):
            return te if seq > base_seq else None
        sig = (str(te.get("code") or ""), str(te.get("ts") or ""))
        base_sig = ext.get("base_task_err_sig") or ("", "")
        return te if sig != base_sig else None

    @staticmethod
    def _detect_ext_route_terminal(state: dict, ext: dict) -> str | None:
        faults = extract_faults(state)
        lr = faults["last_route_result"]
        if not lr or lr.get("routes") != ext.get("route"):
            return None
        base_seq = ext.get("base_route_seq")
        seq = lr.get("seq")
        if base_seq is not None and isinstance(seq, (int, float)):
            if seq <= base_seq:
                return None
        elif ext.get("base_route_sig") is not None:
            sig = (str(lr.get("routes") or ""), str(lr.get("state") or ""), str(lr.get("ts") or ""))
            if sig == ext.get("base_route_sig"):
                return None
        st = str(lr.get("state") or "").upper()
        return st if st in ("SUCCESS", "FAIL", "INTERRUPT") else None

    def _start_external(self, state: dict, cur: dict) -> None:
        route_name = str(cur.get("routes") or "").strip()
        route_id = str(cur.get("route_id") or "").strip()
        route_key = str(cur.get("route_key") or "").strip()
        mode = str(cur.get("mode") or "").strip()
        raw_status = str(cur.get("raw_status") or "").strip()
        title = _ext_title(route_name, route_id)
        call, label = _format_ext_step(route_key, mode, raw_status)
        if self._tracer is not None:
            trace_id = self._tracer.begin("external", title, bind=False) or uuid.uuid4().hex[:8]
        else:
            trace_id = uuid.uuid4().hex[:8]

        faults = extract_faults(state)
        te0 = faults["task_error"]
        lr0 = faults["last_route_result"]
        started_ts = now_ms()
        bat0 = state.get("battery")
        step = {
            "id": "ext-1",
            "type": mode or "external",
            "call": call,
            "label": label,
            "status": "running",
            "inserted": False,
            "note": None,
            "startedTs": started_ts,
            "endedTs": None,
        }
        self._ext = {
            "trace_id": trace_id,
            "route": route_name,
            "route_id": route_id,
            "title": title,
            "started_ts": started_ts,
            "map_name": str(state.get("map_name") or "").strip() or None,
            "battery_start": float(bat0) if isinstance(bat0, (int, float)) and not isinstance(bat0, bool) else None,
            "base_task_err_seq": te0.get("seq") if isinstance(te0, dict) else None,
            "base_task_err_sig": (str(te0.get("code") or ""), str(te0.get("ts") or "")) if isinstance(te0, dict) else ("", ""),
            "base_route_seq": lr0.get("seq") if isinstance(lr0, dict) else None,
            "base_route_sig": (
                (str(lr0.get("routes") or ""), str(lr0.get("state") or ""), str(lr0.get("ts") or ""))
                if isinstance(lr0, dict)
                else None
            ),
            "base_active_codes": {str(x.get("code") or "") for x in faults["active"] if x.get("code")},
            "step_seq": 1,
            "steps": [step],
            "last_key": route_key,
            "last_mode": mode,
            "last_raw_status": raw_status,
            "last_label": label,
        }
        if self._tracer is not None:
            self._tracer.mission_begin(trace_id, "external", title, [step])
        key_part = f"[{route_key}] " if route_key else ""
        self._emit("TASK", f"外部调度 {title} 开始 · {key_part}{label}", "running", trace_id=trace_id)

    def _update_external_step(self, cur: dict) -> None:
        ext = self._ext
        if not ext:
            return
        route_key = str(cur.get("route_key") or "").strip()
        mode = str(cur.get("mode") or "").strip()
        raw_status = str(cur.get("raw_status") or "").strip()
        if (
            route_key == ext["last_key"]
            and mode == ext["last_mode"]
            and raw_status == ext["last_raw_status"]
        ):
            return
        call, label = _format_ext_step(route_key, mode, raw_status)
        steps = ext["steps"]
        now = now_ms()
        if route_key != ext["last_key"] or mode != ext["last_mode"]:
            if steps and steps[-1].get("status") == "running":
                steps[-1]["status"] = "done"
                steps[-1]["endedTs"] = now
            ext["step_seq"] += 1
            steps.append(
                {
                    "id": f"ext-{ext['step_seq']}",
                    "type": mode or "external",
                    "call": call,
                    "label": label,
                    "status": "running",
                    "inserted": False,
                    "note": None,
                    "startedTs": now,
                    "endedTs": None,
                }
            )
            if len(steps) > _EXT_STEP_CAP:
                ext["steps"] = steps[-_EXT_STEP_CAP:]
        elif steps:
            steps[-1]["call"] = call
            steps[-1]["label"] = label
        ext["last_key"] = route_key
        ext["last_mode"] = mode
        ext["last_raw_status"] = raw_status
        ext["last_label"] = label
        if self._tracer is not None:
            self._tracer.mission_set_steps(ext["trace_id"], ext["steps"])
        key_part = f"[{route_key}] " if route_key else ""
        self._emit("TASK", f"外部调度 {ext['title']} 步骤 {key_part}{label}", "running", trace_id=ext["trace_id"])

    def _build_ext_failure(
        self,
        ext: dict,
        code: str,
        detail: str = "",
        source: str = "forkai",
        ts: str = "",
        level: int | None = None,
    ) -> dict:
        info = describe_code(code, detail=detail, source=source, ts=ts, level=level)
        node_label = ext.get("last_label") or ext.get("last_key") or "执行阶段"
        if ext.get("last_key") and ext.get("last_label"):
            node_label = f"[{ext['last_key']}] {ext['last_label']}"
        return {
            **info,
            "flowId": f"external:{ext['route']}",
            "flowName": ext["title"],
            "nodeId": ext.get("last_key") or None,
            "nodeLabel": node_label,
            "occurredAt": now_ms(),
        }

    def _finish_external(self, state: dict, ext: dict, term_state: str | None) -> None:
        ended_ts = now_ms()
        dur_ms = max(0, ended_ts - int(ext.get("started_ts") or ended_ts))
        new_te = self._detect_ext_new_task_error(state, ext)
        faults = extract_faults(state)
        base_active = ext.get("base_active_codes") or set()
        new_load_err = None
        for item in faults["active"]:
            code = str(item.get("code") or "")
            if code in _PALLET_LOAD_ACTIVE_CODES and code not in base_active:
                new_load_err = item
                break

        failure = None
        if state.get("alarm") == "estop":
            final_status = "failed"
            failure = self._build_ext_failure(ext, "FORKAI_ESTOP_ABORT", "外部调度任务执行期间车端触发急停")
        elif new_te:
            final_status = "failed"
            failure = self._build_ext_failure(
                ext,
                str(new_te.get("code") or ""),
                str(new_te.get("detail") or ""),
                source="task",
                ts=str(new_te.get("ts") or ""),
                level=new_te.get("level"),
            )
        elif term_state == "FAIL":
            final_status = "failed"
            if new_load_err:
                failure = self._build_ext_failure(
                    ext,
                    str(new_load_err.get("code") or ""),
                    str(new_load_err.get("detail") or ""),
                    source=str(new_load_err.get("source") or "runtime"),
                    ts=str(new_load_err.get("ts") or ""),
                    level=new_load_err.get("level"),
                )
            else:
                failure = self._build_ext_failure(ext, "FORKAI_ROUTE_FAILED", "车端外部路线返回 FAIL")
        elif term_state == "INTERRUPT":
            final_status = "cancelled"
        elif new_load_err:
            final_status = "failed"
            failure = self._build_ext_failure(
                ext,
                str(new_load_err.get("code") or ""),
                str(new_load_err.get("detail") or ""),
                source=str(new_load_err.get("source") or "runtime"),
                ts=str(new_load_err.get("ts") or ""),
                level=new_load_err.get("level"),
            )
        else:
            final_status = "succeeded"

        steps = ext["steps"]
        if steps and steps[-1].get("status") == "running":
            steps[-1]["status"] = (
                "done"
                if final_status == "succeeded"
                else ("failed" if final_status == "failed" else "skipped")
            )
            steps[-1]["endedTs"] = ended_ts
            if final_status == "failed" and failure and failure.get("code"):
                steps[-1]["errorCode"] = failure.get("code")
        if self._tracer is not None:
            self._tracer.mission_set_steps(ext["trace_id"], steps)
            self._tracer.mission_status(ext["trace_id"], final_status)

        fork_info = state.get("fork_info") if isinstance(state.get("fork_info"), dict) else {}
        h = fork_info.get("fork_height")
        extra = f" · 叉高 {h}mm" if isinstance(h, (int, float)) else ""
        if final_status == "succeeded":
            self._emit("TASK", f"外部调度 {ext['title']} 完成{extra}", "ok", dur_ms=dur_ms, trace_id=ext["trace_id"])
        elif final_status == "failed":
            brief = f"[{failure['code']}] {failure['title']}" if failure and failure.get("code") else ""
            self._emit(
                "TASK",
                f"外部调度 {ext['title']} 失败 {brief}".strip(),
                "fail",
                data=failure,
                dur_ms=dur_ms,
                trace_id=ext["trace_id"],
            )
        else:
            self._emit("TASK", f"外部调度 {ext['title']} 已取消", "warn", dur_ms=dur_ms, trace_id=ext["trace_id"])

        if self._history is not None:
            rid = ext.get("route_id") or ""
            bat_end = state.get("battery")
            bat_end_f = float(bat_end) if isinstance(bat_end, (int, float)) and not isinstance(bat_end, bool) else None
            map_name = ext.get("map_name") or (str(state.get("map_name") or "").strip() or None)
            trace_snap = []
            if self._tracer is not None:
                cap = getattr(self._history, "trace_snapshot_cap", 60)
                snap = self._tracer.snapshot_for(
                    [ext["trace_id"]],
                    started_ts=ext["started_ts"],
                    ended_ts=ended_ts,
                    limit=cap,
                )
                if isinstance(snap, list):
                    trace_snap = snap
            steps_out = [
                {
                    "id": s.get("id"),
                    "type": s.get("type") or "external",
                    "label": s.get("label") or "",
                    "call": s.get("call") or "",
                    "status": s.get("status") or "succeeded",
                    "startedTs": s.get("startedTs"),
                    "endedTs": s.get("endedTs"),
                    "durMs": (
                        max(0, int(s["endedTs"]) - int(s["startedTs"]))
                        if s.get("startedTs") and s.get("endedTs")
                        else None
                    ),
                    "errorCode": s.get("errorCode"),
                }
                for s in steps
            ]
            record = {
                "flowId": f"external:{ext['route']}:{rid}" if rid else f"external:{ext['route']}",
                "flowName": ext["title"],
                "source": "external",
                "category": "external",
                "routeName": ext["route"],
                "routeId": rid,
                "startedTs": ext["started_ts"],
                "endedTs": ended_ts,
                "durMs": dur_ms,
                "status": final_status,
                "cancelReason": "external_interrupt" if final_status == "cancelled" else None,
                "mapName": map_name,
                "batteryStart": ext.get("battery_start"),
                "batteryEnd": bat_end_f,
                "steps": steps_out,
                "failedNodeId": (ext.get("last_key") or None) if final_status == "failed" else None,
                "traceId": ext["trace_id"],
                "traceSnapshot": trace_snap,
            }
            if final_status == "failed" and failure:
                record["failure"] = failure
            try:
                self._history.append(record)
            except Exception as e:
                print(f"[forkai-core] 外部任务历史写入异常: {e}", flush=True)

    def _sync_external(self, state: dict, cur: dict) -> None:
        cur_route = cur.get("routes")
        cur_route_status = str(cur.get("route_status") or "").lower()
        cur_ext_active = (
            _is_external_route_name(cur_route)
            and cur_route_status not in _TERMINAL_ROUTE_STATUS
            and not self._is_forkai_busy()
        )
        if self._ext is not None:
            ext = self._ext
            term_state = self._detect_ext_route_terminal(state, ext)
            cur_id = str(cur.get("route_id") or "").strip()
            same_id = not cur_id or not ext["route_id"] or cur_id == ext["route_id"]
            same_route = (
                cur_ext_active
                and str(cur_route or "").strip() == ext["route"]
                and same_id
                and term_state is None
            )
            if not same_route:
                self._finish_external(state, ext, term_state)
                self._ext = None
                if cur_ext_active:
                    self._start_external(state, cur)
            else:
                self._update_external_step(cur)
        elif cur_ext_active:
            self._start_external(state, cur)

    def _diff(self, state: dict) -> None:
        cur = self._snap(state)
        prev = self._prev
        if cur["mode"] != prev.get("mode"):
            a = _EXT_MODE_MAP.get(prev.get("mode") or "", prev.get("mode") or "未知")
            b = _EXT_MODE_MAP.get(cur["mode"] or "", cur["mode"] or "未知")
            self._emit("OBS", f"模式 {a} → {b}")
        prev_route, cur_route = prev.get("routes"), cur["routes"]
        prev_is_ext = self._ext is not None or _is_external_route_name(prev_route)
        cur_is_ext = _is_external_route_name(cur_route)
        if not cur_is_ext and prev_route in _IDLE_ROUTES and cur_route not in _IDLE_ROUTES and cur_route:
            self._emit("TASK", f"车端路线 {cur_route} 开始", "running")
        if not prev_is_ext and prev_route not in _IDLE_ROUTES and prev_route and cur_route == "TEMP_DEFAULT":
            fork_info = state.get("fork_info") if isinstance(state.get("fork_info"), dict) else {}
            if "forkextend" in str(prev_route).lower() or prev.get("mode") == "ModeFockExtend":
                d = fork_info.get("fork_cur_dis")
                extra = f" · 叉尺 {d}mm" if isinstance(d, (int, float)) else ""
            else:
                h = fork_info.get("fork_height")
                extra = f" · 叉高 {h}mm" if isinstance(h, (int, float)) else ""
            self._emit("TASK", f"车端路线 {prev_route} 结束{extra}")
        self._sync_route_mission(state, cur, prev_route)
        self._sync_external(state, cur)
        if cur["alarm"] != prev.get("alarm"):
            alarm = cur["alarm"] or "normal"
            if alarm != "normal":
                self._emit("GUARD", f"告警：{_ALARM_MAP.get(alarm, alarm)}", "fail")
            else:
                self._emit("GUARD", "告警解除", "ok")
        pb, cb = prev.get("battery"), cur["battery"]
        if isinstance(pb, (int, float)) and isinstance(cb, (int, float)):
            if int(pb) // 10 != int(cb) // 10:
                self._emit("OBS", f"电量 {int(cb)}%")
        if bool(cur["charing"]) != bool(prev.get("charing")):
            self._emit("OBS", "开始充电" if cur["charing"] else "停止充电")
        self._prev = cur

    def _sync_route_mission(self, state: dict, cur: dict, prev_route) -> None:
        tracer = self._tracer
        if tracer is None:
            return
        mission = tracer.current_mission()
        if not mission or mission.get("source") != "route" or mission.get("status") != "running":
            self._route_track = None
            return
        trace_id = mission.get("traceId")
        if self._route_track is None or self._route_track.get("trace_id") != trace_id:
            self._route_track = {
                "trace_id": trace_id,
                "seen_running": prev_route not in _IDLE_ROUTES and bool(prev_route),
                "base_task_err_seq": self._prev.get("task_err_seq"),
                "base_task_err_sig": self._prev.get("task_err_sig") or ("", ""),
                "base_route_seq": self._prev.get("route_res_seq"),
                "base_route_sig": self._prev.get("route_res_sig"),
            }
        cur_route = cur.get("routes")
        mode_l = str(cur.get("mode") or "").strip().lower()
        if (cur_route not in _IDLE_ROUTES and cur_route) or mode_l not in ("", "idle", "stop", "stopped"):
            self._route_track["seen_running"] = True
        # 急停时车端路线可能停留在原任务名（不会回 TEMP_DEFAULT），需立即收口为 failed 避免 MISSION 与全屏页卡死
        if cur.get("alarm") == "estop":
            self._close_route_mission(state, mission, self._route_track)
            self._route_track = None
            return
        # 语音 STOP / jarvis ActiveMode(stop) 不会回到 TEMP_DEFAULT，路线名停在 ActiveMode。
        # 不在此收口则 HMI 会一直盖着「去充电」等执行页。
        if str(cur_route or "") == "ActiveMode" and mode_l in ("", "idle", "stop", "stopped"):
            self._close_route_mission(state, mission, self._route_track, interrupt=True)
            self._route_track = None
            return
        if cur_route != "TEMP_DEFAULT":
            return
        ended_from_active = prev_route not in _IDLE_ROUTES and bool(prev_route)
        started_ts = int(mission.get("startedTs") or 0)
        idle_grace_expired = mode_l in ("", "idle", "stop", "stopped") and (
            self._route_track["seen_running"] or (started_ts > 0 and now_ms() - started_ts >= 3000)
        )
        if not (ended_from_active or idle_grace_expired):
            return
        self._close_route_mission(state, mission, self._route_track)
        self._route_track = None

    def _close_route_mission(
        self,
        state: dict | None = None,
        mission: dict | None = None,
        track: dict | None = None,
        *,
        interrupt: bool = False,
    ) -> None:
        tracer = self._tracer
        if tracer is None:
            return
        if mission is None:
            mission = tracer.current_mission()
        if not mission or mission.get("source") != "route" or mission.get("status") != "running":
            return
        trace_id = mission.get("traceId")
        st = state if isinstance(state, dict) else {}
        trk = track or {}
        new_te = self._detect_ext_new_task_error(st, trk) if st else None
        term_state = None
        if st:
            lr = extract_faults(st)["last_route_result"]
            if isinstance(lr, dict):
                base_seq = trk.get("base_route_seq")
                seq = lr.get("seq")
                is_new = False
                if base_seq is not None and isinstance(seq, (int, float)):
                    is_new = seq > base_seq
                else:
                    sig = (str(lr.get("routes") or ""), str(lr.get("state") or ""), str(lr.get("ts") or ""))
                    is_new = sig != trk.get("base_route_sig")
                if is_new:
                    s_up = str(lr.get("state") or "").upper()
                    if s_up in ("SUCCESS", "FAIL", "INTERRUPT"):
                        term_state = s_up
        ended_ts = now_ms()
        title = str(mission.get("title") or "地图导航")
        step_label = ""
        steps = mission.get("steps") or []
        if steps and isinstance(steps[0], dict):
            step_label = str(steps[0].get("label") or "")
        failure = None
        if st.get("alarm") == "estop":
            final_status = "failed"
            active_faults = extract_faults(st).get("active") or []
            if active_faults:
                f0 = active_faults[0]
                code_str = str(f0.get("code") or "").strip()
                det_str = str(f0.get("detail") or "").strip()
                extra_f = f"（{code_str}: {det_str}）" if code_str and det_str else (f"（{code_str or det_str}）" if (code_str or det_str) else "")
                detail_msg = f"任务执行期间车端触发急停{extra_f}"
            else:
                detail_msg = "任务执行期间车端触发急停"
            info = describe_code("FORKAI_ESTOP_ABORT", detail_msg, source="forkai")
            failure = {
                **info,
                "flowId": f"route:{trace_id}",
                "flowName": title,
                "nodeId": "route",
                "nodeLabel": step_label or title,
                "occurredAt": ended_ts,
            }
        elif new_te:
            final_status = "failed"
            info = describe_code(
                str(new_te.get("code") or ""),
                str(new_te.get("detail") or ""),
                source="task",
                ts=str(new_te.get("ts") or ""),
                level=new_te.get("level"),
            )
            failure = {
                **info,
                "flowId": f"route:{trace_id}",
                "flowName": title,
                "nodeId": "route",
                "nodeLabel": step_label or title,
                "occurredAt": ended_ts,
            }
        elif term_state == "FAIL":
            final_status = "failed"
            info = describe_code("FORKAI_ROUTE_FAILED", "车端路线返回 FAIL", source="forkai")
            failure = {
                **info,
                "flowId": f"route:{trace_id}",
                "flowName": title,
                "nodeId": "route",
                "nodeLabel": step_label or title,
                "occurredAt": ended_ts,
            }
        elif term_state == "INTERRUPT" or (interrupt and term_state not in ("SUCCESS", "FAIL")):
            final_status = "cancelled"
        else:
            final_status = "succeeded"
        step_status = "done" if final_status == "succeeded" else ("failed" if final_status == "failed" else "skipped")
        tracer.mission_step(trace_id, "route", step_status)
        tracer.mission_status(trace_id, final_status)
        if self._history is not None:
            started_ts = int(mission.get("startedTs") or ended_ts)
            meta = mission.get("meta") if isinstance(mission.get("meta"), dict) else {}
            origin = meta.get("origin") or "backend"
            bat_end = st.get("battery")
            bat_end_f = float(bat_end) if isinstance(bat_end, (int, float)) and not isinstance(bat_end, bool) else None
            map_name = meta.get("mapName") or (str(st.get("map_name") or "").strip() or None)
            steps_out = []
            for s in steps:
                if isinstance(s, dict):
                    steps_out.append({
                        "id": s.get("id") or "route",
                        "type": meta.get("stepType") or "route",
                        "label": s.get("label") or title,
                        "call": s.get("call") or "",
                        "status": step_status,
                        "startedTs": started_ts,
                        "endedTs": ended_ts,
                        "durMs": max(0, ended_ts - started_ts),
                        "errorCode": (failure.get("code") if (final_status == "failed" and failure) else None),
                    })
            trace_snap = []
            cap = getattr(self._history, "trace_snapshot_cap", 60)
            tids = [t for t in (meta.get("parentTraceId"), trace_id) if t]
            snap = tracer.snapshot_for(tids, started_ts=started_ts, ended_ts=ended_ts, limit=cap)
            if isinstance(snap, list):
                trace_snap = snap
            cancel_reason = None
            if final_status == "cancelled":
                cancel_reason = "voice_stop" if interrupt else "external_interrupt"
            record = {
                "flowId": f"route:{trace_id}",
                "flowName": title,
                "source": origin,
                "category": meta.get("category"),
                "startedTs": started_ts,
                "endedTs": ended_ts,
                "durMs": max(0, ended_ts - started_ts),
                "status": final_status,
                "cancelReason": cancel_reason,
                "mapName": map_name,
                "batteryStart": meta.get("batteryStart"),
                "batteryEnd": bat_end_f,
                "steps": steps_out,
                "failedNodeId": "route" if final_status == "failed" else None,
                "traceId": trace_id,
                "traceSnapshot": trace_snap,
            }
            if final_status == "failed" and failure:
                record["failure"] = failure
            try:
                self._history.append(record)
            except Exception as e:
                print(f"[forkai-core] 路线任务历史写入异常: {e}", flush=True)

    async def _run(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._poll_ms / 1000.0)
                try:
                    state = await self._jarvis.get_state(max_age_s=0.5)
                except Exception:
                    self._fail_streak += 1
                    if self._fail_streak >= 3 and not self._lost:
                        self._lost = True
                        self._emit("LINK", "车端不可达", "fail")
                    continue
                if self._lost:
                    self._lost = False
                    self._emit("LINK", "车端连接恢复", "ok")
                self._fail_streak = 0
                if not isinstance(state, dict):
                    continue
                try:
                    pallet_active = self.observe_pallet_state(state)
                    if self._pallet_camera is not None and pallet_active != self._last_pallet_active:
                        self._last_pallet_active = pallet_active
                        await self._pallet_camera.set_passive_capture(pallet_active)
                except Exception:
                    pass
                if self._baseline:
                    self._prev = self._snap(state)
                    self._baseline = False
                    try:
                        self._sync_external(state, self._prev)
                    except Exception as e:
                        print(f"[forkai-core] trace 异常: {e}", flush=True)
                    continue
                try:
                    self._diff(state)
                except Exception as e:
                    print(f"[forkai-core] trace 异常: {e}", flush=True)
        except asyncio.CancelledError:
            pass
