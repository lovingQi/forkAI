"""车载屏接口。全部需要已配对。设了密码后，写设置、改话术需要解锁凭证。"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ..hmi.info import collect_info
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
