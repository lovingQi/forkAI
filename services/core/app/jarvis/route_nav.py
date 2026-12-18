"""自由导航 / 库位入库的放行判断、请求体和任务栏说明。

车端 POST /api/control/route_nav。forkAI 只决定是否转发，以及把坐标收成整数。
车端返回成功后，任务栏说明由 route_nav_mission 生成。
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


def route_nav_mission(payload: dict) -> dict | None:
    if not isinstance(payload, dict):
        return None
    target = payload.get("target")
    if target == "pose":
        pose_x = payload.get("poseX")
        pose_y = payload.get("poseY")
        pose_th = payload.get("poseTh")
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (pose_x, pose_y, pose_th)):
            return None
        return {
            "source": "route",
            "title": "自由导航",
            "steps": [
                {
                    "id": "route",
                    "call": f"route_nav(x={pose_x}, y={pose_y}, th={pose_th})",
                    "label": f"前往 {pose_x}, {pose_y}，朝向 {pose_th}",
                    "status": "running",
                    "inserted": False,
                    "note": None,
                }
            ],
        }
    if target == "slot":
        name = payload.get("goal_name")
        if not isinstance(name, str) or not name.strip():
            return None
        goal = name.strip()
        return {
            "source": "route",
            "title": "规划入库",
            "steps": [
                {
                    "id": "route",
                    "call": f"route_nav(goal={goal})",
                    "label": f"规划入库 {goal}",
                    "status": "running",
                    "inserted": False,
                    "note": None,
                }
            ],
        }
    return None


def autodrive_mission(goal_name: str) -> dict | None:
    if not isinstance(goal_name, str) or not goal_name.strip():
        return None
    goal = goal_name.strip()
    return {
        "source": "route",
        "title": f"前往 {goal}",
        "steps": [
            {
                "id": "route",
                "call": f"autodrive(goal={goal})",
                "label": f"自动导航前往 {goal}",
                "status": "running",
                "inserted": False,
                "note": None,
            }
        ],
    }
