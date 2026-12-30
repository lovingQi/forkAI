"""auth 依赖：Bearer token → SessionManager.resolve_token。

未配对抛 UnpairedError（main.py 注册异常处理器返回 401 {"succeed":false,"error":"unpaired"}）。
成功时把 client_id / pair_token 注入 request.state。
"""
from fastapi import Request


class UnpairedError(Exception):
    pass


class LocalOnlyError(Exception):
    pass


def client_ip(request: Request) -> str:
    """提取请求来源 IP（优先 X-Forwarded-For 首段，兜底 TCP 对端地址）。"""
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    client = getattr(request, "client", None)
    host = getattr(client, "host", None) if client is not None else None
    return str(host or "").strip() or "unknown"


async def read_body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


async def auth(request: Request) -> str:
    header = request.headers.get("authorization") or ""
    token = header[7:] if header.startswith("Bearer ") else ""
    rec = request.app.state.sessions.resolve_token(token)
    if not rec:
        raise UnpairedError()
    request.state.client_id = rec["clientId"]
    request.state.pair_token = token
    return rec["clientId"]


async def require_local(request: Request) -> str:
    client_id = await auth(request)
    if not request.app.state.sessions.is_local(client_id):
        raise LocalOnlyError()
    return client_id
