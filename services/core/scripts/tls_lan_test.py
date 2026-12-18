#!/usr/bin/env python3
"""局域网离线 HTTPS 旁路监听 + 根 CA 签发/复用 + WSS + 扫码链接自动切换回归测试。

无需提前启动外部服务（自起临时 uvicorn 端口 19190 / 19543，避免影响 19000 / 19443）。
用法（services/core 目录下）：.venv/bin/python scripts/tls_lan_test.py
"""
import asyncio
import hashlib
import json
import os
import ssl
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import websockets

CORE_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = CORE_ROOT.parent.parent
SETUP_SCRIPT = REPO_ROOT / "deploy" / "scripts" / "setup-lan-tls.sh"

HTTP_PORT = 19190
HTTPS_PORT = 19543

RESULTS: list[tuple[str, bool]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[TLS] {'PASS' if cond else 'FAIL'}  {name}  {detail}")


async def _wait_http(port: int) -> bool:
    async with httpx.AsyncClient(timeout=3.0, trust_env=False) as c:
        for _ in range(40):
            try:
                r = await c.get(f"http://127.0.0.1:{port}/api/health")
                if r.status_code == 200:
                    return True
            except Exception:
                pass
            await asyncio.sleep(0.2)
    return False


async def run_tests() -> None:
    with tempfile.TemporaryDirectory(prefix="forkai-tls-test-") as td:
        tmp = Path(td)
        tls_dir = tmp / "tls"

        # 1. 运行 setup-lan-tls.sh 生成根 CA 与服务端证书
        r1 = subprocess.run(
            [str(SETUP_SCRIPT), "--out-dir", str(tls_dir), "--ip", "127.0.0.1"],
            capture_output=True,
            text=True,
        )
        check("首次签发脚本成功", r1.returncode == 0, r1.stderr.strip()[:120])
        ca_crt = tls_dir / "ca.crt"
        ca_key = tls_dir / "ca.key"
        srv_crt = tls_dir / "server.crt"
        srv_key = tls_dir / "server.key"
        check(
            "证书文件齐全且私钥权限 600",
            all(p.is_file() for p in (ca_crt, ca_key, srv_crt, srv_key))
            and (stat.S_IMODE(ca_key.stat().st_mode) == 0o600)
            and (stat.S_IMODE(srv_key.stat().st_mode) == 0o600),
        )
        ca_hash_1 = hashlib.sha256(ca_crt.read_bytes()).hexdigest()

        # 2. 再次签发（新增 IP）应复用同一根 CA，不破坏已有设备信任
        r2 = subprocess.run(
            [str(SETUP_SCRIPT), "--out-dir", str(tls_dir), "--ip", "172.10.25.151", "--ip", "127.0.0.1"],
            capture_output=True,
            text=True,
        )
        ca_hash_2 = hashlib.sha256(ca_crt.read_bytes()).hexdigest()
        check("重签服务端证书复用同一根 CA", r2.returncode == 0 and ca_hash_1 == ca_hash_2)

        # 3. 启动带 TLS 的临时 forkai-core（HTTP 19190 + HTTPS 19543）
        env = {
            **os.environ,
            "FORKAI_PORT": str(HTTP_PORT),
            "FORKAI_TLS_ENABLED": "true",
            "FORKAI_TLS_PORT": str(HTTPS_PORT),
            "FORKAI_TLS_CERT": str(srv_crt),
            "FORKAI_TLS_KEY": str(srv_key),
            "FORKAI_TLS_CA": str(ca_crt),
        }
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(HTTP_PORT)],
            cwd=str(CORE_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            ready = await _wait_http(HTTP_PORT)
            check("临时 core HTTP 启动就绪", ready)
            if not ready:
                return

            async with httpx.AsyncClient(timeout=5.0, trust_env=False) as hc:
                st = (await hc.get(f"http://127.0.0.1:{HTTP_PORT}/api/tls/status")).json()
                check(
                    "HTTP /api/tls/status 报告 HTTPS 活跃与 CA 可下载",
                    st.get("active") is True
                    and st.get("hasCaCert") is True
                    and st.get("port") == HTTPS_PORT
                    and str(st.get("httpsUrl")).startswith("https://")
                    and str(st.get("caUrl")).endswith("/api/tls/ca.crt"),
                    str(st),
                )

                ca_resp = await hc.get(f"http://127.0.0.1:{HTTP_PORT}/api/tls/ca.crt")
                check(
                    "公开接口 /api/tls/ca.crt 返回完整根证书",
                    ca_resp.status_code == 200
                    and "application/x-x509-ca-cert" in ca_resp.headers.get("content-type", "")
                    and ca_resp.content == ca_crt.read_bytes(),
                    ca_resp.headers.get("content-type", ""),
                )

                # 本地 kiosk 配对后请求 join-ticket，应自动生成 https://...:<HTTPS_PORT>/...
                kiosk_file = CORE_ROOT / "data" / "console" / "kiosk.token"
                ktok = ""
                try:
                    if kiosk_file.is_file():
                        ktok = kiosk_file.read_text(encoding="utf-8").strip()
                except OSError:
                    ktok = ""
                if ktok:
                    pl = (await hc.post(f"http://127.0.0.1:{HTTP_PORT}/api/pair/local", json={"kioskToken": ktok})).json()
                    ptok = pl.get("pairToken", "")
                    jt = (
                        await hc.get(
                            f"http://127.0.0.1:{HTTP_PORT}/api/pair/join-ticket",
                            headers={"Authorization": f"Bearer {ptok}"},
                        )
                    ).json()
                    check(
                        "扫码 join-ticket 返回统一引导入口并附带 HTTPS 目标地址",
                        str(jt.get("url", "")).startswith("http://")
                        and f":{HTTP_PORT}/" in str(jt.get("url", ""))
                        and str(jt.get("httpsUrl", "")).startswith("https://")
                        and f":{HTTPS_PORT}/" in str(jt.get("httpsUrl", "")),
                        f"url={jt.get('url')} httpsUrl={jt.get('httpsUrl')}",
                    )
                else:
                    print("[TLS] SKIP  扫码 join-ticket（当前用户无权读取 root 属主 kiosk.token）")

            # 4. 严格校验根 CA 访问 HTTPS REST 与 WSS WebSocket
            ssl_ctx = ssl.create_default_context(cafile=str(ca_crt))
            async with httpx.AsyncClient(timeout=5.0, trust_env=False, verify=ssl_ctx) as sc:
                hr = await sc.get(f"https://127.0.0.1:{HTTPS_PORT}/api/health")
                check("HTTPS /api/health 严格校验证书链通过", hr.status_code == 200 and hr.json().get("ok") is True)

            async with websockets.connect(f"wss://127.0.0.1:{HTTPS_PORT}/ws/events", ssl=ssl_ctx) as ws:
                await ws.send(json.dumps({"type": "ping"}))
                check("WSS /ws/events 严格校验证书链握手通过", True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

        # 5. 无证书时平滑降级为纯 HTTP，不阻塞启动
        env_no_cert = {
            **os.environ,
            "FORKAI_PORT": str(HTTP_PORT + 1),
            "FORKAI_TLS_ENABLED": "true",
            "FORKAI_TLS_PORT": str(HTTPS_PORT + 1),
            "FORKAI_TLS_CERT": str(tmp / "missing.crt"),
            "FORKAI_TLS_KEY": str(tmp / "missing.key"),
            "FORKAI_TLS_CA": str(tmp / "missing-ca.crt"),
        }
        proc2 = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(HTTP_PORT + 1)],
            cwd=str(CORE_ROOT),
            env=env_no_cert,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            ready2 = await _wait_http(HTTP_PORT + 1)
            check("无证书时平滑降级启动 HTTP", ready2)
            if ready2:
                async with httpx.AsyncClient(timeout=5.0, trust_env=False) as hc:
                    st2 = (await hc.get(f"http://127.0.0.1:{HTTP_PORT + 1}/api/tls/status")).json()
                    ca2 = await hc.get(f"http://127.0.0.1:{HTTP_PORT + 1}/api/tls/ca.crt")
                    check(
                        "无证书时 status.active=False 且 ca.crt 返回 404",
                        st2.get("active") is False and st2.get("hasCaCert") is False and ca2.status_code == 404,
                        f"status={st2} ca={ca2.status_code}",
                    )
        finally:
            proc2.terminate()
            try:
                proc2.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc2.kill()


def main() -> int:
    asyncio.run(run_tests())
    failed = [n for n, ok in RESULTS if not ok]
    print(f"[TLS] {len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
