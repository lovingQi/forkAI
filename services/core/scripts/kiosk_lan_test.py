#!/usr/bin/env python3
"""车载屏局域网配对开关。不依赖已启动的 core。

用法（services/core 目录下）：.venv/bin/python scripts/kiosk_lan_test.py
"""
import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI
from starlette.testclient import TestClient

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.api import routes_pair  # noqa: E402
from app.console.store import ConsoleStore  # noqa: E402
from app.session.manager import SessionManager  # noqa: E402

RESULTS: list = []
LAN = "192.168.227.128"


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[KIOSK-LAN] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        cfg = {
            "vehicleId": "fork-01",
            "pairTokenTtlMs": 86400000,
            "pairCodeTtlMs": 300000,
            "console": {
                "dataDir": tmp,
                "joinTicketTtlMs": 120000,
            },
        }
        app = FastAPI()
        app.include_router(routes_pair.router)
        app.state.cfg = cfg
        app.state.sessions = SessionManager(cfg)
        app.state.console_store = ConsoleStore(cfg)
        token = app.state.console_store.kiosk_token()

        def post(host: str, kiosk_token: str):
            with TestClient(app, client=(host, 12345)) as client:
                return client.post("/api/pair/local", json={"kioskToken": kiosk_token})

        missing = post(LAN, token)
        check(
            "缺省键时局域网拒绝",
            missing.status_code == 403 and missing.json().get("error") == "not_local",
            missing.text,
        )

        cfg["console"]["allowLanKiosk"] = "true"
        quoted = post(LAN, token)
        check(
            "字符串 true 不打开",
            quoted.status_code == 403 and quoted.json().get("error") == "not_local",
            quoted.text,
        )

        cfg["console"]["allowLanKiosk"] = False
        for host in ("127.0.0.1", "::1", "localhost"):
            good = post(host, token)
            body = good.json()
            check(
                f"关闭时回环可配对 {host}",
                good.status_code == 200 and body.get("local") is True and body.get("pairToken"),
                good.text[:160],
            )
        lan_ok = post(LAN, token)
        lan_bad = post(LAN, "nope")
        check(
            "关闭时局域网不校验口令",
            lan_ok.status_code == 403
            and lan_ok.json().get("error") == "not_local"
            and lan_bad.status_code == 403
            and lan_bad.json().get("error") == "not_local",
            f"ok={lan_ok.text} bad={lan_bad.text}",
        )

        cfg["console"]["allowLanKiosk"] = True
        opened_bad = post(LAN, "nope")
        opened = post(LAN, token)
        opened_body = opened.json()
        check(
            "打开时错误口令",
            opened_bad.status_code == 403 and opened_bad.json().get("error") == "invalid_kiosk",
            opened_bad.text,
        )
        check(
            "打开时局域网可配对",
            opened.status_code == 200 and opened_body.get("local") is True and opened_body.get("pairToken"),
            opened.text[:160],
        )

    failed = sum(1 for _, ok in RESULTS if not ok)
    print(f"[KIOSK-LAN] {len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
