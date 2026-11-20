"""调试后台重定位的放行判断与位姿 body。

车端 POST /api/control/localize 受理后固定回 succeed。这里只决定 forkAI 是否转发。
"""

IDLE_ROUTE_NAMES = {"", "TEMP_DEFAULT"}


def localize_block_reason(flow_status: str, routes: str | None) -> str | None:
    """返回拒绝码；空表示可以转发。routes 不是字符串表示车端路线状态未知。"""
    if flow_status == "running":
        return "flow_running"
    if flow_status == "paused":
        return "flow_paused"
    if not isinstance(routes, str):
        return "route_unknown"
    if routes not in IDLE_ROUTE_NAMES:
        return "route_busy"
    return None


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
