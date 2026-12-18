"""局域网 HTTPS 同进程旁路监听（共享同一 FastAPI 实例、EventBus 与 SessionManager）。

- 仅当 server.tls.enabled=true 且服务端证书/私钥文件存在时启动 HTTPS 监听；
- 使用 uvicorn.Config(..., lifespan="off")，不会重复触发 FastAPI startup/shutdown；
- 车载屏本机 http://127.0.0.1:19000 完全不受影响；证书缺失或端口冲突时仅告警降级，不阻断主服务。
"""
import asyncio
import os
from pathlib import Path

import uvicorn

from .config import CORE_ROOT


def _resolve_path(raw: str | None) -> Path | None:
    text = str(raw or "").strip()
    if not text:
        return None
    p = Path(text)
    if not p.is_absolute():
        p = CORE_ROOT / p
    return p


def _parse_bool(val, default: bool) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def resolve_tls_config(cfg: dict) -> dict:
    server = (cfg or {}).get("server") or {}
    tls = server.get("tls") if isinstance(server.get("tls"), dict) else {}
    enabled = _parse_bool(os.environ.get("FORKAI_TLS_ENABLED"), _parse_bool(tls.get("enabled"), True))
    host = str(os.environ.get("FORKAI_TLS_HOST") or tls.get("host") or server.get("host") or "0.0.0.0").strip()
    raw_port = os.environ.get("FORKAI_TLS_PORT") or tls.get("port") or 19443
    try:
        port = int(raw_port)
    except (TypeError, ValueError):
        port = 19443
    cert_path = _resolve_path(os.environ.get("FORKAI_TLS_CERT") or tls.get("certFile") or "config/tls/server.crt")
    key_path = _resolve_path(os.environ.get("FORKAI_TLS_KEY") or tls.get("keyFile") or "config/tls/server.key")
    ca_path = _resolve_path(os.environ.get("FORKAI_TLS_CA") or tls.get("caFile") or "config/tls/ca.crt")
    certs_present = bool(cert_path and cert_path.is_file() and key_path and key_path.is_file())
    has_ca = bool(ca_path and ca_path.is_file())
    return {
        "enabled": enabled,
        "host": host,
        "port": port,
        "cert_path": cert_path,
        "key_path": key_path,
        "ca_path": ca_path,
        "certs_present": certs_present,
        "has_ca": has_ca,
    }


class TlsSidecar:
    def __init__(self, cfg: dict):
        self._cfg = cfg
        self._info = resolve_tls_config(cfg)
        self._server: uvicorn.Server | None = None
        self._task: asyncio.Task | None = None
        self._error: str = ""

    @property
    def port(self) -> int:
        return int(self._info["port"])

    @property
    def active(self) -> bool:
        return (
            self._server is not None
            and bool(getattr(self._server, "started", False))
            and self._task is not None
            and not self._task.done()
        )

    def ca_cert_path(self) -> Path | None:
        p = self._info.get("ca_path")
        if isinstance(p, Path) and p.is_file():
            return p
        return None

    async def start(self, app) -> None:
        self._info = resolve_tls_config(self._cfg)
        self._error = ""
        if not self._info["enabled"]:
            return
        if not self._info["certs_present"]:
            return
        cert_path: Path = self._info["cert_path"]
        key_path: Path = self._info["key_path"]
        host = self._info["host"]
        port = self._info["port"]
        try:
            uconf = uvicorn.Config(
                app,
                host=host,
                port=port,
                ssl_certfile=str(cert_path),
                ssl_keyfile=str(key_path),
                lifespan="off",
                log_level="warning",
            )
            server = uvicorn.Server(uconf)
            server.install_signal_handlers = lambda: None
            self._server = server
            self._task = asyncio.create_task(self._serve(server))
            for _ in range(30):
                if getattr(server, "started", False) or self._task.done():
                    break
                await asyncio.sleep(0.05)
            if self.active:
                print(f"[forkai-core] https://{host}:{port} (LAN TLS ready)", flush=True)
            elif self._error:
                print(f"[forkai-core] HTTPS 启动失败（已降级纯 HTTP）: {self._error}", flush=True)
        except Exception as exc:
            self._error = str(exc)
            self._server = None
            self._task = None
            print(f"[forkai-core] HTTPS 启动异常（已降级纯 HTTP）: {exc}", flush=True)

    async def _serve(self, server: uvicorn.Server) -> None:
        try:
            await server.serve()
        except asyncio.CancelledError:
            raise
        except SystemExit as exc:
            self._error = f"exit({exc.code})"
        except Exception as exc:
            self._error = str(exc)

    async def stop(self) -> None:
        server = self._server
        task = self._task
        self._server = None
        self._task = None
        if server is not None:
            server.should_exit = True
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(task, timeout=3.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                task.cancel()
                try:
                    await task
                except Exception:
                    pass

    def status(self, public_host: str, http_port: int) -> dict:
        ca = self.ca_cert_path()
        host = str(public_host or "").strip()
        return {
            "enabled": bool(self._info["enabled"]),
            "active": self.active,
            "port": self.port,
            "hasCaCert": ca is not None,
            "httpsUrl": f"https://{host}:{self.port}/" if (self.active and host) else "",
            "caUrl": f"http://{host}:{http_port}/api/tls/ca.crt" if (ca is not None and host) else "",
        }
