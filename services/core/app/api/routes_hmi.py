"""车载屏接口。全部需要已配对。设了密码后，写设置、改话术需要解锁凭证。"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ..faults import get_catalog
from ..hmi.info import collect_info
from ..hmi.network import NetError, reject_busy
from ..hmi.utterances import editable_keys, scene_of, validate_override
from ..speak import OVERRIDES, TEMPLATES, set_override
from ..taskflow.engine import FlowBusyError
from ..taskflow.schema import validate
from .deps import auth, read_body

router = APIRouter()

_ADHOC_ID = "hmi-adhoc"


def _store(request: Request):
    return request.app.state.hmi_store


def _unlocked(request: Request) -> bool:
    store = _store(request)
    if not store.has_password():
        return True
    return store.check_unlock(request.headers.get("x-hmi-unlock") or "")


def _need_unlock(request: Request):
    if _unlocked(request):
        return None
    return JSONResponse(status_code=403, content={"succeed": False, "error": "locked"})


_NET_STATUS = {
    "busy": 409,
    "locked": 403,
    "jarvis_params_unconfigured": 503,
    "jarvis_params_invalid": 500,
    "iw_missing": 503,
    "netplan_missing": 503,
    "wifi_nic_required": 400,
    "wifi_nic_invalid": 400,
    "no_wifi_device": 400,
    "ssid_not_allowed": 400,
    "invalid_params": 400,
    "not_static": 400,
    "fiveg_incomplete": 400,
    "connect_failed": 400,
    "command_failed": 502,
}


def _net(request: Request):
    return request.app.state.network


def _busy(request: Request):
    return reject_busy(request.app.state.flow_engine.is_busy())


async def _state_ip(request: Request) -> str:
    try:
        state = await request.app.state.jarvis.get_state()
    except Exception:
        return ""
    return str((state or {}).get("ip") or "")


def _net_call(action):
    try:
        return action()
    except NetError as exc:
        status = _NET_STATUS.get(exc.code, 400)
        return JSONResponse(status_code=status, content={"succeed": False, "error": exc.code})


@router.get("/api/hmi/settings")
async def get_settings(request: Request, _client_id: str = Depends(auth)):
    return _store(request).get_public()


@router.put("/api/hmi/settings")
async def put_settings(request: Request, _client_id: str = Depends(auth)):
    denied = _need_unlock(request)
    if denied:
        return denied
    err = _store(request).update(await read_body(request))
    if err:
        return JSONResponse(status_code=400, content={"succeed": False, "error": err})
    public = _store(request).get_public()
    request.app.state.bus.broadcast("hmi_settings", public)
    return {"succeed": True, **public}


@router.post("/api/hmi/password/verify")
async def verify_password(request: Request, _client_id: str = Depends(auth)):
    body = await read_body(request)
    err, info = _store(request).verify(str(body.get("password") or ""))
    if err == "locked":
        return JSONResponse(status_code=429, content={"succeed": False, "error": "locked", **(info or {})})
    if err:
        return JSONResponse(status_code=401, content={"succeed": False, "error": err, **(info or {})})
    return {"succeed": True, **info}


@router.post("/api/hmi/password")
async def set_password(request: Request, _client_id: str = Depends(auth)):
    body = await read_body(request)
    if "new" not in body:
        return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_params"})
    err = _store(request).set_password(str(body.get("old") or ""), body.get("new"))
    if err == "bad_password":
        return JSONResponse(status_code=401, content={"succeed": False, "error": err})
    if err:
        return JSONResponse(status_code=400, content={"succeed": False, "error": err})
    return {"succeed": True, "hasPassword": _store(request).has_password()}


@router.get("/api/hmi/utterances")
async def get_utterances(_client_id: str = Depends(auth)):
    items = []
    for key in editable_keys():
        items.append({
            "key": key,
            "default": TEMPLATES.get(key, ""),
            "text": OVERRIDES.get(key) or TEMPLATES.get(key, ""),
            "overridden": key in OVERRIDES,
            "scene": scene_of(key),
        })
    return {"items": items}


@router.put("/api/hmi/utterances")
async def put_utterance(request: Request, _client_id: str = Depends(auth)):
    denied = _need_unlock(request)
    if denied:
        return denied
    body = await read_body(request)
    key = str(body.get("key") or "")
    if "text" not in body or body.get("text") is None:
        if key not in editable_keys():
            return JSONResponse(status_code=400, content={"succeed": False, "error": "not_editable"})
        set_override(key, None)
        return {"succeed": True}
    err = validate_override(key, body.get("text"))
    if err:
        return JSONResponse(status_code=400, content={"succeed": False, "error": err})
    set_override(key, body["text"])
    return {"succeed": True}


@router.post("/api/hmi/utterances/reset-all")
async def reset_utterances(request: Request, _client_id: str = Depends(auth)):
    denied = _need_unlock(request)
    if denied:
        return denied
    for key in list(OVERRIDES):
        if key in editable_keys():
            set_override(key, None)
    return {"succeed": True}


@router.get("/api/hmi/info")
async def hmi_info(request: Request, _client_id: str = Depends(auth)):
    return await collect_info(request.app)


@router.get("/api/hmi/history")
async def hmi_history(request: Request, limit: int = 50, _client_id: str = Depends(auth)):
    limit = min(500, max(1, limit))
    return {"items": request.app.state.flow_history.recent(limit)}


@router.get("/api/hmi/fault-catalog")
async def hmi_fault_catalog(_client_id: str = Depends(auth)):
    return {"catalog": get_catalog()}


@router.post("/api/hmi/run-adhoc")
async def run_adhoc(request: Request, _client_id: str = Depends(auth)):
    flow = await read_body(request)
    meta = flow.get("meta") if isinstance(flow.get("meta"), dict) else {}
    flow["meta"] = {**meta, "hidden": True, "source": "hmi"}
    errors = validate(flow)
    if errors:
        return JSONResponse(status_code=400, content={"succeed": False, "errors": errors})
    await request.app.state.flow_store.upsert(_ADHOC_ID, flow)
    try:
        await request.app.state.flow_engine.start(_ADHOC_ID)
    except FlowBusyError:
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": "already_running"},
        )
    return {"succeed": True, "flowId": _ADHOC_ID}


@router.get("/api/hmi/network")
async def hmi_network(request: Request, _client_id: str = Depends(auth)):
    body = _net(request).status(await _state_ip(request))
    body["busy"] = _busy(request) == "busy"
    return body


@router.post("/api/hmi/network/wifi/scan")
async def hmi_network_scan(request: Request, _client_id: str = Depends(auth)):
    result = _net_call(lambda: _net(request).scan())
    if isinstance(result, JSONResponse):
        return result
    return result


@router.put("/api/hmi/network/wifi-interface")
async def hmi_network_wifi_interface(request: Request, _client_id: str = Depends(auth)):
    denied = _need_unlock(request) or _busy_response(request)
    if denied:
        return denied
    body = await read_body(request)
    result = _net_call(lambda: _net(request).set_wifi_interface(str(body.get("interface") or "")))
    if isinstance(result, JSONResponse):
        return result
    return {"succeed": True}


@router.post("/api/hmi/network/wifi/connect")
async def hmi_network_connect(request: Request, _client_id: str = Depends(auth)):
    denied = _need_unlock(request) or _busy_response(request)
    if denied:
        return denied
    body = await read_body(request)
    result = _net_call(lambda: _net(request).connect(
        str(body.get("ssid") or ""),
        str(body.get("password") or ""),
        str(body.get("security") or ""),
    ))
    if isinstance(result, JSONResponse):
        return result
    return {"succeed": True, **result}


@router.post("/api/hmi/network/wifi/cancel")
async def hmi_network_cancel(request: Request, _client_id: str = Depends(auth)):
    denied = _need_unlock(request)
    if denied:
        return denied
    result = _net_call(lambda: _net(request).cancel())
    if isinstance(result, JSONResponse):
        return result
    return {"succeed": True}


@router.put("/api/hmi/network/wifi")
async def hmi_network_save_wifi(request: Request, _client_id: str = Depends(auth)):
    denied = _need_unlock(request) or _busy_response(request)
    if denied:
        return denied
    body = await read_body(request)
    result = _net_call(lambda: _net(request).save_wifi(
        str(body.get("ssid") or ""),
        str(body.get("password") or ""),
        str(body.get("security") or ""),
        str(body.get("ip") or ""),
        str(body.get("netmask") or ""),
        str(body.get("gateway") or ""),
        str(body.get("dns") or ""),
    ))
    if isinstance(result, JSONResponse):
        return result
    return {"succeed": True}


@router.put("/api/hmi/network/fiveg/interface")
async def hmi_network_fiveg_interface(request: Request, _client_id: str = Depends(auth)):
    denied = _need_unlock(request) or _busy_response(request)
    if denied:
        return denied
    body = await read_body(request)
    result = _net_call(lambda: _net(request).set_fiveg_interface(str(body.get("interface") or "")))
    if isinstance(result, JSONResponse):
        return result
    return {"succeed": True}


@router.put("/api/hmi/network/fiveg/address")
async def hmi_network_fiveg_address(request: Request, _client_id: str = Depends(auth)):
    denied = _need_unlock(request) or _busy_response(request)
    if denied:
        return denied
    body = await read_body(request)
    result = _net_call(lambda: _net(request).set_fiveg_address(str(body.get("robotIp") or "")))
    if isinstance(result, JSONResponse):
        return result
    return {"succeed": True}


@router.put("/api/hmi/network/priority")
async def hmi_network_priority(request: Request, _client_id: str = Depends(auth)):
    denied = _need_unlock(request) or _busy_response(request)
    if denied:
        return denied
    body = await read_body(request)
    result = _net_call(lambda: _net(request).set_priority(str(body.get("mode") or "")))
    if isinstance(result, JSONResponse):
        return result
    return {"succeed": True}


@router.post("/api/hmi/network/ping")
async def hmi_network_ping(request: Request, _client_id: str = Depends(auth)):
    body = await read_body(request)
    result = _net_call(lambda: _net(request).ping(str(body.get("iface") or ""), str(body.get("host") or "")))
    if isinstance(result, JSONResponse):
        return result
    return result


def _busy_response(request: Request):
    code = _busy(request)
    if not code:
        return None
    return JSONResponse(status_code=409, content={"succeed": False, "error": code})
