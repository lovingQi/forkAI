"""车端手自动模式解析与前校验辅助。

真车口径（jarvis-fork）：
- 新版 JWebService::AppendForkInfo 导出 fork_info.auto_mode（bool，true=自动 / false=手动），
  单一真相源为 mRobot->Get("robot_control_mode")["IsAutoMode"]。
- 老版车端未导出 fork_info.auto_mode 时，按叉车机型兜底读取 state.input[22]：
  RobotRosForklift::SetInfo 映射 CtlMode = msg->input & (1 << 22)，
  input[22] == 0 为自动，input[22] == 1 为手动。
- 无法判定（离线或非叉车无字段）时返回 None，避免误拦截。
"""

MANUAL_MODE_ERROR = "manual_mode"
MANUAL_MODE_MESSAGE = "当前处于手动模式，请切回自动模式后再下发指令"
CTL_MODE_INPUT_BIT = 22


def resolve_auto_mode(state: dict | None) -> bool | None:
    """返回 True=自动模式，False=手动模式，None=未知。"""
    if not isinstance(state, dict):
        return None
    fork_info = state.get("fork_info")
    if isinstance(fork_info, dict):
        val = fork_info.get("auto_mode")
        if isinstance(val, bool):
            return val
    robot_type = str(state.get("robot_type") or "").lower()
    is_forklift = (
        ("flt" in robot_type)
        or ("fork" in robot_type)
        or (isinstance(fork_info, dict) and bool(fork_info))
    )
    inp = state.get("input")
    if is_forklift and isinstance(inp, (list, tuple)) and len(inp) > CTL_MODE_INPUT_BIT:
        bit = inp[CTL_MODE_INPUT_BIT]
        if isinstance(bit, bool):
            return not bit
        if isinstance(bit, (int, float)):
            return int(bit) == 0
    return None


def is_manual_mode(state: dict | None) -> bool:
    return resolve_auto_mode(state) is False


async def check_manual_mode(jarvis, *, max_age_s: float = 0.0) -> bool:
    """查询车端最新状态并判断是否处于手动模式；车端不可达时返回 False（交由后续正常报离线）。"""
    if jarvis is None:
        return False
    try:
        if max_age_s > 0.0:
            try:
                state = await jarvis.get_state(max_age_s=max_age_s)
            except TypeError:
                state = await jarvis.get_state()
        else:
            state = await jarvis.get_state()
    except Exception:
        return False
    return is_manual_mode(state)
