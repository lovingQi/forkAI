"""控制台 REST。"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ..console.controller import OpResult
from ..console.selfcheck import run_selfcheck
from .deps import auth, client_ip, read_body

router = APIRouter()


def _respond(result: OpResult):
    body = {"succeed": True, **result.data} if result.ok else {"succeed": False, "error": result.error, **result.data}
    if result.ok:
        return body
    return JSONResponse(status_code=result.status, content=body)


def _service_result(result: dict):
    if result.get("ok"):
        payload = {"succeed": True}
        payload.update({k: v for k, v in result.items() if k not in ("ok", "status", "error")})
        return payload
    body = {"succeed": False, "error": result.get("error")}
    if result.get("message"):
        body["message"] = result["message"]
    if result.get("details") is not None:
        body["details"] = result["details"]
    if result.get("backupId"):
        body["backupId"] = result["backupId"]
    return JSONResponse(status_code=int(result.get("status") or 400), content=body)


@router.get("/api/console/selfcheck")
async def selfcheck(request: Request):
    dd = getattr(request.app.state, "direct_driver", None)
    return await run_selfcheck(request.app.state.jarvis, direct_driver=dd)


@router.get("/api/console/setup")
async def get_setup(request: Request, _client_id: str = Depends(auth)):
    return request.app.state.console_store.setup_state()


@router.post("/api/console/setup/complete")
async def complete_setup(request: Request, _client_id: str = Depends(auth)):
    state = request.app.state.console_store.complete_setup()
    request.app.state.bus.broadcast("setup_changed", {"completed": True})
    return {"succeed": True, **state}


@router.post("/api/console/setup/reset")
async def reset_setup(request: Request, client_id: str = Depends(auth)):
    if not request.app.state.sessions.has_site(client_id):
        return JSONResponse(status_code=403, content={"succeed": False, "error": "no_site"})
    state = request.app.state.console_store.reset_setup()
    request.app.state.bus.broadcast("setup_changed", {"completed": False})
    return {"succeed": True, **state}


@router.get("/api/console/status")
async def console_status(request: Request, _client_id: str = Depends(auth)):
    dd = getattr(request.app.state, "direct_driver", None)
    extra = {"directDriver": dd.snapshot()} if dd is not None else {}
    return {"succeed": True, **request.app.state.console.status(), **extra}


@router.get("/api/console/driver-status")
async def console_driver_status(request: Request, _client_id: str = Depends(auth)):
    dd = getattr(request.app.state, "direct_driver", None)
    snap = dd.snapshot() if dd is not None else {"connected": False, "active_faults": []}
    return {"succeed": True, **snap}


@router.post("/api/console/drive")
async def console_drive(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    aloc = getattr(request.app.state, "auto_localize", None)
    result = await request.app.state.console.drive(
        client_id,
        str(body.get("direction") or ""),
        body.get("trans"),
        start=bool(body.get("start")),
        auto_localize=aloc,
    )
    return _respond(result)


@router.post("/api/console/drive/vector")
async def console_drive_vector(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    aloc = getattr(request.app.state, "auto_localize", None)
    result = await request.app.state.console.drive_vector(
        client_id,
        body.get("trans"),
        body.get("rot"),
        start=bool(body.get("start")),
        session_id=str(body.get("sessionId") or ""),
        seq=body.get("seq"),
        auto_localize=aloc,
    )
    return _respond(result)


@router.post("/api/console/drive/stop")
async def console_drive_stop(request: Request, client_id: str = Depends(auth)):
    ip = client_ip(request)
    body = await read_body(request)
    session_id = str(body.get("sessionId") or "").strip() or None
    aloc = getattr(request.app.state, "auto_localize", None)
    print(f"[forkai-core] POST /api/console/drive/stop ip={ip} client={client_id}", flush=True)
    return _respond(await request.app.state.console.drive_stop(client_id, session_id=session_id, auto_localize=aloc))


@router.post("/api/console/avoid")
async def console_avoid(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    result = await request.app.state.console.set_avoid(
        client_id, bool(body.get("enabled")), bool(body.get("confirm"))
    )
    return _respond(result)


@router.post("/api/console/fork")
async def console_fork(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    result = await request.app.state.console.fork(
        client_id,
        str(body.get("axis") or ""),
        str(body.get("mode") or ""),
        delta=body.get("delta"),
        pos=body.get("pos"),
        confirm=bool(body.get("confirm")),
    )
    return _respond(result)


@router.post("/api/console/stop")
async def console_stop(request: Request, client_id: str = Depends(auth)):
    ip = client_ip(request)
    print(f"[forkai-core] POST /api/console/stop ip={ip} client={client_id}", flush=True)
    return _respond(await request.app.state.console.soft_stop(client_id))


@router.post("/api/console/estop")
async def console_estop(request: Request, client_id: str = Depends(auth)):
    ip = client_ip(request)
    print(f"[forkai-core] POST /api/console/estop ip={ip} client={client_id}", flush=True)
    return _respond(await request.app.state.console.estop(client_id))


@router.post("/api/console/estop/release")
async def console_estop_release(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    return _respond(await request.app.state.console.estop_release(client_id, bool(body.get("confirm"))))


@router.get("/api/console/params")
async def console_params(request: Request, _client_id: str = Depends(auth)):
    try:
        return {"succeed": True, **(await request.app.state.params_svc.get_view())}
    except Exception as e:
        return JSONResponse(status_code=502, content={"succeed": False, "error": str(e)})


@router.post("/api/console/params")
async def console_params_apply(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    result = await request.app.state.params_svc.apply(
        client_id, body.get("changes") or {}, bool(body.get("confirm"))
    )
    return _service_result(result)


@router.get("/api/console/params/backups")
async def console_backups(request: Request, _client_id: str = Depends(auth)):
    return {"succeed": True, "backups": request.app.state.params_svc.list_backups()}


@router.post("/api/console/params/restore")
async def console_restore(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    result = await request.app.state.params_svc.restore(
        client_id, str(body.get("backupId") or ""), bool(body.get("confirm"))
    )
    return _service_result(result)


@router.get("/api/console/params/log")
async def console_param_log(request: Request, _client_id: str = Depends(auth)):
    return {"succeed": True, "log": request.app.state.params_svc.read_log()}


@router.get("/api/console/params/files/tree")
async def console_param_files_tree(request: Request, _client_id: str = Depends(auth)):
    return {"succeed": True, **request.app.state.params_svc.list_file_tree()}


@router.get("/api/console/params/files/search")
async def console_param_files_search(
    request: Request,
    q: str = "",
    limit: int = 80,
    _client_id: str = Depends(auth),
):
    return {"succeed": True, **request.app.state.params_svc.search_files(q, limit=limit)}


@router.get("/api/console/params/files/content")
async def console_param_file_content(request: Request, path: str = "", _client_id: str = Depends(auth)):
    return _service_result(request.app.state.params_svc.read_file(path))


@router.post("/api/console/params/files/patch")
async def console_param_file_patch(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    result = await request.app.state.params_svc.patch_file(
        client_id,
        str(body.get("path") or ""),
        body.get("patches") or {},
        bool(body.get("confirm")),
        expected_sha256=body.get("expectedSha256"),
        unlock_advanced=bool(body.get("unlockAdvanced")),
    )
    return _service_result(result)


@router.post("/api/console/params/files/save")
async def console_param_file_save(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    result = await request.app.state.params_svc.save_file(
        client_id,
        str(body.get("path") or ""),
        body.get("content") if isinstance(body.get("content"), str) else "",
        bool(body.get("confirm")),
        expected_sha256=body.get("expectedSha256"),
        unlock_advanced=bool(body.get("unlockAdvanced")),
    )
    return _service_result(result)


@router.post("/api/console/params/restart-service")
async def console_param_restart_service(request: Request, client_id: str = Depends(auth)):
    body = await read_body(request)
    result = await request.app.state.params_svc.restart_urobot(
        client_id,
        bool(body.get("confirm")),
    )
    return _service_result(result)


@router.get("/api/console/pallet-camera/status")
async def pallet_camera_status(request: Request, _client_id: str = Depends(auth)):
    svc = getattr(request.app.state, "pallet_camera", None)
    if svc is None:
        return {"succeed": True, "enabled": False, "available": False}
    return {"succeed": True, **(await svc.status())}


@router.post("/api/console/pallet-camera/enable")
async def pallet_camera_enable(request: Request, client_id: str = Depends(auth)):
    sessions = request.app.state.sessions
    if not (sessions.is_local(client_id) or sessions.has_site(client_id)):
        return JSONResponse(
            status_code=403,
            content={"succeed": False, "error": "no_site", "message": "远程端手动开启/关闭相机预览需先获取现场锁"},
        )
    svc = getattr(request.app.state, "pallet_camera", None)
    if svc is None:
        return JSONResponse(status_code=503, content={"succeed": False, "error": "camera_unavailable"})
    body = await read_body(request)
    if not isinstance(body, dict) or not isinstance(body.get("enable"), bool):
        return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_params"})
    res = await svc.set_camera_enable(body["enable"])
    if res.get("ok"):
        return {
            "succeed": True,
            "enable": bool(res.get("enable")),
            "message": str(res.get("message") or ""),
            "status": res.get("statusInfo") or (await svc.status()),
        }
    return JSONResponse(
        status_code=int(res.get("status") or 500),
        content={
            "succeed": False,
            "error": res.get("error") or "camera_enable_failed",
            "message": str(res.get("message") or "相机预览开关操作失败"),
        },
    )
