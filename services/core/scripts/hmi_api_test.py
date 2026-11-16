#!/usr/bin/env python3
"""车载屏 HMI 接口验证。

前置：mock-jarvis (:8080) 与 forkai-core (:19000) 已启动（含 /api/hmi）。
覆盖：设置读写、密码设置/校验/锁定/凭证、话术覆盖与重置、本机信息、临时任务与记录。

用法（services/core 目录下）：.venv/bin/python scripts/hmi_api_test.py
"""
import asyncio
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _site_helper import clear_site_via_kiosk

BASE = "http://127.0.0.1:19000"
RESULTS: list = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[HMI] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


async def main() -> int:
    async with httpx.AsyncClient(timeout=30) as c:
        code = (await c.post(f"{BASE}/api/pair/start")).json()["code"]
        token = (await c.post(f"{BASE}/api/pair/confirm", json={"code": code})).json()["pairToken"]
        h = {"Authorization": f"Bearer {token}"}
        await clear_site_via_kiosk(c)
        await c.post(f"{BASE}/api/flow-engine/cancel", headers=h)
        try:
            await _run(c, h)
        finally:
            await c.post(f"{BASE}/api/hmi/password", headers=h, json={"old": "1234", "new": ""})
            await c.put(f"{BASE}/api/hmi/settings", headers=h, json={
                "theme": "light", "volume": 80, "idleSeconds": 60, "standbyPoint": None,
            })

    fails = [n for n, ok in RESULTS if not ok]
    print(f"[HMI] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
          + (f"，失败: {fails}" if fails else "，全部通过 ====="), flush=True)
    return 0 if not fails else 1


async def _run(c: httpx.AsyncClient, h: dict) -> None:
    got = (await c.get(f"{BASE}/api/hmi/settings", headers=h)).json()
    check("1.读取设置", "theme" in got and "volume" in got and "hasPassword" in got, str(got))

    put = await c.put(f"{BASE}/api/hmi/settings", headers=h, json={
        "theme": "dark", "volume": 40, "idleSeconds": 30, "standbyPoint": "p1",
    })
    body = put.json()
    check("2.写入设置", put.status_code == 200 and body.get("theme") == "dark"
          and body.get("volume") == 40 and body.get("standbyPoint") == "p1", str(body))
    bad = await c.put(f"{BASE}/api/hmi/settings", headers=h, json={"volume": 200})
    check("3.非法音量拒绝", bad.status_code == 400, bad.text)

    pw = await c.post(f"{BASE}/api/hmi/password", headers=h, json={"old": "", "new": "1234"})
    check("4.设置密码", pw.status_code == 200 and pw.json().get("hasPassword") is True, pw.text)
    locked = await c.put(f"{BASE}/api/hmi/settings", headers=h, json={"volume": 50})
    check("5.未解锁不能改设置", locked.status_code == 403 and locked.json().get("error") == "locked", locked.text)

    wrong = await c.post(f"{BASE}/api/hmi/password/verify", headers=h, json={"password": "0000"})
    check("6.密码错误", wrong.status_code == 401 and wrong.json().get("error") == "bad_password", wrong.text)
    ok = await c.post(f"{BASE}/api/hmi/password/verify", headers=h, json={"password": "1234"})
    token_u = (ok.json() or {}).get("token")
    check("7.密码正确发凭证", ok.status_code == 200 and bool(token_u), ok.text[:80])
    uh = {**h, "X-Hmi-Unlock": token_u or ""}
    put2 = await c.put(f"{BASE}/api/hmi/settings", headers=uh, json={"volume": 55})
    check("8.凭证可改设置", put2.status_code == 200 and put2.json().get("volume") == 55, put2.text)

    bad_txt = await c.put(
        f"{BASE}/api/hmi/utterances", headers=uh, json={"key": "flow_started", "text": "丢掉了占位符"}
    )
    check("9.话术占位符不一致拒绝", bad_txt.status_code == 400, bad_txt.text)
    good_txt = await c.put(
        f"{BASE}/api/hmi/utterances", headers=uh, json={"key": "flow_started", "text": "车载屏开始{name}"}
    )
    listed = (await c.get(f"{BASE}/api/hmi/utterances", headers=h)).json()["items"]
    hit = next(i for i in listed if i["key"] == "flow_started")
    check("10.话术覆盖可读回", good_txt.status_code == 200 and hit["text"] == "车载屏开始{name}"
          and hit["overridden"] is True, str(hit))
    reset = await c.post(f"{BASE}/api/hmi/utterances/reset-all", headers=uh)
    hit2 = next(i for i in (await c.get(f"{BASE}/api/hmi/utterances", headers=h)).json()["items"]
                if i["key"] == "flow_started")
    check("11.话术全部重置", reset.status_code == 200 and hit2["overridden"] is False, str(hit2))

    info = (await c.get(f"{BASE}/api/hmi/info", headers=h)).json()
    check("12.本机信息字段", bool(info.get("vehicleId")) and "coreVersion" in info
          and "gitCommit" in info and "robot" in info and "mapping" in info, str(info)[:180])

    for _ in range(5):
        last = await c.post(f"{BASE}/api/hmi/password/verify", headers=h, json={"password": "9999"})
    check("13.连续错误锁定", last.status_code == 429 and last.json().get("error") == "locked", last.text)

    ad = await c.post(f"{BASE}/api/hmi/run-adhoc", headers=h, json={
        "name": "临时前往",
        "nodes": [{"id": "n1", "type": "wait", "params": {"time": 1}}],
        "edges": [],
        "meta": {"kind": "quick"},
    })
    names = [f["name"] for f in (await c.get(f"{BASE}/api/flows", headers=h)).json()["flows"]]
    deadline = asyncio.get_running_loop().time() + 20
    st: dict = {}
    while asyncio.get_running_loop().time() < deadline:
        st = (await c.get(f"{BASE}/api/flow-engine/status", headers=h)).json()
        if st.get("flowStatus") in ("succeeded", "failed", "cancelled"):
            break
        await asyncio.sleep(0.3)
    hist = (await c.get(f"{BASE}/api/hmi/history?limit=5", headers=h)).json()["items"]
    check(
        "14.临时任务不进清单且写入记录",
        ad.status_code == 200 and "临时前往" not in names and st.get("flowStatus") == "succeeded"
        and any(i.get("flowId") == "hmi-adhoc" and i.get("source") == "hmi" for i in hist),
        f"adhoc={ad.status_code} listed={'临时前往' in names} final={st.get('flowStatus')} hist={hist[:1]}",
    )


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
