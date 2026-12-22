#!/usr/bin/env python3
"""任务流循环任务 + 插齿伸缩（forkextend）专项与安全验证。

前置：mock-jarvis (:8080) 与 forkai-core (:19000) 已启动。
场景：
 1. schema 校验：合法循环/entry 通过；拒绝越界 loop、NaN/负/超上限 forkextend、自环、不可达孤立子环
 2. forkextend 伸出→收回（含可选参数为 None 防回归）+ 超机型行程（>640mm）运行期拦截
 3. 有限循环（max_iterations=2）：首尾相接 2 节点循环跑满 2 轮后自动 succeeded
 4. 无限循环 + 本轮结束后停止（stop-after-round）：跑至第 2 轮调用 stop-after-round，跑完该轮安全 succeeded
 5. 非循环任务运行中调用 stop-after-round 返回 409 not_looping
 6. 失败回边有限循环（max_iterations=2）：全部失败后终态为 failed（非 succeeded）
 7. 失败回边无限循环熔断：连续失败达阈值自动熔断为 failed
 8. 循环中触发急停（alarm=estop）：立即中止并记录 FORKAI_ESTOP_ABORT，不继续下一轮
 9. 循环中低电量自动暂停充电 + 跨轮快照 currentUnit 指向下一轮入口节点

用法（services/core 目录下）：.venv/bin/python scripts/flow_loop_extend_test.py
"""
import asyncio
import json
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


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[LOOP] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


async def wait_terminal(c: httpx.AsyncClient, h: dict, timeout: float = 40.0) -> dict:
    deadline = time.monotonic() + timeout
    st: dict = {}
    while time.monotonic() < deadline:
        st = (await c.get(f"{BASE}/api/flow-engine/status", headers=h)).json()
        if st.get("flowStatus") in ("succeeded", "failed", "cancelled"):
            return st
        await asyncio.sleep(0.25)
    return st


async def main() -> int:
    from app.taskflow.schema import validate

    # 1. schema 校验
    ok_loop = validate({
        "name": "loop_ok",
        "entry": "n1",
        "loop": {"max_iterations": 2},
        "nodes": [
            {"id": "n1", "type": "wait", "params": {"time": 1}},
            {"id": "n2", "type": "forkextend", "params": {"pos": 200}},
        ],
        "edges": [
            {"from": "n1", "to": "n2", "on": "success"},
            {"from": "n2", "to": "n1", "on": "success"},
        ],
    })
    bad_vals = validate({
        "name": "loop_bad",
        "entry": "n1",
        "loop": {"max_iterations": 1000},
        "nodes": [
            {"id": "n1", "type": "forkextend", "params": {"pos": -10}},
            {"id": "n2", "type": "forkextend", "params": {"pos": float("nan")}},
            {"id": "n3", "type": "forkextend", "params": {"pos": 5000}},
        ],
        "edges": [
            {"from": "n1", "to": "n1", "on": "success"},
            {"from": "n2", "to": "n3", "on": "success"},
            {"from": "n3", "to": "n2", "on": "success"},
        ],
    })
    check(
        "1. schema 循环/自环/不可达子环/forkextend 校验",
        len(ok_loop) == 0
        and any("max_iterations" in e for e in bad_vals)
        and any("自环" in e for e in bad_vals)
        and any("孤立节点或子环" in e for e in bad_vals)
        and any("有限数字" in e for e in bad_vals),
        f"ok={ok_loop} bad_count={len(bad_vals)}",
    )

    async with httpx.AsyncClient(timeout=30) as c:
        code = (await c.post(f"{BASE}/api/pair/start")).json()["code"]
        token = (await c.post(f"{BASE}/api/pair/confirm", json={"code": code})).json()["pairToken"]
        h = {"Authorization": f"Bearer {token}"}
        await clear_site_via_kiosk(c)
        await c.post(
            f"{MOCK}/api/debug/state",
            json={"alarm": "normal", "motor": True, "battery": 90, "fork_cur_dis": 0},
        )
        await c.post(f"{BASE}/api/flow-engine/cancel", headers=h)

        created_ids: list[str] = []

        async def mkflow(body: dict) -> str:
            r = await c.post(f"{BASE}/api/flows", headers=h, json=body)
            assert r.status_code == 200, f"建流失败: {r.text}"
            fid = r.json()["id"]
            created_ids.append(fid)
            return fid

        # 2. forkextend 正常执行（含 wait=None/tolerance=None 防 TypeError）+ 超机型行程拦截
        fid_ext = await mkflow({
            "name": "looptest_forkextend",
            "entry": "n1",
            "nodes": [
                {"id": "n1", "type": "forkextend", "params": {"pos": 300, "wait": None, "tolerance": None}},
                {"id": "n2", "type": "forkextend", "params": {"pos": 0}},
            ],
            "edges": [{"from": "n1", "to": "n2", "on": "success"}],
        })
        await c.post(f"{BASE}/api/flows/{fid_ext}/start", headers=h)
        st = await wait_terminal(c, h, timeout=30)
        stt = (await c.get(f"{BASE}/api/state", headers=h)).json()
        cur_dis = (stt.get("fork_info") or {}).get("fork_cur_dis")

        fid_oor = await mkflow({
            "name": "looptest_forkextend_oor",
            "entry": "n1",
            "nodes": [{"id": "n1", "type": "forkextend", "params": {"pos": 1500}}],
            "edges": [],
        })
        await c.post(f"{BASE}/api/flows/{fid_oor}/start", headers=h)
        st_oor = await wait_terminal(c, h, timeout=15)
        check(
            "2. forkextend 伸出收回 + None回退 + 超程拦截",
            st.get("flowStatus") == "succeeded"
            and cur_dis == 0
            and st_oor.get("flowStatus") == "failed"
            and (st_oor.get("lastFailure") or {}).get("code") == "FORKAI_FORK_OUT_OF_RANGE",
            f"ok={st.get('flowStatus')} cur={cur_dis} oor={st_oor.get('flowStatus')}/{(st_oor.get('lastFailure') or {}).get('code')}",
        )

        # 3. 有限循环 max_iterations=2
        fid_fin = await mkflow({
            "name": "looptest_finite",
            "entry": "n1",
            "loop": {"max_iterations": 2},
            "nodes": [
                {"id": "n1", "type": "wait", "params": {"time": 1}},
                {"id": "n2", "type": "wait", "params": {"time": 1}},
            ],
            "edges": [
                {"from": "n1", "to": "n2", "on": "success"},
                {"from": "n2", "to": "n1", "on": "success"},
            ],
        })
        await c.post(f"{BASE}/api/flows/{fid_fin}/start", headers=h)
        st = await wait_terminal(c, h, timeout=20)
        check(
            "3. 有限循环 2 轮自动完成",
            st.get("flowStatus") == "succeeded"
            and st.get("isLoop") is True
            and st.get("iteration") == 2
            and st.get("maxIterations") == 2,
            f"status={st.get('flowStatus')} iter={st.get('iteration')}/{st.get('maxIterations')}",
        )

        # 4. 无限循环 + 本轮结束后停止 + 跨轮快照验证
        fid_inf = await mkflow({
            "name": "looptest_infinite_stop",
            "entry": "n1",
            "loop": {"max_iterations": 0},
            "nodes": [
                {"id": "n1", "type": "wait", "params": {"time": 1}},
                {"id": "n2", "type": "wait", "params": {"time": 1}},
            ],
            "edges": [
                {"from": "n1", "to": "n2", "on": "success"},
                {"from": "n2", "to": "n1", "on": "success"},
            ],
        })
        await c.post(f"{BASE}/api/flows/{fid_inf}/start", headers=h)
        reached_r2 = False
        snap_ok = False
        snap_path = CORE_ROOT / "data" / "flows" / ".engine_state.json"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            mid = (await c.get(f"{BASE}/api/flow-engine/status", headers=h)).json()
            if mid.get("iteration", 0) >= 2:
                reached_r2 = True
                if snap_path.exists():
                    snap = json.loads(snap_path.read_text(encoding="utf-8"))
                    snap_ok = snap.get("iteration") == 2 and snap.get("currentUnit") in ("n1", "n2")
                break
            await asyncio.sleep(0.15)
        stop_r = await c.post(f"{BASE}/api/flow-engine/stop-after-round", headers=h, json={"enabled": True})
        st = await wait_terminal(c, h, timeout=15)
        check(
            "4. 无限循环 + 本轮后停 + 跨轮快照一致",
            reached_r2
            and snap_ok
            and stop_r.status_code == 200
            and stop_r.json().get("stopAfterRound") is True
            and st.get("flowStatus") == "succeeded"
            and st.get("iteration") == 2,
            f"r2={reached_r2} snap_ok={snap_ok} stop={stop_r.status_code} final={st.get('flowStatus')} iter={st.get('iteration')}",
        )

        # 5. 非循环任务调 stop-after-round → 409
        fid_nl = await mkflow({
            "name": "looptest_nonloop",
            "nodes": [{"id": "n1", "type": "wait", "params": {"time": 2}}],
            "edges": [],
        })
        await c.post(f"{BASE}/api/flows/{fid_nl}/start", headers=h)
        await asyncio.sleep(0.3)
        bad_stop = await c.post(f"{BASE}/api/flow-engine/stop-after-round", headers=h)
        await wait_terminal(c, h, timeout=10)
        check(
            "5. 非循环任务 stop-after-round 返回 409",
            bad_stop.status_code == 409 and bad_stop.json().get("error") == "not_looping",
            f"status={bad_stop.status_code} body={bad_stop.text}",
        )

        # 6. 失败回边有限循环（2 轮均失败 → 终态必须为 failed）
        fid_fail_fin = await mkflow({
            "name": "looptest_fail_finite",
            "entry": "n1",
            "loop": {"max_iterations": 2},
            "nodes": [
                {"id": "n1", "type": "wait", "params": {"time": 0}},
                {"id": "n2", "type": "auto_drive", "params": {"goal_name": "zz_missing_point"}},
            ],
            "edges": [
                {"from": "n1", "to": "n2", "on": "success"},
                {"from": "n2", "to": "n1", "on": "fail"},
            ],
        })
        await c.post(f"{BASE}/api/flows/{fid_fail_fin}/start", headers=h)
        st = await wait_terminal(c, h, timeout=15)
        check(
            "6. 失败回边有限循环终态为 failed",
            st.get("flowStatus") == "failed" and st.get("iteration") == 2,
            f"status={st.get('flowStatus')} iter={st.get('iteration')}",
        )

        # 7. 失败回边无限循环 → 连续失败熔断为 failed
        fid_fail_inf = await mkflow({
            "name": "looptest_fail_circuit_breaker",
            "entry": "n1",
            "loop": {"max_iterations": 0},
            "nodes": [
                {"id": "n1", "type": "wait", "params": {"time": 0}},
                {"id": "n2", "type": "auto_drive", "params": {"goal_name": "zz_missing_point"}},
            ],
            "edges": [
                {"from": "n1", "to": "n2", "on": "success"},
                {"from": "n2", "to": "n1", "on": "fail"},
            ],
        })
        await c.post(f"{BASE}/api/flows/{fid_fail_inf}/start", headers=h)
        st = await wait_terminal(c, h, timeout=15)
        check(
            "7. 失败回边无限循环触发连续失败熔断",
            st.get("flowStatus") == "failed" and st.get("iteration", 0) <= 6,
            f"status={st.get('flowStatus')} iter={st.get('iteration')}",
        )

        # 8. 循环中触发急停 → 立即 FORKAI_ESTOP_ABORT 中止
        fid_estop = await mkflow({
            "name": "looptest_estop",
            "entry": "n1",
            "loop": {"max_iterations": 0},
            "nodes": [
                {"id": "n1", "type": "wait", "params": {"time": 3}},
                {"id": "n2", "type": "wait", "params": {"time": 1}},
            ],
            "edges": [
                {"from": "n1", "to": "n2", "on": "success"},
                {"from": "n2", "to": "n1", "on": "success"},
            ],
        })
        await c.post(f"{BASE}/api/flows/{fid_estop}/start", headers=h)
        await asyncio.sleep(0.5)
        await c.post(f"{MOCK}/api/debug/state", json={"alarm": "estop"})
        st = await wait_terminal(c, h, timeout=15)
        await c.post(f"{MOCK}/api/debug/state", json={"alarm": "normal", "motor": True})
        check(
            "8. 循环中物理急停立即中止",
            st.get("flowStatus") == "failed"
            and (st.get("lastFailure") or {}).get("code") == "FORKAI_ESTOP_ABORT",
            f"status={st.get('flowStatus')} code={(st.get('lastFailure') or {}).get('code')}",
        )

        # 9. 循环中低电量自动暂停充电
        fid_lowbat = await mkflow({
            "name": "looptest_lowbat",
            "entry": "n1",
            "loop": {"max_iterations": 0},
            "nodes": [
                {"id": "n1", "type": "wait", "params": {"time": 5}},
                {"id": "n2", "type": "wait", "params": {"time": 1}},
            ],
            "edges": [
                {"from": "n1", "to": "n2", "on": "success"},
                {"from": "n2", "to": "n1", "on": "success"},
            ],
        })
        await c.post(f"{BASE}/api/flows/{fid_lowbat}/start", headers=h)
        await asyncio.sleep(0.5)
        await c.post(f"{MOCK}/api/debug/state", json={"battery": 15})
        await asyncio.sleep(2.0)
        st_mid = (await c.get(f"{BASE}/api/flow-engine/status", headers=h)).json()
        await c.post(f"{MOCK}/api/debug/state", json={"battery": 90})
        await c.post(f"{BASE}/api/flow-engine/cancel", headers=h)
        await wait_terminal(c, h, timeout=10)
        check(
            "9. 循环中低电量自动暂停不续跑",
            st_mid.get("flowStatus") == "paused",
            f"mid_status={st_mid.get('flowStatus')}",
        )

        for fid in created_ids:
            await c.delete(f"{BASE}/api/flows/{fid}", headers=h)

    fails = [n for n, ok in RESULTS if not ok]
    print(
        f"[LOOP] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
        + (f"，失败: {fails}" if fails else "，全部通过 ====="),
        flush=True,
    )
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
