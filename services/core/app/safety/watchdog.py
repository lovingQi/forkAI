"""MotionWatchdog：无指令自动停（asyncio.TimerHandle + asyncio.Lock 串行保护）。

真车点动口径（实测）：body.speed 恒定；线速度在 trans（mm/s）；转向在 rot。
self.speed 保存的是 trans 幅度（配置 speed.default/max/step），不是 jarvis body.speed。
- drive 后重置定时器；支持按次指定 timeout_ms（如陀螺仪 600ms，按键/语音默认 2000ms）。
- drive 与 stop 经同一 asyncio.Lock 串行化，并用单调代次号防止过期超时回调误停或乱序复动。
- stop 仅在 jarvis control("stop") 确认成功后置 _moving=False；看门狗触发但 stop 失败时自动短间隔重试。
- on_any_stop 回调覆盖全部外部停机（含语音 STOP、/api/control/stop 与看门狗超时），确保即时关闭陀螺仪向量会话。
"""
import asyncio
import math

_WATCHDOG_RETRY_S = 0.2
_WATCHDOG_MAX_RETRIES = 10


class MotionWatchdog:
    def __init__(
        self,
        jarvis,
        watchdog_ms: int,
        max_speed: int,
        default_speed: int,
        on_stop=None,
        *,
        on_any_stop=None,
        step: int = 100,
        control_speed: int = 50,
        rot_mag: int = 50,
    ):
        self._jarvis = jarvis
        self._watchdog_ms = watchdog_ms
        self._max_speed = max_speed
        self._step = max(1, int(step))
        self._control_speed = int(control_speed)
        self._rot_mag = int(rot_mag)
        self._on_stop = on_stop
        self._on_any_stop = on_any_stop
        # trans 幅度（mm/s），语音「加速/减速」调此值
        self.speed = default_speed
        self._timer: asyncio.TimerHandle | None = None
        self._retry_timer: asyncio.TimerHandle | None = None
        self._moving = False
        self._gen = 0
        self._lock = asyncio.Lock()

    @property
    def control_speed(self) -> int:
        return self._control_speed

    @property
    def rot_mag(self) -> int:
        return self._rot_mag

    def set_speed(self, v) -> None:
        # JS Math.round（半进一）；下限取 step，上限 max
        lo = self._step
        self.speed = max(lo, min(self._max_speed, int(math.floor(float(v) + 0.5))))

    def bump_speed(self, delta: int) -> None:
        self.set_speed(self.speed + delta)

    async def drive(self, trans: int, rot: int, *, timeout_ms: int | None = None) -> None:
        async with self._lock:
            self._clear_timers()
            self._gen += 1
            gen = self._gen
            res = await self._jarvis.control(
                "drive",
                {"trans": int(trans), "rot": int(rot), "speed": self._control_speed},
            )
            if isinstance(res, dict) and res.get("succeed") is False:
                raise RuntimeError(str(res.get("error") or "jarvis drive rejected"))
            self._moving = True
            self._reset_timer(timeout_ms, gen)

    async def stop(
        self,
        from_watchdog: bool = False,
        *,
        notify_external: bool = True,
        expected_gen: int | None = None,
    ) -> None:
        async with self._lock:
            if expected_gen is not None and expected_gen != self._gen:
                return
            self._clear_timers()
            self._gen += 1
            if notify_external and self._on_any_stop:
                try:
                    self._on_any_stop(bool(from_watchdog))
                except Exception:
                    pass
            res = await self._jarvis.control("stop")
            if isinstance(res, dict) and res.get("succeed") is False:
                raise RuntimeError(str(res.get("error") or "jarvis stop rejected"))
            self._moving = False
            if from_watchdog and self._on_stop:
                self._on_stop()

    def _reset_timer(self, timeout_ms: int | None, gen: int) -> None:
        self._clear_timers()
        loop = asyncio.get_running_loop()
        delay_ms = self._watchdog_ms if timeout_ms is None else max(100, int(timeout_ms))
        self._timer = loop.call_later(delay_ms / 1000.0, self._on_timeout, gen)

    def _on_timeout(self, gen: int) -> None:
        self._timer = None
        if gen != self._gen:
            return
        # 立即先失效外部向量会话（不等 HTTP stop 往返，杜绝 await 窗口复活）
        if self._on_any_stop:
            try:
                self._on_any_stop(True)
            except Exception:
                pass
        asyncio.ensure_future(self._stop_safely(gen, attempt=0))

    async def _stop_safely(self, expected_gen: int, attempt: int = 0) -> None:
        try:
            await self.stop(True, notify_external=True, expected_gen=expected_gen)
        except Exception as exc:
            print(f"[forkai-core] 看门狗停车失败(attempt={attempt + 1}): {exc}", flush=True)
            if attempt == 0 and self._on_stop:
                try:
                    self._on_stop()
                except Exception:
                    pass
            if self._moving and attempt + 1 < _WATCHDOG_MAX_RETRIES:
                retry_gen = self._gen
                loop = asyncio.get_running_loop()
                self._retry_timer = loop.call_later(
                    _WATCHDOG_RETRY_S,
                    lambda: asyncio.ensure_future(self._stop_safely(retry_gen, attempt + 1)),
                )

    def _clear_timers(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._retry_timer is not None:
            self._retry_timer.cancel()
            self._retry_timer = None

    def is_moving(self) -> bool:
        return self._moving
