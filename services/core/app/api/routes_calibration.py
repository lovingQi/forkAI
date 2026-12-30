"""车辆自动标定受控 API 路由（后台调试屏与车载屏共用）。

- GET  /api/calibration/status         读取聚合状态、实时参数值与体检就绪状态
- POST /api/calibration/start          启动标定编排（本机车载屏或持有现场锁的远程端）
- POST /api/calibration/stop           紧急停止标定（任何已配对终端均可立即调用）
- POST /api/calibration/reset          重置失败/完成态回空闲
- POST /api/calibration/apply-lidar3d  干跑满意后将 3D 激光外参写入 lidars.json
- POST /api/calibration/rollback       从本次标定前快照一键恢复参数
- GET  /api/calibration/history        读取历史标定记录
"""
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from .deps import auth, client_ip, read_body

router = APIRouter()


def _require_control_perm(request: Request, client_id: str) -> JSONResponse | None:
    sessions = request.app.state.sessions
    if sessions.is_local(client_id) or sessions.has_site(client_id):
        return None
    return JSONResponse(
        status_code=403,
        content={"succeed": False, "error": "no_site", "message": "远程端请先点击右上角「现场解锁」后再执行标定操作"},
    )


@router.get("/api/calibration/status")
async def calibration_status(request: Request, _client_id: str = Depends(auth)):
    return await request.app.state.calibration.get_status()


@router.post("/api/calibration/start")
async def calibration_start(request: Request, client_id: str = Depends(auth)):
    ip = client_ip(request)
    denied = _require_control_perm(request, client_id)
    if denied is not None:
        return denied
    body = await read_body(request)
    steps = body.get("steps") if isinstance(body.get("steps"), list) else []
    voice_alert = body.get("voiceAlert", True)
    # 3D 激光外参默认直接自动写入（dryRun 默认 False）
    dry_run = bool(body.get("dryRun", False))
    options = body.get("options") if isinstance(body.get("options"), dict) else {}
    print(f"[forkai-core] POST /api/calibration/start steps={steps} ip={ip} client={client_id}", flush=True)
    aloc = getattr(request.app.state, "auto_localize", None)
    code, payload = await request.app.state.calibration.start(
        client_id=client_id,
        steps=steps,
        voice_alert=bool(voice_alert),
        dry_run=dry_run,
        options=options,
        auto_localize=aloc,
    )
    return JSONResponse(status_code=code, content=payload)


@router.post("/api/calibration/stop")
async def calibration_stop(request: Request, client_id: str = Depends(auth)):
    ip = client_ip(request)
    body = await read_body(request)
    reason = str(body.get("reason") or "stopped_by_user")
    print(f"[forkai-core] POST /api/calibration/stop reason={reason} ip={ip} client={client_id}", flush=True)
    return await request.app.state.calibration.stop(reason=reason)


@router.post("/api/calibration/reset")
async def calibration_reset(request: Request, client_id: str = Depends(auth)):
    denied = _require_control_perm(request, client_id)
    if denied is not None:
        return denied
    code, payload = await request.app.state.calibration.reset()
    return JSONResponse(status_code=code, content=payload)


@router.post("/api/calibration/apply-lidar3d")
async def calibration_apply_lidar3d(request: Request, client_id: str = Depends(auth)):
    denied = _require_control_perm(request, client_id)
    if denied is not None:
        return denied
    code, payload = await request.app.state.calibration.apply_lidar3d()
    return JSONResponse(status_code=code, content=payload)


@router.post("/api/calibration/rollback")
async def calibration_rollback(request: Request, client_id: str = Depends(auth)):
    denied = _require_control_perm(request, client_id)
    if denied is not None:
        return denied
    code, payload = await request.app.state.calibration.rollback()
    return JSONResponse(status_code=code, content=payload)


@router.get("/api/calibration/history")
async def calibration_history(
    request: Request,
    limit: int = Query(default=30, ge=1, le=200),
    _client_id: str = Depends(auth),
):
    return {"items": request.app.state.calibration.list_history(limit=limit)}
