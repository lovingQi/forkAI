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
