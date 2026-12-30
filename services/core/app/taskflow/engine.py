"""FlowEngine：任务流执行引擎（步骤37-39）。

- app.state 单例；全局同一时刻只允许一条流 running|paused（start 冲突抛 FlowBusyError）
- 状态机：idle/running/paused/succeeded/failed/cancelled
- 节点状态：pending|running|paused|succeeded|failed|skipped
  （"paused" 为节点态扩展：暂停时当前节点记为 paused，resume 从头重发该节点）
- 并行组：组内节点并发执行，全部 succeeded 才出组；任一 failed → 该成员的 fail 边
  （组级别 adj 取成员第一条 fail 边），无则流 failed
- 完成判定集中在 _judge_node + _physical_verdict（真车 pose.th 为度；head 物理复核按度）
- 低电量：节点轮询时检查 state.battery < low_battery_pct → 自动 pause +
  TTS flow_low_battery + 自动下发 charge(goal=auto)；充到 resume_battery_pct 广播
  flow_charge_full（默认不自动 resume，人工/API 恢复——避免无人值守车在充电桩前自启动）
- 每次节点/流状态变化 broadcast "flow_event" {flowId,nodeId,nodeStatus,flowStatus}
"""
import asyncio
import math
import time

from ..faults import describe_code, extract_faults
from ..jarvis.auto_mode import check_manual_mode, is_manual_mode
from ..jarvis.fork_limits import clamp_get_pallet_heights, resolve_fork_extend_limits
from ..jarvis.routes_builder import build_route
from ..jarvis.station_names import resolve_station_fields
from ..speak import render
from ..trace_labels import node_step
from ..tts.service import synthesize
from .schema import build_units, _group_map, has_cycle, resolve_entry_unit, validate

_NODE_TO_STEP = {
    "pending": "queued",
    "running": "running",
    "paused": "paused",
    "succeeded": "done",
    "failed": "failed",
    "skipped": "skipped",
}
_FLOW_TO_MISSION = {
    "running": "running",
    "paused": "paused",
    "succeeded": "succeeded",
    "failed": "failed",
    "cancelled": "cancelled",
}


def _pose_th(state: dict) -> float | None:
    """从 state.pose（"x,y,th" 字符串）取朝向角 th（度；真车 Jarvis GetTh 口径）。"""
    try:
        return float(str(state.get("pose") or "0,0,0").split(",")[2])
    except (ValueError, IndexError):
        return None


def _pose_xy(state: dict) -> tuple[float, float] | None:
    """从 state.pose（"x,y,th" 字符串）取位置 (x, y)，单位与地图 PathPoint 一致（毫米）。"""
    try:
        parts = str(state.get("pose") or "").split(",")
        return float(parts[0]), float(parts[1])
    except (ValueError, IndexError):
        return None


def _norm_angle_deg(a: float) -> float:
    """归一化到 (-180, 180]。"""
    while a > 180.0:
        a -= 360.0
    while a <= -180.0:
        a += 360.0
    return a


class FlowBusyError(Exception):
    pass


class FlowManualModeError(Exception):
    """车端处于手动模式，禁止启动或恢复自动任务流。"""


class _Paused(Exception):
    """节点执行中检测到暂停请求（resume 后由 _run_node 从头重发）。"""


class _Redispatch(Exception):
    """jarvis 断连恢复后重发当前节点（与 resume 同语义从头执行）。

    真实 jarvis 掉线/重启后任务状态不可信，继续盲等完成标记可能永远等不到；
    重发是当前最安全的恢复语义（各 route 任务幂等可重入）。"""


class _EstopAbort(Exception):
    """检测到物理/车端急停：立即终止整条任务流，禁止沿 fail 边继续推进后续动作节点。"""


class _ManualModeAbort(Exception):
    """检测到车辆切入手动模式：立即终止整条任务流并明确归因 FORKAI_MANUAL_MODE。"""


_PALLET_LOAD_ACTIVE_CODES = ("ERROR0702", "ERROR0703", "ERROR0704")


class FlowEngine:
    def __init__(self, cfg: dict, store, jarvis, bus, tracer=None, history=None):
        self._cfg = cfg
        self._store = store
        self._jarvis = jarvis
        self._bus = bus
        self._tracer = tracer
        self._history = history
        self._trace_id = None
        self._parent_trace_id = None
        self._started_ts = 0
        self._flow_source = "backend"
        self._client_ip: str | None = None
        self._stop_client_ip: str | None = None
        self._step_timings: dict[str, dict[str, int]] = {}
        self._start_map_name: str | None = None
        self._start_battery: float | None = None
        self._cancel_reason: str | None = None
        tf = cfg.get("taskflow", {}) or {}
        self._node_timeout_s = float(tf.get("node_timeout_s", 120))
        self._low_battery_pct = float(tf.get("low_battery_pct", 20))
        self._resume_battery_pct = float(tf.get("resume_battery_pct", 80))
        self._poll_s = float(tf.get("poll_ms", 500)) / 1000.0
        self._arrive_mm = float(tf.get("auto_drive_arrive_mm", 500))
        self._wait_margin_s = float(tf.get("wait_timeout_margin_s", 30))

        self._status = "idle"
        self._flow = None
        self._node_states: dict = {}
        self._node_failures: dict[str, dict] = {}
        self._last_failure: dict | None = None
        self._last_failure_acked: bool = False
        self._current_unit = None  # 当前单元 key（节点 id 或 g{i}）
        self._current_node_id = None
        self._proceeded_node_id = None  # 操作员主动 proceed 结束 wait(-1) 时，车端 stop 产生的 INTERRUPT 视为正常完成
        self._task: asyncio.Task | None = None
        self._pause_flag = False
        self._pause_gen = 0  # pause 代数：每次 pause 递增，用于检测"执行期间被打断"
        self._resume_event = asyncio.Event()
        self._shutting_down = False
        self._estop_aborting = False
        self._estop_abort_detail = ""
        self._is_loop = False
        self._loop_iteration = 0
        self._loop_max_iterations = 0
        self._stop_after_round = False
        self._visited_in_round: set[str] = set()

    # ---- 对外状态 ----
    def is_busy(self) -> bool:
        return self._status in ("running", "paused")

    def last_failure(self) -> dict | None:
        return dict(self._last_failure) if isinstance(self._last_failure, dict) else None

    def is_failure_acked(self) -> bool:
        return bool(self._last_failure_acked)

    def status(self) -> dict:
        return {
            "flowId": (self._flow or {}).get("id"),
            "flowName": (self._flow or {}).get("name") or "",
            "flowStatus": self._status,
            "currentNodeId": self._current_node_id,
            "nodeStates": dict(self._node_states),
            "nodeFailures": dict(self._node_failures),
            "lastFailure": self.last_failure(),
            "failureAcked": self._last_failure_acked,
            "isLoop": self._is_loop,
            "iteration": self._loop_iteration,
            "maxIterations": self._loop_max_iterations,
            "stopAfterRound": self._stop_after_round,
            "startedTs": self._started_ts,
        }

    def ack_failure(self) -> bool:
        """操作员确认已知晓最近一次任务失败（关闭留屏弹窗；保留 lastFailure 供语音问询与诊断查看）。"""
        self._last_failure_acked = True
        if self._last_failure is None:
            return False
        self._bus.broadcast(
            "flow_failure_acked",
            {
                "flowId": (self._flow or {}).get("id"),
                "occurredAt": self._last_failure.get("occurredAt"),
            },
        )
        return True

    def _tr(self, cat, msg, status="info", data=None, dur_ms=None) -> None:
        if self._tracer is None:
            return
        try:
            self._tracer.emit(
                cat, msg, status=status, data=data, dur_ms=dur_ms, trace_id=self._trace_id
            )
        except Exception:
            pass

    def _mission_steps(self, flow: dict) -> list:
        nodes = flow.get("nodes") or []
        ids = [n["id"] for n in nodes]
        errs: list = []
        member_of = _group_map(flow.get("parallel_groups") or [], set(ids), errs)
        _units, adj, members, entries = build_units(ids, flow.get("edges") or [], member_of)
        ordered: list = []
        seen: set = set()
        unit = resolve_entry_unit(flow, _units, member_of, entries, has_cycles=has_cycle(_units, adj))
        guard = 0
        while unit and unit not in seen and guard < 1000:
            seen.add(unit)
            ordered.extend(members.get(unit) or [])
            unit = (adj.get(unit) or {}).get("success")
            guard += 1
        by_id = {n["id"]: n for n in nodes}
        steps = []
        used = set()
        for nid in ordered:
            if nid in by_id:
                steps.append(node_step(by_id[nid]))
                used.add(nid)
        for n in nodes:
            if n["id"] not in used:
                steps.append(node_step(n))
        return steps

    def _node_label(self, nid) -> str:
        node = next((n for n in (self._flow or {}).get("nodes") or [] if n.get("id") == nid), None)
        if not node:
            return ""
        return node_step(node)["label"]

    def _record_node_failure(
        self,
        node: dict | None,
        code: str,
        detail: str = "",
        source: str = "forkai",
        ts: str = "",
        level: int | None = None,
    ) -> dict:
        info = describe_code(code, detail=detail, source=source, ts=ts, level=level)
        nid = (node or {}).get("id")
        label = self._node_label(nid) if nid else ""
        rec = {
            **info,
            "flowId": (self._flow or {}).get("id") or "",
            "flowName": (self._flow or {}).get("name") or "",
            "nodeId": nid,
            "nodeLabel": label,
            "occurredAt": int(time.time() * 1000),
        }
        if nid:
            self._node_failures[nid] = rec
        return rec

    def _emit(self, node_id=None, node_status=None) -> None:
        payload = {
            "flowId": (self._flow or {}).get("id"),
            "flowName": (self._flow or {}).get("name") or "",
            "nodeId": node_id,
            "nodeStatus": node_status,
            "flowStatus": self._status,
            "nodeStates": dict(self._node_states),
            "nodeFailures": dict(self._node_failures),
            "isLoop": self._is_loop,
            "iteration": self._loop_iteration,
            "maxIterations": self._loop_max_iterations,
            "stopAfterRound": self._stop_after_round,
            "startedTs": self._started_ts,
        }
        if node_id and node_status == "failed" and node_id in self._node_failures:
            payload["failure"] = self._node_failures[node_id]
        elif self._status == "failed" and self._last_failure:
            payload["failure"] = self._last_failure
        self._bus.broadcast("flow_event", payload)
        if self._tracer is not None and self._trace_id and self._status in _FLOW_TO_MISSION:
            mapped = {
                nid: _NODE_TO_STEP.get(st, st) for nid, st in self._node_states.items()
            }
            try:
                self._tracer.mission_sync(
                    self._trace_id, mapped, _FLOW_TO_MISSION[self._status]
                )
            except Exception:
                pass

    def _set_flow_status(self, status: str) -> None:
        self._status = status
        if status == "failed":
            if self._last_failure is None:
                failed_ids = [nid for nid, st in self._node_states.items() if st == "failed"]
                picked = None
                for nid in reversed(failed_ids):
                    if nid in self._node_failures:
                        picked = self._node_failures[nid]
                        break
                if picked is None:
                    nid = failed_ids[-1] if failed_ids else None
                    node = next((n for n in (self._flow or {}).get("nodes") or [] if n.get("id") == nid), None)
                    picked = self._record_node_failure(node, "FORKAI_ENGINE_ERROR", "任务步骤执行失败")
                self._last_failure = picked
            self._last_failure_acked = False
        elif status in ("succeeded", "cancelled", "running"):
            if status == "running":
                self._last_failure = None
                self._last_failure_acked = False
        self._emit()
        if status == "succeeded":
            self._tr("TASK", "任务流完成", "ok")
        elif status == "failed":
            f = self._last_failure or {}
            brief = f"[{f.get('code')}] {f.get('title')}" if f.get("code") else ""
            self._tr("TASK", f"任务流失败 {brief}".strip(), "fail", data=f or None)
        elif status == "cancelled":
            ip_tag = f"（来源 IP: {self._stop_client_ip}）" if self._stop_client_ip else ""
            self._tr(
                "TASK",
                f"任务流已取消{ip_tag}",
                "warn",
                data={"cancelReason": self._cancel_reason or "user_cancel", "clientIp": self._stop_client_ip}
                if self._stop_client_ip
                else None,
            )
        if status in ("succeeded", "failed", "cancelled"):
            self._record_history(status)
            self._drop_snapshot()
        else:
            self._save_snapshot()

    def _cached_vehicle_ctx(self) -> tuple[str | None, float | None]:
        st = getattr(self._jarvis, "_state_cache", None)
        if not isinstance(st, dict):
            return None, None
        mname = str(st.get("map_name") or "").strip() or None
        bat = st.get("battery")
        bat_f = float(bat) if isinstance(bat, (int, float)) and not isinstance(bat, bool) else None
        return mname, bat_f

    def _record_history(self, status: str) -> None:
        if self._history is None or not self._flow:
            return
        ended_ts = int(time.time() * 1000)
        failed = (self._last_failure or {}).get("nodeId") if status == "failed" else None
        if failed is None and status == "failed":
            failed_ids = [nid for nid, st in self._node_states.items() if st == "failed"]
            failed = failed_ids[-1] if failed_ids else None

        by_id = {n["id"]: n for n in (self._flow.get("nodes") or []) if isinstance(n, dict)}
        ordered_steps = self._mission_steps(self._flow)
        steps_out = []
        for s in ordered_steps:
            nid = s.get("id")
            node = by_id.get(nid) or {}
            timing = self._step_timings.get(nid) or {}
            s_ts = timing.get("startedTs")
            e_ts = timing.get("endedTs")
            if s_ts and not e_ts and self._node_states.get(nid) in ("succeeded", "failed", "skipped", "cancelled"):
                e_ts = ended_ts
            dur_ms = max(0, e_ts - s_ts) if (s_ts and e_ts) else None
            nf = self._node_failures.get(nid)
            steps_out.append({
                "id": nid,
                "type": str(node.get("type") or ""),
                "label": str(s.get("label") or nid or ""),
                "call": str(s.get("call") or ""),
                "status": self._node_states.get(nid) or "pending",
                "startedTs": s_ts,
                "endedTs": e_ts,
                "durMs": dur_ms,
                "errorCode": (nf.get("code") if isinstance(nf, dict) else None),
            })

        end_map, end_bat = self._cached_vehicle_ctx()
        map_name = self._start_map_name or end_map
        loop_info = None
        if self._is_loop:
            completed = self._loop_iteration if status == "succeeded" else max(0, self._loop_iteration - 1)
            loop_info = {
                "isLoop": True,
                "completedRounds": completed,
                "maxIterations": self._loop_max_iterations,
            }

        trace_snap = []
        if self._tracer is not None:
            cap = getattr(self._history, "trace_snapshot_cap", 60)
            tids = [t for t in (self._parent_trace_id, self._trace_id) if t]
            snap = self._tracer.snapshot_for(
                tids,
                started_ts=self._started_ts,
                ended_ts=ended_ts,
                limit=cap,
            )
            if isinstance(snap, list):
                trace_snap = snap

        record = {
            "flowId": self._flow.get("id"),
            "flowName": self._flow.get("name") or "",
            "source": self._flow_source,
            "clientIp": self._client_ip,
            "stopClientIp": self._stop_client_ip if status == "cancelled" else None,
            "startedTs": self._started_ts,
            "endedTs": ended_ts,
            "durMs": max(0, ended_ts - (self._started_ts or ended_ts)),
            "status": status,
            "cancelReason": (self._cancel_reason or "user_cancel") if status == "cancelled" else None,
            "mapName": map_name,
            "batteryStart": self._start_battery,
            "batteryEnd": end_bat,
            "loop": loop_info,
            "steps": steps_out,
            "failedNodeId": failed,
            "traceId": self._trace_id,
            "traceSnapshot": trace_snap,
        }
        if status == "failed" and self._last_failure:
            record["failure"] = self._last_failure
        try:
            self._history.append(record)
        except Exception:
            pass

    def _set_node_state(self, nid: str, state: str) -> None:
        now = int(time.time() * 1000)
        if state == "running":
            self._step_timings[nid] = {"startedTs": now}
        elif state in ("succeeded", "failed"):
            entry = self._step_timings.setdefault(nid, {"startedTs": now})
            entry["endedTs"] = now
        self._node_states[nid] = state
        self._emit(nid, state)
        label = self._node_label(nid)
        if state == "running":
            self._tr("TASK", f"节点 {nid} {label} 开始执行", "running")
        elif state == "succeeded":
            self._tr("TASK", f"节点 {nid} {label} 完成", "ok")
        elif state == "failed":
            f = self._node_failures.get(nid)
            suffix = f" [{f['code']}] {f['title']}" if f else ""
            self._tr("TASK", f"节点 {nid} {label} 失败{suffix}", "fail", data=f)
        elif state == "paused":
            self._tr("TASK", f"节点 {nid} {label} 暂停", "warn")
        self._save_snapshot()

    # ---- 状态快照（步骤49：崩溃恢复） ----
    @property
    def _snapshot_path(self):
        return self._store.dir / ".engine_state.json"

    def _save_snapshot(self) -> None:
        """running/paused 状态迁移时落盘；供 core 重启后恢复为 paused。"""
        if self._status not in ("running", "paused") or not self._flow:
            return
        import json

        try:
            self._snapshot_path.write_text(
                json.dumps(
                    {
                        "flowId": self._flow.get("id"),
                        "currentNodeId": self._current_node_id,
                        "currentUnit": self._current_unit,
                        "nodeStates": self._node_states,
                        "flowStatus": self._status,
                        "isLoop": self._is_loop,
                        "iteration": self._loop_iteration,
                        "maxIterations": self._loop_max_iterations,
                        "stopAfterRound": self._stop_after_round,
                        "visitedInRound": sorted(self._visited_in_round),
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _drop_snapshot(self) -> None:
        try:
            self._snapshot_path.unlink()
        except OSError:
            pass

    async def restore_snapshot(self) -> bool:
        """core 启动时调用：存在 running/paused 快照 → 恢复为 paused（安全）+ 广播 + 日志。

        恢复后流处于 paused，任务重新挂起等待人工 resume（resume 语义=当前单元
        从头重发，与既有 pause/resume 一致）；流已删除则丢弃快照。
        """
        import json

        try:
            snap = json.loads(self._snapshot_path.read_text(encoding="utf-8"))
        except Exception:
            return False
        if snap.get("flowStatus") not in ("running", "paused"):
            return False
        flow = await self._store.get(snap.get("flowId") or "")
        if not flow:
            self._drop_snapshot()
            return False
        self._flow = flow
        meta = flow.get("meta") if isinstance(flow.get("meta"), dict) else {}
        self._flow_source = meta.get("source") or "backend"
        self._started_ts = int(time.time() * 1000)
        self._node_states = snap.get("nodeStates") or {
            n["id"]: "pending" for n in flow["nodes"]
        }
        self._current_unit = snap.get("currentUnit")
        self._current_node_id = snap.get("currentNodeId")
        self._is_loop = bool(snap.get("isLoop", False))
        self._loop_iteration = int(snap.get("iteration", 1 if self._is_loop else 0))
        self._loop_max_iterations = int(snap.get("maxIterations", 0))
        self._stop_after_round = bool(snap.get("stopAfterRound", False))
        self._visited_in_round = set(snap.get("visitedInRound") or [])
        self._pause_flag = True
        self._resume_event.clear()
        self._status = "paused"
        print(f"[forkai-core] 恢复任务流快照 flow={flow.get('id')} → paused（人工 resume 继续）")
        try:
            if self._tracer is not None:
                self._trace_id = self._tracer.begin("flow", flow.get("name") or "", bind=False)
                steps = self._mission_steps(flow)
                for step in steps:
                    raw = self._node_states.get(step["id"])
                    if raw:
                        step["status"] = _NODE_TO_STEP.get(raw, "queued")
                self._tracer.mission_begin(self._trace_id, "flow", flow.get("name") or "", steps)
                self._tracer.mission_status(self._trace_id, "paused")
            self._tr("TASK", "恢复任务流快照 → 暂停", "warn")
        except Exception as e:
            print(f"[forkai-core] trace 异常: {e}", flush=True)
        self._emit()
        # 重建执行任务：挂起在暂停门内，等人工 resume 后从当前单元重发
        self._task = asyncio.create_task(self._run(start_unit=self._current_unit))
        return True

    # ---- 控制 ----
    async def start(
        self,
        flow_id: str,
        *,
        source_override: str | None = None,
        parent_trace_id: str | None = None,
        client_ip: str | None = None,
    ) -> None:
        if self.is_busy():
            raise FlowBusyError("already_running")
        if await check_manual_mode(self._jarvis):
            raise FlowManualModeError("manual_mode")
        flow = await self._store.get(flow_id)
        if not flow:
            raise KeyError(flow_id)
        await self._start_flow(
            flow,
            source_override=source_override,
            parent_trace_id=parent_trace_id,
            client_ip=client_ip,
        )

    async def start_inline(
        self,
        flow: dict,
        *,
        source_override: str | None = None,
        parent_trace_id: str | None = None,
        client_ip: str | None = None,
    ) -> None:
        """启动一次性内联任务流（不写入 store，如语音复合栈板取货：识别→抬升→缩回）。"""
        if self.is_busy():
            raise FlowBusyError("already_running")
        if await check_manual_mode(self._jarvis):
            raise FlowManualModeError("manual_mode")
        errs = validate(flow)
        if errs:
            raise ValueError("; ".join(errs))
        await self._start_flow(
            flow,
            source_override=source_override,
            parent_trace_id=parent_trace_id,
            client_ip=client_ip,
        )

    async def _start_flow(
        self,
        flow: dict,
        *,
        source_override: str | None = None,
        parent_trace_id: str | None = None,
        client_ip: str | None = None,
    ) -> None:
        self._flow = flow
        meta = flow.get("meta") if isinstance(flow.get("meta"), dict) else {}
        self._flow_source = source_override or meta.get("source") or "backend"
        self._client_ip = (str(client_ip).strip() or None) if client_ip else None
        self._stop_client_ip = None
        self._parent_trace_id = parent_trace_id or meta.get("parentTraceId")
        self._started_ts = int(time.time() * 1000)
        self._start_map_name, self._start_battery = self._cached_vehicle_ctx()
        self._step_timings = {}
        self._cancel_reason = None
        self._node_states = {n["id"]: "pending" for n in flow["nodes"]}
        self._node_failures = {}
        self._last_failure = None
        self._last_failure_acked = False
        self._current_unit = None
        self._current_node_id = None
        self._proceeded_node_id = None
        self._pause_flag = False
        self._estop_aborting = False
        self._estop_abort_detail = ""
        self._resume_event.clear()
        _ids = [n["id"] for n in flow["nodes"]]
        _errs: list = []
        _member_of = _group_map(flow.get("parallel_groups") or [], set(_ids), _errs)
        _units, _adj, _members, _entries = build_units(_ids, flow.get("edges") or [], _member_of)
        _entry_u = resolve_entry_unit(
            flow, _units, _member_of, _entries, has_cycles=has_cycle(_units, _adj)
        )
        self._is_loop = has_cycle(_units, _adj, start_unit=_entry_u)
        loop_cfg = flow.get("loop") if isinstance(flow.get("loop"), dict) else {}
        self._loop_max_iterations = int(loop_cfg.get("max_iterations") or 0) if self._is_loop else 0
        self._loop_iteration = 1 if self._is_loop else 0
        self._stop_after_round = False
        self._visited_in_round = set()
        try:
            if self._tracer is not None:
                self._trace_id = self._tracer.begin("flow", flow.get("name") or "", bind=False)
                steps = self._mission_steps(flow)
                self._tracer.mission_begin(self._trace_id, "flow", flow.get("name") or "", steps)
                ip_tag = f"（来源 IP: {self._client_ip}）" if self._client_ip else ""
                self._tr(
                    "PLAN",
                    f"加载任务流「{flow.get('name') or ''}」：{len(steps)} 个节点{ip_tag}",
                    "ok",
                    data={"clientIp": self._client_ip} if self._client_ip else None,
                )
        except Exception as e:
            print(f"[forkai-core] trace 异常: {e}", flush=True)
        self._set_flow_status("running")
        self._task = asyncio.create_task(self._run())

    async def pause(self, *, client_ip: str | None = None) -> bool:
        if self._status != "running":
            return False
        self._pause_flag = True
        self._pause_gen += 1  # 标记一次打断，_run_node 据此重发
        # 立即停车（步骤38）
        try:
            await self._jarvis.control("stop")
        except Exception:
            pass
        self._status = "paused"
        if self._current_node_id:
            self._set_node_state(self._current_node_id, "paused")
        self._emit()
        ip_s = (str(client_ip).strip() or None) if client_ip else None
        self._tr(
            "TASK",
            f"任务流暂停（来源 IP: {ip_s}）" if ip_s else "任务流暂停",
            "warn",
            data={"clientIp": ip_s} if ip_s else None,
        )
        return True

    async def resume(self) -> bool:
        if self._status != "paused":
            return False
        if await check_manual_mode(self._jarvis):
            raise FlowManualModeError("manual_mode")
        self._pause_flag = False
        self._status = "running"
        # 先清再 set：防止 _wait_paused 在 resume 后迟到执行 clear() 吞掉信号
        self._resume_event.clear()
        self._resume_event.set()
        self._emit()
        self._tr("TASK", "任务流继续", "ok")
        return True

    async def proceed(self) -> bool:
        """结束当前 wait 节点（一直等待由操作员继续）：向车端发 stop，路线结束后节点判完成。"""
        if self._status != "running" or not self._current_node_id:
            return False
        node = next(
            (n for n in (self._flow or {}).get("nodes") or [] if n.get("id") == self._current_node_id),
            None,
        )
        if not node or node.get("type") != "wait":
            return False
        self._proceeded_node_id = self._current_node_id
        try:
            await self._jarvis.control("stop")
        except Exception:
            self._proceeded_node_id = None
            return False
        self._tr("TASK", f"节点 {self._current_node_id} 等待结束（操作员继续）", "ok")
        return True

    def request_stop_after_round(self, enabled: bool = True) -> bool:
        """循环任务柔性停止：跑完当前轮后正常结束，不中途打断正在执行的节点。"""
        if not self.is_busy() or not self._is_loop:
            return False
        self._stop_after_round = bool(enabled)
        self._save_snapshot()
        self._emit()
        self._tr(
            "TASK",
            "已设置：本轮循环结束后停止" if self._stop_after_round else "已取消：本轮结束后停止",
            "warn" if self._stop_after_round else "info",
        )
        return True

    async def abort_on_estop(self, detail: str = "任务执行期间检测到急停触发，已中止任务流") -> bool:
        """物理/车端急停最高优先中止：立即停机、禁止沿 fail 边推进、以 FORKAI_ESTOP_ABORT 落盘失败供留屏展示。"""
        if not self.is_busy():
            return False
        self._estop_aborting = True
        self._estop_abort_detail = detail
        try:
            await self._jarvis.control("stop")
        except Exception:
            pass
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        return True

    async def cancel(self, reason: str = "user_cancel", *, client_ip: str | None = None) -> bool:
        if not self.is_busy():
            return False
        self._cancel_reason = reason or "user_cancel"
        self._stop_client_ip = (str(client_ip).strip() or None) if client_ip else None
        try:
            await self._jarvis.control("stop")
        except Exception:
            pass
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        return True

    async def shutdown(self) -> None:
        # 进程退出 ≠ 用户取消：保留 running/paused 快照供下次启动恢复
        self._shutting_down = True
        await self.cancel(reason="shutdown")

    def _finalize_abort(self, flow: dict, code: str, detail: str) -> None:
        cur_id = self._current_node_id
        cur_node = next((n for n in flow["nodes"] if n.get("id") == cur_id), None)
        picked = self._node_failures.get(cur_id) if cur_id else None
        if picked is None:
            picked = self._record_node_failure(cur_node, code, detail)
        if cur_id and self._node_states.get(cur_id) != "failed":
            self._node_states[cur_id] = "failed"
        for n in flow["nodes"]:
            nid = n["id"]
            if nid != cur_id and self._node_states.get(nid) in ("pending", "running", "paused"):
                self._node_states[nid] = "skipped"
        self._last_failure = picked
        self._set_flow_status("failed")

    def _finalize_estop_abort(self, flow: dict, detail: str = "") -> None:
        self._finalize_abort(flow, "FORKAI_ESTOP_ABORT", detail or "任务执行期间车端触发急停")

    def _finalize_manual_abort(self, flow: dict, detail: str = "") -> None:
        self._finalize_abort(flow, "FORKAI_MANUAL_MODE", detail or "车辆切入手动模式，任务流已中止")

    # ---- 主循环 ----
    async def _run(self, start_unit: str | None = None) -> None:
        if self._tracer is not None and self._trace_id:
            self._tracer.bind(self._trace_id)
        flow = self._flow
        _errs: list = []
        member_of = _group_map(flow.get("parallel_groups") or [],
                               {n["id"] for n in flow["nodes"]}, _errs)
        _units, adj, members, entries = build_units(
            [n["id"] for n in flow["nodes"]], flow.get("edges") or [], member_of
        )
        node_by_id = {n["id"]: n for n in flow["nodes"]}
        # 流级 options 覆盖 config（验证/调试便利；生产用 config taskflow 段）
        opts = flow.get("options") or {}
        if opts.get("node_timeout_s") is not None:
            self._node_timeout_s = float(opts["node_timeout_s"])
        else:
            self._node_timeout_s = float(
                (self._cfg.get("taskflow") or {}).get("node_timeout_s", 120)
            )

        entry_unit = resolve_entry_unit(
            flow, _units, member_of, entries, has_cycles=has_cycle(_units, adj)
        )
        unit = start_unit if start_unit in _units else entry_unit
        final = "succeeded"
        round_start = time.monotonic()
        consecutive_fail_loops = 0
        max_consecutive_fail_loops = 5
        try:
            while unit:
                self._current_unit = unit
                self._visited_in_round.add(unit)
                outcome = await self._run_unit(unit, members[unit], node_by_id)
                if outcome == "succeeded":
                    nxt = adj[unit]["success"]
                    if nxt is None:
                        final = "succeeded"
                        break
                else:
                    nxt = adj[unit]["fail"]
                    if nxt is None:
                        final = "failed"
                        break
                # 即将沿回边跳回本轮已执行过的单元 → 刚完成一轮循环
                if nxt in self._visited_in_round:
                    round_final = "failed" if outcome != "succeeded" else "succeeded"
                    if self._stop_after_round:
                        self._tr("TASK", f"第 {self._loop_iteration} 轮循环完成，按指令安全停止", "ok" if round_final == "succeeded" else "fail")
                        final = round_final
                        break
                    if self._loop_max_iterations > 0 and self._loop_iteration >= self._loop_max_iterations:
                        self._tr(
                            "TASK",
                            f"已完成全部 {self._loop_max_iterations} 轮循环" if round_final == "succeeded" else f"第 {self._loop_max_iterations} 轮失败，已达循环上限",
                            "ok" if round_final == "succeeded" else "fail",
                        )
                        final = round_final
                        break
                    if outcome == "succeeded":
                        consecutive_fail_loops = 0
                    else:
                        consecutive_fail_loops += 1
                        if consecutive_fail_loops >= max_consecutive_fail_loops:
                            self._tr(
                                "TASK",
                                f"连续 {consecutive_fail_loops} 次沿失败回边重试仍失败，触发安全熔断停止",
                                "fail",
                            )
                            final = "failed"
                            break
                    # 防空转安全节流：避免纯零耗时节点死循环打满 CPU/总线
                    elapsed = time.monotonic() - round_start
                    if elapsed < 0.3:
                        await asyncio.sleep(0.3 - elapsed)
                    self._loop_iteration += 1
                    self._visited_in_round.clear()
                    self._node_states = {n["id"]: "pending" for n in flow["nodes"]}
                    self._node_failures = {}
                    self._step_timings = {}
                    # 先推进当前单元并清空当前节点再广播/落盘，避免崩溃恢复重跑上一轮尾节点
                    self._current_unit = nxt
                    self._current_node_id = None
                    round_start = time.monotonic()
                    round_label = (
                        f"第 {self._loop_iteration}/{self._loop_max_iterations} 轮"
                        if self._loop_max_iterations > 0
                        else f"第 {self._loop_iteration} 轮（无限循环）"
                    )
                    self._tr("TASK", f"进入循环 {round_label}", "info")
                    self._emit()
                    self._save_snapshot()
                unit = nxt
            self._set_flow_status(final)
        except _EstopAbort as e:
            self._estop_aborting = False
            self._finalize_estop_abort(flow, str(e) or self._estop_abort_detail)
        except _ManualModeAbort as e:
            self._finalize_manual_abort(flow, str(e))
        except asyncio.CancelledError:
            if self._estop_aborting:
                self._estop_aborting = False
                self._finalize_estop_abort(flow, self._estop_abort_detail)
                return
            if self._shutting_down:
                # 进程退出：不标 cancelled、保留快照（状态停留 running/paused）
                self._save_snapshot()
                raise
            for n in flow["nodes"]:
                if self._node_states.get(n["id"]) in ("pending", "running", "paused"):
                    self._node_states[n["id"]] = "skipped"
            self._set_flow_status("cancelled")  # 终态：清快照
            raise
        except Exception as e:
            print(f"[forkai-core] flow engine 异常: {e}")
            cur_node = next((n for n in flow["nodes"] if n.get("id") == self._current_node_id), None)
            self._last_failure = self._record_node_failure(
                cur_node, "FORKAI_ENGINE_ERROR", str(e) or "未知执行异常"
            )
            self._set_flow_status("failed")
        finally:
            self._current_unit = None
            self._current_node_id = None

    async def _run_unit(self, unit: str, node_ids: list, node_by_id: dict) -> str:
        """单节点或并行组；返回 succeeded|failed。"""
        if len(node_ids) == 1:
            return await self._run_node(node_by_id[node_ids[0]])
        # 并行组：并发执行，全部 succeeded 才出组
        results = await asyncio.gather(
            *(self._run_node(node_by_id[nid]) for nid in node_ids)
        )
        return "succeeded" if all(r == "succeeded" for r in results) else "failed"

    async def _run_node(self, node: dict) -> str:
        """执行单节点；pause 后 resume 从头重发 route（步骤38）。"""
        nid = node["id"]
        while True:
            if self._pause_flag:
                await self._wait_paused()
            self._current_node_id = nid
            self._proceeded_node_id = None
            self._set_node_state(nid, "running")
            # 记录本次执行的起始 pause 代数：执行期间若发生过 pause（代数变化），
            # 即使 _execute_node_once 正常返回也必须重发（车端 route 已被 stop 中止）
            pause_gen = self._pause_gen
            try:
                outcome = await self._execute_node_once(node)
            except _Paused:
                continue  # resume 后重发
            except _Redispatch:
                continue  # jarvis 断连恢复后重发
            if self._pause_gen != pause_gen:
                continue  # 执行期间被 pause 打断过，重发
            self._set_node_state(nid, "succeeded" if outcome else "failed")
            return "succeeded" if outcome else "failed"

    async def _wait_paused(self) -> None:
        """挂起等待 resume / cancel（cancel 经 task.cancel 注入 CancelledError）。"""
        # 不在此处 clear：resume() 已 set 的信号必须能被本轮 wait 看到；
        # 每次进入挂起前由 resume() 负责 clear+set 的配对，避免竞态吞信号。
        while self._pause_flag:
            try:
                await asyncio.wait_for(self._resume_event.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                pass
            # 超时后重查 _pause_flag；resume 已将其置 False 则退出
            if not self._pause_flag:
                break

    async def _execute_node_once(self, node: dict) -> bool:
        ntype, params = node["type"], dict(node.get("params") or {})
        if ntype == "drive":
            return await self._exec_drive(node, params)
        if ntype in ("follow_back", "auto_drive"):
            params = resolve_station_fields(params, await self._jarvis.path_point_names())
        goal_pose = None
        if ntype == "auto_drive":
            poses = await self._jarvis.path_point_poses()
            goal_pose = poses.get(params.get("goal_name"))
            if poses and goal_pose is None:
                goal_name = params.get("goal_name")
                self._tr("ACT", f"auto_drive 目标点不在地图中: {goal_name}", "fail")
                self._record_node_failure(
                    node, "FORKAI_POINT_MISSING", f"地图中不存在目标点：{goal_name}"
                )
                return False
        if ntype == "get_pallet":
            params = clamp_get_pallet_heights(
                params, self._cfg, getattr(self._jarvis, "last_fork_info", None)
            )
        if ntype == "forkextend":
            fork_info = getattr(self._jarvis, "last_fork_info", None)
            if not isinstance(fork_info, dict) or not fork_info:
                try:
                    st_now = await self._jarvis.get_state()
                    fork_info = st_now.get("fork_info") if isinstance(st_now, dict) else None
                except Exception:
                    fork_info = None
            if isinstance(fork_info, dict) and fork_info and "fork_cur_dis" not in fork_info:
                self._record_node_failure(
                    node, "FORKAI_FORK_UNSUPPORTED", "当前车型不支持插齿伸缩（缺少 fork_cur_dis）"
                )
                return False
            lo, hi = resolve_fork_extend_limits(self._cfg, fork_info)
            try:
                want_pos = float(params.get("pos"))
            except (TypeError, ValueError):
                self._record_node_failure(node, "FORKAI_FORK_OUT_OF_RANGE", "插齿伸缩目标位置参数无效")
                return False
            if want_pos < lo or want_pos > hi:
                self._record_node_failure(
                    node,
                    "FORKAI_FORK_OUT_OF_RANGE",
                    f"目标伸缩 {want_pos:g}mm 超出当前车型行程（{lo}–{hi}mm）",
                )
                return False
        route = build_route(ntype, params)
        route_name = route["name"]
        # 下发前采样基线（朝向 + 车端 task_error/last_route_result 序号），
        # 避免瞬时失败在 start_route 后立刻写入时被误当成历史旧错
        base_th = None
        base_sampled = False
        base_task_err_seq = None
        base_task_err_sig = ("", "")
        base_route_seq = None
        base_active_codes: set[str] = set()
        try:
            st0 = await self._jarvis.get_state()
            if isinstance(st0, dict) and st0.get("alarm") == "estop":
                self._record_node_failure(node, "FORKAI_ESTOP_ABORT", "车端处于急停状态，禁止下发任务")
                raise _EstopAbort("车端处于急停状态，禁止下发任务")
            if is_manual_mode(st0):
                self._record_node_failure(node, "FORKAI_MANUAL_MODE", "车端处于手动模式，禁止下发任务")
                raise _ManualModeAbort("车端处于手动模式，禁止下发任务")
            base_sampled = True
            base_th = _pose_th(st0)
            f0 = extract_faults(st0)
            if f0["known"]:
                te0 = f0["task_error"]
                base_task_err_seq = int(te0.get("seq") or 0) if te0 else 0
                base_task_err_sig = (
                    (str(te0.get("code") or ""), str(te0.get("ts") or "")) if te0 else ("", "")
                )
                lr0 = f0["last_route_result"]
                base_route_seq = int(lr0.get("seq") or 0) if lr0 else 0
                base_active_codes = {str(x.get("code") or "") for x in f0["active"]}
        except (_EstopAbort, _ManualModeAbort):
            raise
        except Exception:
            pass
        # 节点下发重试 3 次（间隔 1s）仍失败才判 failed（步骤49 断网续跑）
        dispatched = False
        last_dispatch_err = ""
        for attempt in range(3):
            t0 = time.perf_counter()
            try:
                res = await self._jarvis.start_route(route)
                if isinstance(res, dict) and res.get("succeed") is False:
                    raise RuntimeError(str(res.get("error") or "车端拒绝下发路线"))
                dispatched = True
                self._tr(
                    "ACT",
                    f"start_route {ntype} {route_name}",
                    "ok",
                    {"cmd": ntype, "params": params},
                    int((time.perf_counter() - t0) * 1000),
                )
                break
            except Exception as e:
                last_dispatch_err = str(e) or "车端不可达"
                self._tr(
                    "ACT",
                    f"start_route {ntype} 失败(第{attempt + 1}次)",
                    "fail",
                    {"cmd": ntype, "params": params},
                    int((time.perf_counter() - t0) * 1000),
                )
                print(f"[forkai-core] 节点 {node['id']} 下发失败(第{attempt + 1}次): {e}")
                if self._pause_flag:
                    raise _Paused()
                await asyncio.sleep(1)
        if not dispatched:
            self._record_node_failure(
                node, "FORKAI_DISPATCH_FAILED", f"下发 {ntype} 连续 3 次失败：{last_dispatch_err}"
            )
            return False
        # start_route 的 await 期间可能发生了 pause（HTTP 请求不检查 flag）：
        # 若 pause 已生效（车端已 stop、route 被中止），抛 _Paused 让 _run_node 重发
        if self._pause_flag:
            raise _Paused()
        # 节点级 timeout_s 覆盖（测试/特殊节点），否则流 options / config
        timeout_s = float(params.get("timeout_s") or self._node_timeout_s)
        if ntype == "wait":
            wait_s = int(params.get("time", 0))
            timeout_s = float("inf") if wait_s < 0 else wait_s + self._wait_margin_s
        deadline = asyncio.get_running_loop().time() + timeout_s
        # 启动宽限：jarvis Start 为异步入队，route 名出现在 state 前需要一小段时间
        start_grace_deadline = asyncio.get_running_loop().time() + min(10.0, timeout_s)
        # head 判定基准：下发时刻的朝向；faults 基线：下发前序号
        ctx = {
            "seen_running": False,
            "start_th": base_th,
            "grace_deadline": start_grace_deadline,
            "goal_pose": goal_pose,
            "t0": asyncio.get_running_loop().time(),
            "base_sampled": base_sampled,
            "base_task_err_seq": base_task_err_seq,
            "base_task_err_sig": base_task_err_sig,
            "base_route_seq": base_route_seq,
            "base_active_codes": base_active_codes,
        }
        poll_failures = 0
        lost_announced = False
        last_lost_broadcast = 0.0
        while True:
            if self._pause_flag:
                raise _Paused()
            await asyncio.sleep(self._poll_s)
            if self._pause_flag:
                raise _Paused()
            try:
                state = await self._jarvis.get_state()
                poll_failures = 0
                if lost_announced:
                    # 恢复：广播一次，重发当前节点（见 _Redispatch 注释），继续轮询
                    self._bus.broadcast(
                        "flow_jarvis_back", {"flowId": (self._flow or {}).get("id")}
                    )
                    raise _Redispatch()
            except _Redispatch:
                raise
            except Exception:
                poll_failures += 1
                now = asyncio.get_running_loop().time()
                if now - last_lost_broadcast >= 2.0:
                    self._bus.broadcast(
                        "flow_jarvis_lost",
                        {"flowId": (self._flow or {}).get("id"), "failures": poll_failures},
                    )
                    last_lost_broadcast = now
                    lost_announced = True
                if poll_failures >= 10:
                    # 连续失败 ≈5s 才判节点 failed
                    self._record_node_failure(
                        node, "FORKAI_JARVIS_OFFLINE", "连续 5 秒无法读取车端状态"
                    )
                    return False
                continue
            # 急停最高优先阻断（先于低电量与任何完成判定）：绝不允许急停期间判成功或沿 fail 边推进
            if isinstance(state, dict) and state.get("alarm") == "estop":
                new_te = self._detect_new_task_error(state, ctx)
                self._record_vehicle_or_route_failure(node, state, new_te, None, ctx)
                raise _EstopAbort("任务执行期间车端触发急停")
            # 运行中切入手动模式：立即停车并中止任务流，避免无意义等待直至超时
            if is_manual_mode(state):
                try:
                    await self._jarvis.control("stop")
                except Exception:
                    pass
                self._record_node_failure(
                    node, "FORKAI_MANUAL_MODE", "任务执行期间检测到车辆切入手动模式，已中止任务流"
                )
                raise _ManualModeAbort("任务执行期间检测到车辆切入手动模式，已中止任务流")
            # 低电量检查（步骤39）：先于完成判定
            battery = state.get("battery")
            if isinstance(battery, (int, float)) and battery < self._low_battery_pct:
                await self._low_battery_pause(battery)
                raise _Paused()
            verdict = self._judge_node(state, node, route_name, ctx)
            if ctx.get("estop_abort"):
                raise _EstopAbort("任务执行期间车端触发急停")
            if verdict is not None:
                return verdict
            now = asyncio.get_running_loop().time()
            if not ctx["seen_running"] and now > start_grace_deadline:
                # 超过启动宽限仍未见 route 运行 → 判 failed（优先采用车端新报 task_error）
                te = self._detect_new_task_error(state, ctx)
                if te:
                    self._record_node_failure(
                        node,
                        str(te.get("code") or ""),
                        str(te.get("detail") or ""),
                        source="task",
                        ts=str(te.get("ts") or ""),
                        level=te.get("level"),
                    )
                elif state.get("alarm") == "estop":
                    self._record_node_failure(node, "FORKAI_ESTOP_ABORT", "车端处于急停状态，无法启动任务")
                else:
                    self._record_node_failure(
                        node, "FORKAI_START_TIMEOUT", f"下发 {ntype} 后 10 秒内车端未启动执行"
                    )
                return False
            if now > deadline:
                # 节点超时 → failed（停车防止裸奔）
                try:
                    await self._jarvis.control("stop")
                except Exception:
                    pass
                te = self._detect_new_task_error(state, ctx)
                if te:
                    self._record_node_failure(
                        node,
                        str(te.get("code") or ""),
                        str(te.get("detail") or ""),
                        source="task",
                        ts=str(te.get("ts") or ""),
                        level=te.get("level"),
                    )
                elif state.get("alarm") == "estop":
                    self._record_node_failure(node, "FORKAI_ESTOP_ABORT", "任务执行超时期间触发急停")
                else:
                    self._record_node_failure(
                        node,
                        "FORKAI_NODE_TIMEOUT",
                        f"超过设定时限（{timeout_s:g} 秒），已自动停车",
                    )
                return False

    @staticmethod
    def _detect_new_task_error(state: dict, ctx: dict) -> dict | None:
        faults = extract_faults(state)
        te = faults["task_error"]
        if not te:
            return None
        # 下发前基线采样失败时宁可上报当前 task_error，避免整节点静默漏报
        if ctx.get("base_sampled") is False:
            return te
        base_seq = ctx.get("base_task_err_seq")
        seq = te.get("seq")
        if base_seq is not None and isinstance(seq, (int, float)):
            return te if seq > base_seq else None
        sig = (str(te.get("code") or ""), str(te.get("ts") or ""))
        base_sig = ctx.get("base_task_err_sig")
        if base_sig is None:
            base_sig = ("", "")
        return te if sig != base_sig else None

    @staticmethod
    def _detect_route_terminal(state: dict, route_name: str, ctx: dict) -> str | None:
        faults = extract_faults(state)
        lr = faults["last_route_result"]
        if not lr or lr.get("routes") != route_name:
            return None
        base_seq = ctx.get("base_route_seq")
        seq = lr.get("seq")
        if base_seq is not None and isinstance(seq, (int, float)) and seq <= base_seq:
            return None
        st = str(lr.get("state") or "").upper()
        return st if st in ("SUCCESS", "FAIL", "INTERRUPT") else None

    def _record_vehicle_or_route_failure(
        self, node: dict, state: dict, new_te: dict | None, term_state: str | None, ctx: dict | None = None
    ) -> None:
        if new_te:
            self._record_node_failure(
                node,
                str(new_te.get("code") or ""),
                str(new_te.get("detail") or ""),
                source="task",
                ts=str(new_te.get("ts") or ""),
                level=new_te.get("level"),
            )
            return
        if state.get("alarm") == "estop":
            self._record_node_failure(node, "FORKAI_ESTOP_ABORT", "任务执行期间车端触发急停")
            return
        # 托盘/装载类运行态错（ERROR0702–0704）走 SetErrorCode → faults.active[]，在无新 task_error 时做兜底归因
        base_active = (ctx or {}).get("base_active_codes") or set()
        for item in extract_faults(state)["active"]:
            code = str(item.get("code") or "")
            if code in _PALLET_LOAD_ACTIVE_CODES and code not in base_active:
                self._record_node_failure(
                    node,
                    code,
                    str(item.get("detail") or ""),
                    source=str(item.get("source") or "runtime"),
                    ts=str(item.get("ts") or ""),
                    level=item.get("level"),
                )
                return
        if term_state == "INTERRUPT":
            self._record_node_failure(node, "FORKAI_ROUTE_INTERRUPTED", "车端路线被中断")
            return
        self._record_node_failure(node, "FORKAI_ROUTE_FAILED", "车端路线返回 FAIL")

    def _judge_node(self, state: dict, node: dict, route_name: str, ctx: dict):
        """节点完成/失败判定（唯一集中点）。返回 True=succeeded / False=failed / None=进行中。

        源码依据（jarvis-fork）：
        - route 结束（成功/失败/中止相同表现）：LoopOnce 调 SetDefaultRICK →
          current_routes.routes 变为 "TEMP_DEFAULT"、key="a"、mode 回默认 "Idle"
        - 新版 jarvis-fork 在 /api/state 透出 faults.task_error（带 seq）与
          faults.last_route_result（JRoutes::GetRouteChangeRecord 终态 SUCCESS/FAIL/INTERRUPT）：
          可准确捕捉 follow_back / get_pallet 失败及瞬时拒单（如 ERROR1005/1012/1016/1019）；
          老版车端无 faults 时平滑降级为物理量复合判定。
        """
        new_te = self._detect_new_task_error(state, ctx)
        # 急停最高优先：任何车端版本、任何节点类型在 alarm=="estop" 时绝不可返回 True
        if state.get("alarm") == "estop":
            self._record_vehicle_or_route_failure(node, state, new_te, None, ctx)
            ctx["estop_abort"] = True
            return False
        cr = state.get("current_routes") or {}
        cur = cr.get("routes") if isinstance(cr, dict) else None
        if cur == route_name:
            ctx["seen_running"] = True
            return None
        term_state = self._detect_route_terminal(state, route_name, ctx)
        ctx["term_state"] = term_state
        # 操作员调用 proceed 结束 wait(-1) 会发 stop 使车端记为 INTERRUPT，只要非急停/非新报错即按正常完成处理
        if (
            node.get("type") == "wait"
            and term_state == "INTERRUPT"
            and self._proceeded_node_id == node.get("id")
            and not new_te
        ):
            self._proceeded_node_id = None
            return True
        if ctx.get("seen_running"):
            # route 名消失（→ TEMP_DEFAULT 或被顶替）= 任务已结束
            if new_te or term_state in ("FAIL", "INTERRUPT"):
                self._record_vehicle_or_route_failure(node, state, new_te, term_state, ctx)
                return False
            v, fail_code, fail_detail = self._physical_verdict(node, state, ctx)
            if v is False:
                self._record_node_failure(node, fail_code or "FORKAI_ROUTE_FAILED", fail_detail)
                return False
            return True
        # 从未观察到运行：异步入队中、瞬时失败，或瞬时完成
        if cur in (None, "", "TEMP_DEFAULT"):
            if new_te or term_state in ("FAIL", "INTERRUPT"):
                self._record_vehicle_or_route_failure(node, state, new_te, term_state, ctx)
                return False
            v, fail_code, fail_detail = self._physical_verdict(node, state, ctx)
            if term_state == "SUCCESS":
                if v is False:
                    self._record_node_failure(node, fail_code or "FORKAI_ROUTE_FAILED", fail_detail)
                    return False
                return True
            if v is True:
                return True  # 瞬时完成（物理量已满足）
            return None  # 继续等待（启动宽限/节点超时由调用方兜底）
        # cur 是其他 route 名：可能是上一个 route 的残留（异步入队尚未切换），
        # 也可能是被顶替。启动宽限内且无明确失败时继续等待，宽限外判顶替失败。
        if new_te or term_state in ("FAIL", "INTERRUPT"):
            self._record_vehicle_or_route_failure(node, state, new_te, term_state, ctx)
            return False
        now = asyncio.get_running_loop().time()
        if now < ctx.get("grace_deadline", 0):
            return None
        self._record_node_failure(node, "FORKAI_ROUTE_PREEMPTED", f"车端正在执行其他路线：{cur}")
        return False

    def _physical_verdict(self, node: dict, state: dict, ctx: dict):
        """按任务类型的物理量判定。返回 (True|False|None, fail_code, fail_detail)。"""
        ntype = node["type"]
        params = node.get("params") or {}
        if ntype == "focklift":
            target = int(params.get("pos", 0))
            raw_tol = params.get("tolerance")
            tol = max(int(20 if raw_tol is None or raw_tol == "" else raw_tol), 10)
            h = (state.get("fork_info") or {}).get("fork_height")
            if not isinstance(h, (int, float)):
                return False, "FORKAI_FORK_MISMATCH", f"无法读取当前叉高（目标 {target}mm）"
            if abs(h - target) <= tol:
                return True, None, ""
            return False, "FORKAI_FORK_MISMATCH", f"当前叉高 {h:.0f}mm，目标 {target}±{tol}mm"
        if ntype == "forkextend":
            target = int(params.get("pos", 0))
            raw_tol = params.get("tolerance")
            tol = max(int(5 if raw_tol is None or raw_tol == "" else raw_tol), 5)
            cur_dis = (state.get("fork_info") or {}).get("fork_cur_dis")
            if not isinstance(cur_dis, (int, float)):
                return False, "FORKAI_FORK_MISMATCH", f"无法读取当前叉尺（目标 {target}mm）"
            if abs(cur_dis - target) <= tol:
                return True, None, ""
            return False, "FORKAI_FORK_MISMATCH", f"当前叉尺 {cur_dis:.0f}mm，目标 {target}±{tol}mm"
        if ntype == "charge":
            if state.get("charing") is True:
                return True, None, ""
            bat = state.get("battery")
            raw_full = params.get("full_battery_percent")
            full_pct = 99.0
            if (
                isinstance(raw_full, (int, float))
                and not isinstance(raw_full, bool)
                and math.isfinite(raw_full)
                and 0 < raw_full <= 100
            ):
                full_pct = float(raw_full)
            if (
                (ctx.get("seen_running") or ctx.get("term_state") == "SUCCESS")
                and isinstance(bat, (int, float))
                and not isinstance(bat, bool)
                and math.isfinite(bat)
                and bat >= full_pct
            ):
                return True, None, ""
            return False, "FORKAI_CHARGE_NOT_ACTIVE", "车端结束充电流程后仍未进入充电状态"
        if ntype == "head":
            th_now = _pose_th(state)
            if ctx.get("start_th") is None or th_now is None:
                return None, None, ""
            # pose.th 与 params.angle 均为度；误差再归一，避免 ±180 边界误杀
            want = float(params.get("angle", 0))
            delta = _norm_angle_deg(th_now - ctx["start_th"])
            err = abs(_norm_angle_deg(delta - want))
            if err <= 8.6:  # 原 0.15rad ≈ 8.6°
                return True, None, ""
            return False, "FORKAI_HEAD_DEVIATION", f"目标旋转 {want:g}°，实测偏差 {err:.1f}°"
        if ntype == "auto_drive":
            goal, xy = ctx.get("goal_pose"), _pose_xy(state)
            if goal is None or xy is None:
                return None, None, ""
            dist = ((xy[0] - goal[0]) ** 2 + (xy[1] - goal[1]) ** 2) ** 0.5
            if dist <= self._arrive_mm:
                return True, None, ""
            return (
                False,
                "FORKAI_ARRIVE_DEVIATION",
                f"距目标点 {params.get('goal_name') or ''} 偏差 {dist:.0f}mm（允许上限 {self._arrive_mm:.0f}mm）",
            )
        if ntype == "wait":
            # 车端等待结束即完成；短等待可能在两次轮询间结束，从未观察到运行时按已过时长判定
            wait_s = int(params.get("time", 0))
            if wait_s >= 0 and asyncio.get_running_loop().time() - ctx.get("t0", 0) >= wait_s:
                return True, None, ""
            return None, None, ""
        # follow_back / get_pallet：无物理量可判，由 faults.task_error 与 last_route_result 负责失败检测
        return None, None, ""

    async def _exec_drive(self, node: dict, params: dict) -> bool:
        """流程内定时点动：直接 control('drive') → 定时 → control('stop')，不走 watchdog。
        下发重试 3 次（步骤49 断网续跑）；执行前后及期间检查急停，严禁急停期间推进下一节点。"""
        try:
            st0 = await self._jarvis.get_state()
            if isinstance(st0, dict) and st0.get("alarm") == "estop":
                self._record_node_failure(node, "FORKAI_ESTOP_ABORT", "车端处于急停状态，禁止下发点动")
                raise _EstopAbort("车端处于急停状态，禁止下发点动")
            if is_manual_mode(st0):
                self._record_node_failure(node, "FORKAI_MANUAL_MODE", "车端处于手动模式，禁止下发点动")
                raise _ManualModeAbort("车端处于手动模式，禁止下发点动")
        except (_EstopAbort, _ManualModeAbort):
            raise
        except Exception:
            pass
        dispatched = False
        last_err = ""
        drive_body = {
            "trans": params.get("trans", 500),
            "rot": params.get("rot", 0),
            "speed": params.get("speed", 50),
        }
        for attempt in range(3):
            t0 = time.perf_counter()
            try:
                await self._jarvis.control("drive", drive_body)
                dispatched = True
                self._tr(
                    "ACT",
                    "control drive",
                    "ok",
                    {"cmd": "drive", "params": drive_body},
                    int((time.perf_counter() - t0) * 1000),
                )
                break
            except Exception as e:
                last_err = str(e) or "车端不可达"
                self._tr(
                    "ACT",
                    f"control drive 失败(第{attempt + 1}次)",
                    "fail",
                    {"cmd": "drive", "params": drive_body},
                    int((time.perf_counter() - t0) * 1000),
                )
                if self._pause_flag:
                    raise _Paused()
                await asyncio.sleep(1)
        if not dispatched:
            self._record_node_failure(
                node, "FORKAI_DISPATCH_FAILED", f"点动指令连续 3 次下发失败：{last_err}"
            )
            return False
        duration = float(params.get("duration_s", 1))
        elapsed = 0.0
        ticks = 0
        while elapsed < duration:
            if self._pause_flag:
                raise _Paused()
            await asyncio.sleep(min(0.2, duration - elapsed))
            elapsed += 0.2
            ticks += 1
            if ticks % 2 == 1:
                try:
                    st = await self._jarvis.get_state()
                    if isinstance(st, dict) and st.get("alarm") == "estop":
                        try:
                            await self._jarvis.control("stop")
                        except Exception:
                            pass
                        self._record_node_failure(node, "FORKAI_ESTOP_ABORT", "点动期间车端触发急停")
                        raise _EstopAbort("点动期间车端触发急停")
                    if is_manual_mode(st):
                        try:
                            await self._jarvis.control("stop")
                        except Exception:
                            pass
                        self._record_node_failure(node, "FORKAI_MANUAL_MODE", "点动期间检测到车辆切入手动模式")
                        raise _ManualModeAbort("点动期间检测到车辆切入手动模式")
                except (_EstopAbort, _ManualModeAbort):
                    raise
                except Exception:
                    pass
        try:
            await self._jarvis.control("stop")
        except Exception:
            pass
        try:
            st_end = await self._jarvis.get_state()
            if isinstance(st_end, dict) and st_end.get("alarm") == "estop":
                self._record_node_failure(node, "FORKAI_ESTOP_ABORT", "点动结束时车端处于急停状态")
                raise _EstopAbort("点动结束时车端处于急停状态")
            if is_manual_mode(st_end):
                self._record_node_failure(node, "FORKAI_MANUAL_MODE", "点动结束时车端处于手动模式")
                raise _ManualModeAbort("点动结束时车端处于手动模式")
        except (_EstopAbort, _ManualModeAbort):
            raise
        except Exception:
            pass
        return True

    async def _low_battery_pause(self, battery=None) -> None:
        """低电量自动暂停 + TTS 播报 + 自动下发充电路线；充到阈值广播 flow_charge_full。"""
        self._pause_flag = True
        try:
            await self._jarvis.control("stop")
        except Exception:
            pass
        self._status = "paused"
        if self._current_node_id:
            self._set_node_state(self._current_node_id, "paused")
        self._emit()
        shown = battery if battery is not None else "?"
        self._tr(
            "GUARD",
            f"电量 {shown}% 低于 {self._low_battery_pct:g}%，暂停任务流并自动充电",
            "fail",
        )
        if self._tracer is not None and self._trace_id:
            try:
                self._tracer.mission_insert(
                    self._trace_id,
                    self._current_node_id,
                    {
                        "id": "auto-charge",
                        "call": "task.charge(goal=auto)",
                        "label": "低电量自动充电",
                        "status": "running",
                        "inserted": True,
                        "note": None,
                    },
                )
            except Exception:
                pass
        # TTS 广播话术（复用 piper 合成，前端走既有 tts 事件播放）
        text = render("flow_low_battery")
        spoken = {}
        try:
            spoken = await synthesize(text, "fail", self._cfg)
            audio = spoken.get("audio_base64")
        except Exception:
            audio = None
        self._bus.broadcast(
            "tts",
            {
                "text": text,
                "style": "fail",
                "target": "both",
                "audioBase64": audio,
                "ttsEngine": spoken.get("engine"),
                "ttsMs": spoken.get("ms"),
                "clientId": None,
            },
        )
        # 自动下发充电路线（独立于流，直接调度）
        try:
            await self._jarvis.start_route(build_route("charge", {"goal": "auto"}))
        except Exception as e:
            print(f"[forkai-core] 低电量自动充电路线下发失败: {e}")
        # 等待充满（不自动 resume：人工/API 恢复，避免无人值守自启动）
        while self._pause_flag:
            await asyncio.sleep(self._poll_s * 4)
            try:
                state = await self._jarvis.get_state()
            except Exception:
                continue
            battery = state.get("battery")
            if isinstance(battery, (int, float)) and battery >= self._resume_battery_pct:
                self._bus.broadcast(
                    "flow_charge_full",
                    {"flowId": (self._flow or {}).get("id"), "battery": battery},
                )
                if self._tracer is not None and self._trace_id:
                    try:
                        self._tracer.mission_step(self._trace_id, "auto-charge", "done")
                    except Exception:
                        pass
                return
