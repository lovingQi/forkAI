"""统一车端错误码与任务失败归因知识库。

- 单一真相源：config/fault_catalog.zh-CN.json（对齐《自研叉车实施文档》§6.1 + ucore + FORKAI_*）
- 供 FlowEngine、IntentExecutor（QUERY_ALARM_EXPLAIN）与 /api/hmi/fault-catalog 共用。
"""
import json
from functools import lru_cache
from pathlib import Path

from .config import CORE_ROOT
from .jarvis.auto_mode import is_manual_mode

_CATALOG_PATH = CORE_ROOT / "config" / "fault_catalog.zh-CN.json"

_OBSTACLE_ZH = {
    "front": "车头前方遇阻",
    "back": "货叉后方遇阻",
    "left": "车身左侧遇阻",
    "right": "车身右侧遇阻",
    "side": "车身侧向遇阻",
}

_SEVERITY_ORDER = {"fatal": 0, "error": 1, "warn": 2}


@lru_cache(maxsize=1)
def get_catalog() -> dict:
    try:
        data = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def reload_catalog() -> dict:
    get_catalog.cache_clear()
    return get_catalog()


def describe_code(
    code: str,
    detail: str = "",
    source: str = "runtime",
    ts: str = "",
    level: int | None = None,
) -> dict:
    """将车端或引擎错误码补全为面向现场售后的中文结构。"""
    norm = str(code or "").strip()
    cat = get_catalog()
    entry = cat.get(norm)
    if entry is None and "-" in norm:
        entry = cat.get(norm.rsplit("-", 1)[0])
    if isinstance(entry, dict):
        title = str(entry.get("title") or norm or "未知故障")
        category = str(entry.get("category") or "系统")
        severity = str(entry.get("severity") or ("fatal" if (level or 1) >= 2 else "error"))
        suggestion = str(entry.get("suggestion") or "请检查车体状态或联系售后支持")
    else:
        clean_detail = str(detail or "").strip()
        title = clean_detail or (f"车端故障 {norm}" if norm else "未知故障")
        if source == "driver":
            category = "底层驱动"
            suggestion = "记录底层错误码与状态信息，排查驱动器后复位，必要时联系售后支持"
        else:
            category = "底层硬件" if source == "ucore" else ("任务引擎" if source == "forkai" else "系统")
            suggestion = "请记录错误码并检查车体与传感器连接，必要时联系售后支持"
        severity = "fatal" if (level or 1) >= 2 else "error"
    return {
        "code": norm or "UNKNOWN",
        "title": title,
        "category": category,
        "severity": severity,
        "detail": str(detail or "").strip(),
        "suggestion": suggestion,
        "source": source or "runtime",
        "ts": str(ts or "").strip(),
    }


def extract_faults(state: dict | None) -> dict:
    """从 jarvis /api/state 安全提取 faults 字段；老车端无 faults 时返回空结构。"""
    if not isinstance(state, dict):
        return {"known": False, "active": [], "task_error": None, "last_route_result": None}
    raw = state.get("faults")
    if not isinstance(raw, dict):
        return {"known": False, "active": [], "task_error": None, "last_route_result": None}
    active = []
    for item in raw.get("active") or []:
        if isinstance(item, dict) and item.get("code"):
            active.append(item)
    te = raw.get("task_error")
    task_error = te if isinstance(te, dict) and te.get("code") else None
    lr = raw.get("last_route_result")
    last_route = lr if isinstance(lr, dict) and lr.get("routes") else None
    return {
        "known": True,
        "active": active,
        "task_error": task_error,
        "last_route_result": last_route,
    }


def _rank_active(item: dict) -> tuple:
    code = str(item.get("code") or "")
    info = describe_code(code, item.get("detail") or "", item.get("source") or "runtime", level=item.get("level"))
    # ERROR0900（遇障）已有四向视觉与专属语音，排在硬件/传感器故障之后
    is_obs = 1 if code == "ERROR0900" else 0
    return (is_obs, _SEVERITY_ORDER.get(info["severity"], 2), code)


def summarize_alarm_text(state: dict | None, alarm_map: dict[str, str]) -> str:
    """为 QUERY_ALARM / QUERY_STATUS 生成与活跃故障一致的中文告警摘要。"""
    st = state if isinstance(state, dict) else {}
    alarm = str(st.get("alarm") or "normal")
    if alarm == "estop":
        return alarm_map.get("estop", "急停")
    faults = extract_faults(st)
    non_obs_active = [x for x in faults["active"] if str(x.get("code") or "") != "ERROR0900"]
    if non_obs_active:
        top = sorted(non_obs_active, key=_rank_active)[0]
        info = describe_code(
            str(top.get("code") or ""),
            str(top.get("detail") or ""),
            str(top.get("source") or "runtime"),
            level=top.get("level"),
        )
        return f"故障，{info['title']}"
    return alarm_map.get(alarm, alarm)


def explain_current_faults(
    state: dict | None, last_failure: dict | None = None, failure_acked: bool = False
) -> str:
    """生成 QUERY_ALARM_EXPLAIN（“怎么了/报什么错”）的自然中文答复。"""
    st = state if isinstance(state, dict) else {}
    alarm = str(st.get("alarm") or "normal")
    truck_state = str(st.get("truck_state") or "")
    faults = extract_faults(st)

    if alarm == "estop":
        return "检测到急停触发，请确认现场安全后旋出物理急停按钮并按复位键恢复"

    non_obs_active = [x for x in faults["active"] if str(x.get("code") or "") != "ERROR0900"]
    if non_obs_active:
        ordered = sorted(non_obs_active, key=_rank_active)
        top = ordered[0]
        info = describe_code(
            str(top.get("code") or ""),
            str(top.get("detail") or ""),
            str(top.get("source") or "runtime"),
            level=top.get("level"),
        )
        more = f"，另有 {len(ordered) - 1} 项故障请在屏幕上查看" if len(ordered) > 1 else ""
        return f"当前车辆故障：{info['title']}（{info['code']}），建议{info['suggestion']}{more}"

    if alarm == "lost":
        return "定位丢失，建议核对地图后在后台执行重定位"

    if alarm == "stuck":
        dir_text = _OBSTACLE_ZH.get(truck_state, "周围路径被阻挡")
        return f"车辆安全避障触发，{dir_text}，请清除障碍物"

    if faults["task_error"]:
        te = faults["task_error"]
        info = describe_code(str(te.get("code") or ""), str(te.get("detail") or ""), "task", level=te.get("level"))
        return f"最近任务报错：{info['title']}（{info['code']}），建议{info['suggestion']}"

    if not failure_acked and isinstance(last_failure, dict) and last_failure.get("code"):
        title = last_failure.get("title") or last_failure.get("code")
        sug = last_failure.get("suggestion") or "请查看屏幕详情"
        return f"上一次任务失败：{title}（{last_failure['code']}），建议{sug}"

    if alarm and alarm != "normal":
        return f"当前告警：{alarm}，请检查车体状态"

    if is_manual_mode(st):
        return "当前车辆处于手动模式，无法执行自动任务，请将车身开关切回自动模式"

    return "当前没有告警，车辆正常"
