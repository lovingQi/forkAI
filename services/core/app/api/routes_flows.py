"""任务流 API（步骤40，全部走 auth 依赖）。

- POST /api/flows/{id}/start 要求车载屏本机（is_local）或远程端持有现场锁（has_site），
  防止局域网其他已配对终端在未获取现场锁时误下发任务流。
- 启动、暂停、继续、取消均打印并传递请求来源 IP，便于日志与任务历史溯源。
- 低电量/暂停/取消语义见 app/taskflow/engine.py。
"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ..jarvis.auto_mode import MANUAL_MODE_ERROR, MANUAL_MODE_MESSAGE
from ..taskflow.engine import FlowBusyError, FlowManualModeError
from ..taskflow.schema import validate
from ..tasks.schemas import TASK_SCHEMAS
from .deps import auth, client_ip, read_body

router = APIRouter()

# focklift（点动叉）与 drive（流程内定时点动）不在 TASK_SCHEMAS（按意图建键），
# 这里补全为按 route cmd 建键的参数元信息，供前端动态渲染表单
_EXTRA_NODE_SCHEMAS = {
    "focklift": {
        "route_cmd": "focklift",
        "params": {
            "pos": {"type": "number", "required": True, "safety": True, "ask": "请告诉我目标叉高（毫米）"},
            "wait": {"type": "number", "required": False, "default": 20},
            "tolerance": {"type": "number", "required": False, "default": 20},
        },
    },
    "forkextend": {
        "route_cmd": "forkextend",
        "params": {
            "pos": {"type": "number", "required": True, "safety": True, "ask": "请告诉我目标叉尺（毫米）"},
            "wait": {"type": "number", "required": False, "default": 20},
            "tolerance": {"type": "number", "required": False, "default": 5},
        },
    },
    "drive": {
        "route_cmd": "drive",
        "params": {
            "trans": {"type": "number", "required": False, "default": 500},
            "rot": {"type": "number", "required": False, "default": 0},
            "speed": {"type": "number", "required": False, "default": 50},
            "duration_s": {"type": "number", "required": True, "ask": "请告诉我点动时长（秒）"},
        },
    },
    "auto_drive": {
        "route_cmd": "auto_drive",
        "params": {
            "goal_name": {"type": "name", "required": True, "safety": True, "ask": "请告诉我要前往的点位"},
        },
    },
    "wait": {
        "route_cmd": "wait",
        "params": {
            "time": {"type": "number", "required": True, "default": 30, "ask": "请告诉我停留时长（秒，-1 为一直等待）"},
        },
    },
}


@router.get("/api/tasks/schemas")
async def task_schemas(_client_id: str = Depends(auth)):
    """节点参数元信息（按 route cmd 建键）：过滤仅语音编排使用的虚拟字段。"""
    by_cmd = {}
    for s in TASK_SCHEMAS.values():
        params = {k: v for k, v in (s.get("params") or {}).items() if not v.get("voice_only")}
        by_cmd[s["route_cmd"]] = {**s, "params": params}
    return {"schemas": {**by_cmd, **_EXTRA_NODE_SCHEMAS}}


def _store(request: Request):
    return request.app.state.flow_store


def _engine(request: Request):
    return request.app.state.flow_engine


@router.get("/api/flows")
async def list_flows(request: Request, _client_id: str = Depends(auth)):
    return {"flows": await _store(request).list()}


@router.post("/api/flows")
async def create_flow(request: Request, _client_id: str = Depends(auth)):
    body = await read_body(request)
    errors = validate(body)
    if errors:
        return JSONResponse(status_code=400, content={"succeed": False, "errors": errors})
    fid = await _store(request).create(body)
    return {"succeed": True, "id": fid}


@router.get("/api/flows/{flow_id}")
async def get_flow(flow_id: str, request: Request, _client_id: str = Depends(auth)):
    flow = await _store(request).get(flow_id)
    if not flow:
        return JSONResponse(status_code=404, content={"succeed": False, "error": "not_found"})
    return flow


@router.put("/api/flows/{flow_id}")
async def update_flow(flow_id: str, request: Request, _client_id: str = Depends(auth)):
    body = await read_body(request)
    errors = validate(body)
    if errors:
        return JSONResponse(status_code=400, content={"succeed": False, "errors": errors})
    ok = await _store(request).update(flow_id, body)
    if not ok:
        return JSONResponse(status_code=404, content={"succeed": False, "error": "not_found"})
    return {"succeed": True}


@router.delete("/api/flows/{flow_id}")
async def delete_flow(flow_id: str, request: Request, _client_id: str = Depends(auth)):
    ok = await _store(request).delete(flow_id)
    if not ok:
        return JSONResponse(status_code=404, content={"succeed": False, "error": "not_found"})
    return {"succeed": True}


def _require_flow_start_perm(request: Request, client_id: str) -> JSONResponse | None:
    sessions = getattr(request.app.state, "sessions", None)
    if sessions is None or sessions.is_local(client_id) or sessions.has_site(client_id):
        return None
    return JSONResponse(
        status_code=403,
        content={"succeed": False, "error": "no_site", "message": "远程端请先点击右上角「现场解锁」后再启动任务流"},
    )


@router.post("/api/flows/{flow_id}/start")
async def start_flow(flow_id: str, request: Request, client_id: str = Depends(auth)):
    ip = client_ip(request)
    denied = _require_flow_start_perm(request, client_id)
    if denied is not None:
        print(
            f"[forkai-core] 拒绝启动任务流 flow={flow_id} error=no_site ip={ip} client={client_id}",
            flush=True,
        )
        return denied
    aloc = getattr(request.app.state, "auto_localize", None)
    if aloc is not None and aloc.is_busy:
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": "auto_localize_busy", "message": "自动定位校准进行中，禁止启动任务流"},
        )
    cal = getattr(request.app.state, "calibration", None)
    if cal is not None and cal.is_busy:
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": "calibration_running", "message": "车辆自动标定进行中，禁止启动任务流"},
        )
    engine = _engine(request)
    sessions = getattr(request.app.state, "sessions", None)
    source_override = "hmi" if (sessions and sessions.is_local(client_id)) else None
    print(
        f"[forkai-core] 启动任务流 flow={flow_id} source={source_override or 'backend'} ip={ip} client={client_id}",
        flush=True,
    )
    try:
        await engine.start(flow_id, source_override=source_override, client_ip=ip)
    except FlowBusyError:
        return JSONResponse(
            status_code=409,
            content={
                "succeed": False,
                "error": "already_running",
                "flowId": engine.status().get("flowId"),
            },
        )
    except FlowManualModeError:
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": MANUAL_MODE_ERROR, "message": MANUAL_MODE_MESSAGE},
        )
    except KeyError:
        return JSONResponse(status_code=404, content={"succeed": False, "error": "not_found"})
    return {"succeed": True, "flowId": flow_id}


@router.post("/api/flow-engine/pause")
async def pause_flow(request: Request, client_id: str = Depends(auth)):
    ip = client_ip(request)
    engine = _engine(request)
    fid = engine.status().get("flowId")
    print(f"[forkai-core] 暂停任务流 flow={fid} ip={ip} client={client_id}", flush=True)
    ok = await engine.pause(client_ip=ip)
    if not ok:
        return JSONResponse(status_code=409, content={"succeed": False, "error": "not_running"})
    return {"succeed": True}


@router.post("/api/flow-engine/resume")
async def resume_flow(request: Request, client_id: str = Depends(auth)):
    ip = client_ip(request)
    engine = _engine(request)
    fid = engine.status().get("flowId")
    print(f"[forkai-core] 继续任务流 flow={fid} ip={ip} client={client_id}", flush=True)
    try:
        ok = await engine.resume()
    except FlowManualModeError:
        return JSONResponse(
            status_code=409,
            content={"succeed": False, "error": MANUAL_MODE_ERROR, "message": MANUAL_MODE_MESSAGE},
        )
    if not ok:
        return JSONResponse(status_code=409, content={"succeed": False, "error": "not_paused"})
    return {"succeed": True}


@router.post("/api/flow-engine/cancel")
async def cancel_flow(request: Request, client_id: str = Depends(auth)):
    ip = client_ip(request)
    engine = _engine(request)
    fid = engine.status().get("flowId")
    print(f"[forkai-core] 停止/取消任务流 flow={fid} ip={ip} client={client_id}", flush=True)
    ok = await engine.cancel(reason="user_cancel", client_ip=ip)
    if not ok:
        return JSONResponse(status_code=409, content={"succeed": False, "error": "not_running"})
    return {"succeed": True}


@router.post("/api/flow-engine/proceed")
async def proceed_flow(request: Request, _client_id: str = Depends(auth)):
    ok = await _engine(request).proceed()
    if not ok:
        return JSONResponse(status_code=409, content={"succeed": False, "error": "not_waiting"})
    return {"succeed": True}


@router.post("/api/flow-engine/stop-after-round")
async def stop_after_round(request: Request, _client_id: str = Depends(auth)):
    body = await read_body(request)
    enabled = True if not isinstance(body, dict) or body.get("enabled") is None else bool(body.get("enabled"))
    engine = _engine(request)
    ok = engine.request_stop_after_round(enabled)
    if not ok:
        return JSONResponse(status_code=409, content={"succeed": False, "error": "not_looping"})
    return {"succeed": True, "stopAfterRound": engine.status().get("stopAfterRound", False)}


@router.post("/api/flow-engine/ack-failure")
async def ack_flow_failure(request: Request, _client_id: str = Depends(auth)):
    _engine(request).ack_failure()
    return {"succeed": True}


@router.get("/api/flow-engine/status")
async def flow_status(request: Request, _client_id: str = Depends(auth)):
    return _engine(request).status()
