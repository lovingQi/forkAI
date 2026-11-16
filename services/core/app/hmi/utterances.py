"""车载屏可修改的话术白名单与校验。默认文本仍在 utterances.zh-CN.json。"""
import re

from ..speak import TEMPLATES

_EXACT = {
    "flow_started",
    "flow_paused",
    "flow_resumed",
    "flow_cancelled",
    "flow_low_battery",
    "alarm_estop_exit",
    "goto",
    "dock",
    "idle",
}

_SCENES = {
    "task_head": "原地旋转",
    "task_follow_back": "点到点",
    "task_get_pallet": "取栈板",
    "task_charge": "自动充电",
    "confirm_task": "任务确认",
    "timeout_cancel": "确认超时",
    "flow_started": "任务流开始",
    "flow_paused": "任务流暂停",
    "flow_resumed": "任务流继续",
    "flow_cancelled": "任务流取消",
    "flow_low_battery": "低电量暂停",
    "alarm_estop_exit": "急停退出",
    "goto": "前往点位",
    "dock": "回充",
    "idle": "空闲",
}

_PLACEHOLDER = re.compile(r"\{[A-Za-z0-9_]+\}")


def editable_keys() -> list[str]:
    keys = [k for k in TEMPLATES if k.startswith("task_") or k in _EXACT]
    return sorted(keys)


def scene_of(key: str) -> str:
    return _SCENES.get(key, "")


def validate_override(key: str, text: str) -> str | None:
    """返回错误码，通过返回 None。"""
    if key not in editable_keys():
        return "not_editable"
    if not isinstance(text, str) or not 1 <= len(text) <= 80:
        return "invalid_text"
    default = TEMPLATES.get(key, "")
    if set(_PLACEHOLDER.findall(text)) != set(_PLACEHOLDER.findall(default)):
        return "placeholder_mismatch"
    return None
