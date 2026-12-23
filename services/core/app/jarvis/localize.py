"""调试后台重定位的放行判断与位姿 body。

车端 POST /api/control/localize 受理后固定回 succeed。这里只决定 forkAI 是否转发。
"""
import math

IDLE_ROUTE_NAMES = {"", "TEMP_DEFAULT"}
STATIONARY_MODES = {"idle", "stop", "stopped"}


def _is_vel_stationary(raw_vel) -> bool:
    """严格校验车端速度为零（对缺失/非法值 fail-closed）。"""
    if raw_vel is None or (isinstance(raw_vel, str) and not raw_vel.strip()):
        return False
    vals: list[float] = []
    if isinstance(raw_vel, (list, tuple)):
        if len(raw_vel) < 3:
            return False
        for item in raw_vel[:3]:
            try:
                v = float(item)
            except (TypeError, ValueError):
                return False
            if not math.isfinite(v):
                return False
            vals.append(v)
        return abs(vals[0]) <= 10.0 and abs(vals[1]) <= 10.0 and abs(vals[2]) <= 0.05
    if isinstance(raw_vel, str):
        parts = [p.strip() for p in raw_vel.split(",") if p.strip()]
        if len(parts) < 3:
            return False
        for item in parts[:3]:
            try:
                v = float(item)
            except ValueError:
                return False
            if not math.isfinite(v):
                return False
            vals.append(v)
        # 真车 "v,w,vy"（mm/s, deg/s, mm/s），与 JWebService::IsMoving() 一致
        return abs(vals[0]) <= 10.0 and abs(vals[1]) <= 1.0 and abs(vals[2]) <= 10.0
    return False


def localize_block_reason(
    flow_status: str,
    routes: str | None,
    mode: str = "",
    vel=None,
) -> str | None:
    """返回拒绝码；空表示可以转发。routes 不是字符串表示车端路线状态未知。

    Jarvis 通过 mRoutes->ActiveMode(stop/idle/...) 执行单模式指令时，
    current_routes.routes 会置为伪路线名 "ActiveMode"；仅当 mode 明确处于
    idle/stop/stopped 且速度为零时视作空闲放行。
    """
    if flow_status == "running":
        return "flow_running"
    if flow_status == "paused":
        return "flow_paused"
    if not isinstance(routes, str):
        return "route_unknown"
    if routes in IDLE_ROUTE_NAMES:
        return None
    if routes == "ActiveMode" and str(mode or "").strip().lower() in STATIONARY_MODES and _is_vel_stationary(vel):
        return None
    return "route_busy"


def localize_pose_payload(body: dict) -> dict | None:
    """只接受 target=pose，并把坐标（毫米）和车头角（度）收成整数。"""
    if not isinstance(body, dict) or body.get("target") != "pose":
        return None
    try:
        pose_x = int(round(float(body["poseX"])))
        pose_y = int(round(float(body["poseY"])))
        pose_th = int(round(float(body["poseTh"])))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return {"target": "pose", "poseX": pose_x, "poseY": pose_y, "poseTh": pose_th}
