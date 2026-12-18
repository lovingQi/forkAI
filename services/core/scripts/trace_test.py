#!/usr/bin/env python3
"""追踪模块检查。

离线：环形缓冲、任务生命周期、过期编号、任务流优先、总线映射、ContextVar。
在线：需 mock-jarvis(:8080) 与 forkai-core(:19000)。配对后发文本，并跑一条两节点任务流。

用法（services/core 目录下）：.venv/bin/python scripts/trace_test.py
"""
import asyncio
import sys
from pathlib import Path

import httpx

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.events import EventBus  # noqa: E402
from app.hmi.history import FlowHistory  # noqa: E402
from app.trace_observer import StateObserver  # noqa: E402
from app.tracer import Tracer  # noqa: E402

BASE = "http://127.0.0.1:19000"
RESULTS: list = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[TRACE] {'PASS' if cond else 'FAIL'}  {name}  {detail}")


class _Bus:
    def __init__(self):
        self.events = []
        self._listeners = []

    def add_listener(self, fn):
        self._listeners.append(fn)

    def broadcast(self, type_, payload):
        self.events.append((type_, payload))
        for fn in list(self._listeners):
            fn(type_, payload)


def test_offline() -> None:
    bus = _Bus()
    tracer = Tracer(bus, 3)
    for i in range(5):
        tracer.emit("OBS", str(i))
    hist = tracer.history(10)
    check("容量只留最近3条", [e["msg"] for e in hist] == ["2", "3", "4"], str([e["msg"] for e in hist]))

    bus2 = _Bus()
    tr = Tracer(bus2, 50)
    tr.mission_begin("voice-1", "voice", "前进", [{"id": "s0", "status": "queued", "call": "drive.forward()", "label": "前进", "inserted": False, "note": None}])
    tr.mission_step("voice-1", "s0", "running")
    tr.mission_step("voice-1", "s0", "sent")
    tr.mission_status("voice-1", "succeeded")
    mission = tr.current_mission()
    check(
        "任务生命周期到终态",
        mission["status"] == "succeeded" and mission["steps"][0]["status"] == "sent" and mission["endedTs"],
        str(mission["status"]),
    )
    before = mission["steps"][0]["status"]
    tr.mission_step("stale", "s0", "failed")
    tr.mission_status("stale", "failed")
    check("过期编号被忽略", tr.current_mission()["steps"][0]["status"] == before and tr.current_mission()["status"] == "succeeded")

    tr.mission_begin("flow-1", "flow", "取货", [{"id": "n1", "status": "running", "call": "fork.lift(pos=150)", "label": "货叉", "inserted": False, "note": None}])
    tr.mission_status("flow-1", "running")
    tr.mission_begin("voice-2", "voice", "不要覆盖", [{"id": "s0", "status": "queued"}])
    check("任务流优先不被语音覆盖", tr.current_mission()["traceId"] == "flow-1" and tr.current_mission()["source"] == "flow")

    tr.mission_insert("flow-1", "n1", {"id": "auto-charge", "call": "task.charge(goal=auto)", "label": "低电量自动充电", "status": "running"})
    tr.mission_sync("flow-1", {"n1": "paused"}, "paused")
    steps = {s["id"]: s for s in tr.current_mission()["steps"]}
    check(
        "插入步骤在同步后仍在",
        steps["n1"]["status"] == "paused" and steps["auto-charge"]["inserted"] is True and steps["auto-charge"]["status"] == "running",
    )

    eb = EventBus()
    tr3 = Tracer(eb, 80)
    eb.add_listener(tr3.on_bus_event)
    eb.broadcast("tts", {"text": "好的，前进", "ttsEngine": "piper"})
    eb.broadcast("watchdog_stop", {})
    eb.broadcast("site_changed", {"holderClientId": "c1"})
    eb.broadcast("site_changed", {"holderClientId": None, "reason": "estop"})
    eb.broadcast("wake_armed", {"clientId": "c1"})
    eb.broadcast("flow_jarvis_lost", {"failures": 1})
    eb.broadcast("flow_jarvis_lost", {"failures": 2})
    eb.broadcast("flow_jarvis_back", {})
    eb.broadcast("flow_charge_full", {"battery": 80})
    eb.broadcast("trace", {"cat": "OBS"})
    cats = [(e["cat"], e["msg"], (e.get("data") or {}).get("metric", {}).get("where")) for e in tr3.history(80)]
    check("SAY 本地 piper", any(c == "SAY" and w == "local" and "前进" in m for c, m, w in cats))
    check("看门狗 GUARD", any(c == "GUARD" and "看门狗" in m for c, m, w in cats))
    check("急停 GUARD", any("急停触发" in m for c, m, w in cats))
    check("唤醒 HEAR", any(c == "HEAR" and "唤醒窗口" in m for c, m, w in cats))
    check("失联只记一次", sum(1 for c, m, w in cats if "失联" in m) == 1)
    check("恢复 LINK", any("车端恢复" in m for c, m, w in cats))
    check("充满 GUARD", any("等待人工继续" in m for c, m, w in cats))
    check("trace 事件不回环", sum(1 for c, m, w in cats if c == "SAY") == 1)

    route_steps = [
        {
            "id": "route",
            "status": "running",
            "call": "route_nav(x=10, y=21, th=-1)",
            "label": "前往 10, 21，朝向 -1",
            "inserted": False,
            "note": None,
        }
    ]
    tr.mission_begin("route-1", "route", "自由导航", route_steps)
    tr.mission_begin("voice-r", "voice", "不要覆盖路线", [{"id": "s0", "status": "queued"}])
    current = tr.current_mission()
    check(
        "运行中的路线任务不被语音覆盖",
        current["traceId"] == "route-1" and current["source"] == "route" and current["status"] == "running",
    )
    tr.mission_status("route-1", "succeeded")
    tr.mission_begin("voice-r2", "voice", "可以覆盖", [{"id": "s0", "status": "queued"}])
    check("路线收口后语音可以建立任务", tr.current_mission()["traceId"] == "voice-r2")

    tr.mission_begin("route-2", "route", "自由导航", route_steps)
    tr.mission_begin(
        "flow-2",
        "flow",
        "取货",
        [{"id": "n1", "status": "running", "call": "fork.lift(pos=150)", "label": "货叉", "inserted": False, "note": None}],
    )
    current = tr.current_mission()
    check(
        "任务流可以覆盖运行中的路线任务",
        current["traceId"] == "flow-2" and current["source"] == "flow",
    )

    def arm(obs, routes, mode):
        obs._baseline = False
        obs._prev = {
            "mode": mode,
            "routes": routes,
            "alarm": "normal",
            "battery": 100,
            "charing": False,
        }

    def vehicle(routes, mode="Idle"):
        return {
            "mode": mode,
            "current_routes": {"routes": routes},
            "alarm": "normal",
            "battery": 100,
            "charing": False,
        }

    tr_route = Tracer(_Bus(), 20)
    tr_route.mission_begin("route-obs", "route", "自由导航", route_steps)
    obs_route = StateObserver({}, None, tr_route)
    arm(obs_route, "ActiveMode", "ModeRouteNav")
    obs_route._diff(vehicle("TEMP_DEFAULT"))
    closed = tr_route.current_mission()
    check(
        "TEMP_DEFAULT 收口路线任务",
        closed["status"] == "succeeded" and closed["steps"][0]["status"] == "done" and closed["endedTs"],
        str(closed["status"]),
    )

    tr_idle = Tracer(_Bus(), 20)
    tr_idle.mission_begin("route-idle", "route", "自由导航", route_steps)
    obs_idle = StateObserver({}, None, tr_idle)
    arm(obs_idle, "ActiveMode", "ModeRouteNav")
    obs_idle._diff(vehicle(""))
    stayed = tr_idle.current_mission()
    check(
        "空字符串不收口",
        stayed["status"] == "running" and stayed["steps"][0]["status"] == "running",
        str(stayed["status"]),
    )

    tr_flow = Tracer(_Bus(), 20)
    tr_flow.mission_begin(
        "flow-obs",
        "flow",
        "取货",
        [{"id": "n1", "status": "running", "call": "fork.lift(pos=150)", "label": "货叉", "inserted": False, "note": None}],
    )
    obs_flow = StateObserver({}, None, tr_flow)
    arm(obs_flow, "ActiveMode", "ModeRouteNav")
    obs_flow._diff(vehicle("TEMP_DEFAULT"))
    kept = tr_flow.current_mission()
    check(
        "flow 任务不被路线收口改写",
        kept["source"] == "flow" and kept["status"] == "running" and kept["steps"][0]["status"] == "running",
        str(kept["status"]),
    )

    # ---- 外部调度（如 7273）路线追踪、步骤切换、终态归因与 history.jsonl 落盘 ----
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        hist_path = Path(tmpdir) / "history.jsonl"
        hist = FlowHistory(hist_path)
        tr_ext = Tracer(_Bus(), 100)
        obs_ext = StateObserver({}, None, tr_ext, history=hist)
        arm(obs_ext, "TEMP_DEFAULT", "Idle")

        # 1) 内部路线（voice_/console_/ActiveMode）不应误判为外部调度
        obs_ext._diff({
            "mode": "ModeFocklift",
            "status": "ModeFocklift,lifting",
            "current_routes": {"id": "", "key": "a", "routes": "voice_focklift_123", "status": "running"},
            "alarm": "normal",
            "battery": 80,
            "charing": False,
        })
        check("voice_ 路线不误判为 external", tr_ext.current_mission() is None and len(hist.recent(10)) == 0)

        obs_ext._diff({
            "mode": "Idle",
            "status": "Idle",
            "current_routes": {"id": "", "key": "a", "routes": "TEMP_DEFAULT", "status": "running"},
            "alarm": "normal",
            "battery": 80,
            "charing": False,
        })

        # 2) 7273 外部路线启动与多步切换
        obs_ext._diff({
            "mode": "ModeFollowBack",
            "status": "ModeFollowBack,follow to p1",
            "current_routes": {"id": "", "key": "a11", "routes": "follow_backp1-p2", "status": "running"},
            "alarm": "normal",
            "battery": 65,
            "charing": False,
            "faults": {"active": [], "task_error": None, "last_route_result": None},
        })
        m1 = tr_ext.current_mission()
        check(
            "7273 外部路线自动建 external mission",
            bool(m1)
            and m1["source"] == "external"
            and m1["title"] == "follow_backp1-p2"
            and m1["status"] == "running"
            and m1["steps"][0]["call"] == "key=a11 · ModeFollowBack"
            and "follow to p1" in m1["steps"][0]["label"],
            str(m1),
        )
        # 运行中的外部路线不被语音任务覆盖
        tr_ext.mission_begin("voice-block", "voice", "问电量", [{"id": "s0", "status": "running"}])
        check("运行中外部路线不被语音覆盖", tr_ext.current_mission()["source"] == "external")

        # 步骤切换：a11 -> a -> a111 (Wait)
        obs_ext._diff({
            "mode": "ModeFollowBack",
            "status": "ModeFollowBack,follow to p2",
            "current_routes": {"id": "", "key": "a", "routes": "follow_backp1-p2", "status": "running"},
            "alarm": "normal",
            "battery": 65,
            "charing": False,
            "faults": {"active": [], "task_error": None, "last_route_result": None},
        })
        obs_ext._diff({
            "mode": "Wait",
            "status": "Wait,waiting",
            "current_routes": {"id": "", "key": "a111", "routes": "follow_backp1-p2", "status": "running"},
            "alarm": "normal",
            "battery": 65,
            "charing": False,
            "faults": {"active": [], "task_error": None, "last_route_result": None},
        })
        m2 = tr_ext.current_mission()
        check(
            "外部路线步骤切换更新 mission steps",
            len(m2["steps"]) == 3
            and m2["steps"][0]["status"] == "done"
            and m2["steps"][1]["status"] == "done"
            and m2["steps"][2]["status"] == "running"
            and "key=a111" in m2["steps"][2]["call"],
            str(m2["steps"]),
        )
        ext_traces = [e for e in tr_ext.history(100) if e["traceId"] == m2["traceId"] and e["cat"] == "TASK"]
        check("外部路线 TRACE 记起止与步骤切换", len(ext_traces) >= 3, str([e["msg"] for e in ext_traces]))

        # 3) 外部路线正常结束并写入 history.jsonl
        obs_ext._diff({
            "mode": "Idle",
            "status": "Idle",
            "current_routes": {"id": "", "key": "a", "routes": "TEMP_DEFAULT", "status": "running"},
            "alarm": "normal",
            "battery": 65,
            "charing": False,
            "faults": {"active": [], "task_error": None, "last_route_result": {"routes": "follow_backp1-p2", "state": "SUCCESS", "seq": 1}},
        })
        m3 = tr_ext.current_mission()
        recs = hist.recent(10)
        check(
            "外部路线成功收口并落盘 history",
            m3["status"] == "succeeded"
            and m3["steps"][-1]["status"] == "done"
            and len(recs) == 1
            and recs[0]["source"] == "external"
            and recs[0]["flowName"] == "follow_backp1-p2"
            and recs[0]["status"] == "succeeded",
            str(recs),
        )

        # 4) 外部路线失败（带 task_error 错误码）并落盘 failure 详情
        obs_ext._diff({
            "mode": "ModeAutoGetPallet",
            "status": "ModeAutoGetPallet,detecting",
            "current_routes": {"id": "job42", "key": "pick1", "routes": "ums_pick_A1", "status": "running"},
            "alarm": "normal",
            "battery": 64,
            "charing": False,
            "faults": {"active": [], "task_error": None, "last_route_result": {"routes": "follow_backp1-p2", "state": "SUCCESS", "seq": 1}},
        })
        obs_ext._diff({
            "mode": "Idle",
            "status": "Idle",
            "current_routes": {"id": "", "key": "a", "routes": "TEMP_DEFAULT", "status": "running"},
            "alarm": "normal",
            "battery": 64,
            "charing": False,
            "faults": {
                "active": [],
                "task_error": {"code": "ERROR1016", "detail": "相机无法识别到栈板", "seq": 9, "ts": "2026-12-17 15:00:00"},
                "last_route_result": {"routes": "ums_pick_A1", "state": "FAIL", "seq": 2},
            },
        })
        m4 = tr_ext.current_mission()
        recs2 = hist.recent(10)
        check(
            "外部路线失败记录错误码与步骤",
            m4["status"] == "failed"
            and recs2[0]["source"] == "external"
            and recs2[0]["flowName"] == "ums_pick_A1 #job42"
            and recs2[0]["status"] == "failed"
            and recs2[0]["failedNodeId"] == "pick1"
            and recs2[0]["failure"]["code"] == "ERROR1016",
            str(recs2[0]),
        )

        # 5) 外部路线被中断（INTERRUPT 且无报错）记为 cancelled
        obs_ext._diff({
            "mode": "ModeFollowBack",
            "status": "ModeFollowBack,follow to p3",
            "current_routes": {"id": "", "key": "s1", "routes": "ums_move_p3", "status": "running"},
            "alarm": "normal",
            "battery": 64,
            "charing": False,
            "faults": {
                "active": [],
                "task_error": {"code": "ERROR1016", "detail": "相机无法识别到栈板", "seq": 9, "ts": "2026-12-17 15:00:00"},
                "last_route_result": {"routes": "ums_pick_A1", "state": "FAIL", "seq": 2},
            },
        })
        obs_ext._diff({
            "mode": "Idle",
            "status": "Idle",
            "current_routes": {"id": "", "key": "a", "routes": "TEMP_DEFAULT", "status": "running"},
            "alarm": "normal",
            "battery": 64,
            "charing": False,
            "faults": {
                "active": [],
                "task_error": {"code": "ERROR1016", "detail": "相机无法识别到栈板", "seq": 9, "ts": "2026-12-17 15:00:00"},
                "last_route_result": {"routes": "ums_move_p3", "state": "INTERRUPT", "seq": 3},
            },
        })
        recs3 = hist.recent(10)
        check(
            "外部路线 INTERRUPT 且无新错记为 cancelled（不复用旧 task_error）",
            tr_ext.current_mission()["status"] == "cancelled"
            and recs3[0]["status"] == "cancelled"
            and "failure" not in recs3[0],
            str(recs3[0]),
        )

        # 6) 连续切换两条外部路线 + 步骤上限裁剪（最多 8 步）
        for i in range(12):
            obs_ext._diff({
                "mode": "ModeFollowBack" if i % 2 == 0 else "Wait",
                "status": f"step {i}",
                "current_routes": {"id": "", "key": f"k{i}", "routes": "loop_route", "status": "running"},
                "alarm": "normal",
                "battery": 64,
                "charing": False,
            })
        check("循环外部路线步骤列表裁剪上限为 8", len(tr_ext.current_mission()["steps"]) == 8)

        # 7) 服务启动首帧（baseline）车已在跑外部路线时立即挂载
        tr_base = Tracer(_Bus(), 50)
        obs_base = StateObserver({}, None, tr_base, history=hist)
        init_state = {
            "mode": "ModeFollowBack",
            "status": "ModeFollowBack,follow to p1",
            "current_routes": {"id": "", "key": "a11", "routes": "follow_backp1-p2", "status": "running"},
            "alarm": "normal",
            "battery": 65,
            "charing": False,
        }
        obs_base._prev = obs_base._snap(init_state)
        obs_base._baseline = False
        obs_base._sync_external(init_state, obs_base._prev)
        check(
            "首帧已在跑外部路线立即建 mission",
            bool(tr_base.current_mission())
            and tr_base.current_mission()["source"] == "external"
            and tr_base.current_mission()["title"] == "follow_backp1-p2",
        )

        # 8) 地图到达（autodrive / source=route）收口并写入 history.jsonl + 瞬时到位防卡死收口
        hist_r = FlowHistory(Path(tmpdir) / "route_history.jsonl")
        tr_ad = Tracer(_Bus(), 50)
        obs_ad = StateObserver({}, None, tr_ad, history=hist_r)
        arm(obs_ad, "ActiveMode", "ModeAutoDrive")
        tr_ad.mission_begin(
            "ad-1",
            "route",
            "前往 p1",
            [{"id": "route", "call": "autodrive(goal=p1)", "label": "自动导航前往 p1", "status": "running", "inserted": False, "note": None}],
        )
        obs_ad._diff(vehicle("TEMP_DEFAULT", mode="Stop"))
        ad_recs = hist_r.recent(10)
        check(
            "地图到达收口并落盘 history",
            tr_ad.current_mission()["status"] == "succeeded"
            and len(ad_recs) == 1
            and ad_recs[0]["source"] == "backend"
            and ad_recs[0]["flowName"] == "前往 p1"
            and ad_recs[0]["status"] == "succeeded",
            str(ad_recs),
        )

        # 瞬时到位（未观测到 ActiveMode 且在 TEMP_DEFAULT+Stop 停留 >=3s）防卡死收口
        tr_fast = Tracer(_Bus(), 50)
        obs_fast = StateObserver({}, None, tr_fast, history=hist_r)
        arm(obs_fast, "TEMP_DEFAULT", "Stop")
        tr_fast.mission_begin(
            "ad-fast",
            "route",
            "前往 p2",
            [{"id": "route", "call": "autodrive(goal=p2)", "label": "自动导航前往 p2", "status": "running", "inserted": False, "note": None}],
        )
        tr_fast._mission["startedTs"] -= 3500
        obs_fast._diff(vehicle("TEMP_DEFAULT", mode="Stop"))
        check(
            "瞬时到位路线超时兜底收口防卡死",
            tr_fast.current_mission()["status"] == "succeeded",
            str(tr_fast.current_mission()),
        )

        # 9) 语音 GOTO_GOAL 走 autodrive + 严格 PathPoint 校验 + route mission 建立与收口
        from app.executor import IntentExecutor  # noqa: E402
        from app.speak import render  # noqa: E402

        class _FakeJarvis:
            def __init__(self, pts, docks=None, fork_cur_dis=0, fork_height=100):
                self._pts = list(pts)
                self._docks = list(docks or [])
                self._fork_cur_dis = fork_cur_dis
                self.last_fork_info = {
                    "fork_down": 75,
                    "fork_up": 1500,
                    "fork_max_dis": 599,
                    "fork_cur_dis": fork_cur_dis,
                    "fork_height": fork_height,
                }
                self.calls = []
                self.routes = []

            async def path_point_names(self):
                return list(self._pts)

            async def dock_names(self):
                return list(self._docks)

            async def get_state(self):
                return {
                    "fork_info": dict(self.last_fork_info),
                    "score": 953,
                    "localization_mode": "3d",
                    "alarm": "normal",
                }

            async def control(self, action, payload=None):
                self.calls.append((action, payload))
                return {"succeed": True}

            async def start_route(self, route):
                self.routes.append(route)
                return {"succeed": True}

        class _FakeSessions:
            def has_site(self, _cid):
                return True

            def is_wake_armed(self, _cid):
                return True

        async def _verify_voice_autodrive():
            fj = _FakeJarvis(["p1", "p2", "p3", "p4"], docks=["1号充电桩"], fork_cur_dis=20)
            tr_v = Tracer(_Bus(), 80)
            ex = IntentExecutor({}, _FakeSessions(), fj, None)
            ex.set_tracer(tr_v)
            ctx = {"client_id": "c1", "channel": "ptt"}

            # 1) GOTO_GOAL → autodrive + route mission
            voice_tid = tr_v.begin("utterance", "去P1点")
            tr_v.mission_begin(voice_tid, "voice", "去P1点", [{"id": "s0", "status": "running"}])
            res_ok = await ex.handle({"name": "GOTO_GOAL", "slots": {"goal": "P1点"}, "raw_text": "去P1点"}, ctx)
            tr_v.mission_step(voice_tid, "s0", "sent")
            tr_v.mission_status(voice_tid, "succeeded")
            m_after = tr_v.current_mission()

            calls_before = len(fj.calls)
            res_miss = await ex.handle({"name": "GOTO_GOAL", "slots": {"goal": "p99"}, "raw_text": "去p99"}, ctx)
            miss_utt = render(res_miss.get("utterance_key") or "", res_miss.get("utterance_params") or {})
            check(
                "语音 GOTO_GOAL 走 autodrive 并切为 route mission（不被 voice 收口覆盖）",
                res_ok.get("ok") is True
                and fj.calls == [("autodrive", {"goal_name": "p1"})]
                and bool(m_after)
                and m_after.get("source") == "route"
                and m_after.get("status") == "running"
                and m_after.get("title") == "前往 p1",
                f"calls={fj.calls} mission={m_after}",
            )
            check(
                "语音 GOTO_GOAL 不存在点位拦截并播报「未找到点位」",
                res_miss.get("ok") is False
                and res_miss.get("error_code") == "point_not_found"
                and miss_utt == "未找到点位"
                and len(fj.calls) == calls_before,
                f"res={res_miss} utt={miss_utt!r} calls={fj.calls}",
            )

            # 2) 回充统一走 TASK_CHARGE(cmd=charge) + route mission；缺 Dock 时拦截报「未找到充电桩」
            res_chg = await ex.handle({"name": "TASK_CHARGE", "slots": {}, "raw_text": "回充"}, ctx)
            chg_utt = render(res_chg.get("utterance_key") or "", res_chg.get("utterance_params") or {})
            m_chg = tr_v.current_mission()
            check(
                "语音回充统一走 TASK_CHARGE(cmd=charge) 并建 route mission",
                res_chg.get("ok") is True
                and chg_utt == "好的，前往最近充电桩充电"
                and fj.routes[-1]["content"]["a"]["cmd"] == "charge"
                and fj.routes[-1]["content"]["a"]["goal"] == "auto"
                and m_chg.get("source") == "route"
                and m_chg.get("status") == "running"
                and "充电" in m_chg.get("title", ""),
                f"utt={chg_utt!r} route={fj.routes[-1]} mission={m_chg}",
            )

            fj_nodock = _FakeJarvis(["p1", "p2"], docks=[])
            ex_nd = IntentExecutor({}, _FakeSessions(), fj_nodock, None)
            ex_nd.set_tracer(Tracer(_Bus(), 20))
            res_nd = await ex_nd.handle({"name": "TASK_CHARGE", "slots": {}, "raw_text": "回充"}, ctx)
            nd_utt = render(res_nd.get("utterance_key") or "", res_nd.get("utterance_params") or {})
            res_nd_legacy = await ex_nd.handle({"name": "DOCK", "slots": {}, "raw_text": "回充"}, ctx)
            check(
                "地图无 Dock 时语音回充与旧 DOCK 均拦截报「未找到充电桩」且不下发车端",
                res_nd.get("ok") is False
                and res_nd.get("error_code") == "dock_not_found"
                and nd_utt == "未找到充电桩"
                and res_nd_legacy.get("error_code") == "dock_not_found"
                and not fj_nodock.calls
                and not fj_nodock.routes,
                f"res={res_nd} utt={nd_utt!r}",
            )

            # 3) TASK_FOLLOW_BACK 严格 PathPoint 校验（直达 + 追问）+ route mission
            routes_n = len(fj.routes)
            res_fb_bad = await ex.handle(
                {"name": "TASK_FOLLOW_BACK", "slots": {"start_name": "p1", "target_name": "p99"}, "raw_text": "从p1到p99"},
                ctx,
            )
            fb_bad_utt = render(res_fb_bad.get("utterance_key") or "", res_fb_bad.get("utterance_params") or {})
            check(
                "TASK_FOLLOW_BACK 缺省终点直接拦截报「未找到点位」",
                res_fb_bad.get("ok") is False
                and res_fb_bad.get("error_code") == "point_not_found"
                and fb_bad_utt == "未找到点位"
                and len(fj.routes) == routes_n,
                f"res={res_fb_bad} utt={fb_bad_utt!r}",
            )
            # 追问阶段输入不存在起点也立即拦截
            r_ask = await ex.handle({"name": "TASK_FOLLOW_BACK", "slots": {"get_pallet": True}, "raw_text": "盲叉取货"}, ctx)
            r_bad_start = await ex.handle({"name": "UNKNOWN", "slots": {}, "raw_text": "p88点"}, {**ctx, "text": "p88点"})
            check(
                "TASK_FOLLOW_BACK 追问阶段不存在起点立即拦截",
                r_ask.get("awaiting") is True
                and r_bad_start.get("ok") is False
                and r_bad_start.get("error_code") == "point_not_found",
                f"ask={r_ask} bad={r_bad_start}",
            )
            # 正常点到点：确认后下发并切 route mission
            r_fb_cf = await ex.handle(
                {"name": "TASK_FOLLOW_BACK", "slots": {"start_name": "P1点", "target_name": "P4点"}, "raw_text": "从P1点到P4点"},
                ctx,
            )
            r_fb_go = await ex.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, ctx)
            m_fb = tr_v.current_mission()
            check(
                "TASK_FOLLOW_BACK 确认执行后建 route mission（RUNNING）",
                r_fb_cf.get("awaiting") is True
                and r_fb_go.get("ok") is True
                and fj.routes[-1]["content"]["a"]["cmd"] == "follow_back"
                and fj.routes[-1]["content"]["a"]["start_name"] == "p1"
                and fj.routes[-1]["content"]["a"]["target_name"] == "p4"
                and m_fb.get("source") == "route"
                and m_fb.get("status") == "running"
                and "p1→p4" in m_fb.get("title", ""),
                f"mission={m_fb}",
            )

            # 4) TASK_GET_PALLET / TASK_HEAD / TASK_RESET 均建 route mission
            for it, want_cmd in [
                ({"name": "TASK_GET_PALLET", "slots": {}, "raw_text": "识别栈板"}, "get_pallet"),
                ({"name": "TASK_HEAD", "slots": {"angle": 90}, "raw_text": "原地转90度"}, "head"),
                ({"name": "TASK_RESET", "slots": {"needforkreset": True}, "raw_text": "货叉复位"}, "reset_task"),
            ]:
                r_t = await ex.handle(it, ctx)
                m_t = tr_v.current_mission()
                check(
                    f"语音 {it['name']} 建 route mission（RUNNING）",
                    r_t.get("ok") is True
                    and fj.routes[-1]["content"]["a"]["cmd"] == want_cmd
                    and m_t.get("source") == "route"
                    and m_t.get("status") == "running",
                    f"cmd={fj.routes[-1]['content']['a']} mission={m_t}",
                )

            # 5) 货叉伸缩语音控制：超阈值确认 + 确认后下发 voice_forkextend_*
            r_ext_cf = await ex.handle({"name": "FORK_EXTEND_OUT", "slots": {}, "raw_text": "伸出货叉"}, ctx)
            r_ext_go = await ex.handle({"name": "CONFIRM", "slots": {}, "raw_text": "确认"}, ctx)
            r_ext_small = await ex.handle({"name": "FORK_EXTEND_TO", "slots": {"n": 50}, "raw_text": "叉尺调到50毫米"}, ctx)
            check(
                "货叉伸缩语音支持超阈值确认与直接下发 voice_forkextend",
                r_ext_cf.get("awaiting") is True
                and r_ext_cf.get("utterance_key") == "confirm_fork_extend"
                and r_ext_go.get("ok") is True
                and fj.routes[-2]["name"].startswith("voice_forkextend_")
                and fj.routes[-2]["content"]["a"] == {"cmd": "forkextend", "pos": 599, "wait": 20, "tolerance": 5}
                and r_ext_small.get("ok") is True
                and fj.routes[-1]["content"]["a"] == {"cmd": "forkextend", "pos": 50, "wait": 20, "tolerance": 5},
                f"cf={r_ext_cf} last2={fj.routes[-2:]}",
            )

            # 6) 货叉/叉尺相对微调（基于当前高度/前移加减，超阈值走确认，低阈值直接下发）
            r_ld = await ex.handle({"name": "FORK_LIFT_DELTA", "slots": {"delta": 50}, "raw_text": "升一点"}, ctx)
            r_ed = await ex.handle({"name": "FORK_EXTEND_DELTA", "slots": {"delta": 50}, "raw_text": "伸一点"}, ctx)
            r_ld_big = await ex.handle({"name": "FORK_LIFT_DELTA", "slots": {"delta": 200}, "raw_text": "再升200毫米"}, ctx)
            ex._dialogue.cancel("c1")
            check(
                "货叉与叉尺相对微调按当前值加减并保留超阈值安全确认",
                r_ld.get("ok") is True
                and fj.routes[-2]["content"]["a"]["cmd"] == "focklift"
                and fj.routes[-2]["content"]["a"]["pos"] == 150
                and r_ed.get("ok") is True
                and fj.routes[-1]["content"]["a"]["cmd"] == "forkextend"
                and fj.routes[-1]["content"]["a"]["pos"] == 70
                and r_ld_big.get("awaiting") is True
                and r_ld_big.get("utterance_key") == "confirm_fork",
                f"last2={fj.routes[-2:]} big={r_ld_big}",
            )

            # 7) 查询点位、定位状态、叉尺位置与「知道了」确认报错
            r_pts = await ex.handle({"name": "QUERY_MAP_POINTS", "slots": {}, "raw_text": "有哪些点位"}, ctx)
            u_pts = render(r_pts.get("utterance_key") or "", r_pts.get("utterance_params") or {})
            r_loc = await ex.handle({"name": "QUERY_LOCALIZATION", "slots": {}, "raw_text": "定位怎么样"}, ctx)
            u_loc = render(r_loc.get("utterance_key") or "", r_loc.get("utterance_params") or {})
            r_ext_q = await ex.handle({"name": "QUERY_FORK_EXTEND", "slots": {}, "raw_text": "叉尺多少"}, ctx)
            u_ext_q = render(r_ext_q.get("utterance_key") or "", r_ext_q.get("utterance_params") or {})

            class _AckEngine:
                def __init__(self):
                    self.acked = False
                    self.fail = {"code": "ERROR1016"}

                def is_busy(self):
                    return False

                def last_failure(self):
                    return self.fail

                def is_failure_acked(self):
                    return self.acked

                def ack_failure(self):
                    self.acked = True
                    return True

            eng_ack = _AckEngine()
            ex.set_flow_engine(eng_ack)
            r_ack1 = await ex.handle({"name": "ACK_FAILURE", "slots": {}, "raw_text": "知道了"}, ctx)
            u_ack1 = render(r_ack1.get("utterance_key") or "", {})
            r_ack2 = await ex.handle({"name": "ACK_FAILURE", "slots": {}, "raw_text": "知道了"}, ctx)
            u_ack2 = render(r_ack2.get("utterance_key") or "", {})
            check(
                "查询点位/定位/叉尺与语音「知道了」确认报错",
                u_pts == "当前地图共有4个点位：p1、p2、p3、p4"
                and u_loc == "当前3D定位正常，定位分953"
                and u_ext_q == "当前叉尺位置20毫米"
                and u_ack1 == "好的，已确认报错"
                and eng_ack.acked is True
                and u_ack2 == "当前没有待确认的报错",
                f"pts={u_pts!r} loc={u_loc!r} ext={u_ext_q!r} ack={u_ack1!r}/{u_ack2!r}",
            )

            # 8) route mission 被 INTERRUPT 中止时收口为 cancelled
            tr_int = Tracer(_Bus(), 20)
            hist_int = FlowHistory(Path(tmpdir) / "int_history.jsonl")
            obs_int = StateObserver({}, None, tr_int, history=hist_int)
            arm(obs_int, "voice_head_1", "ModeHead")
            tr_int.mission_begin("r-int", "route", "原地旋转 90°", [{"id": "route", "call": "head(angle=90)", "label": "原地旋转 90°", "status": "running", "inserted": False, "note": None}])
            obs_int._diff({
                "mode": "Stop",
                "current_routes": {"routes": "TEMP_DEFAULT"},
                "alarm": "normal",
                "battery": 80,
                "charing": False,
                "faults": {"active": [], "task_error": None, "last_route_result": {"routes": "voice_head_1", "state": "INTERRUPT", "seq": 1}},
            })
            int_recs = hist_int.recent(5)
            check(
                "单条语音长任务被中断（INTERRUPT）收口为 cancelled",
                tr_int.current_mission()["status"] == "cancelled"
                and bool(int_recs)
                and int_recs[0]["status"] == "cancelled",
                f"mission={tr_int.current_mission()} recs={int_recs}",
            )

        asyncio.run(_verify_voice_autodrive())


async def _ctx_child(tracer: Tracer) -> None:
    tracer.emit("OBS", "child")


def test_context() -> None:
    async def main():
        bus = _Bus()
        tracer = Tracer(bus, 20)
        tid = tracer.begin("utterance", "ctx")
        await asyncio.create_task(_ctx_child(tracer))
        msgs = [e for e in tracer.history(20) if e["msg"] == "child"]
        check("ContextVar 传到子任务", bool(msgs) and msgs[0]["traceId"] == tid, str(msgs[:1]))

    asyncio.run(main())


async def online() -> None:
    async with httpx.AsyncClient(timeout=30, trust_env=False) as c:
        health = await c.get(f"{BASE}/api/health")
        check("core 在线", health.status_code == 200, health.text[:80])
        code = (await c.post(f"{BASE}/api/pair/start")).json()["code"]
        conf = (await c.post(f"{BASE}/api/pair/confirm", json={"code": code})).json()
        token = conf["pairToken"]
        h = {"Authorization": f"Bearer {token}"}
        said = await c.post(f"{BASE}/api/voice/text", headers=h, json={"text": "前进", "channel": "ptt"})
        check("文本指令受理", said.status_code == 200, said.text[:120])
        snap = (await c.get(f"{BASE}/api/trace?limit=300", headers=h)).json()
        entries = snap.get("entries") or []
        check("历史含 HEAR", any(e.get("cat") == "HEAR" and "前进" in str(e.get("msg")) for e in entries))
        check("历史含 NLU", any(e.get("cat") == "NLU" for e in entries))

        await c.post(f"{BASE}/api/flow-engine/cancel", headers=h)
        flow = {
            "name": "trace在线检查",
            "nodes": [
                {"id": "n1", "type": "focklift", "params": {"pos": 150}},
                {"id": "n2", "type": "focklift", "params": {"pos": 75}},
            ],
            "edges": [{"from": "n1", "to": "n2", "on": "success"}],
        }
        created = await c.post(f"{BASE}/api/flows", headers=h, json=flow)
        check("创建两节点流程", created.status_code == 200 and created.json().get("id"), created.text[:160])
        fid = created.json().get("id")
        started = await c.post(f"{BASE}/api/flows/{fid}/start", headers=h)
        check("启动任务流", started.status_code == 200, started.text[:120])
        mission = None
        entries = []
        for _ in range(40):
            snap = (await c.get(f"{BASE}/api/trace?limit=300", headers=h)).json()
            mission = snap.get("mission")
            entries = snap.get("entries") or []
            if mission and mission.get("source") == "flow" and mission.get("status") in ("succeeded", "failed", "cancelled"):
                break
            await asyncio.sleep(0.5)
        check(
            "任务来源 flow 且终态成功",
            bool(mission) and mission.get("source") == "flow" and mission.get("status") == "succeeded",
            str((mission or {}).get("status")),
        )
        statuses = {s.get("id"): s.get("status") for s in (mission or {}).get("steps") or []}
        check("节点终态 done", statuses.get("n1") == "done" and statuses.get("n2") == "done", str(statuses))
        flow_entries = [e for e in entries if mission and e.get("traceId") == mission.get("traceId")]
        check("有 ACT", any(e.get("cat") == "ACT" for e in flow_entries))
        check("有 TASK", any(e.get("cat") == "TASK" for e in flow_entries))


def main() -> int:
    test_offline()
    test_context()
    try:
        asyncio.run(online())
    except Exception as e:
        check("在线部分", False, str(e))
    failed = [n for n, ok in RESULTS if not ok]
    print(f"[TRACE] {len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
