"""车端读代理与控制路由（对齐 index.ts /api/state|map|params|control/:action）。

- GET 代理失败返回 502 {"error": msg}
- POST /api/control/drive 需持有现场锁，否则 403 no_site
- POST /api/control/stop 走 watchdog.stop
- POST /api/control/localize 不要求现场锁。任务流 running/paused、车端路线非空闲或路线未知时 409，非法位姿 400，通过后转发
- POST /api/control/route_nav 同样放行。target=pose 要 x/y/th，target=slot 要 goal_name
- 其余 action 转发 jarvis.control，网络异常 502
"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ..jarvis.auto_mode import MANUAL_MODE_ERROR, MANUAL_MODE_MESSAGE, check_manual_mode
from ..jarvis.client import JarvisError
from ..jarvis.localize import localize_block_reason, localize_pose_payload
from ..jarvis.route_nav import autodrive_mission, route_nav_block_reason, route_nav_mission, route_nav_payload
from .deps import auth, client_ip, read_body

router = APIRouter()


async def _proxy_get(request: Request, method: str):
    try:
        return await getattr(request.app.state.jarvis, method)()
    except JarvisError as e:
        return JSONResponse(status_code=502, content={"error": str(e)})


@router.get("/api/state")
async def get_state(request: Request, _client_id: str = Depends(auth)):
    return await _proxy_get(request, "get_state")


@router.get("/api/map")
async def get_map(request: Request, _client_id: str = Depends(auth)):
    return await _proxy_get(request, "get_map")


@router.get("/api/params")
async def get_params(request: Request, _client_id: str = Depends(auth)):
    return await _proxy_get(request, "get_params")


_MANUAL_BLOCKED_ACTIONS = frozenset({"drive", "autodrive", "route_nav", "goto", "scheduler", "routes"})


def _reject(status: int, error: str, message: str | None = None):
    body = {"succeed": False, "error": error}
    if message:
        body["message"] = message
    return JSONResponse(status_code=status, content=body)


async def _route_gate(request: Request, block_reason):
    flow_status = str(request.app.state.flow_engine.status().get("flowStatus") or "idle")
    if flow_status in ("running", "paused"):
        reason = block_reason(flow_status, "")
        if reason:
            return _reject(409, reason)
    try:
        state = await request.app.state.jarvis.get_state()
    except JarvisError:
        return _reject(409, "route_unknown")
    current = state.get("current_routes") if isinstance(state, dict) else None
    routes = current.get("routes") if isinstance(current, dict) else None
    if not isinstance(routes, str):
        routes = None
    mode = str(state.get("mode") or "") if isinstance(state, dict) else ""
    vel = state.get("vel") if isinstance(state, dict) else None
    reason = block_reason("idle", routes, mode=mode, vel=vel)
    if reason:
        return _reject(409, reason)
    return None


async def _control_localize(request: Request, body: dict):
    blocked = await _route_gate(request, localize_block_reason)
    if blocked is not None:
        return blocked
    payload = localize_pose_payload(body if isinstance(body, dict) else {})
    if payload is None:
        return _reject(400, "invalid_pose")
    try:
        return await request.app.state.jarvis.control("localize", payload)
    except JarvisError as e:
        return _reject(502, str(e))


def _cached_vehicle_ctx(request: Request) -> tuple[str | None, float | None]:
    st = getattr(request.app.state.jarvis, "_state_cache", None)
    if not isinstance(st, dict):
        return None, None
    mname = str(st.get("map_name") or "").strip() or None
    bat = st.get("battery")
    bat_f = float(bat) if isinstance(bat, (int, float)) and not isinstance(bat, bool) else None
    return mname, bat_f


async def _control_route_nav(request: Request, body: dict, client_id: str = ""):
    blocked = await _route_gate(request, route_nav_block_reason)
    if blocked is not None:
        return blocked
    payload = route_nav_payload(body if isinstance(body, dict) else {})
    if payload is None:
        return _reject(400, "invalid_goal")
    try:
        result = await request.app.state.jarvis.control("route_nav", payload)
    except JarvisError as e:
        return _reject(502, str(e))
    if isinstance(result, dict) and result.get("succeed") is True:
        spec = route_nav_mission(payload)
        tracer = getattr(request.app.state, "tracer", None)
        if spec is not None and tracer is not None:
            sessions = getattr(request.app.state, "sessions", None)
            origin = "hmi" if (sessions and client_id and sessions.is_local(client_id)) else "backend"
            mname, bat = _cached_vehicle_ctx(request)
            trace_id = tracer.begin("route", spec["title"], bind=False)
            tracer.mission_begin(
                trace_id,
                spec["source"],
                spec["title"],
                spec["steps"],
                meta={
                    "origin": origin,
                    "category": "nav",
                    "stepType": "route_nav",
                    "mapName": mname,
                    "batteryStart": bat,
                },
            )
            tracer.emit("ACT", f"下发{spec['title']} · {spec['steps'][0]['label']}", status="ok", trace_id=trace_id)
    return result


async def _control_autodrive(request: Request, body: dict, client_id: str = ""):
    try:
        result = await request.app.state.jarvis.control("autodrive", body)
    except JarvisError as e:
        return _reject(502, str(e))
    if isinstance(result, dict) and result.get("succeed") is True:
        goal = body.get("goal_name") if isinstance(body, dict) else ""
        spec = autodrive_mission(goal if isinstance(goal, str) else "")
        tracer = getattr(request.app.state, "tracer", None)
        if spec is not None and tracer is not None:
            sessions = getattr(request.app.state, "sessions", None)
            origin = "hmi" if (sessions and client_id and sessions.is_local(client_id)) else "backend"
            mname, bat = _cached_vehicle_ctx(request)
            trace_id = tracer.begin("route", spec["title"], bind=False)
            tracer.mission_begin(
                trace_id,
                spec["source"],
                spec["title"],
                spec["steps"],
                meta={
                    "origin": origin,
                    "category": "nav",
                    "stepType": "auto_drive",
                    "mapName": mname,
                    "batteryStart": bat,
                },
            )
            tracer.emit("ACT", f"下发到达 · {spec['steps'][0]['label']}", status="ok", trace_id=trace_id)
    return result


_AUTO_LOC_BLOCKED_ACTIONS = frozenset({"drive", "autodrive", "route_nav", "goto", "scheduler", "routes", "localize"})


@router.post("/api/control/{action}")
async def control(action: str, request: Request, client_id: str = Depends(auth)):
    if action in ("motor", "safe"):
        return JSONResponse(status_code=403, content={"succeed": False, "error": "use_console"})
    if action in ("map", "map_mode", "map_index"):
        return JSONResponse(status_code=403, content={"succeed": False, "error": "use_hmi_maps"})
    if action.startswith("calibration"):
        return JSONResponse(status_code=403, content={"succeed": False, "error": "use_calibration_api"})
    if action == "dock":
        return JSONResponse(status_code=410, content={"succeed": False, "error": "deprecated_use_charge"})
    if action in _AUTO_LOC_BLOCKED_ACTIONS:
        aloc = getattr(request.app.state, "auto_localize", None)
        if aloc is not None and aloc.is_busy:
            return _reject(409, "auto_localize_busy", "自动定位校准进行中，禁止并发控制指令")
        cal = getattr(request.app.state, "calibration", None)
        if cal is not None and cal.is_busy:
            return _reject(409, "calibration_running", "车辆自动标定进行中，禁止并发控制指令")
    # drive requires site
    if action == "drive":
        if not request.app.state.sessions.has_site(client_id):
            return JSONResponse(status_code=403, content={"succeed": False, "error": "no_site"})
    if action == "stop":
        ip = client_ip(request)
        cal = getattr(request.app.state, "calibration", None)
        print(
            f"[forkai-core] POST /api/control/stop (ip={ip}, client={client_id}, cal_busy={bool(cal is not None and cal.is_busy)})",
            flush=True,
        )
        if cal is not None and cal.is_busy:
            await cal.stop("stop_command")
        await request.app.state.watchdog.stop(False)
        return {"succeed": True}
    if action in _MANUAL_BLOCKED_ACTIONS and await check_manual_mode(request.app.state.jarvis):
        return _reject(409, MANUAL_MODE_ERROR, MANUAL_MODE_MESSAGE)
    body = await read_body(request)
    if action == "localize":
        return await _control_localize(request, body)
    if action == "route_nav":
        return await _control_route_nav(request, body, client_id=client_id)
    if action == "autodrive":
        return await _control_autodrive(request, body, client_id=client_id)
    try:
        return await request.app.state.jarvis.control(action, body)
    except JarvisError as e:
        return JSONResponse(status_code=502, content={"succeed": False, "error": str(e)})
