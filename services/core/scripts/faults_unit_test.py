#!/usr/bin/env python3
"""故障知识库与 FlowEngine 急停/停机/基线边界离线单元测试（零外部依赖）。

用法（services/core 或仓库根目录）：
  services/core/.venv/bin/python services/core/scripts/faults_unit_test.py
"""
import asyncio
import sys
import tempfile
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.executor import IntentExecutor  # noqa: E402
from app.faults import describe_code, explain_current_faults, get_catalog, summarize_alarm_text  # noqa: E402
from app.taskflow.engine import FlowEngine  # noqa: E402

RESULTS: list[tuple[str, bool]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond)))
    print(f"[FAULT-UNIT] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


class DummyBus:
    def __init__(self):
        self.events = []

    def broadcast(self, typ: str, payload: dict) -> None:
        self.events.append((typ, payload))


class DummyStore:
    def __init__(self, tmpdir: Path):
        self.dir = tmpdir
        self.flows: dict[str, dict] = {}

    async def get(self, fid: str):
        return self.flows.get(fid)


class DummySessions:
    def has_site(self, _cid: str) -> bool:
        return True

    def is_wake_armed(self, _cid: str) -> bool:
        return True

    def clear_wake_arm(self) -> None:
        pass


class DummyWatchdog:
    def __init__(self, jarvis):
        self._jarvis = jarvis
        self.stopped = 0

    async def stop(self, _announce: bool = False) -> None:
        self.stopped += 1
        await self._jarvis.control("stop")


class FakeJarvis:
    """可编程内存车端，用于覆盖老车端、急停、基线异常、无 seq、语音 STOP 等边界。"""

    def __init__(self):
        self.state = {
            "alarm": "normal",
            "truck_state": "none",
            "battery": 85,
            "pose": "0,0,0",
            "fork_info": {"fork_height": 150},
            "charing": False,
            "current_routes": {"routes": "TEMP_DEFAULT", "key": "a", "id": "", "status": "running"},
        }
        self.omit_faults = False
        self.fail_first_get_state = False
        self.get_state_calls = 0
        self.routes_started: list[str] = []
        self.controls: list[tuple[str, dict | None]] = []
        self.on_start_route = None
        self.on_get_state = None
        self.reject_start_route = False

    async def path_point_names(self):
        return ["p1", "p2"]

    async def path_point_poses(self):
        return {"p1": (0.0, 0.0), "p2": (5000.0, 0.0)}

    async def get_state(self):
        self.get_state_calls += 1
        if self.fail_first_get_state and self.get_state_calls == 1:
            raise RuntimeError("transient timeout")
        if self.on_get_state:
            self.on_get_state(self)
        st = dict(self.state)
        if self.omit_faults:
            st.pop("faults", None)
        return st

    async def start_route(self, route: dict):
        if self.reject_start_route:
            return {"succeed": False, "error": "rejected"}
        self.routes_started.append(route["name"])
        self.state["current_routes"] = {"routes": route["name"], "key": "a", "id": "", "status": "running"}
        if self.on_start_route:
            self.on_start_route(self, route)
        return {"succeed": True}

    async def control(self, action: str, payload=None):
        self.controls.append((action, payload))
        if action == "stop":
            self.state["current_routes"] = {"routes": "TEMP_DEFAULT", "key": "a", "id": "", "status": "running"}
        return {"succeed": True}


async def run_flow_to_end(engine: FlowEngine, store: DummyStore, flow: dict, timeout: float = 5.0) -> dict:
    store.flows[flow["id"]] = flow
    await engine.start(flow["id"])
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        st = engine.status()
        if st["flowStatus"] in ("succeeded", "failed", "cancelled"):
            return st
        await asyncio.sleep(0.03)
    return engine.status()


async def main() -> int:
    # 1. 字典查找（精确、后缀回退、未知码）与语音口径一致性
    cat = get_catalog()
    d_exact = describe_code("ERROR1016")
    d_suffix = describe_code("ERROR0511-laser_back", detail="laser_back 初始化失败")
    d_unknown = describe_code("E9999", detail="Custom Board Fault", source="ucore", level=2)
    check(
        "1. 故障字典精确/后缀/未知码回退",
        len(cat) >= 100
        and d_exact["title"] == "相机无法识别到栈板"
        and d_suffix["code"] == "ERROR0511-laser_back"
        and "初始化失败" in d_suffix["title"]
        and d_unknown["category"] == "底层硬件"
        and d_unknown["severity"] == "fatal",
        f"count={len(cat)} suffix={d_suffix['title']} unk={d_unknown['category']}/{d_unknown['severity']}",
    )

    st_active = {
        "alarm": "normal",
        "faults": {"active": [{"code": "ERROR0502", "source": "runtime", "level": 2}], "task_error": None},
    }
    alarm_sum = summarize_alarm_text(st_active, {"normal": "正常", "estop": "急停"})
    exp_unacked = explain_current_faults(
        {"alarm": "normal", "faults": {"active": [], "task_error": None}},
        {"code": "ERROR1016", "title": "相机无法识别到栈板", "suggestion": "检查栈板"},
        failure_acked=False,
    )
    exp_acked = explain_current_faults(
        {"alarm": "normal", "faults": {"active": [], "task_error": None}},
        {"code": "ERROR1016", "title": "相机无法识别到栈板", "suggestion": "检查栈板"},
        failure_acked=True,
    )
    check(
        "2. QUERY_ALARM/STATUS 活跃故障统一口径 + ack 后不再重复旧失败",
        "主激光数据超时" in alarm_sum
        and "ERROR1016" in exp_unacked
        and exp_acked == "当前没有告警，车辆正常",
        f"sum={alarm_sum!r} acked={exp_acked!r}",
    )

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        cfg = {"taskflow": {"poll_ms": 20, "node_timeout_s": 5}}

        # 3. 老版车端（无 faults）急停中断 follow_back/get_pallet/wait/focklift(已到位)/drive：绝不判成功且绝不走 fail 边或推进 n2
        estop_ok = True
        estop_details = []
        for ntype, params in [
            ("follow_back", {"start_name": "p1", "target_name": "p2"}),
            ("get_pallet", {"lift_height": 90}),
            ("wait", {"time": -1}),
            ("focklift", {"pos": 150}),  # 当前叉高已是 150mm（物理量已满足）
            ("drive", {"duration_s": 0.6}),
        ]:
            j = FakeJarvis()
            j.omit_faults = True
            polls = {"n": 0}

            def _trigger_estop(jarvis, _p=polls):
                _p["n"] += 1
                if _p["n"] >= 2:
                    jarvis.state["alarm"] = "estop"
                    jarvis.state["current_routes"] = {"routes": "TEMP_DEFAULT", "key": "a", "id": "", "status": "running"}

            j.on_get_state = _trigger_estop
            store = DummyStore(tmp)
            bus = DummyBus()
            eng = FlowEngine(cfg, store, j, bus)
            flow = {
                "id": f"estop_{ntype}",
                "name": f"急停测试_{ntype}",
                "nodes": [
                    {"id": "n1", "type": ntype, "params": params},
                    {"id": "n2", "type": "head", "params": {"angle": 90}},
                ],
                "edges": [
                    {"from": "n1", "to": "n2", "on": "success"},
                    {"from": "n1", "to": "n2", "on": "fail"},
                ],
            }
            st = await run_flow_to_end(eng, store, flow)
            lf = st.get("lastFailure") or {}
            case_ok = (
                st["flowStatus"] == "failed"
                and st["nodeStates"].get("n1") == "failed"
                and st["nodeStates"].get("n2") == "skipped"
                and lf.get("code") == "FORKAI_ESTOP_ABORT"
                and len(j.routes_started) <= 1
            )
            estop_ok = estop_ok and case_ok
            estop_details.append(f"{ntype}:{st['flowStatus']}/{lf.get('code')}/n2={st['nodeStates'].get('n2')}")
        check("3. 老车端物理急停全节点阻断（含已到位 focklift/drive，禁走 fail 边）", estop_ok, " ".join(estop_details))

        # 4. 下发前基线采样失败 + 缺数值 seq 仍能捕获车端 task_error
        j4 = FakeJarvis()
        j4.fail_first_get_state = True

        def _on_start_4(jarvis, route):
            jarvis.state["current_routes"] = {"routes": "TEMP_DEFAULT", "key": "a", "id": "", "status": "running"}
            jarvis.state["faults"] = {
                "active": [],
                "task_error": {"code": "ERROR1016", "detail": "相机无法识别到栈板", "ts": "2026-12-02 15:00:00", "level": 2},
                "last_route_result": {"seq": 1, "routes": route["name"], "state": "FAIL"},
            }

        j4.on_start_route = _on_start_4
        store4 = DummyStore(tmp)
        eng4 = FlowEngine(cfg, store4, j4, DummyBus())
        st4 = await run_flow_to_end(
            eng4,
            store4,
            {"id": "base_fail", "name": "基线异常", "nodes": [{"id": "n1", "type": "get_pallet", "params": {}}], "edges": []},
        )
        lf4 = st4.get("lastFailure") or {}
        check(
            "4. 基线采样异常且无数值 seq 仍准确捕获 task_error",
            st4["flowStatus"] == "failed" and lf4.get("code") == "ERROR1016",
            f"status={st4['flowStatus']} code={lf4.get('code')}",
        )

        # 5. 基线无错 + 无数值 seq 仍捕获新错 + ERROR0702 运行态托盘错兜底归因
        j5 = FakeJarvis()
        j5.state["faults"] = {"active": [], "task_error": None, "last_route_result": None}

        def _on_start_5(jarvis, route):
            jarvis.state["current_routes"] = {"routes": "TEMP_DEFAULT", "key": "a", "id": "", "status": "running"}
            jarvis.state["faults"] = {
                "active": [{"code": "ERROR0702", "source": "runtime", "level": 2, "detail": "叉车托盘装载失败"}],
                "task_error": None,
                "last_route_result": {"seq": 2, "routes": route["name"], "state": "FAIL"},
            }

        j5.on_start_route = _on_start_5
        store5 = DummyStore(tmp)
        eng5 = FlowEngine(cfg, store5, j5, DummyBus())
        st5 = await run_flow_to_end(
            eng5,
            store5,
            {"id": "load_err", "name": "托盘装载错", "nodes": [{"id": "n1", "type": "get_pallet", "params": {}}], "edges": []},
        )
        lf5 = st5.get("lastFailure") or {}
        check(
            "5. ERROR0702 运行态托盘装载错兜底归因",
            st5["flowStatus"] == "failed" and lf5.get("code") == "ERROR0702",
            f"status={st5['flowStatus']} code={lf5.get('code')}",
        )

        # 6. 语音 STOP 在老车端 wait(-1) / follow_back / drive 下立即取消流程、绝不推进 n2
        stop_ok = True
        stop_details = []
        for ntype, params in [
            ("wait", {"time": -1}),
            ("follow_back", {"start_name": "p1", "target_name": "p2"}),
            ("drive", {"duration_s": 2.0}),
        ]:
            j6 = FakeJarvis()
            j6.omit_faults = True
            store6 = DummyStore(tmp)
            eng6 = FlowEngine(cfg, store6, j6, DummyBus())
            wd6 = DummyWatchdog(j6)
            ex6 = IntentExecutor({}, DummySessions(), j6, wd6)
            ex6._flow_engine = eng6
            flow6 = {
                "id": f"stop_{ntype}",
                "name": f"语音停车_{ntype}",
                "nodes": [
                    {"id": "n1", "type": ntype, "params": params},
                    {"id": "n2", "type": "head", "params": {"angle": 90}},
                ],
                "edges": [
                    {"from": "n1", "to": "n2", "on": "success"},
                    {"from": "n1", "to": "n2", "on": "fail"},
                ],
            }
            store6.flows[flow6["id"]] = flow6
            await eng6.start(flow6["id"])
            await asyncio.sleep(0.1)
            res = await ex6.handle({"name": "STOP", "slots": {}}, {"client_id": "c1", "channel": "ptt"})
            await asyncio.sleep(0.1)
            st6 = eng6.status()
            ok6 = (
                res.get("ok") is True
                and st6["flowStatus"] == "cancelled"
                and st6["nodeStates"].get("n2") == "skipped"
                and len(j6.routes_started) <= 1
            )
            stop_ok = stop_ok and ok6
            stop_details.append(f"{ntype}:{st6['flowStatus']}/n2={st6['nodeStates'].get('n2')}")
        check("6. 语音 STOP 在老车端 wait(-1)/follow_back/drive 下严格只停不进", stop_ok, " ".join(stop_details))

        # 7. start_route 返回 {"succeed": False} 立即判下发失败（不空等 10s）
        j7 = FakeJarvis()
        j7.reject_start_route = True
        store7 = DummyStore(tmp)
        eng7 = FlowEngine(cfg, store7, j7, DummyBus())
        t0 = asyncio.get_running_loop().time()
        st7 = await run_flow_to_end(
            eng7,
            store7,
            {"id": "reject_start", "name": "车端拒单", "nodes": [{"id": "n1", "type": "get_pallet", "params": {}}], "edges": []},
            timeout=6.0,
        )
        took = asyncio.get_running_loop().time() - t0
        lf7 = st7.get("lastFailure") or {}
        check(
            "7. start_route 显式 succeed=false 快速判 FORKAI_DISPATCH_FAILED",
            st7["flowStatus"] == "failed" and lf7.get("code") == "FORKAI_DISPATCH_FAILED" and took < 5.0,
            f"status={st7['flowStatus']} code={lf7.get('code')} took={took:.1f}s",
        )

        # 8. 底层驱动独立错误码（source="driver", 0xXXXX）归类与语音解释
        d_drv = describe_code("0x0102", detail="Lift driver overcurrent", source="driver", level=2)
        drv_state = {
            "alarm": "normal",
            "truck_state": "none",
            "driver_status": {"system_status": "Lift driver overcurrent", "system_error_code": 0x0102},
            "faults": {
                "active": [{"code": "0x0102", "source": "driver", "level": 2, "detail": "Lift driver overcurrent", "ts": ""}],
                "task_error": None,
                "last_route_result": None,
            },
        }
        drv_sum = summarize_alarm_text(drv_state, {"normal": "正常"})
        drv_exp = explain_current_faults(drv_state)
        check(
            "8. 底层驱动独立码表(source=driver)归类与语音解释",
            d_drv["category"] == "底层驱动"
            and d_drv["title"] == "Lift driver overcurrent"
            and d_drv["severity"] == "fatal"
            and "Lift driver overcurrent" in drv_sum
            and "0x0102" in drv_exp
            and "Lift driver overcurrent" in drv_exp,
            f"cat={d_drv['category']} sum={drv_sum!r} exp={drv_exp!r}",
        )

        # 9. charge 节点充满停流（battery=100, charing=False, last_route_result=SUCCESS）判 succeeded
        j9 = FakeJarvis()
        j9.state["battery"] = 25.0
        j9.state["charing"] = False
        j9.state["faults"] = {"active": [], "task_error": None, "last_route_result": None}
        polls9 = {"n": 0, "rname": ""}

        def _on_start_9(jarvis, route):
            polls9["rname"] = route["name"]
            jarvis.state["current_routes"] = {"routes": route["name"], "key": "a", "id": "", "status": "running"}
            jarvis.state["charing"] = True

        def _on_get_9(jarvis):
            if polls9["rname"]:
                polls9["n"] += 1
                if polls9["n"] >= 3:
                    jarvis.state["battery"] = 100.0
                    jarvis.state["charing"] = False
                    jarvis.state["current_routes"] = {"routes": "TEMP_DEFAULT", "key": "a", "id": "", "status": "running"}
                    jarvis.state["faults"] = {
                        "active": [],
                        "task_error": None,
                        "last_route_result": {"seq": 10, "routes": polls9["rname"], "state": "SUCCESS"},
                    }

        j9.on_start_route = _on_start_9
        j9.on_get_state = _on_get_9
        store9 = DummyStore(tmp)
        eng9 = FlowEngine(cfg, store9, j9, DummyBus())
        st9 = await run_flow_to_end(
            eng9,
            store9,
            {"id": "charge_full_ok", "name": "充满正常收口", "nodes": [{"id": "n1", "type": "charge", "params": {"goal": "auto"}}], "edges": []},
        )
        check(
            "9. charge 节点充满停流(100%, charing=False, SUCCESS)判 succeeded",
            st9["flowStatus"] == "succeeded" and st9["nodeStates"].get("n1") == "succeeded",
            f"status={st9['flowStatus']} nodes={st9['nodeStates']} lf={st9.get('lastFailure')}",
        )

        # 10. charge 节点未满电掉充：带 ERROR1025 报 ERROR1025，无 faults 静默退出报 FORKAI_CHARGE_NOT_ACTIVE
        j10a = FakeJarvis()
        j10a.state["battery"] = 50.0
        j10a.state["charing"] = False
        j10a.state["faults"] = {"active": [], "task_error": None, "last_route_result": None}
        polls10a = {"n": 0, "rname": ""}

        def _on_start_10a(jarvis, route):
            polls10a["rname"] = route["name"]
            jarvis.state["current_routes"] = {"routes": route["name"], "key": "a", "id": "", "status": "running"}
            jarvis.state["charing"] = True

        def _on_get_10a(jarvis):
            if polls10a["rname"]:
                polls10a["n"] += 1
                if polls10a["n"] >= 3:
                    jarvis.state["battery"] = 50.0
                    jarvis.state["charing"] = False
                    jarvis.state["current_routes"] = {"routes": "TEMP_DEFAULT", "key": "a", "id": "", "status": "running"}
                    jarvis.state["faults"] = {
                        "active": [],
                        "task_error": {"seq": 11, "code": "ERROR1025", "detail": "已检测到充电信号,但没有在充电", "ts": "2026-12-26 17:41:03", "level": 2},
                        "last_route_result": {"seq": 11, "routes": polls10a["rname"], "state": "FAIL"},
                    }

        j10a.on_start_route = _on_start_10a
        j10a.on_get_state = _on_get_10a
        store10a = DummyStore(tmp)
        eng10a = FlowEngine(cfg, store10a, j10a, DummyBus())
        st10a = await run_flow_to_end(
            eng10a,
            store10a,
            {"id": "charge_drop_err", "name": "未满电掉充", "nodes": [{"id": "n1", "type": "charge", "params": {"goal": "auto"}}], "edges": []},
        )
        lf10a = st10a.get("lastFailure") or {}

        j10b = FakeJarvis()
        j10b.omit_faults = True
        j10b.state["battery"] = 50.0
        j10b.state["charing"] = False
        polls10b = {"n": 0, "rname": ""}

        def _on_start_10b(jarvis, route):
            polls10b["rname"] = route["name"]
            jarvis.state["current_routes"] = {"routes": route["name"], "key": "a", "id": "", "status": "running"}

        def _on_get_10b(jarvis):
            if polls10b["rname"]:
                polls10b["n"] += 1
                if polls10b["n"] >= 3:
                    jarvis.state["current_routes"] = {"routes": "TEMP_DEFAULT", "key": "a", "id": "", "status": "running"}

        j10b.on_start_route = _on_start_10b
        j10b.on_get_state = _on_get_10b
        store10b = DummyStore(tmp)
        eng10b = FlowEngine(cfg, store10b, j10b, DummyBus())
        st10b = await run_flow_to_end(
            eng10b,
            store10b,
            {"id": "charge_silent_fail", "name": "未充静默结束", "nodes": [{"id": "n1", "type": "charge", "params": {"goal": "auto"}}], "edges": []},
        )
        lf10b = st10b.get("lastFailure") or {}
        check(
            "10. charge 未满电掉充仍报 ERROR1025 / 无 faults 静默退出报 FORKAI_CHARGE_NOT_ACTIVE",
            st10a["flowStatus"] == "failed"
            and lf10a.get("code") == "ERROR1025"
            and st10b["flowStatus"] == "failed"
            and lf10b.get("code") == "FORKAI_CHARGE_NOT_ACTIVE",
            f"10a={st10a['flowStatus']}/{lf10a.get('code')} 10b={st10b['flowStatus']}/{lf10b.get('code')}",
        )

        # 11. battery=100 且 charing=False 但尚未观察到路线启动/终态时，不提前误判瞬时完成
        j11 = FakeJarvis()
        eng11 = FlowEngine(cfg, DummyStore(tmp), j11, DummyBus())
        ctx11 = {"seen_running": False, "base_task_err_seq": None, "base_task_err_sig": ("", ""), "base_route_seq": None, "base_route_sig": None}
        verdict11 = eng11._judge_node(
            {"alarm": "normal", "battery": 100.0, "charing": False, "current_routes": {"routes": "TEMP_DEFAULT", "key": "a", "id": "", "status": "running"}},
            {"id": "n1", "type": "charge", "params": {"goal": "auto"}},
            "voice_charge_pending",
            ctx11,
        )
        check(
            "11. 满电但路线尚未启动时 _judge_node 返回 None 不提前误判完成",
            verdict11 is None,
            f"verdict={verdict11!r}",
        )

    fails = [n for n, ok in RESULTS if not ok]
    print(
        f"[FAULT-UNIT] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
        + (f"，失败: {fails}" if fails else "，全部通过 ====="),
        flush=True,
    )
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
