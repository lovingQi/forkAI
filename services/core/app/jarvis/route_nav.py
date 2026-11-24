"""自由导航 / 库位入库的放行判断与请求体。

车端 POST /api/control/route_nav。forkAI 只决定是否转发，以及把坐标收成整数。
"""

from .localize import localize_block_reason


def route_nav_block_reason(flow_status: str, routes: str | None) -> str | None:
    return localize_block_reason(flow_status, routes)


def route_nav_payload(body: dict) -> dict | None:
    if not isinstance(body, dict):
        return None
    target = body.get("target")
    if target == "pose":
        try:
            pose_x = int(round(float(body["poseX"])))
            pose_y = int(round(float(body["poseY"])))
            pose_th = int(round(float(body["poseTh"])))
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        return {"target": "pose", "poseX": pose_x, "poseY": pose_y, "poseTh": pose_th}
    if target == "slot":
        name = body.get("goal_name")
        if not isinstance(name, str) or not name.strip():
            return None
        return {"target": "slot", "goal_name": name.strip()}
    return None
