#!/usr/bin/env python3
"""协议符合性测试（A5）。

前置：mock-jarvis (:8080) 与 forkai-core (:19000) 已启动（新协议版）。
断言：
 (a) JarvisClient.start_route 打到 /api/control/scheduler 且 body 含 name + content 节点表
 (b) mock 的 current_routes.status 恒为 "running"（空闲与 route 执行中都成立）
 (c) focklift route 完整跑通：引擎判定 succeeded（复合判定：routes→TEMP_DEFAULT + 叉高达标）
 (d) mock_fail 路线：引擎判定 failed 并走 fail 边
 (e/f) forkextend route 结构与 /api/config avoid 整段下发
 (g) TCP 建图录包开始/查询/停止
 (h) auto_drive / wait 路线体与车端源码读取的键一致
 (i) truck_state 透传（HTTP /api/state 与 WS /ws/low）、estop 优先级与老车端缺省降级
 (j) faults 透传、get_pallet 失败归因（修复假成功 + 历史落盘 + 不自动播报 TTS）、故障字典与语音问询
 (k) fork_info 载货状态（loaded / pallet_left / pallet_right）HTTP/WS 透传与老车端缺省降级
 (l) steer_angle / wheel_speed（舵轮实时转向角与轮速）HTTP /api/state + WS /ws/high 透传与老车端缺省降级

用法（services/core 目录下）：.venv/bin/python scripts/protocol_conformance.py
"""
import asyncio
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _site_helper import clear_site_via_kiosk

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

BASE = "http://127.0.0.1:19000"
MOCK = "http://127.0.0.1:8080"
RESULTS: list = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[PROTO] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


# ---- (a) 本地 stub 捕获 start_route 的 URL 与 body ----
_captured: dict = {}


class _Stub(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        _captured["path"] = self.path
        _captured["body"] = json.loads(body or b"{}")
        data = json.dumps({"succeed": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


async def test_a() -> None:
    from app.jarvis.client import JarvisClient

    srv = HTTPServer(("127.0.0.1", 0), _Stub)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    client = JarvisClient({"jarvis": {"baseUrl": f"http://127.0.0.1:{port}"}})
    await client.start_route(
        {"name": "voice_focklift_t1", "content": {"a": {"cmd": "focklift", "pos": 150, "wait": 20, "tolerance": 20}}}
    )
    await client.close()
    srv.shutdown()
    path = _captured.get("path", "")
    body = _captured.get("body", {})
    ok = (
        path == "/api/control/scheduler"
        and body.get("name") == "voice_focklift_t1"
        and body.get("content", {}).get("a", {}).get("cmd") == "focklift"
    )
    check("a. start_route→/api/control/scheduler + name/content", ok,
          f"path={path} body_keys={sorted(body.keys())}")


async def test_ef() -> None:
    from app.jarvis.routes_builder import build_fork_extend_route, build_fork_route

    route = build_fork_extend_route(100, 20, 5)
    node = route["content"]["a"]
    ok = (
        str(route["name"]).startswith("console_forkextend_")
        and node == {"cmd": "forkextend", "pos": 100, "wait": 20, "tolerance": 5}
    )
    check("e. forkextend route 结构", ok, str(route))
    voice = build_fork_route(150, 20, 20)
    check("e2. focklift 默认前缀仍是 voice", str(voice["name"]).startswith("voice_focklift_"), voice["name"])

    section = {"clearance_front_max": 3000, "clearance_front_min": 50, "enable_sonar": True}
    srv = HTTPServer(("127.0.0.1", 0), _Stub)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    from app.jarvis.client import JarvisClient

    client = JarvisClient({"jarvis": {"baseUrl": f"http://127.0.0.1:{port}"}})
    await client.post_config({"avoid": section})
    await client.close()
    srv.shutdown()
    path = _captured.get("path", "")
    body = _captured.get("body", {})
    ok = path == "/api/config" and body.get("avoid") == section
    check("f. post_config→/api/config 且整段下发", ok, f"path={path} avoid={body.get('avoid')}")


def test_h() -> None:
    """auto_drive / wait 路线体（JModeAutoDrive.cpp:34-35、JModeWait.cpp:18 读取的键）。"""
    from app.jarvis.routes_builder import build_route

    ad = build_route("auto_drive", {"goal_name": "p3"})
    check(
        "h1. auto_drive route 结构",
        ad["content"]["a"] == {"cmd": "auto_drive", "start_name": "any", "goal_name": "p3"},
        str(ad),
    )
    wt = build_route("wait", {"time": -1})
    check("h2. wait route 结构", wt["content"]["a"] == {"cmd": "wait", "time": -1}, str(wt))
    try:
        build_route("auto_drive", {"goal_name": " "})
        check("h3. auto_drive 空 goal_name 拒绝", False)
    except ValueError:
        check("h3. auto_drive 空 goal_name 拒绝", True)
    rt = build_route("reset_task", {"needforkreset": True})
    check("h3b. reset_task route 结构", rt["content"]["a"] == {"cmd": "reset_task", "needforkreset": True}, str(rt))
    gp = build_route("get_pallet", {})["content"]["a"]
    gp_explicit = build_route("get_pallet", {"stop_dis": 0.0, "need_extend": False})["content"]["a"]
    fe = build_route("forkextend", {"pos": 0})["content"]["a"]
    check(
        "h3c. get_pallet 默认对齐 R1500 且支持 forkextend 任务流节点",
        gp["observe_height"] == 95
        and gp["get_pallet_height"] == 95
        and gp["lift_height"] == 95
        and gp["stop_dis"] == 350.0
        and gp["need_extend"] is True
        and gp["get_pallet"] is True
        and gp_explicit["stop_dis"] == 0.0
        and gp_explicit["need_extend"] is False
        and fe == {"cmd": "forkextend", "pos": 0, "wait": 20, "tolerance": 5},
        f"def={gp} explicit={gp_explicit} fe={fe}",
    )


async def main() -> int:
    await test_a()
    await test_ef()
    test_h()

    async with httpx.AsyncClient(timeout=30) as c:
        # 配对 + 解锁
        code = (await c.post(f"{BASE}/api/pair/start")).json()["code"]
        token = (await c.post(f"{BASE}/api/pair/confirm", json={"code": code})).json()["pairToken"]
        h = {"Authorization": f"Bearer {token}"}
        await clear_site_via_kiosk(c)
        site = (await c.get(f"{BASE}/api/site", headers=h)).json()
        un = await c.post(f"{BASE}/api/site/unlock", headers=h, json={"code": site["code"]})
        if un.status_code == 409:
            await c.post(f"{BASE}/api/site/unlock", headers=h,
                         json={"code": site["code"], "force": True})

        # ---- (b) current_routes.status 恒 running ----
        st_idle = (await c.get(f"{BASE}/api/state", headers=h)).json()
        idle_ok = st_idle["current_routes"]["status"] == "running"
        # 起一条 focklift 路线，执行中再查一次
        fid = (await c.post(f"{BASE}/api/flows", headers=h, json={
            "name": "proto_c",
            "nodes": [{"id": "n1", "type": "focklift", "params": {"pos": 150}}],
            "edges": [],
        })).json()["id"]
        await c.post(f"{BASE}/api/flows/{fid}/start", headers=h)
        await asyncio.sleep(0.4)
        st_run = (await c.get(f"{BASE}/api/state", headers=h)).json()
        run_ok = st_run["current_routes"]["status"] == "running"
        check("b. current_routes.status 恒 running", idle_ok and run_ok,
              f"idle={st_idle['current_routes']!r} running={st_run['current_routes']!r}")

        # ---- (c) focklift 路线判定 succeeded ----
        deadline = time.monotonic() + 20
        st = {}
        while time.monotonic() < deadline:
            st = (await c.get(f"{BASE}/api/flow-engine/status", headers=h)).json()
            if st["flowStatus"] in ("succeeded", "failed"):
                break
            await asyncio.sleep(0.3)
        ok = st["flowStatus"] == "succeeded" and st["nodeStates"].get("n1") == "succeeded"
        check("c. focklift route 引擎判 succeeded", ok, f"final={st['flowStatus']} {st['nodeStates']}")

        # ---- (d) mock_fail → failed + fail 边 ----
        fid2 = (await c.post(f"{BASE}/api/flows", headers=h, json={
            "name": "proto_d",
            "nodes": [
                {"id": "n1", "type": "focklift", "params": {"pos": 210, "mock_fail": True}},
                {"id": "n2", "type": "charge", "params": {}},
            ],
            "edges": [{"from": "n1", "to": "n2", "on": "fail"}],
        })).json()["id"]
        await c.post(f"{BASE}/api/flows/{fid2}/start", headers=h)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            st = (await c.get(f"{BASE}/api/flow-engine/status", headers=h)).json()
            if st["flowStatus"] in ("succeeded", "failed"):
                break
            await asyncio.sleep(0.3)
        ok = (
            st["flowStatus"] == "succeeded"
            and st["nodeStates"].get("n1") == "failed"
            and st["nodeStates"].get("n2") == "succeeded"
        )
        check("d. mock_fail→failed+fail边", ok, f"final={st['flowStatus']} {st['nodeStates']}")

        # ---- (g) TCP 建图录包。核对点 G 未对照真车，这里只对 mock。 ----
        from app.jarvis.tcp_client import JarvisTcpClient
        try:
            tcp = JarvisTcpClient("127.0.0.1", 7273, "test", "test")
            started = await tcp.command("UmMapping", {"name": "proto-scan", "flag": True})
            state = await tcp.command("UmGetMappingState")
            stopped = await tcp.command("UmMapping", {"name": "", "flag": False})
            idle = await tcp.command("UmGetMappingState")
            ok = started.get("ok") is not False and state.get("flag") is True and idle.get("flag") is False and stopped.get("ok") is not False
            check("g. TCP 录包开始/查询/停止", ok, f"state={state} idle={idle}")
        except Exception as exc:
            check("g. TCP 录包开始/查询/停止", False, str(exc))

        # ---- (h4) /api/control/autodrive 在 mock-jarvis 上进入 ModeAutoDrive + ActiveMode，不存在点位拒绝 ----
        ad_bad = (await c.post(f"{BASE}/api/control/autodrive", headers=h, json={"goal_name": "no_such_point"})).json()
        ad_ok = (await c.post(f"{BASE}/api/control/autodrive", headers=h, json={"goal_name": "p1"})).json()
        await asyncio.sleep(0.25)
        st_ad = (await c.get(f"{BASE}/api/state", headers=h)).json()
        await c.post(f"{BASE}/api/control/stop", headers=h, json={})
        check(
            "h4. /api/control/autodrive 存在点位进 ModeAutoDrive+ActiveMode，不存在拒绝",
            ad_bad.get("succeed") is False
            and ad_ok.get("succeed") is True
            and st_ad.get("mode") == "ModeAutoDrive"
            and (st_ad.get("current_routes") or {}).get("routes") == "ActiveMode",
            f"bad={ad_bad} ok={ad_ok} mode={st_ad.get('mode')} routes={st_ad.get('current_routes')}",
        )
        dock_dep = await c.post(f"{BASE}/api/control/dock", headers=h, json={})
        check(
            "h5. /api/control/dock 已弃用返回 410",
            dock_dep.status_code == 410 and dock_dep.json().get("error") == "deprecated_use_charge",
            f"status={dock_dep.status_code} body={dock_dep.text}",
        )

        # ---- (i) truck_state 透传（HTTP /api/state + WS /ws/low）、优先级与老车端缺省 ----
        try:
            ts_ok = True
            ts_detail = []
            for ts in ("front", "back", "left", "right", "side"):
                await c.post(f"{MOCK}/api/debug/state", json={"alarm": "normal", "truck_state": ts, "omitTruckState": False})
                st_ts = (await c.get(f"{BASE}/api/state", headers=h)).json()
                hit = st_ts.get("truck_state") == ts and st_ts.get("alarm") == "stuck"
                ts_ok = ts_ok and hit
                ts_detail.append(f"{ts}:{st_ts.get('alarm')}/{st_ts.get('truck_state')}")
            # estop 优先级高于 lost
            await c.post(f"{MOCK}/api/debug/state", json={"alarm": "lost", "truck_state": "estop", "omitTruckState": False})
            st_es = (await c.get(f"{BASE}/api/state", headers=h)).json()
            estop_ok = st_es.get("alarm") == "estop" and st_es.get("truck_state") == "estop"
            # lost 高于方向避障
            await c.post(f"{MOCK}/api/debug/state", json={"alarm": "lost", "truck_state": "front", "omitTruckState": False})
            st_lost = (await c.get(f"{BASE}/api/state", headers=h)).json()
            lost_ok = st_lost.get("alarm") == "lost" and st_lost.get("truck_state") == "front"
            # WS /ws/low 实帧透传
            await c.post(f"{MOCK}/api/debug/state", json={"alarm": "normal", "truck_state": "back", "omitTruckState": False})
            ws_ok = False
            ws_frame = {}
            async with websockets.connect("ws://127.0.0.1:19000/ws/low") as ws:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    raw = await asyncio.wait_for(ws.recv(), timeout=3.0)
                    ws_frame = json.loads(raw)
                    if ws_frame.get("truck_state") == "back" and ws_frame.get("alarm") == "stuck":
                        ws_ok = True
                        break
            # 老车端缺省 truck_state
            await c.post(f"{MOCK}/api/debug/state", json={"alarm": "stuck", "truck_state": "none", "omitTruckState": True})
            st_legacy = (await c.get(f"{BASE}/api/state", headers=h)).json()
            legacy_ok = "truck_state" not in st_legacy and st_legacy.get("alarm") == "stuck"
            # 恢复 normal/none
            await c.post(f"{MOCK}/api/debug/state", json={"alarm": "normal", "truck_state": "none", "omitTruckState": False})
            st_none = (await c.get(f"{BASE}/api/state", headers=h)).json()
            none_ok = st_none.get("truck_state") == "none" and st_none.get("alarm") == "normal"

            check("i1. truck_state 五向透传与 alarm=stuck 联动", ts_ok and none_ok, " ".join(ts_detail))
            check("i2. truck_state estop/lost 优先级与老车端缺省", estop_ok and lost_ok and legacy_ok,
                  f"estop={st_es.get('alarm')}/{st_es.get('truck_state')} lost={st_lost.get('alarm')}/{st_lost.get('truck_state')} legacy_has_key={'truck_state' in st_legacy}")
            check("i3. WS /ws/low 实时帧透传 truck_state", ws_ok,
                  f"alarm={ws_frame.get('alarm')} truck_state={ws_frame.get('truck_state')}")
        finally:
            await c.post(f"{MOCK}/api/debug/state", json={"alarm": "normal", "truck_state": "none", "omitTruckState": False})

        # ---- (j) faults 透传、get_pallet 假成功修复 + 失败归因 + 历史落盘 + 问询联动 ----
        try:
            # j1: fault-catalog 接口覆盖核心错误码
            cat_res = (await c.get(f"{BASE}/api/hmi/fault-catalog", headers=h)).json()
            cat = cat_res.get("catalog") or {}
            cat_ok = (
                "ERROR0502" in cat
                and "ERROR1016" in cat
                and "ERROR1033" in cat
                and "E2310" in cat
                and "FORKAI_NODE_TIMEOUT" in cat
            )
            check("j1. /api/hmi/fault-catalog 字典完整性", cat_ok, f"count={len(cat)}")

            # j2: faults 透传（HTTP + WS /ws/low）与老车端缺省
            await c.post(
                f"{MOCK}/api/debug/state",
                json={
                    "clearFaults": True,
                    "active_faults": [
                        {"code": "ERROR0502", "source": "runtime", "level": 2, "detail": "主激光数据超时"},
                        {"code": "E2310", "source": "ucore", "level": 2, "detail": "Overcurrent Error."},
                    ],
                },
            )
            st_f = (await c.get(f"{BASE}/api/state", headers=h)).json()
            f_codes = [x.get("code") for x in (st_f.get("faults") or {}).get("active") or []]
            ws_f_ok = False
            async with websockets.connect("ws://127.0.0.1:19000/ws/low") as ws:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=3.0))
                    codes = [x.get("code") for x in (frame.get("faults") or {}).get("active") or []]
                    if "ERROR0502" in codes and "E2310" in codes:
                        ws_f_ok = True
                        break
            # 离线确定性验证 QUERY_ALARM_EXPLAIN（不依赖云端 LLM 额度）
            from app.executor import IntentExecutor
            from app.jarvis.client import JarvisClient

            jc = JarvisClient({"jarvis": {"baseUrl": MOCK}})
            ex = IntentExecutor({}, None, jc, None)
            ask_active = await ex._handle_query("QUERY_ALARM_EXPLAIN")
            ask_active_text = str((ask_active.get("utterance_params") or {}).get("explain") or "")
            ask_active_ok = (
                ("E2310" in ask_active_text or "ERROR0502" in ask_active_text)
                and "另有 1 项故障" in ask_active_text
            )
            # 老车端缺省 faults
            await c.post(f"{MOCK}/api/debug/state", json={"omitFaults": True})
            st_leg_f = (await c.get(f"{BASE}/api/state", headers=h)).json()
            leg_f_ok = "faults" not in st_leg_f
            await c.post(f"{MOCK}/api/debug/state", json={"clearFaults": True})
            check(
                "j2. faults HTTP/WS 透传、老车端缺省与语音问询",
                "ERROR0502" in f_codes and "E2310" in f_codes and ws_f_ok and leg_f_ok and ask_active_ok,
                f"http={f_codes} ws={ws_f_ok} legacy_omit={leg_f_ok} ask={ask_active_text!r}",
            )

            # j3: get_pallet mock_fail + ERROR1016 → 正确判 failed（修复假成功）+ 归因 + 历史落盘 + 选项B不自动播报 TTS
            events_j: list = []

            async def _collect_j():
                async with websockets.connect("ws://127.0.0.1:19000/ws/events") as ws:
                    await ws.send(json.dumps({"type": "auth", "pairToken": token}))
                    async for raw in ws:
                        try:
                            events_j.append(json.loads(raw))
                        except Exception:
                            pass

            ws_j = asyncio.create_task(_collect_j())
            await asyncio.sleep(0.2)
            fid_j = (
                await c.post(
                    f"{BASE}/api/flows",
                    headers=h,
                    json={
                        "name": "proto_j_pallet_fail",
                        "nodes": [
                            {
                                "id": "n1",
                                "type": "get_pallet",
                                "params": {
                                    "mock_fail": True,
                                    "mock_error_code": "ERROR1016",
                                    "mock_error_detail": "相机无法识别到栈板",
                                },
                            }
                        ],
                        "edges": [],
                    },
                )
            ).json()["id"]
            await c.post(f"{BASE}/api/flows/{fid_j}/start", headers=h)
            deadline = time.monotonic() + 15.0
            st_j = {}
            while time.monotonic() < deadline:
                st_j = (await c.get(f"{BASE}/api/flow-engine/status", headers=h)).json()
                if st_j.get("flowStatus") in ("succeeded", "failed", "cancelled"):
                    break
                await asyncio.sleep(0.25)
            await asyncio.sleep(0.2)
            ws_j.cancel()
            lf = st_j.get("lastFailure") or {}
            hist = (await c.get(f"{BASE}/api/hmi/history?limit=5", headers=h)).json().get("items") or []
            top_hist = hist[0] if hist else {}
            hf = top_hist.get("failure") or {}
            auto_tts = [e for e in events_j if e.get("type") == "tts"]
            flow_fail_ev = any(
                e.get("type") == "flow_event"
                and (e.get("payload") or {}).get("flowStatus") == "failed"
                and ((e.get("payload") or {}).get("failure") or {}).get("code") == "ERROR1016"
                for e in events_j
            )
            class _EngStub:
                def __init__(self, failure, acked):
                    self._f = failure
                    self._a = acked
                def last_failure(self):
                    return self._f
                def is_failure_acked(self):
                    return self._a

            ex_j = IntentExecutor({}, None, jc, None)
            ex_j._flow_engine = _EngStub(lf, False)
            ask_task = await ex_j._handle_query("QUERY_ALARM_EXPLAIN")
            ask_task_text = str((ask_task.get("utterance_params") or {}).get("explain") or "")
            ask_task_ok = "ERROR1016" in ask_task_text and "栈板" in ask_task_text
            ack_before = st_j.get("failureAcked") is False
            await c.post(f"{BASE}/api/flow-engine/ack-failure", headers=h)
            st_after_ack = (await c.get(f"{BASE}/api/flow-engine/status", headers=h)).json()
            ack_after = st_after_ack.get("failureAcked") is True and (st_after_ack.get("lastFailure") or {}).get("code") == "ERROR1016"
            await c.post(f"{MOCK}/api/debug/state", json={"clearFaults": True, "alarm": "normal", "truck_state": "none"})
            ex_after = IntentExecutor({}, None, jc, None)
            ex_after._flow_engine = _EngStub(st_after_ack.get("lastFailure"), st_after_ack.get("failureAcked"))
            ask_after_ack = await ex_after._handle_query("QUERY_ALARM_EXPLAIN")
            ask_after_ack_text = str((ask_after_ack.get("utterance_params") or {}).get("explain") or "")
            ask_cleared_ok = ask_after_ack_text == "当前没有告警，车辆正常"
            await jc.close()
            await c.delete(f"{BASE}/api/flows/{fid_j}", headers=h)
            j3_ok = (
                st_j.get("flowStatus") == "failed"
                and lf.get("code") == "ERROR1016"
                and lf.get("title") == "相机无法识别到栈板"
                and top_hist.get("status") == "failed"
                and hf.get("code") == "ERROR1016"
                and flow_fail_ev
                and len(auto_tts) == 0
                and ask_task_ok
                and ack_before
                and ack_after
                and ask_cleared_ok
            )
            check(
                "j3. get_pallet 失败归因(ERROR1016)+历史落盘+选项B静默+语音问询+确认闭环",
                j3_ok,
                f"status={st_j.get('flowStatus')} code={lf.get('code')} hist={hf.get('code')} auto_tts={len(auto_tts)} ack={ack_before}/{ack_after} cleared={ask_cleared_ok} ask={ask_task_text!r}",
            )

            # j4. driver_status 透传、老车端缺省与底层驱动故障联动（十六进制独立码表）
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"clearFaults": True, "driver_status": {"system_status": "Normal...", "system_error_code": 0}},
            )
            st_norm = (await c.get(f"{BASE}/api/state", headers=h)).json()
            ds_norm = st_norm.get("driver_status") or {}
            norm_ok = (
                ds_norm.get("system_status") == "Normal..."
                and ds_norm.get("system_error_code") == 0
                and len((st_norm.get("faults") or {}).get("active") or []) == 0
            )
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"driver_status": {"system_status": "Lift driver overcurrent", "system_error_code": 0x0102}},
            )
            st_err = (await c.get(f"{BASE}/api/state", headers=h)).json()
            ds_err = st_err.get("driver_status") or {}
            drv_active = [
                f for f in ((st_err.get("faults") or {}).get("active") or []) if f.get("source") == "driver"
            ]
            ws_drv_ok = False
            async with websockets.connect("ws://127.0.0.1:19000/ws/low") as ws:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=3.0))
                    fds = frame.get("driver_status") or {}
                    if (
                        fds.get("system_status") == "Lift driver overcurrent"
                        and fds.get("system_error_code") == 0x0102
                    ):
                        ws_drv_ok = True
                        break
            jc_drv = JarvisClient({"jarvis": {"baseUrl": MOCK, "httpTimeoutMs": 3000}})
            ex_drv = IntentExecutor({}, None, jc_drv, None)
            ask_drv = await ex_drv._handle_query("QUERY_ALARM_EXPLAIN")
            await jc_drv.close()
            ask_drv_text = str((ask_drv.get("utterance_params") or {}).get("explain") or "")
            await c.post(f"{MOCK}/api/debug/state", json={"omitDriverStatus": True})
            st_leg = (await c.get(f"{BASE}/api/state", headers=h)).json()
            leg_omit_ok = "driver_status" not in st_leg
            j4_ok = (
                norm_ok
                and ds_err.get("system_error_code") == 0x0102
                and len(drv_active) == 1
                and drv_active[0].get("code") == "0x0102"
                and drv_active[0].get("detail") == "Lift driver overcurrent"
                and ws_drv_ok
                and "0x0102" in ask_drv_text
                and "Lift driver overcurrent" in ask_drv_text
                and leg_omit_ok
            )
            check(
                "j4. driver_status HTTP/WS 透传、老车端缺省与底层驱动十六进制故障联动",
                j4_ok,
                f"norm={norm_ok} err={drv_active} ws={ws_drv_ok} legacy_omit={leg_omit_ok} ask={ask_drv_text!r}",
            )
        finally:
            await c.post(f"{BASE}/api/flow-engine/ack-failure", headers=h)
            await c.post(f"{MOCK}/api/debug/state", json={"clearFaults": True, "alarm": "normal", "truck_state": "none"})

        # ---- (k) fork_info 载货与托盘挡板状态（HTTP /api/state + WS /ws/low）与老车端缺省 ----
        try:
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"loaded": True, "pallet_left": True, "pallet_right": True, "omitLoadState": False},
            )
            st_loaded = (await c.get(f"{BASE}/api/state", headers=h)).json()
            fi_loaded = st_loaded.get("fork_info") or {}
            http_loaded_ok = (
                fi_loaded.get("loaded") is True
                and fi_loaded.get("pallet_left") is True
                and fi_loaded.get("pallet_right") is True
            )
            ws_loaded_ok = False
            async with websockets.connect("ws://127.0.0.1:19000/ws/low") as ws:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=3.0))
                    ffi = frame.get("fork_info") or {}
                    if (
                        ffi.get("loaded") is True
                        and ffi.get("pallet_left") is True
                        and ffi.get("pallet_right") is True
                    ):
                        ws_loaded_ok = True
                        break
            await c.post(f"{MOCK}/api/debug/state", json={"omitLoadState": True})
            st_legacy_load = (await c.get(f"{BASE}/api/state", headers=h)).json()
            fi_legacy = st_legacy_load.get("fork_info") or {}
            legacy_load_ok = (
                "loaded" not in fi_legacy
                and "pallet_left" not in fi_legacy
                and "pallet_right" not in fi_legacy
            )
            check(
                "k. fork_info 载货/挡板状态 HTTP+WS 透传与老车端缺省",
                http_loaded_ok and ws_loaded_ok and legacy_load_ok,
                f"http={fi_loaded} ws={ws_loaded_ok} legacy_omit={legacy_load_ok}",
            )
        finally:
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"loaded": False, "pallet_left": False, "pallet_right": False, "omitLoadState": False},
            )

        # ---- (l) steer_angle / wheel_speed（舵轮转向角与轮速，左正右负）HTTP+WS 透传与老车端缺省 ----
        try:
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"vel": [650, 0, 0.25], "steer_angle": 24.5, "wheel_speed": 650.0, "omitSteer": False},
            )
            st_steer = (await c.get(f"{BASE}/api/state", headers=h)).json()
            http_steer_ok = (
                abs(float(st_steer.get("steer_angle", -999)) - 24.5) < 0.05
                and abs(float(st_steer.get("wheel_speed", -999)) - 650.0) < 0.5
            )
            ws_steer_ok = False
            async with websockets.connect("ws://127.0.0.1:19000/ws/high?laser=0") as ws:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=3.0))
                    if (
                        isinstance(frame.get("steer_angle"), (int, float))
                        and abs(float(frame["steer_angle"]) - 24.5) < 0.05
                        and isinstance(frame.get("wheel_speed"), (int, float))
                        and abs(float(frame["wheel_speed"]) - 650.0) < 0.5
                    ):
                        ws_steer_ok = True
                        break
            await c.post(f"{MOCK}/api/debug/state", json={"omitSteer": True})
            st_legacy_steer = (await c.get(f"{BASE}/api/state", headers=h)).json()
            legacy_steer_ok = (
                "steer_angle" not in st_legacy_steer and "wheel_speed" not in st_legacy_steer
            )
            check(
                "l. steer_angle/wheel_speed HTTP+WS 透传与老车端缺省",
                http_steer_ok and ws_steer_ok and legacy_steer_ok,
                f"http=({st_steer.get('steer_angle')},{st_steer.get('wheel_speed')}) ws={ws_steer_ok} legacy_omit={legacy_steer_ok}",
            )
        finally:
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"vel": [0, 0, 0], "steer_angle": 0, "wheel_speed": 0, "omitSteer": False},
            )

        # ---- (m) fork_info.auto_mode HTTP+WS 透传、老车端 input[22] 兜底与手动模式全链路拦截 ----
        try:
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"auto_mode": False, "omitAutoMode": False, "input": []},
            )
            st_man = (await c.get(f"{BASE}/api/state", headers=h)).json()
            http_man_ok = (st_man.get("fork_info") or {}).get("auto_mode") is False

            ws_man_ok = False
            async with websockets.connect("ws://127.0.0.1:19000/ws/low") as ws:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=3.0))
                    if (frame.get("fork_info") or {}).get("auto_mode") is False:
                        ws_man_ok = True
                        break

            r_auto = await c.post(
                f"{BASE}/api/control/autodrive", headers=h, json={"goal_name": "p1"}
            )
            r_nav = await c.post(
                f"{BASE}/api/control/route_nav",
                headers=h,
                json={"target": "pose", "poseX": 0, "poseY": 0, "poseTh": 0},
            )
            r_adhoc = await c.post(
                f"{BASE}/api/hmi/run-adhoc",
                headers=h,
                json={"name": "manual-test", "nodes": [{"id": "n1", "type": "head", "params": {"angle": 90}}], "edges": []},
            )
            r_stop = await c.post(f"{BASE}/api/control/stop", headers=h)
            r_loc = await c.post(
                f"{BASE}/api/control/localize",
                headers=h,
                json={"target": "pose", "poseX": 0, "poseY": 0, "poseTh": 0},
            )
            gates_ok = (
                r_auto.status_code == 409
                and r_auto.json().get("error") == "manual_mode"
                and r_nav.status_code == 409
                and r_nav.json().get("error") == "manual_mode"
                and r_adhoc.status_code == 409
                and r_adhoc.json().get("error") == "manual_mode"
                and r_stop.status_code == 200
                and r_loc.status_code == 200
            )

            # 老车端缺省 fork_info.auto_mode 时通过 input[22]=1 兜底识别手动模式并拦截
            inp_manual = [0] * 32
            inp_manual[22] = 1
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"auto_mode": True, "omitAutoMode": True, "input": inp_manual},
            )
            st_leg = (await c.get(f"{BASE}/api/state", headers=h)).json()
            r_leg_block = await c.post(
                f"{BASE}/api/control/autodrive", headers=h, json={"goal_name": "p1"}
            )
            legacy_man_ok = (
                "auto_mode" not in (st_leg.get("fork_info") or {})
                and r_leg_block.status_code == 409
                and r_leg_block.json().get("error") == "manual_mode"
            )

            check(
                "m. fork_info.auto_mode HTTP+WS 透传、input[22] 兜底与手动模式拦截",
                http_man_ok and ws_man_ok and gates_ok and legacy_man_ok,
                f"http={http_man_ok} ws={ws_man_ok} gates={gates_ok} legacy={legacy_man_ok}",
            )
        finally:
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"auto_mode": True, "omitAutoMode": False, "input": []},
            )

        # ---- (n) pallet_detect HTTP+WS 透传、get_pallet 多阶段保留、老车端缺省与第一视角相机门控/推帧 ----
        try:
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"pallet_detect": None, "omitPalletDetect": False},
            )
            # 1) 注入 pallet_detect 并验证 HTTP /api/state + WS /ws/high 透传
            sample_pd = {
                "version": 99,
                "active": True,
                "source": "get_pallet",
                "stage": "GotoForward",
                "frame": "map",
                "source_frame": "odom",
                "filtered": True,
                "sample_count": 10,
                "need_frames": 10,
                "pallet_width": 1000.0,
                "pallet_length": 0.0,
                "pose": {"x": -10000.5, "y": -624.0, "th": 90.5},
                "raw_pose": {"x": -9998.0, "y": -620.0, "th": 90.8},
                "raw_local": {"x": -1850.0, "y": 25.0, "th": 0.5},
                "raw_samples": [{"x": -9998.0, "y": -620.0, "th": 90.8}],
                "ref_line": [{"x": -10000.5, "y": 2876.0}, {"x": -10000.5, "y": 726.0}],
            }
            await c.post(f"{MOCK}/api/debug/state", json={"pallet_detect": sample_pd})
            st_pd = (await c.get(f"{BASE}/api/state", headers=h)).json()
            pd_http = st_pd.get("pallet_detect") or {}
            http_pd_ok = (
                pd_http.get("stage") == "GotoForward"
                and pd_http.get("filtered") is True
                and isinstance(pd_http.get("pose"), dict)
                and abs(float(pd_http["pose"]["x"]) - (-10000.5)) < 0.2
                and len(pd_http.get("ref_line") or []) == 2
            )

            ws_pd_ok = False
            async with websockets.connect("ws://127.0.0.1:19000/ws/high?laser=0") as ws:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=3.0))
                    pd_w = frame.get("pallet_detect")
                    if isinstance(pd_w, dict) and pd_w.get("stage") == "GotoForward" and pd_w.get("filtered") is True:
                        ws_pd_ok = True
                        break

            # 2) 无现场锁远程端 -> 403 no_site；非布尔 enable="false" -> 400 invalid_params
            await c.post(f"{BASE}/api/site/end", headers=h, json={"force": True})
            r_cam_nosite = await c.post(f"{BASE}/api/console/pallet-camera/enable", headers=h, json={"enable": True})
            cam_nosite_ok = r_cam_nosite.status_code == 403 and r_cam_nosite.json().get("error") == "no_site"

            # 获取现场锁后校验：非布尔参数 400 + 任务运行中 409 + ModeAutoGetPallet 兜底 409
            site_info = (await c.get(f"{BASE}/api/site", headers=h)).json()
            await c.post(f"{BASE}/api/site/unlock", headers=h, json={"code": site_info["code"], "force": True})
            r_cam_bad = await c.post(f"{BASE}/api/console/pallet-camera/enable", headers=h, json={"enable": "false"})
            cam_bad_ok = r_cam_bad.status_code == 400 and r_cam_bad.json().get("error") == "invalid_params"

            r_cam_busy = await c.post(f"{BASE}/api/console/pallet-camera/enable", headers=h, json={"enable": False})
            cam_busy_ok = (
                r_cam_busy.status_code == 409 and r_cam_busy.json().get("error") == "pallet_task_active"
            )

            await c.post(
                f"{MOCK}/api/debug/state",
                json={"pallet_detect": None, "mode": "ModeAutoGetPallet"},
            )
            r_mode_busy = await c.post(f"{BASE}/api/console/pallet-camera/enable", headers=h, json={"enable": True})
            cam_mode_busy_ok = (
                r_mode_busy.status_code == 409 and r_mode_busy.json().get("error") == "pallet_task_active"
            )
            await c.post(f"{MOCK}/api/debug/state", json={"mode": "Idle"})

            # WS 无效 token 必须以 4401 关闭
            ws_unauth_ok = False
            try:
                async with websockets.connect("ws://127.0.0.1:19000/ws/console/pallet-camera?mode=rgb") as wsu:
                    await wsu.send(json.dumps({"type": "auth", "pairToken": "invalid-token"}))
                    await asyncio.wait_for(wsu.recv(), timeout=3.0)
            except websockets.exceptions.ConnectionClosed as exc:
                ws_unauth_ok = exc.code == 4401

            # 3) 空闲态：允许开启预览并经 /ws/console/pallet-camera 收到合法二进制帧 + 切换 depth 模式
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"pallet_detect": {**sample_pd, "active": False, "stage": "Succeed"}},
            )
            r_cam_on = await c.post(f"{BASE}/api/console/pallet-camera/enable", headers=h, json={"enable": True})
            cam_on_ok = r_cam_on.status_code == 200 and r_cam_on.json().get("succeed") is True

            ws_cam_ok = False
            async with websockets.connect("ws://127.0.0.1:19000/ws/console/pallet-camera?mode=rgb") as wsc:
                await wsc.send(json.dumps({"type": "auth", "pairToken": token, "mode": "rgb"}))
                got_rgb = False
                got_depth = False
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline and not (got_rgb and got_depth):
                    msg_c = await asyncio.wait_for(wsc.recv(), timeout=3.0)
                    if isinstance(msg_c, bytes) and len(msg_c) > 8:
                        hlen = int.from_bytes(msg_c[:4], "big")
                        meta = json.loads(msg_c[4 : 4 + hlen].decode("utf-8"))
                        img_body = msg_c[4 + hlen :]
                        if len(img_body) > 64:
                            if meta.get("mode") == "rgb" and not got_rgb:
                                got_rgb = True
                                await wsc.send(json.dumps({"type": "mode", "mode": "depth"}))
                            elif meta.get("mode") == "depth":
                                got_depth = True
                ws_cam_ok = got_rgb and got_depth

            await c.post(f"{BASE}/api/console/pallet-camera/enable", headers=h, json={"enable": False})

            # 4) 调度真实 get_pallet 路线：验证多阶段上报并在 Succeed 后保留最近观测
            await c.post(f"{MOCK}/api/debug/state", json={"pallet_detect": None})
            r_sched = await c.post(
                f"{BASE}/api/control/scheduler",
                headers=h,
                json={"name": "voice_get_pallet_proto", "content": {"a": {"cmd": "get_pallet", "pallet_length": 0.0}}},
            )
            saw_active = False
            saw_retained = False
            if r_sched.status_code == 200:
                deadline = time.monotonic() + 6.0
                while time.monotonic() < deadline:
                    st_gp = (await c.get(f"{BASE}/api/state", headers=h)).json()
                    pd_gp = st_gp.get("pallet_detect")
                    if isinstance(pd_gp, dict):
                        if pd_gp.get("active") is True:
                            saw_active = True
                        elif saw_active and pd_gp.get("active") is False and pd_gp.get("stage") == "Succeed" and pd_gp.get("pose"):
                            saw_retained = True
                            break
                    await asyncio.sleep(0.2)

            # 5) 老车端缺省 pallet_detect 时不报错且缺省该键
            await c.post(f"{MOCK}/api/debug/state", json={"omitPalletDetect": True})
            st_leg_pd = (await c.get(f"{BASE}/api/state", headers=h)).json()
            legacy_pd_ok = "pallet_detect" not in st_leg_pd

            check(
                "n. pallet_detect HTTP+WS 透传、多阶段保留、老车端缺省与第一视角门控/鉴权/推帧",
                http_pd_ok
                and ws_pd_ok
                and cam_nosite_ok
                and cam_bad_ok
                and cam_busy_ok
                and cam_mode_busy_ok
                and ws_unauth_ok
                and cam_on_ok
                and ws_cam_ok
                and saw_active
                and saw_retained
                and legacy_pd_ok,
                f"http={http_pd_ok} ws={ws_pd_ok} nosite403={cam_nosite_ok} bad400={cam_bad_ok} busy409={cam_busy_ok}/{cam_mode_busy_ok} ws4401={ws_unauth_ok} cam_on={cam_on_ok} ws_cam={ws_cam_ok} sched={saw_active}/{saw_retained} legacy={legacy_pd_ok}",
            )
        finally:
            await c.post(
                f"{MOCK}/api/debug/state",
                json={"pallet_detect": None, "omitPalletDetect": False},
            )
            await c.post(f"{BASE}/api/site/end", headers=h, json={"force": True})

    fails = [n for n, ok in RESULTS if not ok]
    print(f"[PROTO] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
          + (f"，失败: {fails}" if fails else "，全部通过 ====="), flush=True)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
