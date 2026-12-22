"""动态解析货叉升降与前移量程（mm）。

优先级（由高到低）：
1. 车端实时 `fork_info`（`fork_down` / `fork_up` / `fork_max_dis`，来自 jarvis-g）；
2. 车端本地 `/usr/local/urobot/params/device/robot_adapter.json`（按 `params.json` 的
   `robot_sub_type` 或 `fork_info.sub_type` 查 `<车型>.fork_lift.forklift_minpos/maxpos`）；
3. `core.config.yaml` 中 `fork.min_pos / max_pos`（开发机/Mock 兜底）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_DEFAULT_ADAPTER_PATH = Path("/usr/local/urobot/params/device/robot_adapter.json")
_DEFAULT_PARAMS_PATH = Path("/usr/local/urobot/params/params.json")

_SUB_TYPE_MAP = {
    0: "A1500",
    1: "P1500",
    2: "R1500",
}

_cache: dict[str, tuple[float, Any]] = {}


def _read_json_cached(path: Path) -> dict | None:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    key = str(path)
    hit = _cache.get(key)
    if hit is not None and hit[0] == mtime:
        return hit[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    _cache[key] = (mtime, data)
    return data


def _resolve_sub_type(cfg: dict, fork_info: dict | None) -> str:
    fork_cfg = (cfg or {}).get("fork") or {}
    params_path = Path(str(fork_cfg.get("params_path") or _DEFAULT_PARAMS_PATH))
    params = _read_json_cached(params_path)
    if isinstance(params, dict):
        # 兼容顶层或 robot 节下的 robot_sub_type
        st = params.get("robot_sub_type")
        if not st and isinstance(params.get("robot"), dict):
            st = params["robot"].get("robot_sub_type")
        if isinstance(st, str) and st.strip():
            return st.strip()
    if isinstance(fork_info, dict):
        sub_code = fork_info.get("sub_type")
        if isinstance(sub_code, int) and sub_code in _SUB_TYPE_MAP:
            return _SUB_TYPE_MAP[sub_code]
    return ""


def read_adapter_fork_limits(cfg: dict, fork_info: dict | None = None) -> tuple[int, int] | None:
    """读取车端 robot_adapter.json 中对应车型的 (forklift_minpos, forklift_maxpos)。"""
    fork_cfg = (cfg or {}).get("fork") or {}
    adapter_path = Path(str(fork_cfg.get("adapter_path") or _DEFAULT_ADAPTER_PATH))
    adapter = _read_json_cached(adapter_path)
    if not isinstance(adapter, dict):
        return None
    sub_type = _resolve_sub_type(cfg, fork_info)
    if not sub_type:
        return None
    section = adapter.get(sub_type)
    if not isinstance(section, dict):
        return None
    lift = section.get("fork_lift")
    if not isinstance(lift, dict):
        return None
    lo = lift.get("forklift_minpos")
    hi = lift.get("forklift_maxpos")
    if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and not isinstance(lo, bool) and not isinstance(hi, bool):
        lo_i, hi_i = int(round(lo)), int(round(hi))
        if 0 <= lo_i < hi_i:
            return lo_i, hi_i
    return None


def resolve_fork_lift_limits(cfg: dict | None, fork_info: dict | None = None) -> tuple[int, int]:
    """返回生效的货叉升降量程 (min_mm, max_mm)。"""
    cfg = cfg or {}
    if isinstance(fork_info, dict):
        lo = fork_info.get("fork_down")
        hi = fork_info.get("fork_up")
        if (
            isinstance(lo, (int, float))
            and isinstance(hi, (int, float))
            and not isinstance(lo, bool)
            and not isinstance(hi, bool)
        ):
            lo_i, hi_i = int(round(lo)), int(round(hi))
            if hi_i > 0 and 0 <= lo_i < hi_i:
                return lo_i, hi_i

    from_file = read_adapter_fork_limits(cfg, fork_info)
    if from_file is not None:
        return from_file

    fork_cfg = cfg.get("fork") or {}
    lo_fb = int(fork_cfg.get("min_pos", 75))
    hi_fb = int(fork_cfg.get("max_pos", 210))
    return (lo_fb, hi_fb) if lo_fb < hi_fb else (75, 210)


def resolve_fork_extend_limits(cfg: dict | None, fork_info: dict | None = None) -> tuple[int, int]:
    """返回生效的货叉前移量程 (min_mm, max_mm)。"""
    cfg = cfg or {}
    console_cfg = cfg.get("console") or {}
    extend = ((console_cfg.get("fork") or {}).get("extend")) or console_cfg.get("forkExtend") or {}
    lo = int(extend.get("min", extend.get("min_pos", 0)))
    hi = int(extend.get("max", extend.get("max_pos", 640)))
    if isinstance(fork_info, dict):
        max_dis = fork_info.get("fork_max_dis")
        if isinstance(max_dis, (int, float)) and not isinstance(max_dis, bool) and max_dis > lo:
            hi = min(hi, int(round(max_dis))) if hi > lo else int(round(max_dis))
    return lo, hi


def clamp_get_pallet_heights(
    params: dict | None, cfg: dict | None = None, fork_info: dict | None = None
) -> dict:
    """填充 get_pallet 默认参数（对齐 R1500 实车值，可由 core.config.yaml 覆盖）并按车型实时 fork_down/fork_up 保护三个高度。"""
    out = dict(params or {})
    gp_cfg = (cfg or {}).get("get_pallet") or {}
    if out.get("get_pallet") is None:
        out["get_pallet"] = bool(gp_cfg.get("get_pallet", True))
    if out.get("stop_dis") is None:
        out["stop_dis"] = float(gp_cfg.get("stop_dis", 350.0))
    if out.get("need_extend") is None:
        out["need_extend"] = bool(gp_cfg.get("need_extend", True))

    lo, hi = resolve_fork_lift_limits(cfg, fork_info)
    # 若下发高度低于车型机械下限（如 R1500 fork_down=78mm），抬升至安全下限（lo+10mm）
    safe_floor = min(hi, lo + 10) if lo > 75 else lo

    def _safe_h(val, default_v: int) -> int:
        try:
            v = int(round(float(val))) if val is not None else default_v
        except (TypeError, ValueError):
            v = default_v
        if v < lo:
            return safe_floor
        return max(lo, min(hi, v))

    obs_def = int(gp_cfg.get("observe_height", 95))
    get_def = int(gp_cfg.get("get_pallet_height", 95))
    lift_def = int(gp_cfg.get("lift_height", 95))
    obs_h = _safe_h(out.get("observe_height"), obs_def)
    get_h = _safe_h(out.get("get_pallet_height"), get_def)
    lift_h = _safe_h(out.get("lift_height"), lift_def)
    if lift_h < get_h:
        lift_h = get_h
    out["observe_height"] = obs_h
    out["get_pallet_height"] = get_h
    out["lift_height"] = lift_h
    if out.get("post_lift") and out.get("post_lift_height") is not None:
        out["post_lift_height"] = _safe_h(out.get("post_lift_height"), get_h)
    return out
