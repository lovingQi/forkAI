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

    fails = [n for n, ok in RESULTS if not ok]
    print(f"[PROTO] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
          + (f"，失败: {fails}" if fails else "，全部通过 ====="), flush=True)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
