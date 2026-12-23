#!/usr/bin/env python3
"""手自动模式解析与全链路拦截单元测试（无需启动外部服务）。"""
import asyncio
import sys
import tempfile
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

from app.console.controller import ConsoleController
from app.executor import IntentExecutor
from app.faults import explain_current_faults
from app.jarvis.auto_mode import (
    MANUAL_MODE_ERROR,
    MANUAL_MODE_MESSAGE,
    check_manual_mode,
    is_manual_mode,
    resolve_auto_mode,
)
from app.speak import render
from app.taskflow.engine import FlowEngine, FlowManualModeError
from app.taskflow.store import FlowStore


class DummyBus:
    def __init__(self):
        self.events = []

    def broadcast(self, kind, payload):
        self.events.append((kind, payload))


class FakeSessions:
    def __init__(self, has_site=True):
        self._has = has_site

    def has_site(self, _cid):
        return self._has

    def get_site_holder(self):
        return "c1" if self._has else None

    def remote_force_allowed(self):
        return True

    def is_wake_armed(self, _cid):
        return True

    def clear_wake_arm(self):
        pass


class FakeWatchdog:
    def __init__(self):
        self.speed = 500
        self.rot_mag = 100
        self.drives = []
        self.stops = 0

    def is_moving(self):
        return False

    async def drive(self, trans, rot):
        self.drives.append((trans, rot))

    async def stop(self, _flag=False):
        self.stops += 1


class FakeJarvis:
    def __init__(self, state=None):
        self.state = state if state is not None else {"robot_type": "flt", "fork_info": {"auto_mode": True, "fork_height": 100}}
        self.last_fork_info = self.state.get("fork_info")
        self.routes = []
        self.controls = []

    async def get_state(self, max_age_s: float = 0.0):
        return dict(self.state)

    async def start_route(self, route):
        self.routes.append(route)
        return {"succeed": True}

    async def control(self, action, payload=None):
        self.controls.append((action, payload))
        return {"succeed": True}

    async def path_point_names(self):
        return ["p1", "p2"]

    async def dock_names(self):
        return ["dock1"]

    async def path_point_poses(self):
        return {"p1": (0.0, 0.0, 0.0), "p2": (1000.0, 0.0, 0.0)}


def test_resolve_auto_mode():
    # 1. 新协议 fork_info.auto_mode 优先
    assert resolve_auto_mode({"fork_info": {"auto_mode": True}}) is True
    assert resolve_auto_mode({"fork_info": {"auto_mode": False}}) is False
    assert is_manual_mode({"fork_info": {"auto_mode": False}}) is True
    assert is_manual_mode({"fork_info": {"auto_mode": True}}) is False

    # 2. 新协议优先于旧 input[22]
    inp_manual = [0] * 32
    inp_manual[22] = 1
    assert resolve_auto_mode({"robot_type": "flt", "fork_info": {"auto_mode": True}, "input": inp_manual}) is True

    # 3. 老车端兜底 input[22]（0=自动，1=手动）
    inp_auto = [0] * 32
    assert resolve_auto_mode({"robot_type": "flt", "fork_info": {"fork_height": 88}, "input": inp_auto}) is True
    assert resolve_auto_mode({"robot_type": "flt", "fork_info": {"fork_height": 88}, "input": inp_manual}) is False
    assert is_manual_mode({"robot_type": "forklift", "input": inp_manual}) is True

    # 4. 离线/未知/非叉车不误判
    assert resolve_auto_mode(None) is None
    assert resolve_auto_mode({}) is None
    assert resolve_auto_mode({"robot_type": "amr", "input": inp_manual}) is None
    assert is_manual_mode({}) is False


async def test_flow_engine_gates():
    cfg = {"taskflow": {"poll_ms": 20, "node_timeout_s": 5}}
    with tempfile.TemporaryDirectory() as td:
        store = FlowStore(Path(td))
        fid = await store.create(
            {
                "name": "测试流",
                "nodes": [
                    {"id": "n1", "type": "head", "params": {"angle": 90}},
                    {"id": "n2", "type": "head", "params": {"angle": 0}},
                ],
                "edges": [{"from": "n1", "to": "n2", "on": "fail"}],
            }
        )
        bus = DummyBus()
        jarvis = FakeJarvis({"robot_type": "flt", "fork_info": {"auto_mode": False}, "alarm": "normal", "battery": 80})
        engine = FlowEngine(cfg, store, jarvis, bus)

        # 手动模式下 start / start_inline 直接抛 FlowManualModeError
        try:
            await engine.start(fid)
            raise AssertionError("start should reject manual mode")
        except FlowManualModeError:
            pass
        assert len(jarvis.routes) == 0

        try:
            await engine.start_inline(
                {"id": "inline1", "name": "内联", "nodes": [{"id": "n1", "type": "head", "params": {"angle": 90}}], "edges": []}
            )
            raise AssertionError("start_inline should reject manual mode")
        except FlowManualModeError:
            pass

        # 自动模式启动后，运行中切入手动模式 -> 立刻中止并报 FORKAI_MANUAL_MODE，绝不沿 fail 边进 n2
        jarvis.state = {
            "robot_type": "flt",
            "fork_info": {"auto_mode": True},
            "alarm": "normal",
            "battery": 80,
            "pose": "0,0,0",
            "current_routes": {"routes": "TEMP_DEFAULT"},
        }
        await engine.start(fid)
        await asyncio.sleep(0.05)
        jarvis.state["fork_info"]["auto_mode"] = False
        for _ in range(50):
            if not engine.is_busy():
                break
            await asyncio.sleep(0.02)
        st = engine.status()
        assert st["flowStatus"] == "failed", st
        assert st["lastFailure"]["code"] == "FORKAI_MANUAL_MODE", st
        assert st["nodeStates"]["n1"] == "failed", st
        assert st["nodeStates"]["n2"] == "skipped", st
        assert any(a == "stop" for a, _ in jarvis.controls)

        # 暂停态切手动后再 resume -> 拒绝
        jarvis.state["fork_info"]["auto_mode"] = True
        await engine.start(fid)
        await asyncio.sleep(0.04)
        assert await engine.pause() is True
        jarvis.state["fork_info"]["auto_mode"] = False
        try:
            await engine.resume()
            raise AssertionError("resume should reject manual mode")
        except FlowManualModeError:
            pass
        await engine.cancel()


async def test_console_and_executor_gates():
    cfg = {
        "speed": {"step": 100},
        "fork": {"min_pos": 75, "max_pos": 210, "wait": 5, "tolerance": 20, "confirm_threshold": 100},
        "console": {"drive": {"minTrans": 100, "defaultTrans": 500, "maxTrans": 1000, "stepTrans": 50, "unsafeMaxTrans": 300}},
        "wakeWords": ["你好玖物"],
    }
    bus = DummyBus()
    sessions = FakeSessions(has_site=True)
    wd = FakeWatchdog()
    jarvis = FakeJarvis(
        {
            "robot_type": "flt",
            "alarm": "normal",
            "motor": True,
            "battery": 85,
            "vel": "0,0,0",
            "fork_info": {"auto_mode": False, "fork_height": 100, "fork_down": 75, "fork_up": 210},
        }
    )

    with tempfile.TemporaryDirectory() as td:
        store = FlowStore(Path(td))
        await store.create(
            {"name": "取货流程", "nodes": [{"id": "n1", "type": "head", "params": {"angle": 90}}], "edges": []}
        )
        engine = FlowEngine({"taskflow": {"poll_ms": 50}}, store, jarvis, bus)
        ctrl = ConsoleController(cfg, sessions, jarvis, wd, bus, engine)

        # Console drive(start=True/False) & fork 拦截，stop 放行
        r1 = await ctrl.drive("c1", "fwd", 300, start=True)
        assert not r1.ok and r1.status == 409 and r1.error == MANUAL_MODE_ERROR and r1.data.get("message") == MANUAL_MODE_MESSAGE
        r2 = await ctrl.drive("c1", "fwd", 300, start=False)
        assert not r2.ok and r2.status == 409 and r2.error == MANUAL_MODE_ERROR
        r3 = await ctrl.fork("c1", "lift", "step", delta=50)
        assert not r3.ok and r3.status == 409 and r3.error == MANUAL_MODE_ERROR
        assert len(wd.drives) == 0
        assert (await ctrl.soft_stop("c1")).ok is True

        # Executor 语音运动/货叉/任务/导航/任务流均拦，STOP 与 QUERY 放行
        ex = IntentExecutor(cfg, sessions, jarvis, wd)
        ex.set_flow_engine(engine)
        ex.set_flow_store(store)
        ctx = {"client_id": "c1", "channel": "cabin", "wake_ok": True, "text": ""}

        for intent in (
            {"name": "MOVE_FWD", "slots": {}},
            {"name": "FORK_LIFT_UP", "slots": {}},
            {"name": "TASK_CHARGE", "slots": {}},
            {"name": "GOTO_GOAL", "slots": {"goal": "p1"}},
            {"name": "FLOW_START", "slots": {"name": "取货流程"}},
        ):
            res = await ex.handle(intent, ctx)
            assert res["ok"] is False and res.get("error_code") == "manual_mode" and res.get("utterance_key") == "fail_manual_mode", (intent, res)

        assert render("fail_manual_mode") == "当前车辆处于手动模式，请先切换为自动模式"

        res_stop = await ex.handle({"name": "STOP", "slots": {}}, ctx)
        assert res_stop["ok"] is True

        res_bat = await ex.handle({"name": "QUERY_BATTERY", "slots": {}}, ctx)
        assert res_bat["ok"] is True and res_bat["utterance_params"]["n"] == 85

        res_exp = await ex.handle({"name": "QUERY_ALARM_EXPLAIN", "slots": {}}, ctx)
        assert res_exp["ok"] is True and "手动模式" in res_exp["utterance_params"]["explain"]
        assert "手动模式" in explain_current_faults(jarvis.state)
        assert await check_manual_mode(jarvis) is True


async def main():
    test_resolve_auto_mode()
    await test_flow_engine_gates()
    await test_console_and_executor_gates()
    print("OK manual_mode_test: all assertions passed")


if __name__ == "__main__":
    asyncio.run(main())
