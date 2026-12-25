"""统一追踪：内存环形缓冲 + trace/mission 广播。

方法内部异常只打印，不影响主链路。
"""
import uuid
from collections import deque
from contextvars import ContextVar

from .config import now_ms

_CURRENT_TRACE: ContextVar[str | None] = ContextVar("forkai_trace_id", default=None)

_TERMINAL = {"succeeded", "failed", "cancelled"}


def _guard(fn):
    def wrap(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception as e:
            print(f"[forkai-core] trace 异常: {e}", flush=True)
            return None

    return wrap


class Tracer:
    def __init__(self, bus, capacity: int = 500):
        self._bus = bus
        try:
            cap = int(capacity)
        except (TypeError, ValueError):
            cap = 500
        self._capacity = max(1, cap)
        self._buf: deque = deque(maxlen=self._capacity)
        self._metrics: deque = deque(maxlen=48)
        self._seq = 0
        self._mission = None
        self._link_lost = False

    @property
    def capacity(self) -> int:
        return self._capacity

    @_guard
    def begin(self, kind: str, title: str, *, bind: bool = True) -> str:
        tid = uuid.uuid4().hex[:8]
        if bind:
            _CURRENT_TRACE.set(tid)
        return tid

    @_guard
    def bind(self, trace_id: str) -> None:
        if trace_id:
            _CURRENT_TRACE.set(trace_id)

    def current_id(self):
        try:
            return _CURRENT_TRACE.get()
        except Exception:
            return None

    @_guard
    def emit(self, cat, msg, *, status="info", data=None, dur_ms=None, trace_id=None):
        tid = trace_id if trace_id is not None else _CURRENT_TRACE.get()
        self._seq += 1
        entry = {
            "id": self._seq,
            "ts": now_ms(),
            "traceId": tid,
            "cat": str(cat),
            "msg": str(msg),
            "status": status,
            "durMs": dur_ms,
            "data": data,
        }
        self._buf.append(entry)
        if isinstance(data, dict):
            metric = data.get("metric")
            if (
                isinstance(metric, dict)
                and metric.get("kind") in ("asr", "llm", "tts")
                and isinstance(metric.get("ms"), (int, float))
                and not isinstance(metric.get("ms"), bool)
            ):
                self._metrics.append(entry)
        if self._bus is not None:
            self._bus.broadcast("trace", entry)
        return entry

    def _same(self, trace_id) -> bool:
        return bool(self._mission) and self._mission.get("traceId") == trace_id

    def _broadcast_mission(self) -> None:
        if self._bus is not None and self._mission is not None:
            self._bus.broadcast("mission", self.current_mission())

    @_guard
    def mission_begin(self, trace_id, source, title, steps, *, meta=None) -> None:
        if (
            source == "voice"
            and self._mission
            and self._mission.get("source") in ("flow", "external")
            and self._mission.get("status") in ("running", "paused")
        ):
            return
        if (
            source == "voice"
            and self._mission
            and self._mission.get("source") == "route"
            and self._mission.get("status") == "running"
        ):
            return
        if (
            source == "external"
            and self._mission
            and self._mission.get("source") in ("flow", "route")
            and self._mission.get("status") in ("running", "paused")
        ):
            return
        self._mission = {
            "traceId": trace_id,
            "source": source,
            "title": title,
            "status": "running",
            "startedTs": now_ms(),
            "endedTs": None,
            "steps": [dict(s) for s in (steps or [])],
            "meta": dict(meta) if isinstance(meta, dict) else {},
        }
        self._broadcast_mission()

    @_guard
    def mission_set_steps(self, trace_id, steps) -> None:
        if not self._same(trace_id):
            return
        self._mission["steps"] = [dict(s) for s in (steps or [])]
        self._broadcast_mission()

    @_guard
    def mission_step(self, trace_id, step_id, status, note=None) -> None:
        if not self._same(trace_id):
            return
        for step in self._mission["steps"]:
            if step.get("id") == step_id:
                step["status"] = status
                if note is not None:
                    step["note"] = note
                self._broadcast_mission()
                return

    @_guard
    def mission_status(self, trace_id, status) -> None:
        if not self._same(trace_id):
            return
        self._mission["status"] = status
        if status in _TERMINAL:
            self._mission["endedTs"] = now_ms()
        self._broadcast_mission()

    @_guard
    def mission_sync(self, trace_id, step_statuses: dict, status: str) -> None:
        if not self._same(trace_id):
            return
        for step in self._mission["steps"]:
            sid = step.get("id")
            if sid in (step_statuses or {}):
                step["status"] = step_statuses[sid]
        self._mission["status"] = status
        if status in _TERMINAL:
            if not self._mission.get("endedTs"):
                self._mission["endedTs"] = now_ms()
        else:
            self._mission["endedTs"] = None
        self._broadcast_mission()

    @_guard
    def mission_insert(self, trace_id, after_step_id, step: dict) -> None:
        if not self._same(trace_id):
            return
        item = dict(step or {})
        item["inserted"] = True
        item.setdefault("note", None)
        steps = self._mission["steps"]
        for existing in steps:
            if existing.get("id") == item.get("id"):
                existing.update(item)
                existing["inserted"] = True
                self._broadcast_mission()
                return
        idx = next(
            (i for i, s in enumerate(steps) if s.get("id") == after_step_id),
            len(steps) - 1,
        )
        steps.insert(max(0, idx + 1), item)
        self._broadcast_mission()

    @_guard
    def history(self, limit: int) -> list:
        try:
            n = int(limit)
        except (TypeError, ValueError):
            n = self._capacity
        n = max(1, min(n, self._capacity))
        return list(self._buf)[-n:]

    @_guard
    def metrics(self, limit: int = 48) -> list:
        try:
            n = int(limit)
        except (TypeError, ValueError):
            n = 48
        n = max(1, min(n, self._metrics.maxlen or 48))
        return list(self._metrics)[-n:]

    @_guard
    def snapshot_for(
        self,
        trace_ids,
        *,
        started_ts: int | None = None,
        ended_ts: int | None = None,
        limit: int = 60,
    ) -> list:
        """提取指定 traceId 集合及同时间窗关键 GUARD/LINK 告警的精简日志快照。"""
        id_set = {str(tid).strip() for tid in (trace_ids or []) if tid}
        if not id_set and not (started_ts and ended_ts):
            return []
        cap = max(0, min(200, int(limit or 60)))
        if cap == 0:
            return []
        win_start = (int(started_ts) - 1500) if started_ts else None
        win_end = (int(ended_ts) + 1500) if ended_ts else None
        out = []
        for entry in list(self._buf):
            tid = entry.get("traceId")
            ts = int(entry.get("ts") or 0)
            cat = str(entry.get("cat") or "")
            matched = bool(tid and str(tid) in id_set)
            if not matched and win_start is not None and win_end is not None:
                if win_start <= ts <= win_end and cat in ("GUARD", "LINK"):
                    matched = True
            if not matched:
                continue
            item = {
                "id": entry.get("id"),
                "ts": ts,
                "traceId": tid,
                "cat": cat,
                "status": entry.get("status") or "info",
                "msg": str(entry.get("msg") or "")[:300],
                "durMs": entry.get("durMs"),
            }
            data = entry.get("data")
            if isinstance(data, dict):
                compact = {}
                for k in ("code", "title", "reason", "cmd", "nodeId", "nodeLabel"):
                    if data.get(k) not in (None, ""):
                        compact[k] = data[k]
                if compact:
                    item["data"] = compact
            out.append(item)
        return out[-cap:]

    @_guard
    def current_mission(self):
        if self._mission is None:
            return None
        return {
            **self._mission,
            "steps": [dict(s) for s in self._mission["steps"]],
            "meta": dict(self._mission.get("meta") or {}),
        }

    @_guard
    def on_bus_event(self, type_: str, payload: dict) -> None:
        payload = payload or {}
        if type_ in ("trace", "mission"):
            return
        if type_ == "tts":
            engine = str(payload.get("ttsEngine") or "")
            if engine in ("cloud", "cloud-cache"):
                where = "cloud"
            elif engine == "piper":
                where = "local"
            else:
                where = "browser"
            raw_ms = payload.get("ttsMs")
            tts_ms = (
                int(raw_ms)
                if isinstance(raw_ms, (int, float)) and not isinstance(raw_ms, bool)
                else None
            )
            metric = {
                "kind": "tts",
                "engine": engine,
                "where": where,
                "ok": True,
            }
            if tts_ms is not None:
                metric["ms"] = tts_ms
            self.emit(
                "SAY",
                str(payload.get("text") or ""),
                status="ok",
                dur_ms=tts_ms,
                data={"metric": metric},
            )
            return
        if type_ == "watchdog_stop":
            self.emit("GUARD", "看门狗：无指令自动停车", status="fail")
            return
        if type_ == "site_changed":
            if payload.get("reason") == "estop":
                self.emit("GUARD", "急停触发，强制退出现场", status="fail")
            elif payload.get("holderClientId"):
                self.emit("GUARD", "现场点动权已授予", status="ok")
            else:
                self.emit("GUARD", "现场点动权已释放", status="info")
            return
        if type_ == "wake_armed":
            self.emit("HEAR", "唤醒窗口已武装", status="info")
            return
        if type_ == "flow_jarvis_lost":
            if not self._link_lost:
                self._link_lost = True
                self.emit("LINK", "任务流轮询失败，车端失联", status="fail")
            return
        if type_ == "flow_jarvis_back":
            self._link_lost = False
            self.emit("LINK", "车端恢复，当前节点重发", status="ok")
            return
        if type_ == "flow_charge_full":
            self.emit(
                "GUARD",
                f"电量恢复到 {payload.get('battery')}%，等待人工继续",
                status="ok",
            )
