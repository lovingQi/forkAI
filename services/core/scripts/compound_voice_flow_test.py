#!/usr/bin/env python3
"""复杂多步语音指令（NLU 地图上下文 + 内联任务流编译 + 整链确认 + 串行执行）测试。

默认离线运行（无需启动 mock-jarvis / forkai-core / 云端 LLM Key），覆盖 E1 单元与本地引擎集成：
1. Prompt 地图上下文注入与待机点/站点解析
2. router.parse_intent 透传 map_context 并保留地图精确站点名
3. 4 步典型指令「前往p1→取货→前往p2→回待机点」编译、整链确认、串行执行至 succeeded
4. 点位缺失整链拒收（不发车）
5. 安全门控双检（现场锁、手动模式、自动定位占用、取消）
6. 中途节点失败立刻中止，不跳过失败步骤继续后续点位
7. 取货口述 post_lift/post_retract 自动展开与连续货叉增量递推
8. 单步取货追问回归与单步「回待机点」别名解析

加 --e2e 参数时，额外对接运行中的 mock-jarvis(:8080) + forkai-core(:19000) 做真 HTTP/FlowEngine 联调。

用法（在 services/core 目录下）：
    .venv/bin/python scripts/compound_voice_flow_test.py
    .venv/bin/python scripts/compound_voice_flow_test.py --e2e
"""
import asyncio
import sys
import tempfile
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.config import load_config  # noqa: E402
from app.events import EventBus  # noqa: E402
from app.executor import IntentExecutor  # noqa: E402
from app.hmi.point_profiles import PointProfileStore  # noqa: E402
from app.jarvis.station_names import (  # noqa: E402
    find_path_point_name,
    resolve_goal_point_name,
)
from app.nlu.prompts import system_prompt  # noqa: E402
from app.nlu.router import parse_intent, rule_route  # noqa: E402
from app.session.manager import SessionManager  # noqa: E402
from app.speak import render  # noqa: E402
from app.taskflow.engine import FlowEngine  # noqa: E402
from app.taskflow.store import FlowStore  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
_TMP_DIRS: list[tempfile.TemporaryDirectory] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(f"[compound] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


class FakeLLM:
    def __init__(self, reply: list[dict]):
        self.reply = reply
        self.last_map_context = None

    async def extract_detailed(self, text: str, map_context: dict | None = None):
        self.last_map_context = map_context
        return self.reply, {"model": "fake-llm", "ms": 5, "error": None}


class FakeWatchdog:
    def __init__(self):
        self.speed = 500
        self.rot_mag = 50
        self.stopped = 0

    async def stop(self, *_args, **_kwargs):
        self.stopped += 1

    async def drive(self, *_args, **_kwargs):
        pass


class FakeJarvis:
    """可编程假车端：按顺序记录 start_route，并模拟每条路线短时运行后 SUCCESS 复位。"""

    def __init__(self, points: list[str], docks: list[str] | None = None, *, fail_cmd: str | None = None):
        self._points = list(points)
        self._docks = list(docks or ["1号充电桩"])
        self._poses = {p: (float(i * 1000), 0.0, 0.0) for i, p in enumerate(self._points)}
        self.manual_mode = False
        self.estop = False
        self.offline = False
        self.fail_cmd = fail_cmd
        self.last_fork_info = {
            "fork_height": 90,
            "fork_down": 75,
            "fork_up": 210,
            "fork_cur_dis": 0,
            "fork_max_dis": 640,
        }
        self.map_name = "test_map.json"
        self._state_cache: dict = {}
        self.routes_started: list[dict] = []
        self.controls: list[tuple[str, dict]] = []
        self._active_route: str | None = None
        self._active_cmd: str | None = None
        self._active_node: dict = {}
        self._ticks_left = 0
        self._route_seq = 0
        self._task_err_seq = 0
        self._last_route_result: dict | None = None
        self._task_error: dict | None = None
        self._pose = (0.0, 0.0, 0.0)

    async def path_point_names(self) -> list[str]:
        return list(self._points)

    async def dock_names(self) -> list[str]:
        return list(self._docks)

    async def path_point_poses(self) -> dict:
        return dict(self._poses)

    async def control(self, action: str, payload: dict | None = None):
        self.controls.append((action, dict(payload or {})))
        if action == "stop":
            self._active_route = None
            self._ticks_left = 0
        return {"succeed": True}

    async def start_route(self, route: dict):
        node = (route.get("content") or {}).get("a") or {}
        self.routes_started.append({"name": route["name"], "node": dict(node)})
        self._active_route = route["name"]
        self._active_cmd = node.get("cmd")
        self._active_node = dict(node)
        self._ticks_left = 2
        return {"succeed": True}

    async def get_state(self) -> dict:
        if self.offline:
            raise RuntimeError("jarvis unreachable")
        if self._active_route:
            if self._ticks_left > 0:
                self._ticks_left -= 1
                routes_name = self._active_route
            else:
                finished_name = self._active_route
                cmd = self._active_cmd
                node = self._active_node
                self._active_route = None
                self._active_cmd = None
                self._route_seq += 1
                if self.fail_cmd and cmd == self.fail_cmd:
                    self._task_err_seq += 1
                    self._task_error = {
                        "seq": self._task_err_seq,
                        "code": "ERROR1016",
                        "detail": "模拟栈板识别失败",
                        "ts": "2026-12-24 13:00:00",
                    }
                    self._last_route_result = {
                        "seq": self._route_seq,
                        "routes": finished_name,
                        "state": "FAIL",
                    }
                else:
                    if cmd == "auto_drive":
                        g = node.get("goal_name")
                        if g in self._poses:
                            self._pose = self._poses[g]
                    elif cmd == "focklift":
                        self.last_fork_info["fork_height"] = int(node.get("pos", 90))
                    elif cmd == "forkextend":
                        self.last_fork_info["fork_cur_dis"] = int(node.get("pos", 0))
                    elif cmd == "head":
                        x, y, th = self._pose
                        self._pose = (x, y, th + float(node.get("angle", 0)))
                    self._last_route_result = {
                        "seq": self._route_seq,
                        "routes": finished_name,
                        "state": "SUCCESS",
                    }
                routes_name = "TEMP_DEFAULT"
        else:
            routes_name = "TEMP_DEFAULT"

        x, y, th = self._pose
        st = {
            "battery": 85,
            "alarm": "estop" if self.estop else "normal",
            "mode": "Idle" if routes_name == "TEMP_DEFAULT" else "ModeAutoDrive",
            "map_name": self.map_name,
            "pose": f"{x},{y},{th}",
            "fork_info": {**self.last_fork_info, "auto_mode": not self.manual_mode},
            "current_routes": {"routes": routes_name, "status": "running"},
            "faults": {
                "active": [],
                "task_error": self._task_error,
                "last_route_result": self._last_route_result,
            },
        }
        self._state_cache = st
        return st


class FakeAutoLocalize:
    def __init__(self, busy: bool = False):
        self.is_busy = busy


def make_env(
    points: list[str],
    *,
    standby_point: str = "",
    fail_cmd: str | None = None,
    unlock_site: bool = True,
    point_profiles_data: dict | None = None,
):
    cfg = load_config()
    cfg.setdefault("nlu", {})["standby_point"] = standby_point
    cfg.setdefault("taskflow", {})["poll_ms"] = 20
    cfg["taskflow"]["node_timeout_s"] = 10
    sessions = SessionManager(cfg)
    cid = "test-client"
    if unlock_site:
        sessions.unlock_site(cid, force=True, bypass_code=True)
    bus = EventBus()
    jarvis = FakeJarvis(points, fail_cmd=fail_cmd)
    wd = FakeWatchdog()
    td = tempfile.TemporaryDirectory(prefix="forkai-compound-test-")
    _TMP_DIRS.append(td)
    store = FlowStore(Path(td.name))
    pstore = PointProfileStore(base_dir=Path(td.name) / "profiles")
    if point_profiles_data:
        pstore.save(jarvis.map_name, point_profiles_data, valid_point_names=points)
    engine = FlowEngine(cfg, store, jarvis, bus)
    ex = IntentExecutor(cfg, sessions, jarvis, wd)
    ex.set_flow_engine(engine)
    ex.set_flow_store(store)
    ex.set_bus(bus)
    ex.set_point_profiles(pstore)
    return cfg, sessions, jarvis, engine, ex, cid


async def wait_engine_terminal(engine: FlowEngine, timeout: float = 5.0) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        st = engine.status()
        if st["flowStatus"] in ("succeeded", "failed", "cancelled"):
            return st
        await asyncio.sleep(0.03)
    return engine.status()


async def run_unit_tests() -> None:
    # 1. Prompt 注入地图上下文与关键消歧规则
    p = system_prompt(
        5,
        map_context={"points": ["p1", "p2", "standby"], "docks": ["1号充电桩"], "standby_point": "standby"},
    )
    ok_prompt = (
        "当前地图可用点位：p1、p2、standby" in p
        and "当前地图可用充电桩：1号充电桩" in p
        and "默认待机点：standby" in p
        and "严禁把「回待机点/去待机点」判成 IDLE" in p
        and "去p4点取货并运回p1" in p
        and "PICK_AT" in p
        and "PLACE_AT" in p
    )
    check("1.Prompt地图上下文与消歧规则", ok_prompt)

    # 2. 站点与待机点解析（含停靠点/休息点及贪婪规则防吞噬）
    ok_station = (
        find_path_point_name("待机", ["p1", "p2", "待机点"]) == "待机点"
        and resolve_goal_point_name("待机点", ["p1", "p2", "待机点"]) == "待机点"
        and resolve_goal_point_name("待机点", ["p1", "p2", "standby"]) == "standby"
        and resolve_goal_point_name("待机点", ["p1", "p2", "p0"], standby_point="p0") == "p0"
        and resolve_goal_point_name("停靠点", ["p1", "p2", "p0"], standby_point="p0") == "p0"
        and resolve_goal_point_name("停靠", ["p1", "p2", "p0"], standby_point="p0") == "p0"
        and resolve_goal_point_name("休息点", ["p1", "p2", "p0"], standby_point="p0") == "p0"
        and resolve_goal_point_name("休息", ["p1", "p2", "p0"], standby_point="p0") == "p0"
        and resolve_goal_point_name("待机点", ["p1", "p2"]) is None
        and resolve_goal_point_name("不存在的点", ["p1", "p2"], standby_point="p0") is None
    )
    check("2a.站点与待机点严格匹配/别名兜底（含停靠点/休息点）", ok_station)

    anti_swallow_cases = [
        "去p4点取货并运回p1",
        "去p4点取货",
        "去p1放货",
        "运回p1",
        "前往p1点取货，送到p2点",
        "去p1取货然后去p2",
        "去p1点，然后去p2点",
        "前往p1点，再前往p2点",
        "前往p1点再前往p2点",
        "从p1到p2，再回到待机点",
        "从p1到p2，然后去p3点",
        "前往p1点取货，取完货之后送到p2点，再回到p0点",
    ]
    swallowed = [s for s in anti_swallow_cases if rule_route(s)[0] != "need_llm"]
    check("2b.默认rules_enabled下多步复合句不被贪婪规则吞噬", not swallowed, f"swallowed={swallowed}")

    # 3. router.parse_intent 透传 map_context 且保留地图精确站名（含 PICK_AT / PLACE_AT）
    fake_llm = FakeLLM([
        {"intent": "PICK_AT", "slots": {"goal": "P1点"}},
        {"intent": "PLACE_AT", "slots": {"goal": "P2点"}},
        {"intent": "GOTO_GOAL", "slots": {"goal": "待机点"}},
    ])
    meta: dict = {}
    intents_pp = await parse_intent(
        "前往p1点取货，取完货之后送到p2点，再回到待机点",
        fake_llm,
        {"nlu": {"rules_enabled": True, "max_intents": 5}},
        meta=meta,
        map_context={"points": ["p1", "p2", "待机点"], "docks": [], "standby_point": ""},
    )
    ok_router = (
        fake_llm.last_map_context is not None
        and fake_llm.last_map_context["points"] == ["p1", "p2", "待机点"]
        and [i["name"] for i in intents_pp] == ["PICK_AT", "PLACE_AT", "GOTO_GOAL"]
        and [i["slots"].get("goal") for i in intents_pp] == ["p1", "p2", "待机点"]
    )
    check("3.router透传map_context并保留地图点名", ok_router, f"intents={intents_pp}")

    # 4. 4 步显式高度栈板识别复合指令：编译 → 汇总确认 → 确认后 FlowEngine 串行执行至 succeeded
    intents = [
        {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
        {"name": "TASK_GET_PALLET", "slots": {"observe_height": 95, "get_pallet_height": 95}, "raw_text": ""},
        {"name": "GOTO_GOAL", "slots": {"goal": "p2"}, "raw_text": ""},
        {"name": "GOTO_GOAL", "slots": {"goal": "待机点"}, "raw_text": ""},
    ]
    _cfg, _sessions, jarvis, engine, ex, cid = make_env(["p1", "p2", "p0"], standby_point="p0")
    ctx = {"client_id": cid, "channel": "ptt", "wake_ok": True, "text": "前往p1点取货，取完货之后送到p2点，再回到待机点"}
    check("4a.can_compile_compound_plan判定为True", ex.can_compile_compound_plan(intents))
    res = await ex.handle_compound_plan(intents, ctx)
    utt = render(res["utterance_key"], res.get("utterance_params") or {})
    tts_utt = render(res.get("tts_utterance_key") or "", res.get("tts_utterance_params") or {})
    ok_confirm = (
        res["ok"]
        and res.get("awaiting") is True
        and res.get("utterance_key") == "confirm_plan"
        and res.get("tts_utterance_key") == "confirm_plan_tts"
        and tts_utt == "确认执行以下4步任务吗"
        and len(jarvis.routes_started) == 0
        and "第1步前往p1" in utt
        and "第2步栈板识别取货（观察95毫米，入叉95毫米）" in utt
        and "第3步前往p2" in utt
        and "第4步前往p0" in utt
    )
    check("4b.4步计划预检通过并挂起整链确认（屏幕含安全高度复述，语音仅播报步数，发车前0下发）", ok_confirm, f"utt={utt!r} tts={tts_utt!r}")

    res2 = await ex.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx, "text": "确认"})
    st = await wait_engine_terminal(engine)
    cmds = [(r["node"].get("cmd"), r["node"].get("goal_name")) for r in jarvis.routes_started]
    ok_run = (
        res2["ok"]
        and res2.get("utterance_key") == "plan_started"
        and st["flowStatus"] == "succeeded"
        and cmds == [
            ("auto_drive", "p1"),
            ("get_pallet", None),
            ("auto_drive", "p2"),
            ("auto_drive", "p0"),
        ]
    )
    check("4c.确认后串行逐节点跑通至succeeded", ok_run, f"status={st['flowStatus']} cmds={cmds}")

    # 5. 点位缺失整链拒收（不发车，不挂起确认）
    _cfg, _sessions, jarvis5, _engine5, ex5, cid5 = make_env(["p1", "p2"], standby_point="")
    ctx5 = {"client_id": cid5, "channel": "ptt", "wake_ok": True, "text": "前往p1点取货，送到p2点，再回待机点"}
    res5 = await ex5.handle_compound_plan(intents, ctx5)
    utt5 = render(res5["utterance_key"], res5.get("utterance_params") or {})
    ok_miss = (
        not res5["ok"]
        and res5.get("error_code") == "point_not_found"
        and "待机点" in utt5
        and len(jarvis5.routes_started) == 0
        and ex5._dialogue.current(cid5) is None
    )
    check("5.任意点位缺失整链拒收不发车", ok_miss, f"utt={utt5!r}")

    # 6. 安全门控双检：无现场锁拒收；确认期间失锁/切手动/自动定位占用均拒收
    _cfg, sessions6, jarvis6, _engine6, ex6, cid6 = make_env(["p1", "p2", "p0"], standby_point="p0", unlock_site=False)
    ctx6 = {"client_id": cid6, "channel": "ptt", "wake_ok": True, "text": ""}
    r_nosite = await ex6.handle_compound_plan(intents, ctx6)
    sessions6.unlock_site(cid6, force=True, bypass_code=True)
    r_aloc = await ex6.handle_compound_plan(intents, {**ctx6, "auto_localize": FakeAutoLocalize(busy=True)})
    jarvis6.manual_mode = True
    r_manual = await ex6.handle_compound_plan(intents, ctx6)
    jarvis6.manual_mode = False
    r_parked = await ex6.handle_compound_plan(intents, ctx6)
    # 确认瞬间失锁
    sessions6.end_site(cid6, force=True)
    r_confirm_lost = await ex6.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx6, "text": "确认"})
    ok_guard = (
        r_nosite.get("error_code") == "no_site"
        and r_aloc.get("error_code") == "auto_localize_busy"
        and r_manual.get("error_code") == "manual_mode"
        and r_parked.get("awaiting") is True
        and r_confirm_lost.get("error_code") == "no_site"
        and len(jarvis6.routes_started) == 0
    )
    check("6.安全门控双检（现场锁/手动模式/自动定位）", ok_guard)

    # 7. 取消确认不发车
    _cfg, _sessions, jarvis7, _engine7, ex7, cid7 = make_env(["p1", "p2", "p0"], standby_point="p0")
    ctx7 = {"client_id": cid7, "channel": "ptt", "wake_ok": True, "text": ""}
    await ex7.handle_compound_plan(intents, ctx7)
    r_cancel = await ex7.handle({"name": "CANCEL", "slots": {}, "raw_text": "取消"}, {**ctx7, "text": "取消"})
    check(
        "7.取消整链确认不发车",
        r_cancel["ok"] and r_cancel.get("utterance_key") == "cancel_ok" and len(jarvis7.routes_started) == 0,
    )

    # 8. 中途节点失败（get_pallet 失败）→ 立刻中止，不继续前往 p2 和 p0
    _cfg, _sessions, jarvis8, engine8, ex8, cid8 = make_env(
        ["p1", "p2", "p0"], standby_point="p0", fail_cmd="get_pallet"
    )
    ctx8 = {"client_id": cid8, "channel": "ptt", "wake_ok": True, "text": ""}
    await ex8.handle_compound_plan(intents, ctx8)
    await ex8.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx8, "text": "确认"})
    st8 = await wait_engine_terminal(engine8)
    cmds8 = [r["node"].get("cmd") for r in jarvis8.routes_started]
    ok_fail_stop = (
        st8["flowStatus"] == "failed"
        and cmds8 == ["auto_drive", "get_pallet"]
        and st8["nodeStates"].get("n1") == "succeeded"
        and st8["nodeStates"].get("n2") == "failed"
        and st8["nodeStates"].get("n3") == "pending"
    )
    check("8.中途取货失败立即中止不跳过继续跑后续点位", ok_fail_stop, f"cmds={cmds8} nodes={st8['nodeStates']}")

    # 9. 取货含 post_lift + post_retract 展开 + 连续货叉微调递推
    _cfg, _sessions, jarvis9, engine9, ex9, cid9 = make_env(["p1", "p2"], standby_point="")
    ctx9 = {"client_id": cid9, "channel": "ptt", "wake_ok": True, "text": ""}
    intents9 = [
        {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
        {
            "name": "TASK_GET_PALLET",
            "slots": {"observe_height": 100, "get_pallet_height": 100, "post_lift": True, "post_lift_height": 180, "post_retract": True},
            "raw_text": "",
        },
        {"name": "FORK_LIFT_DELTA", "slots": {"delta": 20}, "raw_text": ""},
        {"name": "GOTO_GOAL", "slots": {"goal": "p2"}, "raw_text": ""},
    ]
    r9 = await ex9.handle_compound_plan(intents9, ctx9)
    await ex9.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx9, "text": "确认"})
    st9 = await wait_engine_terminal(engine9)
    nodes9 = [
        (r["node"].get("cmd"), r["node"]["pos"] if "pos" in r["node"] else r["node"].get("goal_name"))
        for r in jarvis9.routes_started
    ]
    ok_expand = (
        r9.get("plan_steps") == 6
        and st9["flowStatus"] == "succeeded"
        and nodes9 == [
            ("auto_drive", "p1"),
            ("get_pallet", None),
            ("focklift", 180),
            ("forkextend", 0),
            ("focklift", 200),
            ("auto_drive", "p2"),
        ]
    )
    check("9.取货附带抬升缩回展开+货叉相对增量递推", ok_expand, f"nodes={nodes9}")

    # 10. 单步兼容：单次 TASK_GET_PALLET 仍逐项追问；单步 GOTO_GOAL("待机点") 走别名解析
    _cfg, _sessions, jarvis10, _engine10, ex10, cid10 = make_env(["p1", "p0"], standby_point="p0")
    ctx10 = {"client_id": cid10, "channel": "ptt", "wake_ok": True, "text": ""}
    r_single_gp = await ex10.handle({"name": "TASK_GET_PALLET", "slots": {}, "raw_text": "识别栈板"}, ctx10)
    ex10._dialogue.cancel(cid10)
    r_single_sb = await ex10.handle({"name": "GOTO_GOAL", "slots": {"goal": "待机点"}, "raw_text": "回到待机点"}, ctx10)
    ok_compat = (
        r_single_gp.get("awaiting") is True
        and "观察高度" in (r_single_gp.get("speak_text") or "")
        and r_single_sb["ok"]
        and r_single_sb.get("utterance_params") == {"goal": "p0"}
        and jarvis10.controls[-1] == ("autodrive", {"goal_name": "p0"})
    )
    check("10.单步取货追问兼容+单步回待机点解析", ok_compat)

    # 11. P1-2 取货后货叉增量安全：cur_lift 按 get_pallet_height(95) 递推，cur_extend 未知时拒收 FORK_EXTEND_DELTA
    _cfg, _sessions, jarvis11, engine11, ex11, cid11 = make_env(["p1", "p2"])
    jarvis11.last_fork_info["fork_height"] = 200  # 初始高度 200mm，取货后应落至 lift_height=95mm
    ctx11 = {"client_id": cid11, "channel": "ptt", "wake_ok": True, "text": ""}
    intents11_lift = [
        {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
        {"name": "TASK_GET_PALLET", "slots": {"observe_height": 95, "get_pallet_height": 95}, "raw_text": ""},
        {"name": "FORK_LIFT_DELTA", "slots": {"delta": 50}, "raw_text": ""},
        {"name": "GOTO_GOAL", "slots": {"goal": "p2"}, "raw_text": ""},
    ]
    r11_lift = await ex11.handle_compound_plan(intents11_lift, ctx11)
    await ex11.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx11, "text": "确认"})
    st11 = await wait_engine_terminal(engine11)
    lift_nodes = [r["node"].get("pos") for r in jarvis11.routes_started if r["node"].get("cmd") == "focklift"]
    intents11_ext = [
        {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
        {"name": "TASK_GET_PALLET", "slots": {"observe_height": 95, "get_pallet_height": 95}, "raw_text": ""},
        {"name": "FORK_EXTEND_DELTA", "slots": {"delta": 50}, "raw_text": ""},
    ]
    r11_ext = await ex11.handle_compound_plan(intents11_ext, ctx11)
    check(
        "11a.取货后FORK_LIFT_DELTA按lift_height(95+50=145)递推且FORK_EXTEND_DELTA被拒收",
        r11_lift.get("awaiting") is True
        and st11["flowStatus"] == "succeeded"
        and lift_nodes == [145]
        and (not r11_ext["ok"])
        and "叉尺位置不定" in (r11_ext.get("utterance_params") or {}).get("reason", ""),
        f"lift_nodes={lift_nodes} ext_res={r11_ext}",
    )

    # 11b. post_lift 缺高度拒收（不静默吞步）、仅 post_lift_height 隐含抬升、无伸缩车型 post_retract 拒收
    r11_no_h = await ex11.handle_compound_plan(
        [
            {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
            {"name": "TASK_GET_PALLET", "slots": {"observe_height": 95, "get_pallet_height": 95, "post_lift": True}, "raw_text": ""},
        ],
        ctx11,
    )
    r11_imp_h = await ex11.handle_compound_plan(
        [
            {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
            {"name": "TASK_GET_PALLET", "slots": {"observe_height": 95, "get_pallet_height": 95, "post_lift_height": 170}, "raw_text": ""},
        ],
        ctx11,
    )
    ex11._dialogue.cancel(cid11)
    jarvis11.last_fork_info.pop("fork_cur_dis", None)
    jarvis11.last_fork_info.pop("fork_max_dis", None)
    r11_no_ext = await ex11.handle_compound_plan(
        [
            {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
            {"name": "TASK_GET_PALLET", "slots": {"observe_height": 95, "get_pallet_height": 95, "post_retract": True}, "raw_text": ""},
        ],
        ctx11,
    )
    check(
        "11b.post_lift缺高度拒收+post_lift_height隐含抬升+无伸缩车型post_retract预检拒收",
        (not r11_no_h["ok"])
        and r11_imp_h.get("plan_steps") == 3
        and (not r11_no_ext["ok"])
        and "不支持叉尺伸缩" in (r11_no_ext.get("utterance_params") or {}).get("reason", ""),
    )

    # 12. 急停/离线双检（不先播启动再失败）+ STOP 抢占待确认与运行中内联流
    _cfg, _sessions, jarvis12, engine12, ex12, cid12 = make_env(["p1", "p2", "p0"], standby_point="p0")
    ctx12 = {"client_id": cid12, "channel": "ptt", "wake_ok": True, "text": ""}
    jarvis12.estop = True
    r12_estop_pre = await ex12.handle_compound_plan(intents, ctx12)
    jarvis12.estop = False
    jarvis12.offline = True
    r12_off_pre = await ex12.handle_compound_plan(intents, ctx12)
    jarvis12.offline = False
    await ex12.handle_compound_plan(intents, ctx12)
    jarvis12.estop = True
    r12_estop_cfm = await ex12.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx12, "text": "确认"})
    jarvis12.estop = False
    # STOP 抢占待确认
    await ex12.handle_compound_plan(intents, ctx12)
    r12_stop_parked = await ex12.handle({"name": "STOP", "slots": {}, "raw_text": "停止"}, {**ctx12, "text": "停止"})
    ok_stop_parked = r12_stop_parked["ok"] and ex12._dialogue.current(cid12) is None
    # STOP 抢占运行中的内联任务流
    await ex12.handle_compound_plan(intents, ctx12)
    await ex12.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx12, "text": "确认"})
    await asyncio.sleep(0.03)
    await ex12.handle({"name": "STOP", "slots": {}, "raw_text": "停止"}, {**ctx12, "text": "停止"})
    st12 = await wait_engine_terminal(engine12)
    check(
        "12.急停/离线双检+STOP抢占待确认与运行中内联流",
        (not r12_estop_pre["ok"])
        and (not r12_off_pre["ok"])
        and (not r12_estop_cfm["ok"])
        and ok_stop_parked
        and st12["flowStatus"] == "cancelled",
        f"estop_pre={r12_estop_pre} estop_cfm={r12_estop_cfm} st={st12['flowStatus']}",
    )

    # 13. 脏槽位防御（TASK_CHARGE side=None / TASK_HEAD speed=-1 / NaN 不崩溃）
    _cfg, _sessions, _jarvis13, _engine13, ex13, cid13 = make_env(["p1", "p2"])
    ctx13 = {"client_id": cid13, "channel": "ptt", "wake_ok": True, "text": ""}
    r13_chg_none = await ex13.handle_compound_plan(
        [
            {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
            {"name": "TASK_CHARGE", "slots": {"side": None, "angle": None, "waitTime": None}, "raw_text": ""},
        ],
        ctx13,
    )
    ex13._dialogue.cancel(cid13)
    r13_head_bad = await ex13.handle_compound_plan(
        [
            {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
            {"name": "TASK_HEAD", "slots": {"angle": 90, "speed": -5}, "raw_text": ""},
        ],
        ctx13,
    )
    r13_nan = await ex13.handle_compound_plan(
        [
            {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
            {"name": "FORK_LIFT_TO", "slots": {"n": float("nan")}, "raw_text": ""},
        ],
        ctx13,
    )
    check(
        "13.脏槽位防御（TASK_CHARGE null默认值 / 非法speed与NaN优雅拒收）",
        r13_chg_none.get("awaiting") is True
        and (not r13_head_bad["ok"])
        and (not r13_nan["ok"]),
    )

    # 14. 盲叉取货 + 放货组合（「去p4点取货并运回p1」）：11 个底层节点 + 2 个业务段确认播报 + 标定最大伸出距离
    profiles14 = {
        "p4": {
            "pick": {
                "enabled": True,
                "mode": "blind",
                "approach_point": "p4_pre",
                "entry_height": 95,
                "extend_pos": None,
                "post_lift_height": 180,
            }
        },
        "p1": {
            "place": {
                "enabled": True,
                "approach_point": "p1_pre",
                "pre_drop_height": 180,
                "extend_pos": None,
                "drop_height": 95,
            }
        },
    }
    _cfg, _sessions, jarvis14, engine14, ex14, cid14 = make_env(
        ["p1_pre", "p1", "p4_pre", "p4", "p5"], point_profiles_data=profiles14
    )
    jarvis14.last_fork_info["fork_max_dis"] = 720  # 超过默认兜底 640，验证优先用标定值
    ctx14 = {"client_id": cid14, "channel": "ptt", "wake_ok": True, "text": "去p4点取货并运回p1"}
    intents14 = [
        {"name": "PICK_AT", "slots": {"goal": "p4"}, "raw_text": "去p4点取货并运回p1"},
        {"name": "PLACE_AT", "slots": {"goal": "p1"}, "raw_text": "去p4点取货并运回p1"},
    ]
    r14 = await ex14.handle_compound_plan(intents14, ctx14)
    utt14 = render(r14["utterance_key"], r14.get("utterance_params") or {})
    tts14 = render(r14.get("tts_utterance_key") or "", r14.get("tts_utterance_params") or {})
    ok_14a = (
        r14["ok"]
        and r14.get("awaiting") is True
        and r14.get("plan_steps") == 11
        and r14.get("plan_segments") == 2
        and r14.get("tts_utterance_key") == "confirm_plan_tts"
        and tts14 == "确认执行以下2步任务吗"
        and "确认执行以下2步任务吗" in utt14
        and "第1步在p4盲叉取货（前置点p4_pre，入叉95毫米，抬升180毫米，缩回）" in utt14
        and "第2步运回p1放货（前置点p1_pre，对位180毫米，放货95毫米，缩回）" in utt14
    )
    check("14a.盲叉取货+放货按业务段确认且编译为11个底层节点（语音仅播报步数）", ok_14a, f"utt={utt14!r} tts={tts14!r} steps={r14.get('plan_steps')}")

    await ex14.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx14, "text": "确认"})
    st14 = await wait_engine_terminal(engine14)
    seq14 = [
        (
            r["node"].get("cmd"),
            r["node"].get("goal_name")
            or (f"{r['node'].get('start_name')}->{r['node'].get('target_name')}" if r["node"].get("cmd") == "follow_back" else r["node"].get("pos")),
        )
        for r in jarvis14.routes_started
    ]
    expected14 = [
        ("auto_drive", "p4_pre"),
        ("focklift", 95),
        ("forkextend", 720),
        ("follow_back", "p4_pre->p4"),
        ("focklift", 180),
        ("forkextend", 0),
        ("auto_drive", "p1_pre"),
        ("focklift", 180),
        ("forkextend", 720),
        ("focklift", 95),
        ("forkextend", 0),
    ]
    check("14b.盲叉取货+放货11步完整顺序执行（含标定720mm伸叉与缩回）", st14["flowStatus"] == "succeeded" and seq14 == expected14, f"seq={seq14}")

    # 15. 栈板识别点位单步 PICK_AT：4 节点展开 + confirm_task 播报
    profiles15 = {
        "p5": {
            "pick": {
                "enabled": True,
                "mode": "vision",
                "approach_point": "p5_pre",
                "observe_height": 110,
                "entry_height": 95,
                "post_lift_height": 175,
            }
        }
    }
    _cfg, _sessions, jarvis15, engine15, ex15, cid15 = make_env(["p5_pre", "p5"], point_profiles_data=profiles15)
    ctx15 = {"client_id": cid15, "channel": "ptt", "wake_ok": True, "text": "去p5取货"}
    intents15 = [{"name": "PICK_AT", "slots": {"goal": "p5"}, "raw_text": "去p5取货"}]
    check("15a.单步PICK_AT可进入内联任务流编排", ex15.can_compile_compound_plan(intents15))
    r15 = await ex15.handle(intents15[0], ctx15)
    utt15 = render(r15["utterance_key"], r15.get("utterance_params") or {})
    await ex15.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx15, "text": "确认"})
    st15 = await wait_engine_terminal(engine15)
    cmds15 = [r["node"].get("cmd") for r in jarvis15.routes_started]
    gp_node15 = jarvis15.routes_started[1]["node"] if len(jarvis15.routes_started) > 1 else {}
    ok_15b = (
        r15.get("utterance_key") == "confirm_task"
        and not r15.get("tts_utterance_key")
        and "在p5栈板识别取货（前置点p5_pre，观察110毫米，入叉95毫米，抬升175毫米，缩回）" in utt15
        and st15["flowStatus"] == "succeeded"
        and cmds15 == ["auto_drive", "get_pallet", "focklift", "forkextend"]
        and jarvis15.routes_started[0]["node"].get("goal_name") == "p5_pre"
        and gp_node15.get("observe_height") == 110
        and gp_node15.get("get_pallet_height") == 95
    )
    check("15b.栈板识别点位4步展开执行成功（单步确认语音不精简）", ok_15b, f"utt={utt15!r} cmds={cmds15}")

    # 16. 无伸叉车型自动跳过 forkextend 步骤
    _cfg, _sessions, jarvis16, engine16, ex16, cid16 = make_env(
        ["p1_pre", "p1", "p4_pre", "p4"], point_profiles_data=profiles14
    )
    jarvis16.last_fork_info.pop("fork_cur_dis", None)
    jarvis16.last_fork_info.pop("fork_max_dis", None)
    ctx16 = {"client_id": cid16, "channel": "ptt", "wake_ok": True, "text": "去p4点取货并运回p1"}
    r16 = await ex16.handle_compound_plan(intents14, ctx16)
    utt16 = render(r16["utterance_key"], r16.get("utterance_params") or {})
    await ex16.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx16, "text": "确认"})
    st16 = await wait_engine_terminal(engine16)
    cmds16 = [r["node"].get("cmd") for r in jarvis16.routes_started]
    check(
        "16.无伸叉车型自动跳过forkextend步骤",
        r16.get("plan_steps") == 7
        and "缩回" not in utt16
        and st16["flowStatus"] == "succeeded"
        and cmds16 == ["auto_drive", "focklift", "follow_back", "focklift", "auto_drive", "focklift", "focklift"],
        f"cmds={cmds16} utt={utt16!r}",
    )

    # 17. 点位高度/伸叉超车型量程编译期直接报错拦截（不静默夹紧、零下发）
    _cfg, _sessions, jarvis17, _engine17, ex17, cid17 = make_env(
        ["p1_pre", "p1", "p4_pre", "p4"], point_profiles_data=profiles14
    )
    jarvis17.last_fork_info["fork_down"] = 110  # p4 入叉高度 95 < 110
    ctx17 = {"client_id": cid17, "channel": "ptt", "wake_ok": True, "text": ""}
    r17_low = await ex17.handle_compound_plan([{"name": "PICK_AT", "slots": {"goal": "p4"}, "raw_text": ""}], ctx17)
    jarvis17.last_fork_info["fork_down"] = 75
    jarvis17.last_fork_info["fork_up"] = 160  # p1 放货前对位高度 180 > 160
    r17_high = await ex17.handle_compound_plan([{"name": "PLACE_AT", "slots": {"goal": "p1"}, "raw_text": ""}], ctx17)
    check(
        "17.点位参数超车型量程编译期硬拦截（不静默夹紧）",
        (not r17_low["ok"])
        and "入叉高度(95毫米)超出当前车型升降量程(110至210毫米)" in (r17_low.get("utterance_params") or {}).get("reason", "")
        and (not r17_high["ok"])
        and "放货前对位高度(180毫米)超出当前车型升降量程(75至160毫米)" in (r17_high.get("utterance_params") or {}).get("reason", "")
        and len(jarvis17.routes_started) == 0,
        f"low={r17_low} high={r17_high}",
    )

    # 18. 未配置点位硬拦截 + 复合无参 TASK_GET_PALLET 不再静默填 95mm
    _cfg, _sessions, jarvis18, _engine18, ex18, cid18 = make_env(["p1", "p4"])
    ctx18 = {"client_id": cid18, "channel": "ptt", "wake_ok": True, "text": ""}
    r18_pick = await ex18.handle_compound_plan([{"name": "PICK_AT", "slots": {"goal": "p4"}, "raw_text": ""}], ctx18)
    r18_place = await ex18.handle_compound_plan([{"name": "PLACE_AT", "slots": {"goal": "p1"}, "raw_text": ""}], ctx18)
    r18_gp_empty = await ex18.handle_compound_plan(
        [
            {"name": "GOTO_GOAL", "slots": {"goal": "p4"}, "raw_text": ""},
            {"name": "TASK_GET_PALLET", "slots": {}, "raw_text": ""},
            {"name": "GOTO_GOAL", "slots": {"goal": "p1"}, "raw_text": ""},
        ],
        ctx18,
    )
    check(
        "18.未配置点位硬拦截+复合无参TASK_GET_PALLET禁止静默95mm",
        r18_pick.get("error_code") == "point_profile_missing"
        and r18_pick.get("utterance_key") == "fail_point_pick_unconfigured"
        and r18_place.get("error_code") == "point_profile_missing"
        and r18_place.get("utterance_key") == "fail_point_place_unconfigured"
        and (not r18_gp_empty["ok"])
        and "缺少观察高度或取货高度" in (r18_gp_empty.get("utterance_params") or {}).get("reason", "")
        and len(jarvis18.routes_started) == 0,
        f"pick={r18_pick} place={r18_place} gp={r18_gp_empty}",
    )

    # 19. 语音串联多个已保存任务流（含上下文注入、自然口语不吞词、失败边保留、循环/无限等待拦截）
    p_flows = system_prompt(
        5,
        map_context={
            "points": ["p1", "p2", "p0"],
            "docks": ["1号充电桩"],
            "standby_point": "p0",
            "flows": ["去一号厂区的A库位拿料", "去二号厂区的B库位拿料"],
        },
    )
    ok_19a = (
        "当前已保存的任务流：去一号厂区的A库位拿料、去二号厂区的B库位拿料" in p_flows
        and rule_route("从一号厂区A库位拿料")[0] == "need_llm"
        and rule_route("从一号厂区A库位拿料去二号厂区B库位拿料")[0] == "need_llm"
        and rule_route("先帮我从一号厂区的A库位拿料，再帮我去二号厂区的B库位拿料")[0] == "need_llm"
        and rule_route("执行流程A再执行流程B")[0] == "need_llm"
    )
    check("19a.任务流上下文注入Prompt且口语拿料/串联句不被贪婪规则吞噬", ok_19a)

    _cfg, _sessions, jarvis19, engine19, ex19, cid19 = make_env(["p1", "p2", "p0"], standby_point="p0")
    store19 = ex19._flow_store
    await store19.create({
        "name": "去一号厂区的A库位拿料",
        "nodes": [
            {"id": "n1", "type": "auto_drive", "params": {"goal_name": "p1"}},
            {"id": "n2", "type": "focklift", "params": {"pos": 150, "wait": 20, "tolerance": 20}},
            {"id": "n3", "type": "charge", "params": {"goal": "auto", "side": 0, "angle": 5, "waitTime": 10}},
        ],
        "edges": [
            {"from": "n1", "to": "n2", "on": "success"},
            {"from": "n1", "to": "n3", "on": "fail"},
        ],
    })
    await store19.create({
        "name": "去二号厂区的B库位拿料",
        "nodes": [
            {"id": "n1", "type": "auto_drive", "params": {"goal_name": "p2"}},
            {"id": "n2", "type": "focklift", "params": {"pos": 180, "wait": 20, "tolerance": 20}},
        ],
        "edges": [{"from": "n1", "to": "n2", "on": "success"}],
    })
    await store19.create({
        "name": "无限循环搬运",
        "entry": "n1",
        "loop": {"max_iterations": 0},
        "nodes": [
            {"id": "n1", "type": "auto_drive", "params": {"goal_name": "p1"}},
            {"id": "n2", "type": "auto_drive", "params": {"goal_name": "p2"}},
        ],
        "edges": [
            {"from": "n1", "to": "n2", "on": "success"},
            {"from": "n2", "to": "n1", "on": "success"},
        ],
    })
    await store19.create({
        "name": "无限等待流程",
        "nodes": [
            {"id": "n1", "type": "auto_drive", "params": {"goal_name": "p1"}},
            {"id": "n2", "type": "wait", "params": {"time": -1}},
        ],
        "edges": [{"from": "n1", "to": "n2", "on": "success"}],
    })

    ctx19 = {"client_id": cid19, "channel": "ptt", "wake_ok": True, "text": ""}
    # 单步 FLOW_START 不走复合编排，保持原有单流确认
    single_flow_intents = [{"name": "FLOW_START", "slots": {"name": "去一号厂区的A库位拿料"}, "raw_text": ""}]
    check("19b.单条FLOW_START保持原单流确认入口", not ex19.can_compile_compound_plan(single_flow_intents))

    # 两条已保存任务流 + 回待机点串联执行
    chained_intents = [
        {"name": "FLOW_START", "slots": {"name": "去一号厂区的A库位拿料"}, "raw_text": ""},
        {"name": "FLOW_START", "slots": {"name": "去二号厂区的B库位拿料"}, "raw_text": ""},
        {"name": "GOTO_GOAL", "slots": {"goal": "待机点"}, "raw_text": ""},
    ]
    check("19c.多条FLOW_START混编进入复合编排", ex19.can_compile_compound_plan(chained_intents))
    r19 = await ex19.handle_compound_plan(chained_intents, ctx19)
    utt19 = render(r19["utterance_key"], r19.get("utterance_params") or {})
    await ex19.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx19, "text": "确认"})
    st19 = await wait_engine_terminal(engine19)
    seq19 = [
        (r["node"].get("cmd"), r["node"].get("goal_name") if r["node"].get("cmd") == "auto_drive" else r["node"].get("pos"))
        for r in jarvis19.routes_started
    ]
    ok_19d = (
        r19["ok"]
        and r19.get("plan_segments") == 3
        and "第1步执行任务流去一号厂区的A库位拿料" in utt19
        and "第2步执行任务流去二号厂区的B库位拿料" in utt19
        and "第3步前往p0" in utt19
        and st19["flowStatus"] == "succeeded"
        and seq19 == [
            ("auto_drive", "p1"),
            ("focklift", 150),
            ("auto_drive", "p2"),
            ("focklift", 180),
            ("auto_drive", "p0"),
        ]
    )
    check("19d.两任务流+回待机点按序执行完成（保留内部fail边不影响主链路）", ok_19d, f"utt={utt19!r} seq={seq19}")

    # 循环流程与无限等待流程串联拦截
    r19_loop = await ex19.handle_compound_plan(
        [
            {"name": "FLOW_START", "slots": {"name": "无限循环搬运"}, "raw_text": ""},
            {"name": "GOTO_GOAL", "slots": {"goal": "p0"}, "raw_text": ""},
        ],
        ctx19,
    )
    r19_wait = await ex19.handle_compound_plan(
        [
            {"name": "FLOW_START", "slots": {"name": "无限等待流程"}, "raw_text": ""},
            {"name": "FLOW_START", "slots": {"name": "去二号厂区的B库位拿料"}, "raw_text": ""},
        ],
        ctx19,
    )
    r19_miss = await ex19.handle_compound_plan(
        [
            {"name": "FLOW_START", "slots": {"name": "不存在的流程"}, "raw_text": ""},
            {"name": "FLOW_START", "slots": {"name": "去二号厂区的B库位拿料"}, "raw_text": ""},
        ],
        ctx19,
    )
    check(
        "19e.循环流/无限等待流/不存在流串联均被安全拦截",
        (not r19_loop["ok"])
        and "循环流程" in (r19_loop.get("utterance_params") or {}).get("reason", "")
        and (not r19_wait["ok"])
        and "无限等待" in (r19_wait.get("utterance_params") or {}).get("reason", "")
        and r19_miss.get("error_code") == "flow_not_found",
        f"loop={r19_loop} wait={r19_wait} miss={r19_miss}",
    )

    # 20. PathPoint 别名解析（Prompt 注入 + 规则快路径 GOTO_GOAL + 复合 PICK_AT/PLACE_AT + QUERY_MAP_POINTS）
    p_alias = system_prompt(
        5,
        map_context={
            "points": ["p1", "p4_pre", "p4"],
            "point_aliases": {"p1": ["叉车区一号库位点", "一号库位"], "p4": ["冷库四号位"]},
        },
    )
    ok_20a = (
        "p1（别名：叉车区一号库位点/一号库位）" in p_alias
        and "p4（别名：冷库四号位）" in p_alias
        and find_path_point_name("叉车区一号库位", ["p1", "p4"], aliases={"p1": ["叉车区一号库位点"]}) == "p1"
        and find_path_point_name("冷库四号位点", ["p1", "p4"], aliases={"p4": ["冷库四号位"]}) == "p4"
    )
    check("20a.点位别名Prompt注入与加减「点」字容错匹配", ok_20a)

    profiles20 = {
        "p4": {
            "aliases": ["冷库四号位"],
            "pick": {
                "enabled": True,
                "mode": "blind",
                "approach_point": "p4_pre",
                "entry_height": 95,
                "post_lift_height": 180,
            },
        },
        "p1": {
            "aliases": ["叉车区一号库位点", "一号库位"],
            "place": {
                "enabled": True,
                "approach_point": "p1_pre",
                "pre_drop_height": 180,
                "drop_height": 95,
            },
        },
    }
    _cfg, _sessions, jarvis20, engine20, ex20, cid20 = make_env(
        ["p1_pre", "p1", "p4_pre", "p4"], point_profiles_data=profiles20
    )
    await jarvis20.get_state()  # 填充 _state_cache.map_name
    ctx20 = {"client_id": cid20, "channel": "ptt", "wake_ok": True, "text": ""}
    # 单步规则快路径说别名直接导航到 p1
    r20_goto = await ex20.handle({"name": "GOTO_GOAL", "slots": {"goal": "叉车区一号库位"}, "raw_text": "去叉车区一号库位"}, ctx20)
    # 查地图点位附带别名播报
    r20_q = await ex20.handle({"name": "QUERY_MAP_POINTS", "slots": {}, "raw_text": "有哪些点位"}, ctx20)
    # 复合指令说别名取货并运回别名放货
    r20_plan = await ex20.handle_compound_plan(
        [
            {"name": "PICK_AT", "slots": {"goal": "冷库四号位点"}, "raw_text": ""},
            {"name": "PLACE_AT", "slots": {"goal": "一号库位"}, "raw_text": ""},
        ],
        ctx20,
    )
    await ex20.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, {**ctx20, "text": "确认"})
    st20 = await wait_engine_terminal(engine20)
    ok_20b = (
        r20_goto["ok"]
        and jarvis20.controls[-1] == ("autodrive", {"goal_name": "p1"})
        and "p1（叉车区一号库位点）" in (r20_q.get("utterance_params") or {}).get("points", "")
        and r20_plan["ok"]
        and r20_plan.get("plan_steps") == 11
        and st20["flowStatus"] == "succeeded"
    )
    check("20b.说点位别名直通单步导航+复合取放货+点位列表播报", ok_20b, f"goto={r20_goto} q={r20_q} st={st20['flowStatus']}")

    # 21. run_utterance 端到端验证：多步确认仅播报步数（SAY/tts），界面保留明细（ASK/utterance）；单步不精简
    from types import SimpleNamespace
    import app.api.routes_voice as rv
    from app.tracer import Tracer

    profiles21 = {
        "p6": {
            "pick": {
                "enabled": True,
                "mode": "vision",
                "approach_point": "p4",
                "observe_height": 85,
                "entry_height": 85,
                "post_lift_height": 500,
            },
            "place": {
                "enabled": True,
                "approach_point": "p4",
                "pre_drop_height": 500,
                "drop_height": 85,
            },
        }
    }
    cfg21, sessions21, jarvis21, engine21, ex21, cid21 = make_env(
        ["p1", "p4", "p6"], point_profiles_data=profiles21
    )
    cfg21.setdefault("fork", {})["max_pos"] = 1000
    jarvis21.last_fork_info["fork_up"] = 1000
    bus21 = EventBus()
    tracer21 = Tracer(bus21)
    bus21.add_listener(tracer21.on_bus_event)
    tts_events21: list[dict] = []
    bus21.add_listener(lambda t, p: tts_events21.append(p) if t == "tts" else None)

    orig_synth = rv.synthesize

    async def fake_synth(text: str, style: str, cfg: dict) -> dict:
        return {"text": text, "audio_base64": None, "engine": "browser", "ms": 1}

    rv.synthesize = fake_synth
    try:
        # 21a: 多步 3 段任务（取货 -> 前往p1 -> 放货）
        req21a = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(
                    cfg=cfg21,
                    bus=bus21,
                    sessions=sessions21,
                    executor=ex21,
                    llm=FakeLLM([
                        {"intent": "PICK_AT", "slots": {"goal": "p6"}},
                        {"intent": "GOTO_GOAL", "slots": {"goal": "p1"}},
                        {"intent": "PLACE_AT", "slots": {"goal": "p6"}},
                    ]),
                    tracer=tracer21,
                    jarvis=jarvis21,
                    flow_store=None,
                    point_profiles=None,
                    vehicle_maps=None,
                    auto_localize=None,
                    voice_audit=None,
                )
            )
        )
        out21a = await rv.run_utterance(req21a, cid21, "ptt", "去p6取货到p1再回p6放货")
        says21a = [e["msg"] for e in tracer21.history(50) if e["cat"] == "SAY"]
        asks21a = [e["msg"] for e in tracer21.history(50) if e["cat"] == "ASK"]
        ok_21a = (
            out21a.get("succeed") is True
            and out21a.get("awaiting") is True
            and out21a.get("ttsText") == "确认执行以下3步任务吗"
            and "确认执行以下3步任务吗：第1步在p6栈板识别取货（前置点p4，观察85毫米，入叉85毫米，抬升500毫米，缩回）" in (out21a.get("utterance") or "")
            and "第2步前往p1" in (out21a.get("utterance") or "")
            and "第3步运回p6放货（前置点p4，对位500毫米，放货85毫米，缩回）" in (out21a.get("utterance") or "")
            and bool(tts_events21)
            and tts_events21[-1].get("text") == "确认执行以下3步任务吗"
            and tts_events21[-1].get("displayText") == out21a.get("utterance")
            and bool(says21a) and says21a[-1] == "确认执行以下3步任务吗"
            and bool(asks21a) and asks21a[-1] == out21a.get("utterance")
        )
        check("21a.run_utterance多步确认仅播报步数且ASK/utterance保留完整明细", ok_21a, f"tts={out21a.get('ttsText')!r} say={says21a[-1:]!r}")

        # 21b: 单步点位取货不精简语音
        req21b = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(
                    cfg=cfg21,
                    bus=bus21,
                    sessions=sessions21,
                    executor=ex21,
                    llm=FakeLLM([{"intent": "PICK_AT", "slots": {"goal": "p6"}}]),
                    tracer=tracer21,
                    jarvis=jarvis21,
                    flow_store=None,
                    point_profiles=None,
                    vehicle_maps=None,
                    auto_localize=None,
                    voice_audit=None,
                )
            )
        )
        out21b = await rv.run_utterance(req21b, cid21, "ptt", "去p6取货")
        says21b = [e["msg"] for e in tracer21.history(50) if e["cat"] == "SAY"]
        asks21b = [e["msg"] for e in tracer21.history(50) if e["cat"] == "ASK"]
        expected_21b = "确认执行：在p6栈板识别取货（前置点p4，观察85毫米，入叉85毫米，抬升500毫米，缩回）吗"
        ok_21b = (
            out21b.get("succeed") is True
            and "ttsText" not in out21b
            and out21b.get("utterance") == expected_21b
            and tts_events21[-1].get("text") == expected_21b
            and says21b[-1] == expected_21b
            and asks21b[-1] == expected_21b
        )
        check("21b.run_utterance单步点位取货确认语音与界面均保留完整参数", ok_21b, f"utt={out21b.get('utterance')!r} say={says21b[-1:]!r}")
    finally:
        rv.synthesize = orig_synth

    # 22. 单托物理载货守恒：Prompt 消歧示例 + 编译期硬拦截连续放货/连续取货，允许多轮取放与单步放货
    p22 = system_prompt(5)
    ok_22a = (
        "物理载货守恒" in p22
        and "去p6取货，运回p1，再回p6放货" in p22
        and '{"intent": "GOTO_GOAL", "slots": {"goal": "p1"}}' in p22
    )
    check("22a.Prompt含「运回中转vs最终放货」消歧规则与单托守恒约束", ok_22a)

    profiles22 = {
        "p6": {
            "pick": {
                "enabled": True,
                "mode": "vision",
                "approach_point": "p4",
                "observe_height": 85,
                "entry_height": 85,
                "post_lift_height": 500,
            },
            "place": {
                "enabled": True,
                "approach_point": "p4",
                "pre_drop_height": 500,
                "drop_height": 85,
            },
        },
        "p1": {
            "pick": {
                "enabled": True,
                "mode": "blind",
                "approach_point": "p7",
                "entry_height": 85,
                "post_lift_height": 500,
            },
            "place": {
                "enabled": True,
                "approach_point": "p7",
                "pre_drop_height": 500,
                "drop_height": 85,
            },
        },
    }
    cfg22, _sessions22, jarvis22, _engine22, ex22, cid22 = make_env(
        ["p1", "p4", "p6", "p7"], point_profiles_data=profiles22
    )
    cfg22.setdefault("fork", {})["max_pos"] = 1000
    jarvis22.last_fork_info["fork_up"] = 1000
    ctx22 = {"client_id": cid22, "channel": "ptt", "wake_ok": True, "text": ""}

    # p1 和 p6 均配置了放货点时，PICK(p6) -> PLACE(p1) -> PLACE(p6) 必须被编译期拦截
    r22_dbl_place = await ex22.handle_compound_plan(
        [
            {"name": "PICK_AT", "slots": {"goal": "p6"}, "raw_text": ""},
            {"name": "PLACE_AT", "slots": {"goal": "p1"}, "raw_text": ""},
            {"name": "PLACE_AT", "slots": {"goal": "p6"}, "raw_text": ""},
        ],
        ctx22,
    )
    # 连续两个 PLACE_AT 也必须拦截
    r22_two_place = await ex22.handle_compound_plan(
        [
            {"name": "PLACE_AT", "slots": {"goal": "p1"}, "raw_text": ""},
            {"name": "PLACE_AT", "slots": {"goal": "p6"}, "raw_text": ""},
        ],
        ctx22,
    )
    # 连续两个取货（PICK_AT -> PICK_AT 与 PICK_AT -> TASK_GET_PALLET）也必须拦截
    r22_dbl_pick = await ex22.handle_compound_plan(
        [
            {"name": "PICK_AT", "slots": {"goal": "p6"}, "raw_text": ""},
            {"name": "PICK_AT", "slots": {"goal": "p1"}, "raw_text": ""},
        ],
        ctx22,
    )
    r22_pick_gp = await ex22.handle_compound_plan(
        [
            {"name": "PICK_AT", "slots": {"goal": "p6"}, "raw_text": ""},
            {"name": "TASK_GET_PALLET", "slots": {"observe_height": 85, "get_pallet_height": 85}, "raw_text": ""},
        ],
        ctx22,
    )
    ok_22b = (
        not r22_dbl_place["ok"]
        and "连续放货" in (r22_dbl_place.get("utterance_params") or {}).get("reason", "")
        and "p1" in (r22_dbl_place.get("utterance_params") or {}).get("reason", "")
        and not r22_two_place["ok"]
        and "连续放货" in (r22_two_place.get("utterance_params") or {}).get("reason", "")
        and not r22_dbl_pick["ok"]
        and "连续取货" in (r22_dbl_pick.get("utterance_params") or {}).get("reason", "")
        and not r22_pick_gp["ok"]
        and "连续取货" in (r22_pick_gp.get("utterance_params") or {}).get("reason", "")
        and len(jarvis22.routes_started) == 0
    )
    check("22b.编译期硬拦截连续放货与连续取货（即使p1也配了放货点）", ok_22b, f"dbl_place={r22_dbl_place} dbl_pick={r22_dbl_pick}")

    # 合法序列：两轮完整取放（PICK->PLACE->PICK->PLACE）与单步放货（初始未知）均放行
    r22_two_rounds = await ex22.handle_compound_plan(
        [
            {"name": "PICK_AT", "slots": {"goal": "p6"}, "raw_text": ""},
            {"name": "PLACE_AT", "slots": {"goal": "p1"}, "raw_text": ""},
            {"name": "PICK_AT", "slots": {"goal": "p1"}, "raw_text": ""},
            {"name": "PLACE_AT", "slots": {"goal": "p6"}, "raw_text": ""},
        ],
        ctx22,
    )
    r22_single_place = await ex22.handle_compound_plan(
        [{"name": "PLACE_AT", "slots": {"goal": "p1"}, "raw_text": ""}],
        ctx22,
    )
    ok_22c = (
        r22_two_rounds["ok"]
        and r22_two_rounds.get("plan_segments") == 4
        and r22_single_place["ok"]
        and r22_single_place.get("utterance_key") == "confirm_task"
    )
    check("22c.多轮取放（PICK→PLACE→PICK→PLACE）与单步PLACE_AT正常放行", ok_22c, f"two={r22_two_rounds.get('ok')} single={r22_single_place.get('ok')}")


async def run_mock_e2e() -> None:
    """对接运行中的 mock-jarvis(:8080) + forkai-core(:19000) 做 HTTP/FlowEngine 闭环验证。"""
    import httpx

    base = "http://127.0.0.1:19000"
    async with httpx.AsyncClient(timeout=30) as c:
        code = (await c.post(f"{base}/api/pair/start")).json()["code"]
        token = (await c.post(f"{base}/api/pair/confirm", json={"code": code})).json()["pairToken"]
        h = {"Authorization": f"Bearer {token}"}
        # 现场解锁
        site_info = (await c.get(f"{base}/api/site", headers=h)).json()
        u = (await c.post(f"{base}/api/site/unlock", headers=h, json={"code": site_info["code"]})).json()
        check("E2E-1.配对与现场解锁", bool(u.get("succeed")), f"unlock={u}")

        # 触发两条可入流动作复合句（不依赖待机点是否存在于默认 mock 地图）
        r1 = (await c.post(f"{base}/api/voice/text", headers=h, json={"text": "升到150毫米然后去p1点"})).json()
        names = [i["name"] for i in r1.get("intents", [])]
        ok_ask = (
            r1.get("succeed")
            and names == ["FORK_LIFT_TO", "GOTO_GOAL"]
            and "确认执行以下2步任务吗：" in (r1.get("utterance") or "")
            and r1.get("ttsText") == "确认执行以下2步任务吗"
        )
        check("E2E-2.复合指令挂起整链确认（界面含明细，语音仅播报步数）", ok_ask, f"utt={r1.get('utterance')!r} tts={r1.get('ttsText')!r} intents={names}")

        r2 = (await c.post(f"{base}/api/voice/text", headers=h, json={"text": "确认"})).json()
        ok_start = r2.get("succeed") and "按顺序执行2步任务" in (r2.get("utterance") or "")
        st = {}
        for _ in range(80):
            st = (await c.get(f"{base}/api/flow-engine/status", headers=h)).json()
            if st.get("flowStatus") in ("succeeded", "failed", "cancelled"):
                break
            await asyncio.sleep(0.25)
        check(
            "E2E-3.确认后内联任务流串行跑完",
            ok_start and st.get("flowStatus") == "succeeded",
            f"start={r2.get('utterance')!r} flowStatus={st.get('flowStatus')} nodes={st.get('nodeStates')}",
        )
        await c.post(f"{base}/api/site/end", headers=h)


async def main() -> int:
    await run_unit_tests()
    if "--e2e" in sys.argv:
        await run_mock_e2e()
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = sum(1 for _, ok, _ in RESULTS if not ok)
    print(f"\n[compound] 合计: {passed}/{len(RESULTS)} 通过，{failed} 失败")
    for td in _TMP_DIRS:
        td.cleanup()
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
