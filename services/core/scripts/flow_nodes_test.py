#!/usr/bin/env python3
"""任务流 auto_drive / wait 节点验证（V2.2 车载屏）。

前置：mock-jarvis (:8080) 与 forkai-core (:19000) 已启动（含本次节点改动）。
场景：
 1. 路线体：auto_drive / wait 结构（离线）
 2. schema：缺 goal_name、wait time 越界被拒
 3. auto_drive 前往 p3：succeeded，车辆位置在到位阈值内
 4. auto_drive 前往不存在的点：failed
 5. wait 2 秒：succeeded，耗时 ≥ 2 秒
 6. wait -1：保持 running，proceed 后 succeeded
 7. 非等待节点时 proceed → 409 not_waiting

用法（services/core 目录下）：.venv/bin/python scripts/flow_nodes_test.py
"""
import asyncio
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _site_helper import clear_site_via_kiosk

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

BASE = "http://127.0.0.1:19000"
MOCK = "http://127.0.0.1:8080"
RESULTS: list = []
ARRIVE_MM = 500


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[NODES] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


async def wait_terminal(c: httpx.AsyncClient, h: dict, timeout: float = 40.0) -> dict:
    deadline = time.monotonic() + timeout
    st: dict = {}
    while time.monotonic() < deadline:
        st = (await c.get(f"{BASE}/api/flow-engine/status", headers=h)).json()
        if st["flowStatus"] in ("succeeded", "failed", "cancelled"):
            return st
        await asyncio.sleep(0.3)
    return st


async def main() -> int:
    from app.jarvis.routes_builder import build_route
    from app.taskflow.schema import validate

    ad = build_route("auto_drive", {"goal_name": "p1"})["content"]["a"]
    wt = build_route("wait", {"time": 5})["content"]["a"]
    check("1. 路线体", ad == {"cmd": "auto_drive", "start_name": "any", "goal_name": "p1"}
          and wt == {"cmd": "wait", "time": 5}, f"{ad} {wt}")

    bad = validate({"name": "x", "nodes": [
        {"id": "a", "type": "auto_drive", "params": {}},
        {"id": "b", "type": "wait", "params": {"time": 4000}},
        {"id": "c", "type": "wait", "params": {"time": -2}},
    ], "edges": [{"from": "a", "to": "b", "on": "success"}, {"from": "b", "to": "c", "on": "success"}]})
    check("2. schema 拒绝缺 goal_name 与越界 time", len(bad) == 3, str(bad))

    async with httpx.AsyncClient(timeout=30) as c:
        code = (await c.post(f"{BASE}/api/pair/start")).json()["code"]
        token = (await c.post(f"{BASE}/api/pair/confirm", json={"code": code})).json()["pairToken"]
        h = {"Authorization": f"Bearer {token}"}
        await clear_site_via_kiosk(c)
        await c.post(f"{MOCK}/api/debug/state", json={"alarm": "normal", "motor": True, "battery": 90})
        await c.post(f"{BASE}/api/flow-engine/cancel", headers=h)

        async def run(name: str, nodes: list) -> str:
            edges = [{"from": nodes[i]["id"], "to": nodes[i + 1]["id"], "on": "success"}
                     for i in range(len(nodes) - 1)]
            fid = (await c.post(f"{BASE}/api/flows", headers=h,
                                json={"name": name, "nodes": nodes, "edges": edges})).json()["id"]
            r = await c.post(f"{BASE}/api/flows/{fid}/start", headers=h)
            assert r.status_code == 200, r.text
            return fid

        poses = {}
        mp = (await c.get(f"{BASE}/api/map", headers=h)).json()
        for p in (mp.get("data") or {}).get("Objs", {}).get("PathPoint", []):
            xs = str(p.get("pose", "")).split()
            if len(xs) >= 2:
                poses[p["name"]] = (float(xs[0]), float(xs[1]))

        await run("nodes_goto_p3", [{"id": "n1", "type": "auto_drive", "params": {"goal_name": "p3"}}])
        st = await wait_terminal(c, h)
        pose = str((await c.get(f"{BASE}/api/state", headers=h)).json().get("pose", "")).split(",")
        dist = None
        if "p3" in poses and len(pose) >= 2:
            dist = ((float(pose[0]) - poses["p3"][0]) ** 2 + (float(pose[1]) - poses["p3"][1]) ** 2) ** 0.5
        check("3. auto_drive p3 成功且到位", st.get("flowStatus") == "succeeded"
              and dist is not None and dist <= ARRIVE_MM, f"final={st.get('flowStatus')} dist={dist}")

        await run("nodes_goto_missing", [{"id": "n1", "type": "auto_drive", "params": {"goal_name": "zz9"}}])
        st = await wait_terminal(c, h)
        check("4. auto_drive 不存在的点失败", st.get("flowStatus") == "failed", f"final={st.get('flowStatus')}")

        t0 = time.monotonic()
        await run("nodes_wait2", [{"id": "n1", "type": "wait", "params": {"time": 2}}])
        st = await wait_terminal(c, h)
        took = time.monotonic() - t0
        check("5. wait 2 秒成功且耗时 ≥ 2 秒", st.get("flowStatus") == "succeeded" and took >= 2.0,
              f"final={st.get('flowStatus')} took={took:.1f}s")

        await run("nodes_wait_forever", [
            {"id": "n1", "type": "wait", "params": {"time": -1}},
            {"id": "n2", "type": "wait", "params": {"time": 1}},
        ])
        await asyncio.sleep(3)
        mid = (await c.get(f"{BASE}/api/flow-engine/status", headers=h)).json()
        pr = await c.post(f"{BASE}/api/flow-engine/proceed", headers=h)
        st = await wait_terminal(c, h)
        check("6. wait -1 保持运行，proceed 后完成",
              mid.get("flowStatus") == "running" and mid.get("currentNodeId") == "n1"
              and pr.status_code == 200 and st.get("flowStatus") == "succeeded"
              and st["nodeStates"].get("n2") == "succeeded",
              f"mid={mid.get('flowStatus')}/{mid.get('currentNodeId')} proceed={pr.status_code} final={st.get('flowStatus')}")

        pr = await c.post(f"{BASE}/api/flow-engine/proceed", headers=h)
        check("7. 非等待时 proceed → 409", pr.status_code == 409
              and pr.json().get("error") == "not_waiting", f"{pr.status_code} {pr.text}")

        for f in (await c.get(f"{BASE}/api/flows", headers=h)).json()["flows"]:
            if str(f.get("name", "")).startswith("nodes_"):
                await c.delete(f"{BASE}/api/flows/{f['id']}", headers=h)

    fails = [n for n, ok in RESULTS if not ok]
    print(f"[NODES] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
          + (f"，失败: {fails}" if fails else "，全部通过 ====="), flush=True)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
