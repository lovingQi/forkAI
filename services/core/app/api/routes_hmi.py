"""车载屏接口。全部需要已配对。设了密码后，写设置、改话术、切换或保存正式地图需要解锁凭证。"""
import asyncio
import json
import re
from urllib.parse import quote
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from ..config import now_ms
from ..faults import get_catalog
from ..hmi.info import collect_info
from ..hmi.maps import (
    TraverseMapDeployService,
    VehicleMapError,
    normalize_draft_umcl,
    normalize_localization_mode,
    normalize_map_name,
)
from ..hmi.network import NetError, reject_busy
from ..hmi.utterances import editable_keys, scene_of, validate_override
from ..jarvis.auto_mode import MANUAL_MODE_ERROR, MANUAL_MODE_MESSAGE
from ..jarvis.client import JarvisError
from ..speak import OVERRIDES, TEMPLATES, set_override
from ..taskflow.engine import FlowBusyError, FlowManualModeError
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
    return JSONResponse(
        status_code=403,
        content={"succeed": False, "error": "locked", "message": "车端已设管理密码，请先解锁后再操作"},
    )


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
    "wifi_not_saved": 400,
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
    body = await read_body(request)
    kws = getattr(request.app.state, "kws", None)
    if kws is not None and isinstance(body, dict) and "wakeWord" in body:
        if not isinstance(body["wakeWord"], str):
            return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_params"})
        v_err = kws.validate_wake_word(body["wakeWord"])
        if v_err:
            return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_wake_word", "detail": v_err})
    err = _store(request).update(body)
    if err:
        return JSONResponse(status_code=400, content={"succeed": False, "error": err})
    public = _store(request).get_public()
    if kws is not None and isinstance(body, dict) and (
        "wakeWord" in body or "wakeSensitivity" in body
    ):
        kws.reload(public["wakeWord"], public["wakeSensitivity"])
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
    except FlowManualModeError:
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": MANUAL_MODE_ERROR, "message": MANUAL_MODE_MESSAGE},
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
        str(body.get("method") or "manual"),
    ))
    if isinstance(result, JSONResponse):
        return result
    return {"succeed": True, **(result or {})}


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


def _vmaps(request: Request):
    return request.app.state.vehicle_maps


def _tmaps(request: Request) -> TraverseMapDeployService:
    svc = getattr(request.app.state, "traverse_maps", None)
    if svc is None:
        svc = TraverseMapDeployService(request.app.state.cfg)
        request.app.state.traverse_maps = svc
    return svc


def _map_err_response(exc: VehicleMapError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={"succeed": False, "error": exc.code, "message": exc.message},
    )


_DRAFT_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_STATIONARY_MODES = {"", "idle", "stop", "stopped"}


def _need_map_write_access(request: Request, client_id: str) -> JSONResponse | None:
    denied = _need_unlock(request)
    if denied:
        return denied
    sessions = request.app.state.sessions
    if not (sessions.is_local(client_id) or sessions.has_site(client_id)):
        return JSONResponse(
            status_code=403,
            content={"succeed": False, "error": "no_site", "message": "远程客户端修改或切换车端地图需先获取现场锁"},
        )
    return None


def _parse_vel(raw) -> tuple[float, float, float]:
    if isinstance(raw, (list, tuple)):
        vals = []
        for idx in range(3):
            try:
                vals.append(float(raw[idx]) if len(raw) > idx else 0.0)
            except (TypeError, ValueError):
                vals.append(0.0)
        return vals[0], vals[1], vals[2]
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        vals = []
        for idx in range(3):
            try:
                vals.append(float(parts[idx]) if len(parts) > idx else 0.0)
            except ValueError:
                vals.append(0.0)
        return vals[0], vals[1], vals[2]
    return 0.0, 0.0, 0.0


def _vehicle_busy_reason(state: dict | None) -> tuple[str, str] | None:
    if not isinstance(state, dict):
        return None
    mode_raw = str(state.get("mode") or "").strip()
    if mode_raw.lower() not in _STATIONARY_MODES:
        return "robot_moving", f"车辆当前处于 {mode_raw} 状态，禁止切换或重载地图"
    raw_vel = state.get("vel")
    v0, v1, v2 = _parse_vel(raw_vel)
    if isinstance(raw_vel, (list, tuple)):
        # Mock/结构化数组口径 [vx(mm/s), vy(mm/s), omega(rad/s)]
        vel_busy = abs(v0) > 10.0 or abs(v1) > 10.0 or abs(v2) > 0.05
    else:
        # 真车 /api/state 字符串口径 "v,w,vy"（mm/s, deg/s, mm/s），与 JWebService::IsMoving() 一致
        vel_busy = abs(v0) > 10.0 or abs(v1) > 1.0 or abs(v2) > 10.0
    if vel_busy:
        return "robot_moving", "车辆正在运动或旋转，禁止切换或重载地图"
    cognition = state.get("cognition")
    if isinstance(cognition, dict):
        # 对齐 jarvis-fork JCognitionBrain::StateJson()（mission.status ∈ {running,held} 或 pending_consult 非空）
        mission = cognition.get("mission")
        mstatus = str(mission.get("status") or "").strip().lower() if isinstance(mission, dict) else ""
        if mstatus in ("running", "held") or bool(cognition.get("pending_consult")):
            return "mission_busy", "车端认知任务执行中，禁止切换或重载地图"
    cur_routes = state.get("current_routes")
    if isinstance(cur_routes, dict):
        rname = str(cur_routes.get("routes") or "").strip()
        # Jarvis 通过 mRoutes->ActiveMode(stop/idle/...) 执行单模式指令时，
        # current_routes.routes 会固定置为内部伪路线名 "ActiveMode"；
        # 当 mode 明确为静止态（idle/stop/stopped）且速度为零时不应误判为正在执行路线。
        if rname == "ActiveMode" and mode_raw.lower() in ("idle", "stop", "stopped"):
            pass
        elif rname and rname != "TEMP_DEFAULT":
            return "route_busy", f"车端正在执行路线（{rname}），禁止切换或重载地图"
    return None


def _extract_error_payload(resp: JSONResponse) -> tuple[str, str]:
    try:
        err_obj = json.loads(resp.body.decode("utf-8", errors="ignore"))
    except Exception:
        err_obj = {}
    code = str(err_obj.get("error") or "map_reload_failed")
    msg = str(err_obj.get("message") or code)
    return code, msg


def _apply_activation_result(saved: dict, act: JSONResponse | dict) -> dict:
    if isinstance(act, JSONResponse):
        code, msg = _extract_error_payload(act)
        saved["activation"] = {
            "succeed": False,
            "reloaded": False,
            "error": code,
            "message": msg,
        }
        saved["reloaded"] = False
        saved["reloadError"] = code
        saved["reloadMessage"] = msg
        return saved
    saved["activation"] = act
    saved["reloaded"] = bool(act.get("reloaded"))
    return saved


def _effective_localization_mode(request: Request, state: dict | None, online: bool) -> str:
    if online and isinstance(state, dict):
        raw = str(state.get("localization_mode") or "").strip().lower()
        if raw in ("2d", "3d"):
            return raw
    return _vmaps(request).read_localization_mode()


def _check_active_map_write_gate(
    request: Request,
    target_name: str,
    *,
    auto_suffix: bool,
    state: dict | None,
    online: bool,
) -> JSONResponse | None:
    """覆写当前配置或当前车端已加载的活跃地图前，强制执行运动/任务流/路线/认知锁门控。"""
    vmaps = _vmaps(request)
    try:
        if auto_suffix:
            target_entry = normalize_map_name(target_name, auto_suffix=True)
        else:
            target_entry = vmaps.resolve_map_entry(target_name, auto_suffix=False)["mapEntry"]
    except VehicleMapError as exc:
        return _map_err_response(exc)
    configured_name, _ = vmaps.read_configured_map()
    loaded_name = str((state or {}).get("map_name") or "") if online else ""
    if target_entry != configured_name and target_entry != loaded_name:
        return None
    if request.app.state.flow_engine.is_busy():
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": "flow_busy", "message": "任务流执行中，禁止修改当前生效地图"},
        )
    if online:
        busy = _vehicle_busy_reason(state)
        if busy:
            return JSONResponse(
                status_code=409,
                content={"succeed": False, "error": busy[0], "message": f"{busy[1]}（禁止覆写当前生效地图）"},
            )
    return None


async def _fetch_jarvis_state(request: Request) -> tuple[dict | None, bool]:
    try:
        st = await asyncio.wait_for(request.app.state.jarvis.get_state(), timeout=2.0)
        return (st if isinstance(st, dict) else {}), True
    except Exception:
        return None, False


def _normalize_loc3d_state(raw: dict | None) -> dict:
    src = raw if isinstance(raw, dict) else {}
    return {
        "available": bool(src.get("available")),
        "phase": int(src.get("phase") or 0),
        "phaseName": str(src.get("phase_name") or ""),
        "scanSeen": bool(src.get("scan_seen")),
        "odomAvailable": bool(src.get("odom_available")),
        "mapLoading": bool(src.get("map_loading")),
        "mapReady": bool(src.get("map_ready")),
        "initialized": bool(src.get("initialized")),
        "healthAvailable": bool(src.get("health_available")),
        "mapEpoch": int(src.get("map_epoch") or 0),
        "activeMapName": str(src.get("active_map_name") or ""),
        "activeMapPath": str(src.get("active_map_path") or ""),
        "lastMapError": str(src.get("last_map_error") or ""),
        "detail": str(src.get("detail") or ""),
        "updatedAtMs": int(src.get("updated_at_ms") or 0),
        "switchState": str(src.get("switch_state") or "idle"),
        "switchId": str(src.get("switch_id") or ""),
        "targetMapEntry": str(src.get("target_map_entry") or ""),
        "targetMapName": str(src.get("target_map_name") or ""),
        "targetMapPath": str(src.get("target_map_path") or ""),
        "oldEpoch": int(src.get("old_epoch") or 0),
        "indexSaved": bool(src.get("index_saved", True)),
        "switchError": str(src.get("switch_error") or ""),
        "switchMessage": str(src.get("switch_message") or ""),
    }


async def _activate_vehicle_map(request: Request, raw_name: str, *, reload_3d: bool = False) -> JSONResponse | dict:
    vmaps = _vmaps(request)
    try:
        # 确保目标地图（2D 单文件或 3D 地图包）存在且 UMCL 有效
        doc = await asyncio.to_thread(vmaps.read_map_document, raw_name)
    except VehicleMapError as exc:
        return _map_err_response(exc)

    map_entry = str(doc["mapEntry"])
    map_id = str(doc["name"])
    dimension = str(doc.get("dimension") or "2d")

    if request.app.state.flow_engine.is_busy():
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": "flow_busy", "message": "任务流执行中，禁止切换或重载地图"},
        )

    state, online = await _fetch_jarvis_state(request)
    prev_loaded = str((state or {}).get("map_name") or "")
    loc_mode = _effective_localization_mode(request, state, online)

    if dimension != loc_mode:
        msg = (
            "当前为 3D 定位模式，禁止切换到 2D 地图"
            if loc_mode == "3d"
            else "当前为 2D 定位模式，禁止切换到 3D 地图包"
        )
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": "map_mode_mismatch", "message": msg},
        )

    if online:
        busy = _vehicle_busy_reason(state)
        if busy:
            return JSONResponse(
                status_code=409,
                content={"succeed": False, "error": busy[0], "message": busy[1]},
            )
        ctrl_payload: dict[str, Any] = {"name": map_entry}
        if reload_3d:
            ctrl_payload["reload_3d"] = True
        try:
            res = await request.app.state.jarvis.control("map", ctrl_payload, timeout=30.0)
        except JarvisError as exc:
            # 车端在线时通信超时/中断禁止静默回退到离线写 map.json，避免磁盘与内存分叉
            is_timeout = "timed out" in str(exc).lower() or "timeout" in str(exc).lower()
            return JSONResponse(
                status_code=504 if is_timeout else 502,
                content={
                    "succeed": False,
                    "error": "jarvis_reload_timeout" if is_timeout else "jarvis_reload_unreachable",
                    "message": "车端地图重载超时或通信中断，未修改配置，请先查询定位状态后再决定是否重试",
                },
            )
        if not isinstance(res, dict) or res.get("succeed") is not True:
            if not isinstance(res, dict) or "succeed" not in res:
                return JSONResponse(
                    status_code=502,
                    content={
                        "succeed": False,
                        "error": "jarvis_invalid_response",
                        "message": "车端地图接口返回无效响应，未修改配置，请检查车端版本与状态",
                    },
                )
            err_code = str(res.get("error") or "map_reload_failed")
            err_msg = str(res.get("message") or err_code)
            if err_code in {
                "robot_moving",
                "route_busy",
                "mission_busy",
                "scheduler_busy",
                "map_mode_mismatch",
                "loc3d_switch_in_progress",
                "loc3d_busy",
            }:
                status = 409
            elif err_code in {"loc3d_service_unavailable", "loc3d_call_failed", "loc3d_node_error"}:
                status = 503
            else:
                status = 400
            return JSONResponse(
                status_code=status,
                content={"succeed": False, "error": err_code, "message": err_msg},
            )

        # 3D 异步切换已受理：禁止此时修改 map.json，交由车端确认安装生效后再写索引，前端轮询 localization-state
        if isinstance(res, dict) and (res.get("status") == "loading" or res.get("accepted") is True):
            switch_id = str(res.get("switch_id") or "")
            target_proj_name = str(res.get("target_project_name") or doc.get("displayName") or "")
            target_proj_path = str(res.get("target_project_path") or "")
            old_epoch = int(res.get("old_epoch") or 0)
            msg = str(res.get("message") or "已提交 3D 地图加载请求，正在等待定位节点生效")
            request.app.state.bus.broadcast(
                "map_switch_started",
                {
                    "id": map_id,
                    "name": prev_loaded,
                    "targetName": map_entry,
                    "targetProjectName": target_proj_name,
                    "targetProjectPath": target_proj_path,
                    "switchId": switch_id,
                    "oldEpoch": old_epoch,
                    "dimension": dimension,
                    "localizationMode": loc_mode,
                    "ts": now_ms(),
                },
            )
            return {
                "succeed": True,
                "accepted": True,
                "status": "loading",
                "switchId": switch_id,
                "id": map_id,
                "name": prev_loaded,
                "targetName": map_entry,
                "targetProjectName": target_proj_name,
                "targetProjectPath": target_proj_path,
                "oldEpoch": old_epoch,
                "dimension": dimension,
                "localizationMode": loc_mode,
                "reloaded": False,
                "vehicleOnline": True,
                "sameMap": False,
                "needRelocalizeHint": True,
                "loc3dReloaded": False,
                "loc3dSwitchPending": True,
                "loc3dMessage": msg,
                "message": msg,
            }

        index_saved = bool(res.get("index_saved", True)) if isinstance(res, dict) else True
        if index_saved:
            # 仅当车端未写入同一目录的 map.json 时再由 core 补写，避免同机双写竞争
            configured_now, _ = await asyncio.to_thread(vmaps.read_configured_map)
            if configured_now != map_entry:
                try:
                    await asyncio.to_thread(vmaps.write_configured_map, map_entry)
                except VehicleMapError as exc:
                    return _map_err_response(exc)
        request.app.state.jarvis.invalidate_map_cache()
        same_map = bool(prev_loaded and prev_loaded == map_entry)
        need_reloc = bool(prev_loaded and prev_loaded != map_entry)
        loc3d_reloaded = bool(isinstance(res, dict) and res.get("loc3d_reloaded"))
        loc3d_pending = bool(isinstance(res, dict) and res.get("loc3d_switch_pending"))
        loc3d_msg = str((res or {}).get("loc3d_message") or "") if isinstance(res, dict) else ""
        if not index_saved:
            msg = str((res or {}).get("message") or "运行地图已切换，启动选择未保存")
        elif same_map:
            msg = "已重载当前 3D 地图的 2D 路网（未中断 3D 定位）" if dimension == "3d" else "已重载当前地图"
        elif loc3d_pending and loc3d_msg:
            msg = loc3d_msg
        else:
            msg = "已切换并重载地图，请确认或重新定位后再发车"
        request.app.state.bus.broadcast(
            "map_changed",
            {
                "id": map_id,
                "name": map_entry,
                "dimension": dimension,
                "localizationMode": loc_mode,
                "reloaded": True,
                "vehicleOnline": True,
                "sameMap": same_map,
                "needRelocalizeHint": need_reloc,
                "indexSaved": index_saved,
                "loc3dReloaded": loc3d_reloaded,
                "loc3dSwitchPending": loc3d_pending,
                "ts": now_ms(),
            },
        )
        return {
            "succeed": True,
            "id": map_id,
            "name": map_entry,
            "dimension": dimension,
            "localizationMode": loc_mode,
            "reloaded": True,
            "vehicleOnline": True,
            "sameMap": same_map,
            "needRelocalizeHint": need_reloc,
            "indexSaved": index_saved,
            "loc3dReloaded": loc3d_reloaded,
            "loc3dSwitchPending": loc3d_pending,
            "loc3dMessage": loc3d_msg,
            "status": "index_save_failed" if not index_saved else "reloaded",
            "error": "" if index_saved else "index_write_failed",
            "message": msg,
        }

    # 车端离线兜底：仅原子写 map.json 并明确提示
    try:
        await asyncio.to_thread(vmaps.write_configured_map, map_entry)
    except VehicleMapError as exc:
        return _map_err_response(exc)
    request.app.state.jarvis.invalidate_map_cache()
    request.app.state.bus.broadcast(
        "map_changed",
        {
            "id": map_id,
            "name": map_entry,
            "dimension": dimension,
            "localizationMode": loc_mode,
            "reloaded": False,
            "vehicleOnline": False,
            "sameMap": False,
            "needRelocalizeHint": True,
            "ts": now_ms(),
        },
    )
    return {
        "succeed": True,
        "id": map_id,
        "name": map_entry,
        "dimension": dimension,
        "localizationMode": loc_mode,
        "reloaded": False,
        "vehicleOnline": False,
        "sameMap": False,
        "needRelocalizeHint": True,
        "status": "saved_offline",
        "message": "车端离线：已写入 map.json，车端上线或重启后生效",
    }


@router.get("/api/hmi/maps")
async def hmi_list_maps(request: Request, _client_id: str = Depends(auth)):
    state, online = await _fetch_jarvis_state(request)
    loaded_name = str((state or {}).get("map_name") or "") if online else ""
    loc_mode = _effective_localization_mode(request, state, online)
    return await asyncio.to_thread(_vmaps(request).list_maps, loaded_name, online, loc_mode)


@router.get("/api/hmi/maps/mode")
async def hmi_get_map_mode(request: Request, _client_id: str = Depends(auth)):
    state, online = await _fetch_jarvis_state(request)
    loaded_name = str((state or {}).get("map_name") or "") if online else ""
    loc_mode = _effective_localization_mode(request, state, online)
    listing = await asyncio.to_thread(_vmaps(request).list_maps, loaded_name, online, loc_mode)
    return {
        "mode": loc_mode,
        "localizationMode": loc_mode,
        "configuredName": listing.get("configuredName") or "",
        "loadedName": loaded_name,
        "configuredCompatible": bool(listing.get("configuredCompatible", True)),
        "vehicleOnline": online,
    }


@router.put("/api/hmi/maps/mode")
async def hmi_set_map_mode(request: Request, client_id: str = Depends(auth)):
    denied = _need_map_write_access(request, client_id)
    if denied:
        return denied
    body = await read_body(request)
    try:
        clean_mode = normalize_localization_mode(body.get("mode"))
    except VehicleMapError as exc:
        return _map_err_response(exc)
    if request.app.state.flow_engine.is_busy():
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": "flow_busy", "message": "任务流执行中，禁止切换定位模式"},
        )
    state, online = await _fetch_jarvis_state(request)
    vmaps = _vmaps(request)
    if online:
        busy = _vehicle_busy_reason(state)
        if busy:
            return JSONResponse(
                status_code=409,
                content={"succeed": False, "error": busy[0], "message": f"{busy[1]}（禁止切换定位模式）"},
            )
        try:
            res = await request.app.state.jarvis.control("map_mode", {"mode": clean_mode}, timeout=15.0)
        except JarvisError as exc:
            is_timeout = "timed out" in str(exc).lower() or "timeout" in str(exc).lower()
            return JSONResponse(
                status_code=504 if is_timeout else 502,
                content={
                    "succeed": False,
                    "error": "jarvis_mode_timeout" if is_timeout else "jarvis_mode_unreachable",
                    "message": "车端定位模式切换超时或通信中断，请检查车端状态后重试",
                },
            )
        if not isinstance(res, dict) or res.get("succeed") is not True:
            if not isinstance(res, dict) or "succeed" not in res:
                return JSONResponse(
                    status_code=502,
                    content={
                        "succeed": False,
                        "error": "jarvis_invalid_response",
                        "message": "车端定位模式接口返回无效响应，未修改配置",
                    },
                )
            err_code = str(res.get("error") or "map_mode_failed")
            err_msg = str(res.get("message") or err_code)
            status = (
                409
                if err_code in {"robot_moving", "route_busy", "mission_busy", "scheduler_busy", "loc3d_switch_in_progress"}
                else 400
            )
            return JSONResponse(
                status_code=status,
                content={"succeed": False, "error": err_code, "message": err_msg},
            )
        if vmaps.dir_available() and await asyncio.to_thread(vmaps.read_localization_mode) != clean_mode:
            try:
                await asyncio.to_thread(vmaps.write_localization_mode, clean_mode)
            except VehicleMapError as exc:
                return _map_err_response(exc)
    else:
        try:
            await asyncio.to_thread(vmaps.write_localization_mode, clean_mode)
        except VehicleMapError as exc:
            return _map_err_response(exc)

    loaded_name = str((state or {}).get("map_name") or "") if online else ""
    listing = await asyncio.to_thread(vmaps.list_maps, loaded_name, online, clean_mode)
    configured_ok = bool(listing.get("configuredCompatible", True))
    msg = (
        f"已切换为 {'3D' if clean_mode == '3d' else '2D'} 定位模式"
        if online
        else f"车端离线：已将定位模式写入 map_mode.json（{'3D' if clean_mode == '3d' else '2D'}），车端上线后生效"
    )
    if not configured_ok and listing.get("configuredName"):
        msg += f"；当前配置地图（{listing['configuredName']}）与新模式不匹配，请激活对应地图"
    payload = {
        "succeed": True,
        "mode": clean_mode,
        "localizationMode": clean_mode,
        "configuredName": listing.get("configuredName") or "",
        "loadedName": loaded_name,
        "configuredCompatible": configured_ok,
        "vehicleOnline": online,
        "message": msg,
        "ts": now_ms(),
    }
    request.app.state.bus.broadcast("map_mode_changed", payload)
    return payload


@router.post("/api/hmi/maps/publish-draft")
async def hmi_publish_draft_map(request: Request, client_id: str = Depends(auth)):
    denied = _need_map_write_access(request, client_id)
    if denied:
        return denied
    body = await read_body(request)
    draft_id = str(body.get("draftId") or "").strip()
    target_name = str(body.get("targetName") or "").strip()
    overwrite = bool(body.get("overwrite", False))
    activate = bool(body.get("activate", False))
    if not draft_id or not target_name:
        return JSONResponse(
            status_code=400,
            content={"succeed": False, "error": "invalid_params", "message": "缺少草稿编号或目标地图名"},
        )
    if ".." in draft_id or not _DRAFT_ID_RE.match(draft_id):
        return JSONResponse(
            status_code=400,
            content={"succeed": False, "error": "invalid_draft_id", "message": "建图草稿编号格式无效"},
        )
    state, online = await _fetch_jarvis_state(request)
    loc_mode = _effective_localization_mode(request, state, online)
    if loc_mode != "2d":
        return JSONResponse(
            status_code=409,
            content={
                "succeed": False,
                "error": "map_mode_mismatch",
                "message": "当前为 3D 定位模式，请先切换为 2D 定位模式再发布 2D 地图",
            },
        )
    if overwrite:
        blocked = _check_active_map_write_gate(
            request, target_name, auto_suffix=True, state=state, online=online
        )
        if blocked:
            return blocked
    mapping_cfg = request.app.state.cfg.get("mapping") or {}
    base = str(mapping_cfg.get("baseUrl") or "").rstrip("/")
    client = getattr(request.app.state, "mapping_http", None)
    if not base or client is None:
        return JSONResponse(
            status_code=502,
            content={"succeed": False, "error": "mapping_unavailable", "message": "建图服务不可用"},
        )
    try:
        upstream = await client.get(f"{base}/api/v1/mapping/maps/{quote(draft_id, safe='')}/editor")
    except Exception:
        return JSONResponse(
            status_code=502,
            content={"succeed": False, "error": "mapping_unavailable", "message": "无法读取建图草稿"},
        )
    if upstream.status_code != 200:
        return JSONResponse(
            status_code=upstream.status_code,
            content={"succeed": False, "error": "draft_not_found", "message": "建图草稿不存在或不支持 2D 导出"},
        )
    payload = upstream.json()
    doc = (payload.get("map") or payload.get("document")) if isinstance(payload, dict) else None
    if not isinstance(doc, dict):
        return JSONResponse(
            status_code=400,
            content={"succeed": False, "error": "invalid_draft_document", "message": "建图草稿缺少有效 UMCL 地图数据"},
        )
    doc = normalize_draft_umcl(doc)
    loaded_name = str((state or {}).get("map_name") or "") if online else ""
    try:
        saved = await asyncio.to_thread(
            _vmaps(request).save_map,
            target_name,
            doc,
            create=True,
            overwrite=overwrite,
            loaded_name=loaded_name,
        )
    except VehicleMapError as exc:
        return _map_err_response(exc)
    if activate:
        act = await _activate_vehicle_map(request, saved["name"])
        return _apply_activation_result(saved, act)
    return saved


@router.get("/api/hmi/maps/3d")
async def hmi_list_3d_maps(request: Request, _client_id: str = Depends(auth)):
    return await asyncio.to_thread(_tmaps(request).list_deployed)


async def _check_3d_publish_busy_gate(request: Request) -> JSONResponse | None:
    if request.app.state.flow_engine.is_busy():
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": "flow_busy", "message": "任务流执行中，禁止更新 3D 地图索引"},
        )
    state, online = await _fetch_jarvis_state(request)
    if online:
        busy = _vehicle_busy_reason(state)
        if busy:
            return JSONResponse(
                status_code=409,
                content={"succeed": False, "error": busy[0], "message": f"{busy[1]}（禁止更新 3D 地图索引）"},
            )
    return None


@router.post("/api/hmi/maps/publish-3d")
async def hmi_publish_3d_map(request: Request, client_id: str = Depends(auth)):
    """将 3D 建图工程以不含 MCAP 的运行地图形式原子发布到车端地图目录 <asset-id>/。"""
    denied = _need_map_write_access(request, client_id)
    if denied:
        return denied
    body = await read_body(request)
    draft_id = str(body.get("draftId") or "").strip()
    asset_id = str(body.get("assetId") or draft_id).strip()
    overwrite = bool(body.get("overwrite", False))
    activate = bool(body.get("activate", False))
    if not draft_id or ".." in draft_id or not _DRAFT_ID_RE.match(draft_id):
        return JSONResponse(
            status_code=400,
            content={"succeed": False, "error": "invalid_draft_id", "message": "3D 建图工程编号格式无效"},
        )
    state, online = await _fetch_jarvis_state(request)
    loc_mode = _effective_localization_mode(request, state, online)
    if loc_mode != "3d":
        return JSONResponse(
            status_code=409,
            content={
                "succeed": False,
                "error": "map_mode_mismatch",
                "message": "当前为 2D 定位模式，请先切换为 3D 定位模式再发布 3D 运行地图",
            },
        )
    tmaps = _tmaps(request)
    vmaps = _vmaps(request)
    # 1. 拉取大包前先做编号合法性、重名冲突与当前已选/已加载不可覆写校验
    try:
        clean_asset_id = await asyncio.to_thread(tmaps.preflight_deploy, asset_id, overwrite=overwrite)
    except VehicleMapError as exc:
        return _map_err_response(exc)
    loaded_name = str((state or {}).get("map_name") or "") if online else ""
    if loaded_name == f"{clean_asset_id}/project.json":
        return JSONResponse(
            status_code=409,
            content={
                "succeed": False,
                "error": "active_map_immutable",
                "message": f"不能原地覆盖车端当前已加载的 3D 运行地图 {clean_asset_id}，请使用新编号发布",
            },
        )
    if activate:
        blocked = await _check_3d_publish_busy_gate(request)
        if blocked:
            return blocked
    mapping_cfg = request.app.state.cfg.get("mapping") or {}
    base = str(mapping_cfg.get("baseUrl") or "").rstrip("/")
    client = getattr(request.app.state, "mapping_http", None)
    if not base or client is None:
        return JSONResponse(
            status_code=502,
            content={"succeed": False, "error": "mapping_unavailable", "message": "建图服务不可用"},
        )
    try:
        upstream = await client.get(f"{base}/api/v1/mapping/maps/{quote(draft_id, safe='')}/runtime.zip", timeout=120.0)
    except Exception:
        return JSONResponse(
            status_code=502,
            content={"succeed": False, "error": "mapping_unavailable", "message": "无法导出 3D 运行地图"},
        )
    if upstream.status_code != 200:
        msg = "无法导出 3D 运行地图"
        try:
            err = upstream.json()
            if isinstance(err, dict) and isinstance(err.get("error"), dict) and err["error"].get("message"):
                msg = str(err["error"]["message"])
        except Exception:
            pass
        return JSONResponse(
            status_code=upstream.status_code,
            content={"succeed": False, "error": "runtime_export_failed", "message": msg},
        )
    # 2. 落盘并写索引前二次复核模式、已加载活跃地图与车辆静止/任务流空闲，消除下载窗口 TOCTOU
    state_after, online_after = await _fetch_jarvis_state(request)
    loc_mode_after = _effective_localization_mode(request, state_after, online_after)
    if loc_mode_after != "3d":
        return JSONResponse(
            status_code=409,
            content={
                "succeed": False,
                "error": "map_mode_mismatch",
                "message": "发布期间定位模式已变更，请切换为 3D 定位模式后重试",
            },
        )
    loaded_after = str((state_after or {}).get("map_name") or "") if online_after else ""
    if loaded_after == f"{clean_asset_id}/project.json":
        return JSONResponse(
            status_code=409,
            content={
                "succeed": False,
                "error": "active_map_immutable",
                "message": f"不能原地覆盖车端当前已加载的 3D 运行地图 {clean_asset_id}，请使用新编号发布",
            },
        )
    if activate:
        blocked = await _check_3d_publish_busy_gate(request)
        if blocked:
            return blocked
    same_dir = tmaps.projects_dir.resolve() == vmaps.map_dir.resolve()
    try:
        deployed = await asyncio.to_thread(
            tmaps.deploy_runtime_zip,
            clean_asset_id,
            upstream.content,
            overwrite=overwrite,
            activate=(activate and not same_dir),
            loaded_name=loaded_after,
        )
    except VehicleMapError as exc:
        return _map_err_response(exc)
    if activate and same_dir:
        act = await _activate_vehicle_map(request, deployed["relativeEntry"])
        deployed = _apply_activation_result(deployed, act)
        act_obj = deployed.get("activation") or {}
        is_loading = act_obj.get("status") == "loading"
        index_saved = bool(act_obj.get("indexSaved", True))
        deployed["activated"] = bool(act_obj.get("succeed", False)) and not is_loading and index_saved
        if deployed["activated"]:
            deployed["selectedName"] = deployed["relativeEntry"]
    return deployed


@router.get("/api/hmi/maps/localization-state")
async def hmi_get_localization_state(request: Request, refresh: bool = False, _client_id: str = Depends(auth)):
    """查询车端 3D 定位与异步切图状态（供前端轮询 localization_state）。"""
    vmaps = _vmaps(request)
    configured_name, _ = await asyncio.to_thread(vmaps.read_configured_map)
    raw_loc: dict | None = None
    map_name = ""
    loc_mode = ""
    online = False
    try:
        resp = await asyncio.wait_for(
            request.app.state.jarvis.get_localization_state(refresh=refresh),
            timeout=5.0,
        )
        if isinstance(resp, dict):
            raw_loc = resp
            map_name = str(resp.get("map_name") or "")
            loc_mode = str(resp.get("localization_mode") or "").strip().lower()
            online = True
    except Exception:
        # 兼容老版本 jarvis-g（无 /api/localization/state 时降级读取 /api/state）
        state, online = await _fetch_jarvis_state(request)
        if online and isinstance(state, dict):
            raw_loc = state.get("localization_state") if isinstance(state.get("localization_state"), dict) else None
            map_name = str(state.get("map_name") or "")
            loc_mode = str(state.get("localization_mode") or "").strip().lower()

    if loc_mode not in ("2d", "3d"):
        loc_mode = await asyncio.to_thread(vmaps.read_localization_mode)
    norm = _normalize_loc3d_state(raw_loc)

    # 异步 3D 切图刚完成时，去重触发一次缓存失效与全局 map_changed 广播
    sw_state = norm["switchState"]
    sw_id = norm["switchId"]
    if online and sw_id and sw_state in ("succeeded", "index_save_failed"):
        last_sw = getattr(request.app.state, "_last_loc3d_broadcast_switch_id", "")
        if last_sw != sw_id:
            request.app.state._last_loc3d_broadcast_switch_id = sw_id
            request.app.state.jarvis.invalidate_map_cache()
            target_entry = norm["targetMapEntry"] or map_name
            request.app.state.bus.broadcast(
                "map_changed",
                {
                    "id": target_entry.split("/")[0] if "/" in target_entry else target_entry,
                    "name": target_entry,
                    "dimension": "3d",
                    "localizationMode": loc_mode,
                    "reloaded": True,
                    "vehicleOnline": True,
                    "sameMap": False,
                    "needRelocalizeHint": True,
                    "indexSaved": norm["indexSaved"],
                    "loc3dReloaded": True,
                    "loc3dSwitchPending": False,
                    "switchId": sw_id,
                    "ts": now_ms(),
                },
            )

    return {
        "succeed": True,
        "vehicleOnline": online,
        "localizationMode": loc_mode,
        "mapName": map_name,
        "configuredName": configured_name,
        "state": norm,
    }


@router.post("/api/hmi/maps/save-index")
async def hmi_save_map_index(request: Request, client_id: str = Depends(auth)):
    """索引写入失败后，核对活动地图并重试原子保存启动选择 map.json。"""
    denied = _need_map_write_access(request, client_id)
    if denied:
        return denied
    body = await read_body(request)
    raw_name = str(body.get("name") or "").strip()
    if not raw_name:
        return JSONResponse(
            status_code=400,
            content={"succeed": False, "error": "invalid_params", "message": "缺少目标地图标识"},
        )
    vmaps = _vmaps(request)
    try:
        doc = await asyncio.to_thread(vmaps.read_map_document, raw_name)
    except VehicleMapError as exc:
        return _map_err_response(exc)
    map_entry = str(doc["mapEntry"])
    dimension = str(doc.get("dimension") or "2d")
    state, online = await _fetch_jarvis_state(request)
    loc_mode = _effective_localization_mode(request, state, online)
    if dimension != loc_mode:
        return JSONResponse(
            status_code=409,
            content={
                "succeed": False,
                "error": "map_mode_mismatch",
                "message": "目标地图维度与当前定位模式不匹配，禁止保存启动索引",
            },
        )
    if online:
        try:
            res = await request.app.state.jarvis.control("map_index", {"name": map_entry}, timeout=15.0)
        except JarvisError as exc:
            is_timeout = "timed out" in str(exc).lower() or "timeout" in str(exc).lower()
            return JSONResponse(
                status_code=504 if is_timeout else 502,
                content={
                    "succeed": False,
                    "error": "jarvis_save_index_timeout" if is_timeout else "jarvis_save_index_unreachable",
                    "message": "车端保存启动索引通信超时或中断，请稍后重试",
                },
            )
        if not isinstance(res, dict) or res.get("succeed") is not True:
            if not isinstance(res, dict) or "succeed" not in res:
                return JSONResponse(
                    status_code=502,
                    content={
                        "succeed": False,
                        "error": "jarvis_invalid_response",
                        "message": "车端未支持或未确认保存启动索引（活动地图核对未通过），未改写 map.json",
                    },
                )
            err_code = str(res.get("error") or "index_write_failed")
            err_msg = str(res.get("message") or "运行地图已切换，启动选择未保存")
            status = 409 if err_code in {"loc3d_switch_in_progress", "active_map_mismatch", "map_mode_mismatch", "robot_moving"} else 500
            return JSONResponse(
                status_code=status,
                content={"succeed": False, "error": err_code, "message": err_msg},
            )
        configured_now, _ = await asyncio.to_thread(vmaps.read_configured_map)
        if configured_now != map_entry:
            try:
                await asyncio.to_thread(vmaps.write_configured_map, map_entry)
            except VehicleMapError as exc:
                return _map_err_response(exc)
        request.app.state.bus.broadcast(
            "map_changed",
            {
                "id": str(doc["name"]),
                "name": map_entry,
                "dimension": str(doc.get("dimension") or "3d"),
                "localizationMode": _effective_localization_mode(request, state, online),
                "reloaded": True,
                "vehicleOnline": True,
                "indexSaved": True,
                "ts": now_ms(),
            },
        )
        return {
            "succeed": True,
            "indexSaved": True,
            "name": map_entry,
            "message": str((res or {}).get("message") or "已保存下次启动使用的地图索引"),
        }

    try:
        await asyncio.to_thread(vmaps.write_configured_map, map_entry)
    except VehicleMapError as exc:
        return _map_err_response(exc)
    return {
        "succeed": True,
        "indexSaved": True,
        "name": map_entry,
        "message": "车端离线：已写入启动选择 map.json",
    }


@router.get("/api/hmi/maps/{name:path}/thumbnail")
async def hmi_map_thumbnail(name: str, request: Request, theme: str = "dark", _client_id: str = Depends(auth)):
    try:
        png = await asyncio.to_thread(_vmaps(request).render_thumbnail, name, theme)
    except VehicleMapError as exc:
        return _map_err_response(exc)
    return Response(
        content=png,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=30"},
    )


@router.post("/api/hmi/maps/{name:path}/activate")
async def hmi_activate_map(name: str, request: Request, client_id: str = Depends(auth)):
    denied = _need_map_write_access(request, client_id)
    if denied:
        return denied
    body = await read_body(request)
    reload_3d = bool(body.get("reload3d") or body.get("reload_3d")) if isinstance(body, dict) else False
    return await _activate_vehicle_map(request, name, reload_3d=reload_3d)


@router.get("/api/hmi/maps/{name:path}")
async def hmi_get_map(name: str, request: Request, _client_id: str = Depends(auth)):
    state, online = await _fetch_jarvis_state(request)
    loaded_name = str((state or {}).get("map_name") or "") if online else ""
    try:
        return await asyncio.to_thread(_vmaps(request).read_map_document, name, loaded_name)
    except VehicleMapError as exc:
        return _map_err_response(exc)


@router.put("/api/hmi/maps/{name:path}")
async def hmi_save_map(name: str, request: Request, client_id: str = Depends(auth)):
    denied = _need_map_write_access(request, client_id)
    if denied:
        return denied
    body = await read_body(request)
    data = body.get("data")
    reload_after = bool(body.get("reload", False))
    map2d_from_localization = body.get("map2dFromLocalization")
    state, online = await _fetch_jarvis_state(request)
    blocked = _check_active_map_write_gate(request, name, auto_suffix=False, state=state, online=online)
    if blocked:
        return blocked
    loaded_name = str((state or {}).get("map_name") or "") if online else ""
    try:
        saved = await asyncio.to_thread(
            _vmaps(request).save_map,
            name,
            data,
            create=False,
            overwrite=True,
            loaded_name=loaded_name,
            map2d_from_localization=map2d_from_localization,
        )
    except VehicleMapError as exc:
        return _map_err_response(exc)
    if reload_after:
        act = await _activate_vehicle_map(request, saved["name"])
        return _apply_activation_result(saved, act)
    return saved


@router.post("/api/hmi/maps")
async def hmi_save_map_as(request: Request, client_id: str = Depends(auth)):
    denied = _need_map_write_access(request, client_id)
    if denied:
        return denied
    body = await read_body(request)
    name = str(body.get("name") or "")
    data = body.get("data")
    overwrite = bool(body.get("overwrite", False))
    activate = bool(body.get("activate", False))
    state, online = await _fetch_jarvis_state(request)
    if overwrite:
        blocked = _check_active_map_write_gate(request, name, auto_suffix=True, state=state, online=online)
        if blocked:
            return blocked
    loaded_name = str((state or {}).get("map_name") or "") if online else ""
    try:
        saved = await asyncio.to_thread(
            _vmaps(request).save_map,
            name,
            data,
            create=True,
            overwrite=overwrite,
            loaded_name=loaded_name,
        )
    except VehicleMapError as exc:
        return _map_err_response(exc)
    if activate:
        act = await _activate_vehicle_map(request, saved["name"])
        return _apply_activation_result(saved, act)
    return saved
