"""TASK_* 任务参数 schema（步骤27）。

每个任务：
- route_cmd: jarvis route 节点 cmd（见 routes_builder）
- params: {参数名: {type, required, safety, default, ask}}
  - required+safety 且用户没说 → ParamDialogue 依次追问（ask 话术）
  - safety 但有默认（如 get_pallet.lift_height=90）→ 不追问，汇总确认时复述
  - 无 default 且 required → 缺参时 routes_builder 抛 ValueError（兜底）
- confirm: True → 参数齐后仍需汇总确认（confirm_task 话术）才执行；
  False → 参数齐直接执行（head/get_pallet/charge 现状，注释见 executor）
- utterance: 执行成功话术 key（utterances.zh-CN.json）

意图槽位名与 schema 参数名一致（rules.py / prompts.py 同步）。
drive 点动不入 schema（走 watchdog 现状不动）。
"""

TASK_SCHEMAS = {
    "TASK_HEAD": {
        "route_cmd": "head",
        "confirm": False,
        "params": {
            "angle": {
                "type": "number",
                "required": True,
                "safety": True,
                "ask": "请告诉我旋转角度，多少度",
            },
            "speed": {"type": "number", "required": False, "default": 30},
        },
        "utterance": "task_head",
    },
    "TASK_FOLLOW_BACK": {
        "route_cmd": "follow_back",
        "confirm": True,  # 起止点均为 safety：集齐后必须汇总确认
        "params": {
            "start_name": {
                "type": "name",
                "required": True,
                "safety": True,
                "ask": "请告诉我起点",
            },
            "target_name": {
                "type": "name",
                "required": True,
                "safety": True,
                "ask": "请告诉我终点",
            },
            "get_pallet": {"type": "bool", "required": False, "default": False},
        },
        "utterance": "task_follow_back",
    },
    "TASK_GET_PALLET": {
        "route_cmd": "get_pallet",
        "confirm": True,  # 语音下发：依次追问观察高度/取货高度/是否抬起(及抬升高度)/是否缩回，再汇总确认
        "params": {
            "get_pallet": {"type": "bool", "required": False, "default": True},
            "pallet_length": {"type": "number", "required": False, "default": 0.0},
            "stop_dis": {"type": "number", "required": False, "default": 350.0},
            "observe_height": {
                "type": "number",
                "unit": "mm",
                "required": False,
                "voice_required": True,
                "safety": True,
                "default": 95,
                "ask": "请告诉我观察高度，多少毫米",
            },
            "get_pallet_height": {
                "type": "number",
                "unit": "mm",
                "required": False,
                "voice_required": True,
                "safety": True,
                "default": 95,
                "ask": "请告诉我取货高度，多少毫米",
            },
            "post_lift": {
                "type": "bool",
                "required": False,
                "voice_required": True,
                "voice_only": True,
                "safety": True,
                "ask": "挡板触发后需要抬起货叉吗",
            },
            "post_lift_height": {
                "type": "number",
                "unit": "mm",
                "required": False,
                "voice_required": True,
                "voice_only": True,
                "safety": True,
                "when": ("post_lift", True),
                "ask": "请告诉我抬升到多少毫米",
            },
            "post_retract": {
                "type": "bool",
                "required": False,
                "voice_required": True,
                "voice_only": True,
                "safety": True,
                "ask": "叉齿需要缩回吗",
            },
            "lift_height": {
                "type": "number",
                "unit": "mm",
                "required": False,
                "default": 95,
            },
            "need_extend": {"type": "bool", "required": False, "default": True},
            "need_check": {"type": "bool", "required": False, "default": False},
            "pallet_x": {"type": "number", "required": False, "default": 0.0},
            "pallet_y": {"type": "number", "required": False, "default": 0.0},
            "need_scan_barcode": {"type": "bool", "required": False, "default": False},
        },
        "utterance": "task_get_pallet",
    },
    "TASK_CHARGE": {
        "route_cmd": "charge",
        "confirm": False,  # goal 默认 auto（不追问），直接执行
        "params": {
            "goal": {"type": "name", "required": False, "default": "auto"},
            "side": {"type": "number", "required": False, "default": 0},
            "angle": {"type": "number", "required": False, "default": 5},
            "waitTime": {"type": "number", "required": False, "default": 10},
        },
        "utterance": "task_charge",
    },
    "TASK_RESET": {
        "route_cmd": "reset_task",
        "confirm": False,
        "params": {
            "needforkreset": {"type": "bool", "required": False, "default": False},
        },
        "utterance": "task_reset",
    },
}


def summary_for(intent: str, params: dict) -> str:
    """汇总确认文本（confirm_task 的 {summary}）。"""
    if intent == "TASK_HEAD":
        return f"原地转{params.get('angle')}度"
    if intent == "TASK_FOLLOW_BACK":
        s = f"从{params.get('start_name')}到{params.get('target_name')}"
        if params.get("get_pallet"):
            s += "并取货"
        return s
    if intent == "TASK_GET_PALLET":
        s = (
            f"栈板识别取货（观察高度{params.get('observe_height')}毫米，"
            f"取货高度{params.get('get_pallet_height')}毫米）"
        )
        post = []
        if params.get("post_lift") and params.get("post_lift_height") is not None:
            post.append(f"抬升货叉到{params.get('post_lift_height')}毫米")
        if params.get("post_retract"):
            post.append("缩回货叉")
        if post:
            s += "，完成后" + "并".join(post)
        return s
    if intent == "TASK_CHARGE":
        g = params.get("goal")
        g_zh = "最近充电桩" if not g or g == "auto" else g
        return f"前往{g_zh}充电"
    if intent == "TASK_RESET":
        return "任务复位并复位货叉" if params.get("needforkreset") else "任务复位"
    return intent


def utterance_params_for(intent: str, params: dict) -> dict:
    """执行话术模板参数。"""
    if intent == "TASK_HEAD":
        return {"n": params.get("angle")}
    if intent == "TASK_FOLLOW_BACK":
        return {"start": params.get("start_name"), "goal": params.get("target_name")}
    if intent == "TASK_CHARGE":
        g = params.get("goal")
        return {"goal": "最近充电桩" if not g or g == "auto" else g}
    return {}
