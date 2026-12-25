"""配对路由（对齐 index.ts /api/pair/*）。"""
import secrets

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse

from ..console.net import resolve_public_host
from .deps import auth, read_body, require_local

router = APIRouter()


def _loopback(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in ("127.0.0.1", "::1", "localhost")


def _allow_lan_kiosk(request: Request) -> bool:
    console = (request.app.state.cfg.get("console") or {})
    return console.get("allowLanKiosk") is True


def _token_eq(a: str, b: str) -> bool:
    a = str(a or "")
    b = str(b or "")
    if len(a) != len(b) or not a:
        return False
    return secrets.compare_digest(a, b)


@router.post("/api/pair/start")
async def pair_start(request: Request):
    pending = request.app.state.sessions.start_pair()
    return {"code": pending["code"], "expiresAt": pending["expiresAt"]}


@router.get("/api/pair/pending")
async def pair_pending(request: Request):
    pending = request.app.state.sessions.get_pair_pending()
    return pending or {"code": None, "expiresAt": 0}


@router.post("/api/pair/confirm")
async def pair_confirm(request: Request):
    body = await read_body(request)
    code = str(body.get("code") or "")
    result = request.app.state.sessions.confirm_pair(code)
    if not result:
        return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_code"})
    return {
        "succeed": True,
        "pairToken": result["pairToken"],
        "expiresAt": result["expiresAt"],
        "clientId": result["clientId"],
        "vehicleId": request.app.state.cfg["vehicleId"],
    }


@router.post("/api/pair/local")
async def pair_local(request: Request):
    """车载屏免码配对：默认为本机回环地址加口令；console.allowLanKiosk 为真时不限制来源。"""
    if not _loopback(request) and not _allow_lan_kiosk(request):
        return JSONResponse(status_code=403, content={"succeed": False, "error": "not_local"})
    body = await read_body(request)
    store = request.app.state.console_store
    if not _token_eq(str(body.get("kioskToken") or ""), store.kiosk_token()):
        return JSONResponse(status_code=403, content={"succeed": False, "error": "invalid_kiosk"})
    result = request.app.state.sessions.pair_local()
    return {
        "succeed": True,
        "pairToken": result["pairToken"],
        "expiresAt": result["expiresAt"],
        "clientId": result["clientId"],
        "vehicleId": request.app.state.cfg["vehicleId"],
        "local": True,
    }


@router.post("/api/pair/join")
async def pair_join(request: Request):
    """核销扫码凭证或 HTTP→HTTPS 跨源跳转凭证：仅完成配对，不自动解锁现场锁。"""
    body = await read_body(request)
    ticket = str(body.get("ticket") or "")
    sessions = request.app.state.sessions
    is_qr_join = True
    result = sessions.consume_join_ticket(ticket)
    if not result:
        is_qr_join = False
        result = sessions.consume_handoff_ticket(ticket)
    if not result:
        return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_ticket"})
    if is_qr_join:
        request.app.state.bus.broadcast(
            "join_consumed",
            {"clientId": result["clientId"]},
        )
    return {
        "succeed": True,
        "pairToken": result["pairToken"],
        "expiresAt": result["expiresAt"],
        "clientId": result["clientId"],
        "vehicleId": request.app.state.cfg["vehicleId"],
        "local": False,
    }


@router.post("/api/pair/handoff")
async def pair_handoff(request: Request, _client_id: str = Depends(auth)):
    """已配对终端签发一次性跳转凭证（供 HTTP → HTTPS 切换免重新扫码/配对）。"""
    sessions = request.app.state.sessions
    issued = sessions.issue_handoff_ticket(getattr(request.state, "pair_token", ""))
    if not issued:
        return JSONResponse(status_code=401, content={"succeed": False, "error": "unpaired"})
    return {
        "succeed": True,
        "ticket": issued["ticket"],
        "expiresAt": issued["expiresAt"],
    }


@router.get("/api/pair/join-ticket")
async def join_ticket(request: Request, _client_id: str = Depends(require_local)):
    sessions = request.app.state.sessions
    issued = sessions.issue_join_ticket()
    cfg = request.app.state.cfg
    host = await resolve_public_host(cfg, request.app.state.jarvis)
    http_port = cfg["server"]["port"]
    vehicle = cfg["vehicleId"]
    tls = getattr(request.app.state, "tls", None)
    tls_status = tls.status(host, http_port) if tls is not None else {
        "enabled": False,
        "active": False,
        "port": 19443,
        "hasCaCert": False,
        "httpsUrl": "",
        "caUrl": "",
    }
    url = f"http://{host}:{http_port}/?v={vehicle}&join={issued['ticket']}"
    https_url = (
        f"https://{host}:{tls_status['port']}/?v={vehicle}&join={issued['ticket']}"
        if tls_status.get("active")
        else ""
    )
    return {
        "ticket": issued["ticket"],
        "expiresAt": issued["expiresAt"],
        "url": url,
        "httpsUrl": https_url,
        "tls": tls_status,
    }


@router.get("/api/tls/status")
async def tls_status(request: Request):
    cfg = request.app.state.cfg
    host = await resolve_public_host(cfg, request.app.state.jarvis)
    http_port = cfg["server"]["port"]
    tls = getattr(request.app.state, "tls", None)
    if tls is None:
        return {"enabled": False, "active": False, "port": 19443, "hasCaCert": False, "httpsUrl": "", "caUrl": ""}
    return tls.status(host, http_port)


@router.get("/api/tls/ca.crt")
async def tls_ca_cert(request: Request):
    tls = getattr(request.app.state, "tls", None)
    ca_path = tls.ca_cert_path() if tls is not None else None
    if ca_path is None:
        return JSONResponse(status_code=404, content={"succeed": False, "error": "ca_not_configured"})
    return FileResponse(
        ca_path,
        media_type="application/x-x509-ca-cert",
        filename="easyfork-ca.crt",
        headers={"Cache-Control": "no-store, max-age=0"},
    )
