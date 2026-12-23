"""自由导航 / 库位入库的放行判断、请求体和任务栏说明。

车端 POST /api/control/route_nav。forkAI 只决定是否转发，以及把坐标收成整数。
车端返回成功后，任务栏说明由 route_nav_mission 生成。
"""

from .localize import localize_block_reason


def route_nav_block_reason(
    flow_status: str,
    routes: str | None,
    mode: str = "",
    vel=None,
) -> str | None:
    return localize_block_reason(flow_status, routes, mode=mode, vel=vel)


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


def voice_task_mission(intent_name: str, params: dict | None = None) -> dict | None:
    """单条语音长任务对应的 route mission（后台 MISSION + 车载屏全屏执行页 + history 落盘）。"""
    p = params or {}
    if intent_name == "TASK_FOLLOW_BACK":
        start = str(p.get("start_name") or "?").strip()
        target = str(p.get("target_name") or "?").strip()
        gp = bool(p.get("get_pallet"))
        title = f"盲叉取货 {start}→{target}" if gp else f"点到点 {start}→{target}"
        label = f"盲叉取货 {start} → {target}" if gp else f"点到点行驶 {start} → {target}"
        call = f"follow_back({start}→{target})"
    elif intent_name == "TASK_GET_PALLET":
        title = "栈板识别取货"
        label = "相机识别栈板并取货"
        call = "get_pallet()"
    elif intent_name == "TASK_CHARGE":
        goal = str(p.get("goal") or "auto").strip()
        goal_zh = "最近充电桩" if not goal or goal == "auto" else goal
        title = f"前往{goal_zh}充电"
        label = f"自动导航前往{goal_zh}充电"
        call = f"charge(goal={goal or 'auto'})"
    elif intent_name == "TASK_HEAD":
        angle = p.get("angle", "?")
        title = f"原地旋转 {angle}°"
        label = f"原地旋转 {angle}°"
        call = f"head(angle={angle})"
    elif intent_name == "TASK_RESET":
        fork_reset = bool(p.get("needforkreset"))
        title = "任务复位（含货叉复位）" if fork_reset else "任务复位"
        label = "执行任务复位与货叉回零" if fork_reset else "执行任务状态复位"
        call = f"reset_task(needforkreset={str(fork_reset).lower()})"
    else:
        return None
    return {
        "source": "route",
        "title": title,
        "steps": [
            {
                "id": "route",
                "call": call,
                "label": label,
                "status": "running",
                "inserted": False,
                "note": None,
            }
        ],
    }
