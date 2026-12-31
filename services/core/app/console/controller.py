"""基本控制：按住行驶、陀螺仪连续向量控制、避障开关、货叉步进、软件急停。"""
import asyncio
from collections import deque
import math
import time

from ..config import now_ms
from ..jarvis.auto_mode import MANUAL_MODE_ERROR, MANUAL_MODE_MESSAGE, check_manual_mode, is_manual_mode
from ..jarvis.client import JarvisError
from ..jarvis.fork_limits import resolve_fork_extend_limits, resolve_fork_lift_limits
from ..jarvis.routes_builder import build_fork_extend_route, build_fork_route

# 符号与 executor 真车实测一致：前进左正右负；后退左负右正。
_DIRECTIONS = {
    "fwd": (1, 0),
    "back": (-1, 0),
    "fwd_left": (1, 1),
    "fwd_right": (1, -1),
    "back_left": (-1, -1),
    "back_right": (-1, 1),
    "spin_left": (0, 1),
    "spin_right": (0, -1),
}


class OpResult:
    def __init__(self, ok: bool = True, status: int = 200, error: str | None = None, data: dict | None = None):
        self.ok = ok
        self.status = status
        self.error = error
        self.data = data or {}


def _fail(status: int, error: str, **data) -> OpResult:
    return OpResult(False, status, error, data)


def _vel_moving(state: dict) -> bool:
    vel = state.get("vel")
    try:
        if isinstance(vel, str):
            parts = vel.split(",")
            vx = float(parts[0] or 0)
            vy = float(parts[1] or 0) if len(parts) > 1 else 0.0
        elif isinstance(vel, (list, tuple)) and vel:
            vx = float(vel[0] or 0)
            vy = float(vel[1] or 0) if len(vel) > 1 else 0.0
        else:
            return False
    except (TypeError, ValueError):
        return False
    return abs(vx) > 10 or abs(vy) > 10


class ConsoleController:
    def __init__(self, cfg: dict, sessions, jarvis, watchdog, bus, flow_engine):
        self._cfg = cfg
        self._sessions = sessions
        self._jarvis = jarvis
        self._watchdog = watchdog
        self._bus = bus
        self._flow = flow_engine
        console = cfg.get("console") or {}
        drive = console.get("drive") or {}
        gyro = console.get("gyro") or {}
        avoid = console.get("avoid") or {}
        fork = cfg.get("fork") or {}
        extend = ((console.get("fork") or {}).get("extend") or {})
        self._min_trans = int(drive.get("minTrans", 100))
        self._default_trans = int(drive.get("defaultTrans", 500))
        self._max_trans = int(drive.get("maxTrans", 1000))
        self._step_trans = max(1, int(drive.get("stepTrans", 50)))
        self._unsafe_max = int(drive.get("unsafeMaxTrans", 300))
        self._gyro_heartbeat_ms = max(50, int(gyro.get("heartbeatMs", 200)))
        self._gyro_watchdog_ms = max(200, int(gyro.get("watchdogMs", 1000)))
        self._gyro_max_trans = max(50, min(self._max_trans, int(gyro.get("maxTrans", 1000))))
        self._gyro_max_rot = max(5, min(int(self._watchdog.rot_mag), int(gyro.get("maxRot", 50))))
        self._gyro_require_avoid = bool(gyro.get("requireAvoid", True))
        self._gyro_allow_spin = bool(gyro.get("allowSpinInPlace", True))
        self._restore_ms = int(avoid.get("autoRestoreMs", 5000))
        self._lift_min = int(fork.get("min_pos", 75))
        self._lift_max = int(fork.get("max_pos", 210))
        self._lift_step = int(fork.get("step", 50))
        self._lift_wait = int(fork.get("wait", 20))
        self._lift_tol = int(fork.get("tolerance", 20))
        self._confirm_threshold = int(fork.get("confirm_threshold", 100))
        self._ext_min = int(extend.get("min", 0))
        self._ext_max = int(extend.get("max", 640))
        self._ext_step = int(extend.get("step", 50))
        self._ext_wait = int(extend.get("wait", 20))
        self._ext_tol = int(extend.get("tolerance", 5))
        self._estop_latched = False
        self._avoid_enabled = True
        self._avoid_holder = None
        self._avoid_deadline = 0
        self._fork_busy = False
        self._fork_gen = 0
        self._guard: asyncio.Task | None = None
        self._calibration = None
        self._vector_session_id: str | None = None
        self._vector_client_id: str | None = None
        self._vector_last_seq: int = -1
        self._vector_closed_order: deque[str] = deque()
        self._vector_closed_set: set[str] = set()
        self._lock = asyncio.Lock()

    def _close_vector_session(self, session_id: str | None = None) -> None:
        """关闭指定或当前连续向量会话，防止松手/停机后迟到 HTTP 包触发复动。"""
        targets: list[str] = []
        if session_id is None:
            if self._vector_session_id:
                targets.append(self._vector_session_id)
        else:
            targets.append(session_id)
        for sid in targets:
            if sid not in self._vector_closed_set:
                self._vector_closed_set.add(sid)
                self._vector_closed_order.append(sid)
                while len(self._vector_closed_order) > 128:
                    old = self._vector_closed_order.popleft()
                    self._vector_closed_set.discard(old)
        if session_id is None or session_id == self._vector_session_id:
            self._vector_session_id = None
            self._vector_client_id = None
            self._vector_last_seq = -1

    def on_external_stop(self, from_watchdog: bool = False) -> None:
        """任意外部停机（语音 STOP、/api/control/stop、看门狗超时）即时失效当前向量会话并同步状态。"""
        had_session = self._vector_session_id is not None
        self._close_vector_session()
        if had_session or from_watchdog:
            self._emit()

    def on_watchdog_stop(self) -> None:
        """看门狗超时自动停机时失效当前向量会话并广播最新控制台状态。"""
        self.on_external_stop(from_watchdog=True)

    async def on_site_lost(self, reason: str = "site_changed") -> None:
        """现场锁被释放或强制抢占时立即停车并失效向量会话，防止滑行。"""
        async with self._lock:
            self._close_vector_session()
            if self._watchdog.is_moving():
                print(f"[forkai-core] 现场锁变更({reason})，立即停车", flush=True)
                try:
                    await self._watchdog.stop(False)
                except Exception as e:
                    print(f"[forkai-core] 现场锁变更停车失败: {e}", flush=True)
                if not self._avoid_enabled:
                    try:
                        await self._apply_safe(True)
                    except Exception as e:
                        print(f"[forkai-core] 现场锁变更恢复避障失败: {e}", flush=True)
                self._emit()

    def set_calibration(self, calibration) -> None:
        self._calibration = calibration

    def _calibration_busy(self) -> bool:
        return self._calibration is not None and bool(getattr(self._calibration, "is_busy", False))

    def status(self) -> dict:
        fork_info = getattr(self._jarvis, "last_fork_info", None)
        lift_min, lift_max = resolve_fork_lift_limits(self._cfg, fork_info)
        ext_min, ext_max = resolve_fork_extend_limits(self._cfg, fork_info)
        return {
            "estopLatched": self._estop_latched,
            "avoidEnabled": self._avoid_enabled,
            "forkBusy": self._fork_busy,
            "chassisMoving": self._watchdog.is_moving(),
            "allowRemoteForce": self._sessions.remote_force_allowed(),
            "limits": {
                "trans": {
                    "min": self._min_trans,
                    "max": self._max_trans,
                    "step": self._step_trans,
                    "default": self._default_trans,
                    "unsafeMax": self._unsafe_max,
                },
                "rot": int(self._watchdog.rot_mag),
                "gyro": {
                    "heartbeatMs": self._gyro_heartbeat_ms,
                    "watchdogMs": self._gyro_watchdog_ms,
                    "maxTrans": self._gyro_max_trans,
                    "maxRot": self._gyro_max_rot,
                    "requireAvoid": self._gyro_require_avoid,
                    "allowSpinInPlace": self._gyro_allow_spin,
                },
                "forkLift": {
                    "min": lift_min,
                    "max": lift_max,
                    "step": self._lift_step,
                    "confirmThreshold": self._confirm_threshold,
                },
                "forkExtend": {
                    "min": ext_min,
                    "max": ext_max,
                    "step": self._ext_step,
                    "tolerance": self._ext_tol,
                    "confirmThreshold": self._confirm_threshold,
                },
            },
        }

    def _emit(self) -> None:
        self._bus.broadcast("console_state", self.status())

    def _clip_trans(self, requested: int, avoid_on: bool) -> int:
        hi = self._max_trans if avoid_on else min(self._max_trans, self._unsafe_max)
        lo = self._min_trans
        step = self._step_trans
        try:
            value = int(requested)
        except (TypeError, ValueError):
            value = lo
        value = max(lo, min(hi, value))
        steps = int(math.floor((value - lo) / step + 0.5))
        snapped = lo + steps * step
        if snapped > hi:
            snapped = hi - ((hi - lo) % step)
        return max(lo, min(hi, snapped))

    async def _chassis_moving(self):
        if self._watchdog.is_moving():
            return True
        state = await self._jarvis.get_state()
        if isinstance(state, dict) and _vel_moving(state):
            return True
        return False

    async def _apply_safe(self, enabled: bool) -> None:
        res = await self._jarvis.control("safe", {"flag": bool(enabled)})
        if isinstance(res, dict) and res.get("succeed") is False:
            raise JarvisError(str(res.get("error") or "safe failed"))
        self._avoid_enabled = bool(enabled)
        if enabled:
            self._avoid_holder = None
            self._avoid_deadline = 0

    async def on_startup(self) -> None:
        try:
            await self._apply_safe(True)
        except Exception as e:
            print(f"[forkai-core] 启动恢复避障失败: {e}", flush=True)
            self._avoid_enabled = True
        self._guard = asyncio.create_task(self._guard_loop())

    async def shutdown(self) -> None:
        if self._guard:
            self._guard.cancel()
            self._guard = None

    async def on_alarm_estop(self) -> None:
        async with self._lock:
            self._close_vector_session()
            await self._stop_moving_quietly()
            self._fork_gen += 1
            self._fork_busy = False
            try:
                await self._apply_safe(True)
            except Exception as e:
                print(f"[forkai-core] 急停时恢复避障失败: {e}", flush=True)
            self._emit()

    async def _guard_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(0.5)
                async with self._lock:
                    if self._avoid_enabled:
                        continue
                    holder = self._sessions.get_site_holder()
                    timed_out = now_ms() >= self._avoid_deadline > 0
                    stolen = holder != self._avoid_holder
                    if not (timed_out or stolen):
                        continue
                    try:
                        await self._apply_safe(True)
                    except Exception as e:
                        print(f"[forkai-core] 自动恢复避障失败: {e}", flush=True)
                        continue
                    self._emit()
        except asyncio.CancelledError:
            pass

    async def drive(self, client_id: str, direction: str, trans, start: bool = False, auto_localize=None) -> OpResult:
        async with self._lock:
            self._close_vector_session()
            if not self._sessions.has_site(client_id):
                return _fail(403, "no_site")
            if self._calibration_busy():
                return _fail(409, "calibration_running", message="自动标定运行中，禁止手动点动")
            if auto_localize is not None and getattr(auto_localize, "is_busy", False):
                return _fail(409, "auto_localize_busy", message="自动定位校准进行中，禁止手动点动")
            if self._flow is not None and self._flow.is_busy():
                return _fail(409, "flow_running")
            if self._estop_latched:
                return _fail(409, "estop")
            if self._fork_busy:
                return _fail(409, "fork_busy")
            spec = _DIRECTIONS.get(str(direction or ""))
            if spec is None:
                return _fail(400, "invalid_direction")
            if start:
                try:
                    state = await self._jarvis.get_state()
                except JarvisError as e:
                    return _fail(502, str(e))
                if isinstance(state, dict) and (state.get("alarm") == "estop" or state.get("motor") is False):
                    return _fail(409, "estop")
                if is_manual_mode(state):
                    return _fail(409, MANUAL_MODE_ERROR, message=MANUAL_MODE_MESSAGE)
            elif await check_manual_mode(self._jarvis, max_age_s=0.4):
                try:
                    await self._watchdog.stop(False)
                except Exception:
                    pass
                return _fail(409, MANUAL_MODE_ERROR, message=MANUAL_MODE_MESSAGE)
            sign, rot_sign = spec
            magnitude = self._default_trans if trans is None else trans
            try:
                magnitude = int(magnitude)
            except (TypeError, ValueError):
                return _fail(400, "invalid_params")
            if sign == 0:
                trans_out = 0
            else:
                trans_out = sign * self._clip_trans(abs(magnitude), self._avoid_enabled)
            rot_out = rot_sign * int(self._watchdog.rot_mag)
            try:
                await self._watchdog.drive(trans_out, rot_out)
            except JarvisError as e:
                return _fail(502, str(e))
            except Exception as e:
                return _fail(502, str(e) or "drive failed")
            if not self._avoid_enabled:
                self._avoid_deadline = now_ms() + self._restore_ms
                self._avoid_holder = client_id
            self._emit()
            return OpResult(data={"trans": trans_out, "rot": rot_out})

    async def _stop_moving_quietly(self) -> None:
        if self._watchdog.is_moving():
            try:
                await self._watchdog.stop(False)
            except Exception:
                pass

    async def drive_vector(
        self,
        client_id: str,
        trans,
        rot,
        *,
        start: bool = False,
        session_id: str = "",
        seq=None,
        auto_localize=None,
    ) -> OpResult:
        """陀螺仪连续向量控车：独立限幅、避障强制校验、专属短看门狗与 sessionId/seq 防乱序。"""
        async with self._lock:
            if not self._sessions.has_site(client_id):
                # 现场锁 TTL 自然过期时，若该客户端正持有活动向量会话则立即停机并关闭会话
                if client_id == self._vector_client_id:
                    self._close_vector_session()
                    await self._stop_moving_quietly()
                    self._emit()
                return _fail(403, "no_site")

            sid = str(session_id or "").strip()
            if not sid or len(sid) > 64:
                return _fail(400, "invalid_params", message="缺少有效的体感会话标识 sessionId")
            if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
                return _fail(400, "invalid_params", message="缺少有效的单调帧序号 seq")
            if isinstance(trans, bool) or isinstance(rot, bool):
                return _fail(400, "invalid_params", message="trans/rot 参数类型无效")
            try:
                trans_val = float(trans)
                rot_val = float(rot)
            except (TypeError, ValueError):
                return _fail(400, "invalid_params", message="trans/rot 参数无效")
            if not (math.isfinite(trans_val) and math.isfinite(rot_val)):
                return _fail(400, "invalid_params", message="trans/rot 必须为有限数值")

            # 防乱序/防松手复动：已关闭的会话或旧 seq 直接丢弃，绝不触发运动
            if sid in self._vector_closed_set:
                return OpResult(data={"trans": 0, "rot": 0, "ignored": "stale_session", "watchdogMs": self._gyro_watchdog_ms})
            if start:
                if sid == self._vector_session_id and seq <= self._vector_last_seq:
                    return OpResult(data={"trans": 0, "rot": 0, "ignored": "stale_seq", "watchdogMs": self._gyro_watchdog_ms})
                if self._vector_session_id and self._vector_session_id != sid:
                    self._close_vector_session(self._vector_session_id)
            else:
                if sid != self._vector_session_id or client_id != self._vector_client_id:
                    return OpResult(data={"trans": 0, "rot": 0, "ignored": "session_inactive", "watchdogMs": self._gyro_watchdog_ms})
                if seq <= self._vector_last_seq:
                    return OpResult(data={"trans": 0, "rot": 0, "ignored": "stale_seq", "watchdogMs": self._gyro_watchdog_ms})

            # 全套互斥与安全门控（失败时若车在动则先停车并关闭会话）
            if self._calibration_busy():
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(409, "calibration_running", message="自动标定运行中，禁止体感控车")
            if auto_localize is not None and getattr(auto_localize, "is_busy", False):
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(409, "auto_localize_busy", message="自动定位校准进行中，禁止体感控车")
            if self._flow is not None and self._flow.is_busy():
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(409, "flow_running", message="任务流执行中，禁止体感控车")
            if self._estop_latched:
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(409, "estop", message="急停锁定中，禁止体感控车")
            if self._fork_busy:
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(409, "fork_busy", message="货叉动作未完成，禁止体感控车")
            if self._gyro_require_avoid and not self._avoid_enabled:
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(409, "avoid_disabled", message="实车体感控制要求避障处于开启状态，请先开启避障")

            # 实时核验车端急停/电机/手动模式/避障状态
            try:
                state = await self._jarvis.get_state(max_age_s=0.0 if start else 0.4)
            except JarvisError as e:
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(502, str(e))

            # await 返回后二次复核会话与现场锁（杜绝 await 期间看门狗超时、语音 STOP 或强抢锁导致会话复活复动）
            if sid in self._vector_closed_set:
                return OpResult(data={"trans": 0, "rot": 0, "ignored": "stale_session", "watchdogMs": self._gyro_watchdog_ms})
            if not self._sessions.has_site(client_id):
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(403, "no_site")
            if not start and (sid != self._vector_session_id or client_id != self._vector_client_id):
                return OpResult(data={"trans": 0, "rot": 0, "ignored": "session_inactive", "watchdogMs": self._gyro_watchdog_ms})

            if isinstance(state, dict) and (state.get("alarm") == "estop" or state.get("motor") in (False, 0)):
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(409, "estop", message="车端处于急停或电机失能状态，禁止体感控车")
            if is_manual_mode(state):
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(409, MANUAL_MODE_ERROR, message=MANUAL_MODE_MESSAGE)
            if self._gyro_require_avoid and isinstance(state, dict) and state.get("safe") in (False, 0):
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(409, "avoid_disabled", message="车端安全避障已关闭，禁止实车体感控车")

            # 服务端独立硬限幅
            max_t = self._gyro_max_trans
            max_r = self._gyro_max_rot
            trans_out = max(-max_t, min(max_t, int(round(trans_val))))
            rot_out = max(-max_r, min(max_r, int(round(rot_val))))
            if not self._gyro_allow_spin and trans_out == 0 and rot_out != 0:
                rot_out = 0

            self._vector_session_id = sid
            self._vector_client_id = client_id
            self._vector_last_seq = seq

            was_moving = self._watchdog.is_moving()

            # 回到死区（0, 0）：若当前在运动则立即刹停，但保持会话开启以便继续倾角恢复行驶
            if trans_out == 0 and rot_out == 0:
                if was_moving:
                    try:
                        await self._watchdog.stop(False, notify_external=False)
                    except (JarvisError, Exception) as e:
                        return _fail(502, str(e) or "stop failed")
                    self._emit()
                return OpResult(data={"trans": 0, "rot": 0, "stopped": True, "watchdogMs": self._gyro_watchdog_ms})

            try:
                await self._watchdog.drive(trans_out, rot_out, timeout_ms=self._gyro_watchdog_ms)
            except JarvisError as e:
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(502, str(e))
            except Exception as e:
                self._close_vector_session(sid)
                await self._stop_moving_quietly()
                self._emit()
                return _fail(502, str(e) or "drive failed")
            if not was_moving:
                self._emit()
            return OpResult(data={"trans": trans_out, "rot": rot_out, "watchdogMs": self._gyro_watchdog_ms})

    async def drive_stop(self, client_id: str, *, session_id: str | None = None, auto_localize=None) -> OpResult:
        async with self._lock:
            if not self._sessions.has_site(client_id):
                if session_id:
                    self._close_vector_session(session_id)
                return _fail(403, "no_site")
            # 迟到的旧会话 stop 不得误停或污染已建立的新体感会话
            if session_id and self._vector_session_id and session_id != self._vector_session_id:
                self._close_vector_session(session_id)
                return OpResult(data={"ignored": "stale_session"})
            self._close_vector_session(session_id)
            # 页面卸载（ControlView / HmiManual / MappingView）或体感握手拒收后可能自动调用 drive_stop 做点动兜底；
            # 自动标定/自动定位/货叉/任务流运行中且并非点动行驶态时，禁止误发 /api/control/stop 导致意外中止
            if not self._watchdog.is_moving():
                if self._calibration_busy():
                    print(
                        f"[forkai-core] 忽略标定运行期间的非点动 drive_stop (client={client_id})",
                        flush=True,
                    )
                    return OpResult(data={"ignored": "calibration_running"})
                if auto_localize is not None and getattr(auto_localize, "is_busy", False):
                    print(
                        f"[forkai-core] 忽略自动定位运行期间的非点动 drive_stop (client={client_id})",
                        flush=True,
                    )
                    return OpResult(data={"ignored": "auto_localize_busy"})
                if session_id and self._fork_busy:
                    print(
                        f"[forkai-core] 忽略货叉动作期间的非点动体感 drive_stop (client={client_id})",
                        flush=True,
                    )
                    return OpResult(data={"ignored": "fork_busy"})
                if session_id and self._flow is not None and self._flow.is_busy():
                    print(
                        f"[forkai-core] 忽略任务流运行期间的非点动体感 drive_stop (client={client_id})",
                        flush=True,
                    )
                    return OpResult(data={"ignored": "flow_running"})
            print(
                f"[forkai-core] drive_stop -> jarvis stop (client={client_id}, moving={self._watchdog.is_moving()})",
                flush=True,
            )
            try:
                await self._watchdog.stop(False, notify_external=False)
            except (JarvisError, Exception) as e:
                return _fail(502, str(e) or "stop failed")
            if not self._avoid_enabled:
                try:
                    await self._apply_safe(True)
                except JarvisError as e:
                    return _fail(502, str(e))
            self._emit()
            return OpResult()

    async def set_avoid(self, client_id: str, enabled: bool, confirm: bool) -> OpResult:
        async with self._lock:
            if not self._sessions.has_site(client_id):
                return _fail(403, "no_site")
            if self._calibration_busy():
                return _fail(409, "calibration_running", message="自动标定运行中，禁止修改避障开关")
            try:
                moving = await self._chassis_moving()
            except JarvisError as e:
                return _fail(502, str(e))
            if moving:
                return _fail(409, "robot_moving")
            if not enabled and not confirm:
                return _fail(400, "confirm_required")
            try:
                await self._apply_safe(bool(enabled))
            except JarvisError as e:
                return _fail(502, str(e))
            if not enabled:
                self._avoid_holder = client_id
                self._avoid_deadline = now_ms() + self._restore_ms
            self._emit()
            return OpResult()

    async def fork(self, client_id: str, axis: str, mode: str, delta=None, pos=None, confirm: bool = False) -> OpResult:
        async with self._lock:
            if not self._sessions.has_site(client_id):
                return _fail(403, "no_site")
            if self._calibration_busy():
                return _fail(409, "calibration_running", message="自动标定运行中，禁止手动控制货叉")
            if self._estop_latched:
                return _fail(409, "estop")
            if self._fork_busy:
                return _fail(409, "fork_busy")
            try:
                moving = await self._chassis_moving()
                state = await self._jarvis.get_state()
            except JarvisError as e:
                return _fail(502, str(e))
            if moving:
                return _fail(409, "chassis_moving")
            if is_manual_mode(state):
                return _fail(409, MANUAL_MODE_ERROR, message=MANUAL_MODE_MESSAGE)
            info = state.get("fork_info") if isinstance(state, dict) else None
            if not isinstance(info, dict):
                info = {}
            if axis == "lift":
                current = info.get("fork_height")
                current = int(current) if isinstance(current, (int, float)) else 0
                lo, hi = resolve_fork_lift_limits(self._cfg, info)
                step = self._lift_step
                wait, tol = self._lift_wait, self._lift_tol
            elif axis == "extend":
                if "fork_cur_dis" not in info:
                    return _fail(400, "not_supported")
                current = int(info.get("fork_cur_dis") or 0)
                reported = info.get("fork_max_dis")
                cap = int(reported) if isinstance(reported, (int, float)) else self._ext_max
                lo, hi = self._ext_min, min(self._ext_max, cap)
                step = self._ext_step
                wait, tol = self._ext_wait, self._ext_tol
            else:
                return _fail(400, "invalid_params")
            if mode == "step":
                try:
                    delta_i = int(delta)
                except (TypeError, ValueError):
                    return _fail(400, "invalid_params")
                if delta_i == 0:
                    return _fail(400, "invalid_params")
                target = current + delta_i
            elif mode == "target":
                try:
                    target = int(pos)
                except (TypeError, ValueError):
                    return _fail(400, "invalid_params")
            else:
                return _fail(400, "invalid_params")
            target = max(lo, min(hi, target))
            if abs(target - current) > self._confirm_threshold and not confirm:
                return _fail(400, "confirm_required", current=current, target=target)
            if target == current:
                return OpResult(data={"current": current, "target": target, "busy": False})
            route = (
                build_fork_route(target, wait, tol, prefix="console")
                if axis == "lift"
                else build_fork_extend_route(target, wait, tol)
            )
            try:
                res = await self._jarvis.start_route(route)
            except JarvisError as e:
                return _fail(502, str(e))
            if isinstance(res, dict) and res.get("succeed") is False:
                return _fail(502, str(res.get("error") or "route rejected"))
            self._fork_gen += 1
            gen = self._fork_gen
            self._fork_busy = True
            self._emit()
            asyncio.create_task(self._poll_fork(gen, axis, target, tol, wait))
            return OpResult(data={"current": current, "target": target, "busy": True})

    async def _poll_fork(self, gen: int, axis: str, target: int, tol: int, wait_s: int) -> None:
        key = "fork_height" if axis == "lift" else "fork_cur_dis"
        deadline = time.monotonic() + max(1, int(wait_s))
        try:
            while time.monotonic() < deadline:
                await asyncio.sleep(0.5)
                if gen != self._fork_gen:
                    return
                try:
                    state = await self._jarvis.get_state()
                except Exception:
                    continue
                info = state.get("fork_info") if isinstance(state, dict) else None
                cur = (info or {}).get(key) if isinstance(info, dict) else None
                if isinstance(cur, (int, float)) and abs(float(cur) - target) <= tol:
                    break
        finally:
            async with self._lock:
                if gen == self._fork_gen:
                    self._fork_busy = False
                    self._emit()

    async def soft_stop(self, _client_id: str) -> OpResult:
        if self._calibration_busy():
            try:
                await self._calibration.stop("console_stop")
            except Exception as e:
                print(f"[forkai-core] 软停取消自动标定失败: {e}", flush=True)
        async with self._lock:
            err = await self._halt_motion(restore_avoid=True)
            self._emit()
            if err:
                return _fail(502, err)
            return OpResult()

    async def estop(self, client_id: str) -> OpResult:
        if self._calibration_busy():
            try:
                await self._calibration.stop("console_estop")
            except Exception as e:
                print(f"[forkai-core] 软件急停取消自动标定失败: {e}", flush=True)
        async with self._lock:
            self._estop_latched = True
            err = await self._halt_motion(restore_avoid=True)
            if self._flow is not None and self._flow.is_busy():
                try:
                    await self._flow.cancel()
                except Exception as e:
                    print(f"[forkai-core] 急停取消任务流失败: {e}", flush=True)
            try:
                res = await self._jarvis.control("motor", {"flag": False})
                if isinstance(res, dict) and res.get("succeed") is False:
                    err = err or str(res.get("error") or "motor off failed")
            except JarvisError as e:
                err = err or str(e)
            self._bus.broadcast("console_estop", {"by": client_id})
            self._emit()
            if err:
                return _fail(502, err)
            return OpResult()

    async def estop_release(self, client_id: str, confirm: bool) -> OpResult:
        async with self._lock:
            if not self._sessions.has_site(client_id):
                return _fail(403, "no_site")
            if not confirm:
                return _fail(400, "confirm_required")
            try:
                res = await self._jarvis.control("motor", {"flag": True})
            except JarvisError as e:
                return _fail(502, str(e))
            if isinstance(res, dict) and res.get("succeed") is False:
                return _fail(502, str(res.get("error") or "motor on failed"))
            self._estop_latched = False
            self._emit()
            return OpResult()

    async def _halt_motion(self, restore_avoid: bool) -> str | None:
        err = None
        self._close_vector_session()
        self._fork_gen += 1
        self._fork_busy = False
        try:
            await self._watchdog.stop(False)
        except Exception as e:
            err = str(e) or "stop failed"
        if restore_avoid and not self._avoid_enabled:
            try:
                await self._apply_safe(True)
            except Exception as e:
                err = err or str(e)
        return err
