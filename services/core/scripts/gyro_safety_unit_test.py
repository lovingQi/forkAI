#!/usr/bin/env python3
"""陀螺仪实车控车与 MotionWatchdog 故障注入/并发安全单元测试（E1，无需外部服务）。

覆盖：
1. 看门狗超时时 jarvis.control("stop") 首次失败：_moving 保持 True、向量会话即时关闭、200ms 自动重试成功停机；
2. drive_vector 在 await get_state() 期间看门狗超时触发：唤醒后复核 _vector_closed_set，返回 stale_session 且绝不复动；
3. 外部 stop（语音 STOP / /api/control/stop）经 on_any_stop 立即失效当前向量会话；
4. 死区 (0, 0) 停机传 notify_external=False，不关闭会话且允许继续行驶。

用法（services/core 目录下）：.venv/bin/python scripts/gyro_safety_unit_test.py
"""
import asyncio
import sys
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.console.controller import ConsoleController
from app.safety.watchdog import MotionWatchdog


class _DummyBus:
    def __init__(self):
        self.events = []

    def broadcast(self, typ, payload):
        self.events.append((typ, payload))


class _DummySessions:
    def __init__(self, holder="c1"):
        self.holder = holder

    def has_site(self, cid):
        return cid == self.holder

    def get_site_holder(self):
        return self.holder

    def remote_force_allowed(self):
        return True


class _FakeJarvis:
    def __init__(self):
        self.calls = []
        self.stop_fail_times = 0
        self.state_delay_s = 0.0
        self.last_fork_info = None

    async def get_state(self, max_age_s: float = 0.0):
        if self.state_delay_s > 0:
            await asyncio.sleep(self.state_delay_s)
        return {"alarm": "normal", "motor": True, "auto_mode": True, "safe": True, "vel": "0,0,0"}

    async def control(self, action: str, payload=None):
        self.calls.append((action, payload))
        if action == "stop" and self.stop_fail_times > 0:
            self.stop_fail_times -= 1
            raise RuntimeError("injected transient stop failure")
        return {"succeed": True}


RESULTS = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[GYRO-UNIT] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


async def test_watchdog_stop_retry_and_session_invalidation() -> None:
    jarvis = _FakeJarvis()
    bus = _DummyBus()
    sessions = _DummySessions("c1")
    holder = {"console": None}

    wd = MotionWatchdog(
        jarvis,
        2000,
        1000,
        500,
        on_stop=lambda: bus.broadcast("watchdog_stop", {}),
        on_any_stop=lambda from_wd: holder["console"].on_external_stop(from_watchdog=from_wd),
    )
    cfg = {
        "console": {
            "gyro": {
                "heartbeatMs": 100,
                "watchdogMs": 200,
                "maxTrans": 400,
                "maxRot": 50,
                "requireAvoid": True,
                "allowSpinInPlace": True,
            }
        }
    }
    ctrl = ConsoleController(cfg, sessions, jarvis, wd, bus, flow_engine=None)
    holder["console"] = ctrl

    jarvis.stop_fail_times = 1
    r1 = await ctrl.drive_vector("c1", 200, 10, start=True, session_id="s_retry", seq=1)
    assert r1.ok and wd.is_moving()

    # 等待首次看门狗超时（200ms，stop 注入失败）+ 重试（+200ms，第二次成功）
    await asyncio.sleep(0.26)
    still_moving_after_fail = wd.is_moving()
    # 会话应已在首次超时瞬间失效，禁止复动
    r_mid = await ctrl.drive_vector("c1", 200, 0, start=False, session_id="s_retry", seq=2)
    await asyncio.sleep(0.30)
    stopped_after_retry = not wd.is_moving()
    stop_calls = [c for c in jarvis.calls if c[0] == "stop"]
    check(
        "1.看门狗 stop 首次失败保留 moving 状态、立即失效会话并自动重试停机",
        still_moving_after_fail
        and r_mid.data.get("ignored") == "stale_session"
        and stopped_after_retry
        and len(stop_calls) >= 2,
        f"still_moving={still_moving_after_fail} mid={r_mid.data} stopped={stopped_after_retry} stops={len(stop_calls)}",
    )


async def test_await_get_state_race_cannot_revive_session() -> None:
    jarvis = _FakeJarvis()
    bus = _DummyBus()
    sessions = _DummySessions("c1")
    holder = {"console": None}

    wd = MotionWatchdog(
        jarvis,
        2000,
        1000,
        500,
        on_stop=lambda: bus.broadcast("watchdog_stop", {}),
        on_any_stop=lambda from_wd: holder["console"].on_external_stop(from_watchdog=from_wd),
    )
    cfg = {"console": {"gyro": {"watchdogMs": 200, "maxTrans": 400, "maxRot": 50}}}
    ctrl = ConsoleController(cfg, sessions, jarvis, wd, bus, flow_engine=None)
    holder["console"] = ctrl

    await ctrl.drive_vector("c1", 200, 0, start=True, session_id="s_race", seq=1)
    drive_count_before = sum(1 for a, _ in jarvis.calls if a == "drive")

    # 模拟下一次 drive_vector 在 get_state() 上耗时 320ms，期间 200ms 看门狗触发
    jarvis.state_delay_s = 0.32
    r_race = await ctrl.drive_vector("c1", 250, 0, start=False, session_id="s_race", seq=2)
    jarvis.state_delay_s = 0.0
    await asyncio.sleep(0.05)

    drive_count_after = sum(1 for a, _ in jarvis.calls if a == "drive")
    check(
        "2.await get_state 期间看门狗触发时 drive_vector 返回 stale_session 且绝不复动",
        r_race.ok
        and r_race.data.get("ignored") == "stale_session"
        and drive_count_after == drive_count_before
        and not wd.is_moving(),
        f"race={r_race.data} drives={drive_count_before}->{drive_count_after} moving={wd.is_moving()}",
    )


async def test_deadzone_stop_keeps_session_while_external_stop_closes_it() -> None:
    jarvis = _FakeJarvis()
    bus = _DummyBus()
    sessions = _DummySessions("c1")
    holder = {"console": None}

    wd = MotionWatchdog(
        jarvis,
        2000,
        1000,
        500,
        on_stop=lambda: bus.broadcast("watchdog_stop", {}),
        on_any_stop=lambda from_wd: holder["console"].on_external_stop(from_watchdog=from_wd),
    )
    cfg = {"console": {"gyro": {"watchdogMs": 600, "maxTrans": 400, "maxRot": 50}}}
    ctrl = ConsoleController(cfg, sessions, jarvis, wd, bus, flow_engine=None)
    holder["console"] = ctrl

    await ctrl.drive_vector("c1", 180, 0, start=True, session_id="s_dz", seq=1)
    r_dz = await ctrl.drive_vector("c1", 0, 0, start=False, session_id="s_dz", seq=2)
    r_resume = await ctrl.drive_vector("c1", 150, 0, start=False, session_id="s_dz", seq=3)
    # 模拟语音 STOP / /api/control/stop 调用 watchdog.stop(False)
    await wd.stop(False)
    r_after_ext = await ctrl.drive_vector("c1", 150, 0, start=False, session_id="s_dz", seq=4)
    check(
        "3.死区停机保持会话可续跑，外部 watchdog.stop 立即关闭会话防复动",
        r_dz.data.get("stopped") is True
        and r_resume.data.get("trans") == 150
        and not r_resume.data.get("ignored")
        and r_after_ext.data.get("ignored") == "stale_session"
        and not wd.is_moving(),
        f"dz={r_dz.data} resume={r_resume.data} after_ext={r_after_ext.data}",
    )


async def main() -> int:
    await test_watchdog_stop_retry_and_session_invalidation()
    await test_await_get_state_race_cannot_revive_session()
    await test_deadzone_stop_keeps_session_while_external_stop_closes_it()
    fails = [n for n, ok in RESULTS if not ok]
    print(
        f"[GYRO-UNIT] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
        + (f"，失败: {fails}" if fails else "，全部通过 ====="),
        flush=True,
    )
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
