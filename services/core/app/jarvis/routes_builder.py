"""jarvis 路线构建（步骤29：全任务）。

route 节点格式（JMode* 执行，jarvis 侧已研究确认）：
- head（原地旋转 JModeHead）：
  {"cmd":"head","angle":度(可负),"speed":度/秒,"steer_angle":0,"use_pid":true}
- focklift（货叉 JModeFocklift）：
  {"cmd":"focklift","pos":mm,"wait":秒,"tolerance":mm}
- forkextend（货叉伸缩 JModeFockExtend）：
  {"cmd":"forkextend","pos":mm,"wait":秒,"tolerance":mm}
- follow_back（点到点/盲叉 JModeFollowBack）：
  {"cmd":"follow_back","start_name":...,"target_name":...,"get_pallet":bool,
   "is_target":false,"rms_task":false,"init_task_id":""}
- get_pallet（相机栈板识别 JModeAutoGetPallet，默认对齐 R1500 实测跑通参数）：
  {"cmd":"get_pallet","get_pallet":true,"pallet_length":0.0,"stop_dis":350.0,
   "lift_height":95,"observe_height":95,"get_pallet_height":95,"need_extend":true,
   "need_check":false,"pallet_x":0.0,"pallet_y":0.0,"need_scan_barcode":false}
- charge（自动充电 JModeFltCharge）：
  {"cmd":"charge","goal":"充电桩名或auto","side":0,"angle":5,"waitTime":10}
- auto_drive（前往点位 JModeAutoDrive，src/mode/fork/JModeAutoDrive.cpp）：
  {"cmd":"auto_drive","start_name":"any","goal_name":PathPoint名}
- wait（停留等待 JModeWait，ext/grm_ext/src/task/JModeWait.cpp；期间车保持停止）：
  {"cmd":"wait","time":秒}，-1 为一直等待

build_route(task_type, params) 通用入口；缺 required 参数抛 ValueError；
未知 task_type 抛 NotImplementedError。
"""
from ..config import now_ms


def build_fork_route(pos: int, wait: int, tolerance: int, prefix: str = "voice") -> dict:
    """单节点货叉升降路线。prefix 默认 voice，控制台调用传 console。"""
    return {
        "name": f"{prefix}_focklift_{now_ms()}",
        "content": {"a": {"cmd": "focklift", "pos": int(pos), "wait": int(wait), "tolerance": int(tolerance)}},
    }


def build_fork_extend_route(pos: int, wait: int, tolerance: int, prefix: str = "console") -> dict:
    """单节点货叉伸缩路线。prefix 默认 console，语音调用传 voice。"""
    return {
        "name": f"{prefix}_forkextend_{now_ms()}",
        "content": {"a": {"cmd": "forkextend", "pos": int(pos), "wait": int(wait), "tolerance": int(tolerance)}},
    }


def _require(params: dict, *names: str) -> None:
    missing = [n for n in names if params.get(n) is None]
    if missing:
        raise ValueError(f"缺 required 参数: {', '.join(missing)}")


def _pick_int(params: dict, key: str, default: int) -> int:
    v = params.get(key)
    return default if v is None or v == "" else int(v)


def _pick_num(params: dict, key: str, default: float) -> float:
    v = params.get(key)
    return default if v is None or v == "" else float(v)


def _build_head(params: dict) -> dict:
    _require(params, "angle")
    return {
        "cmd": "head",
        "angle": params["angle"],
        "speed": _pick_num(params, "speed", 30),
        "steer_angle": 0,
        "use_pid": True,
    }


def _build_focklift(params: dict) -> dict:
    _require(params, "pos")
    return {
        "cmd": "focklift",
        "pos": int(params["pos"]),
        "wait": _pick_int(params, "wait", 20),
        "tolerance": _pick_int(params, "tolerance", 20),
    }


def _build_forkextend(params: dict) -> dict:
    _require(params, "pos")
    return {
        "cmd": "forkextend",
        "pos": int(params["pos"]),
        "wait": _pick_int(params, "wait", 20),
        "tolerance": _pick_int(params, "tolerance", 5),
    }


def _build_follow_back(params: dict) -> dict:
    _require(params, "start_name", "target_name")
    return {
        "cmd": "follow_back",
        "start_name": params["start_name"],
        "target_name": params["target_name"],
        "get_pallet": bool(params.get("get_pallet", False)),
        "is_target": False,
        "rms_task": False,
        "init_task_id": "",
    }


def _build_get_pallet(params: dict) -> dict:
    # 全部有默认（对齐 R1500 实测跑通值）；显式传 0 / False 时不被默认值覆盖
    def _pick(key: str, default):
        v = params.get(key)
        return default if v is None else v

    return {
        "cmd": "get_pallet",
        "get_pallet": bool(_pick("get_pallet", True)),
        "pallet_length": float(_pick("pallet_length", 0.0)),
        "stop_dis": float(_pick("stop_dis", 350.0)),
        "lift_height": _pick("lift_height", 95),
        "observe_height": _pick("observe_height", 95),
        "get_pallet_height": _pick("get_pallet_height", 95),
        "need_extend": bool(_pick("need_extend", True)),
        "need_check": bool(_pick("need_check", False)),
        "pallet_x": float(_pick("pallet_x", 0.0)),
        "pallet_y": float(_pick("pallet_y", 0.0)),
        "need_scan_barcode": bool(_pick("need_scan_barcode", False)),
    }


def _build_charge(params: dict) -> dict:
    return {
        "cmd": "charge",
        "goal": params.get("goal") or "auto",
        "side": _pick_int(params, "side", 0),
        "angle": _pick_int(params, "angle", 5),
        "waitTime": _pick_int(params, "waitTime", 10),
    }


def _build_auto_drive(params: dict) -> dict:
    _require(params, "goal_name")
    goal = str(params["goal_name"]).strip()
    if not goal:
        raise ValueError("缺 required 参数: goal_name")
    return {"cmd": "auto_drive", "start_name": "any", "goal_name": goal}


def _build_wait(params: dict) -> dict:
    _require(params, "time")
    return {"cmd": "wait", "time": int(params["time"])}


def _build_reset_task(params: dict) -> dict:
    return {"cmd": "reset_task", "needforkreset": bool(params.get("needforkreset", False))}


_BUILDERS = {
    "head": _build_head,
    "focklift": _build_focklift,
    "forkextend": _build_forkextend,
    "follow_back": _build_follow_back,
    "get_pallet": _build_get_pallet,
    "charge": _build_charge,
    "auto_drive": _build_auto_drive,
    "wait": _build_wait,
    "reset_task": _build_reset_task,
}


def build_route(task_type: str, params: dict) -> dict:
    """{"name": f"voice_{cmd}_{ts}", "content": {"a": {节点}}}。

    节点表必须在 "content" 键下（JRoutes::Start(JArg) 只认 routes/key/id/content，
    JRoutes.h:45 + GetRKICFromArg 反汇编键名）。缺 required 抛 ValueError。
    """
    builder = _BUILDERS.get(task_type)
    if builder is None:
        raise NotImplementedError(f"route task_type 未实现: {task_type}")
    node = builder(params or {})
    # mock_fail 透传（mock-jarvis 联调用：模拟任务失败路径；真车 jarvis 会忽略未知键）
    if (params or {}).get("mock_fail"):
        node["mock_fail"] = True
        if (params or {}).get("mock_error_code"):
            node["mock_error_code"] = str(params["mock_error_code"])
        if (params or {}).get("mock_error_detail"):
            node["mock_error_detail"] = str(params["mock_error_detail"])
    return {"name": f"voice_{task_type}_{now_ms()}", "content": {"a": node}}
