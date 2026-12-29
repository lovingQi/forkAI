"""ParamDialogue：TASK_* 参数追问 + 汇总确认（步骤30）。

按 clientId 隔离的多轮对话挂起态，统一接管：
- TASK_* 缺 safety/required 参数 → 依次追问（stage=collect）→ 集齐 → 汇总确认（stage=confirm）
- 参数齐但 schema.confirm=True → 直接进汇总确认
- 货叉安全确认（原 PendingStore 行为，迁移至此，对外行为不变）

会话：{"kind": "task"|"fork", "stage": "collect"|"confirm", "intent", "slots",
       "missing", "schema", "exec", "summary", "activity"}
超时：30s 无应答自动清（惰性检查，下一次交互时发现；晚到的 CONFIRM/CANCEL
得到 timeout_cancel 话术）；硬 TTL 120s 兜底。
任何轮次说"取消"放弃；说"停止"放弃并执行停车。
"""
import re
import time

from ..nlu.rules import norm

IDLE_TIMEOUT_MS = 30_000
MAX_CONFIRM_IDLE_TIMEOUT_MS = 75_000
CONFIRM_SPEECH_MS_PER_CHAR = 280
HARD_TTL_MS = 120_000


def _now_ms() -> int:
    return int(time.time() * 1000)


_UNIT_TO_MM = {"毫米": 1, "mm": 1, "厘米": 10, "cm": 10, "米": 1000, "m": 1000}
_BOOL_NO_RE = re.compile(
    r"(不需要|不用了?|不要了?|不必|不抬|不升|不缩|不收|不想|不行|不是|没必要|没有|别抬|别缩|别收|^(否|不|no|false)$)",
    re.IGNORECASE,
)
_BOOL_YES_RE = re.compile(
    r"(需要|是的|好的|可以|确认|确定|抬起|抬升|升起|抬到|升到|缩回|收回|回缩|^(要|是|好|行|对|对的|嗯|抬|升|缩|收|yes|true)$)",
    re.IGNORECASE,
)


def _extract_mm(text: str):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(毫米|mm|厘米|cm|米|m)?", text, re.IGNORECASE)
    if not m:
        return False, None
    v = float(m.group(1))
    unit = (m.group(2) or "毫米").lower()
    return True, int(v * _UNIT_TO_MM.get(unit, 1) + 0.5)


def _extract_value(spec: dict, text: str):
    """从用户回答提取参数值。返回 (ok, value)。"""
    ptype = spec.get("type", "name")
    if ptype == "bool":
        v = norm(text)
        if not v:
            return False, None
        # 先判否定，避免「不要/不需要/不抬/不缩」误命中肯定词
        if _BOOL_NO_RE.search(v):
            return True, False
        if _BOOL_YES_RE.search(v):
            return True, True
        return False, None
    if ptype == "number":
        if spec.get("unit") == "mm":
            return _extract_mm(text)
        m = re.search(r"-?\d+(?:\.\d+)?", text)
        if not m:
            return False, None
        v = float(m.group(0))
        return True, int(v) if v == int(v) else v
    # name：取原文过 norm；剥引导介词与尾部「站点/点/语气词」，保留「区」。
    # 大小写下发前按地图 PathPoint 匹配。
    v = norm(text)
    v = re.sub(r"^(从|自|到|去|往)+", "", v)
    v = re.sub(r"(站点|吧|啊|呀|呢)$", "", v)
    if v.endswith("点") and len(v) > 1:
        v = v[:-1]
    return (bool(v), v or None)


class ParamDialogue:
    def __init__(self, idle_timeout_ms: int = IDLE_TIMEOUT_MS, ttl_ms: int = HARD_TTL_MS):
        self._idle_ms = idle_timeout_ms
        self._ttl_ms = ttl_ms
        self._sessions: dict[str, dict] = {}

    def _confirm_timeout_ms(self, text: str = "") -> int:
        """按确认话术字数动态放宽确认超时（基础 30s + 预计播报时长），避免长确认话术播完即超时。"""
        extra = len(str(text or "")) * CONFIRM_SPEECH_MS_PER_CHAR
        return min(MAX_CONFIRM_IDLE_TIMEOUT_MS, max(self._idle_ms, self._idle_ms + extra))

    # ---- 会话生命周期 ----
    def _put(self, client_id: str, session: dict) -> None:
        session["activity"] = _now_ms()
        session["created"] = _now_ms()
        self._sessions[client_id] = session

    def start_task_collect(self, client_id: str, intent: str, slots: dict,
                           missing: list, schema: dict) -> None:
        self._put(client_id, {
            "kind": "task", "stage": "collect", "intent": intent,
            "slots": dict(slots), "missing": list(missing), "schema": schema,
        })

    def start_task_confirm(self, client_id: str, intent: str, slots: dict, summary: str) -> None:
        self._put(client_id, {
            "kind": "task", "stage": "confirm", "intent": intent,
            "slots": dict(slots), "missing": [], "summary": summary,
            "idle_timeout_ms": self._confirm_timeout_ms(summary),
            "exec": {"kind": "task", "intent": intent, "slots": dict(slots)},
        })

    def start_fork_confirm(self, client_id: str, pos: int, key: str) -> None:
        self._put(client_id, {
            "kind": "fork", "stage": "confirm",
            "exec": {"kind": "fork", "pos": pos, "key": key},
        })

    def start_fork_extend_confirm(self, client_id: str, pos: int, key: str) -> None:
        self._put(client_id, {
            "kind": "fork_extend", "stage": "confirm",
            "exec": {"kind": "fork_extend", "pos": pos, "key": key},
        })

    def start_flow_confirm(self, client_id: str, flow_id: str, name: str) -> None:
        """任务流启动确认（步骤48）：CONFIRM 后由 executor._dispatch_exec 执行 engine.start。"""
        self._put(client_id, {
            "kind": "flow", "stage": "confirm",
            "idle_timeout_ms": self._confirm_timeout_ms(name),
            "exec": {"kind": "flow", "flow_id": flow_id, "name": name},
        })

    def start_inline_flow_confirm(
        self,
        client_id: str,
        flow: dict,
        summary: str,
        step_count: int,
    ) -> None:
        """多步复合语音指令整链确认：CONFIRM 后由 executor._dispatch_exec 启动内联任务流。"""
        self._put(client_id, {
            "kind": "inline_flow",
            "stage": "confirm",
            "summary": summary,
            "idle_timeout_ms": self._confirm_timeout_ms(summary),
            "exec": {
                "kind": "inline_flow",
                "flow": flow,
                "summary": summary,
                "step_count": int(step_count),
            },
        })

    def _expired(self, session: dict) -> bool:
        now = _now_ms()
        idle_limit = int(session.get("idle_timeout_ms") or self._idle_ms)
        return (now - session["activity"] > idle_limit) or (
            now - session["created"] > self._ttl_ms
        )

    def peek(self, client_id: str):
        """只读当前未过期挂起会话，不清理过期会话（供前置判断使用，保留过期态给 check_timeout 报 timeout_cancel）。"""
        session = self._sessions.get(client_id)
        if not session or self._expired(session):
            return None
        return session

    def current(self, client_id: str):
        """取会话；过期则清除并返回 None（超时惰性清理）。"""
        session = self._sessions.get(client_id)
        if not session:
            return None
        if self._expired(session):
            del self._sessions[client_id]
            return None
        return session

    def check_timeout(self, client_id: str) -> bool:
        """存在过期的挂起会话 → 清除并返回 True（用于给晚到应答回 timeout_cancel）。"""
        session = self._sessions.get(client_id)
        if session and self._expired(session):
            del self._sessions[client_id]
            return True
        return False

    def touch(self, client_id: str) -> None:
        if client_id in self._sessions:
            self._sessions[client_id]["activity"] = _now_ms()

    def cancel(self, client_id: str) -> bool:
        return self._sessions.pop(client_id, None) is not None

    def pop(self, client_id: str):
        session = self._sessions.pop(client_id, None)
        if not session or self._expired(session):
            return None
        return session

    # ---- 参数续答 ----
    def feed_collect(self, client_id: str, text: str) -> dict:
        """collect 阶段喂入用户回答。返回:
        {"action": "ask"|"reask", "prompt": 追问话术}
        {"action": "confirm", "summary": 汇总文本}
        """
        session = self._sessions[client_id]
        schema = session["schema"]
        missing = session["missing"]
        pname = missing[0]
        spec = schema["params"][pname]
        ok, value = _extract_value(spec, text)
        # 快捷答法：追问 post_lift 时用户直接报高度（如「抬到200」或「200毫米」），视作需要抬起并同时填入高度
        shortcut_h = None
        if pname == "post_lift" and not _BOOL_NO_RE.search(norm(text)):
            h_ok, h_val = _extract_mm(text)
            if h_ok:
                ok, value = True, True
                shortcut_h = h_val
        if not ok:
            return {"action": "reask", "prompt": spec["ask"]}
        session["slots"][pname] = value
        missing.pop(0)
        if shortcut_h is not None and "post_lift_height" in schema["params"]:
            session["slots"]["post_lift_height"] = shortcut_h
            if "post_lift_height" in missing:
                missing.remove("post_lift_height")
        # 条件参数裁剪：依赖项已定且不满足 when 条件则自动跳过（如 post_lift=False 跳过 post_lift_height）
        while missing:
            nxt_spec = schema["params"][missing[0]]
            cond = nxt_spec.get("when")
            if cond and cond[0] in session["slots"] and session["slots"][cond[0]] != cond[1]:
                missing.pop(0)
                continue
            break
        self.touch(client_id)
        if missing:
            nxt = missing[0]
            return {"action": "ask", "prompt": schema["params"][nxt]["ask"]}
        # 集齐 → 进汇总确认
        from .schemas import summary_for

        session["stage"] = "confirm"
        session["exec"] = {
            "kind": "task",
            "intent": session["intent"],
            "slots": dict(session["slots"]),
        }
        summary = summary_for(session["intent"], session["slots"])
        session["summary"] = summary
        session["idle_timeout_ms"] = self._confirm_timeout_ms(summary)
        return {"action": "confirm", "summary": summary}
