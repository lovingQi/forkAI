"""口语站点名 → 地图 PathPoint 名。

地图点常见为 p1/p4（小写、不带「点」）。口语「P1点」若原样下发，真车对不上会空跑。
解析时剥尾部「点/站点」；下发前再按 /api/map 的 PathPoint 做大小写不敏感匹配。
无地图时：纯 ASCII 站名（P1、A）改小写。
"""
from __future__ import annotations

import re

_ASCII_STATION = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
_STATION_KEYS = ("start_name", "target_name", "goal", "goal_name")
_STANDBY_SPOKEN_RE = re.compile(
    r"^(?:待机(?:点|位|站点|站|区)?|停靠(?:点|位|区)?|休息(?:点|位|区)?|standby)$",
    re.IGNORECASE,
)
_STANDBY_MAP_ALIASES = ("待机点", "待机位", "待机", "待机区", "standby")


def strip_spoken_station_suffix(name: str) -> str:
    s = str(name or "").strip()
    if not s:
        return s
    if s.endswith("站点") and len(s) > 2:
        return s[:-2]
    if s.endswith("点") and len(s) > 1:
        return s[:-1]
    return s


def _variants(name: str) -> list[str]:
    raw = str(name or "").strip()
    if not raw:
        return []
    out: list[str] = []
    for v in (raw, strip_spoken_station_suffix(raw)):
        if v and v not in out:
            out.append(v)
    return out


def extract_path_point_names(payload) -> list[str]:
    """从 Jarvis GET /api/map JSON 取 PathPoint.name。结构因车型略有差异。"""
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, dict):
        data = payload
    names: list[str] = []

    def _add(n) -> None:
        if n is None:
            return
        s = str(n).strip()
        if s and s not in names:
            names.append(s)

    objs = data.get("Objs") or data.get("objs")
    if isinstance(objs, dict):
        pts = objs.get("PathPoint") or objs.get("pathPoint") or []
        if isinstance(pts, list):
            for p in pts:
                if isinstance(p, dict):
                    _add(p.get("name"))

    path_points = data.get("path_points") or payload.get("path_points")
    if isinstance(path_points, dict):
        points = path_points.get("points") or []
        if isinstance(points, list):
            for p in points:
                if isinstance(p, dict):
                    _add(p.get("name") or p.get("id"))
                elif isinstance(p, str):
                    _add(p)
    return names


def extract_path_point_poses(payload) -> dict:
    """从 Jarvis GET /api/map JSON 取 PathPoint 坐标：{名称: (x_mm, y_mm, yaw_deg)}。

    UMCL 的 pose 为字符串 "x y yaw"（毫米、度）；解析失败的点跳过。
    """
    if not isinstance(payload, dict):
        return {}
    data = payload.get("data")
    if not isinstance(data, dict):
        data = payload
    objs = data.get("Objs") or data.get("objs")
    if not isinstance(objs, dict):
        return {}
    pts = objs.get("PathPoint") or objs.get("pathPoint") or []
    out: dict = {}
    if not isinstance(pts, list):
        return out
    for p in pts:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()
        parts = str(p.get("pose") or "").split()
        if not name or len(parts) < 2:
            continue
        try:
            x, y = float(parts[0]), float(parts[1])
            yaw = float(parts[2]) if len(parts) > 2 else 0.0
        except ValueError:
            continue
        out[name] = (x, y, yaw)
    return out


def extract_dock_names(payload) -> list[str]:
    """从 Jarvis GET /api/map JSON 取 Dock.name（JModeFltCharge 读取的充电点对象）。"""
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, dict):
        data = payload
    objs = data.get("Objs") or data.get("objs")
    if not isinstance(objs, dict):
        return []
    docks = objs.get("Dock") or objs.get("dock") or []
    if not isinstance(docks, list):
        return []
    names: list[str] = []
    for item in docks:
        if isinstance(item, dict):
            n = str(item.get("name") or "").strip()
            if n and n not in names:
                names.append(n)
    return names


def _dock_variants(name: str) -> list[str]:
    raw = str(name or "").strip()
    if not raw:
        return []
    out: list[str] = [raw]
    for suffix in ("充电桩", "充电站", "站点", "点"):
        if raw.endswith(suffix) and len(raw) > len(suffix):
            trimmed = raw[: -len(suffix)].strip()
            if trimmed and trimmed not in out:
                out.append(trimmed)
    return out


def find_dock_name(name: str, dock_names: list[str] | None) -> str | None:
    """严格按地图 Dock 列表匹配口语充电桩名（精确优先，其次忽略大小写与尾部后缀）。未命中返回 None。"""
    raw = str(name or "").strip()
    if not raw or not dock_names:
        return None
    variants = _dock_variants(raw)
    exact = {n: n for n in dock_names if n}
    folded = {n.casefold(): n for n in dock_names if n}
    for v in variants:
        if v in exact:
            return exact[v]
    for v in variants:
        hit = folded.get(v.casefold())
        if hit:
            return hit
    return None


def find_path_point_name(
    name: str,
    map_names: list[str] | None,
    aliases: dict[str, list[str]] | None = None,
) -> str | None:
    """严格按地图 PathPoint 列表（及可选点位别名表）匹配口语站名。未命中返回 None。"""
    raw = str(name or "").strip()
    if not raw or not map_names:
        return None
    variants = _variants(raw)
    exact = {n: n for n in map_names if n}
    folded = {n.casefold(): n for n in map_names if n}
    for v in variants:
        if v in exact:
            return exact[v]
    for v in variants:
        hit = folded.get(v.casefold())
        if hit:
            return hit
    stripped_hits: dict[str, list[str]] = {}
    for n in map_names:
        if not n:
            continue
        key = strip_spoken_station_suffix(n).casefold()
        stripped_hits.setdefault(key, []).append(n)
    for v in variants:
        cands = stripped_hits.get(v.casefold()) or []
        if len(cands) == 1:
            return cands[0]

    # 按点位别名表匹配（仅映射到当前地图实际存在的 PathPoint）
    if isinstance(aliases, dict) and aliases:
        alias_exact: dict[str, str] = {}
        alias_folded: dict[str, list[str]] = {}
        alias_stripped: dict[str, list[str]] = {}
        for pt_key, pt_aliases in aliases.items():
            canonical_pt = exact.get(pt_key) or folded.get(str(pt_key or "").casefold())
            if not canonical_pt or not isinstance(pt_aliases, list):
                continue
            for a in pt_aliases:
                clean_a = str(a or "").strip()
                if not clean_a:
                    continue
                alias_exact.setdefault(clean_a, canonical_pt)
                fl = clean_a.casefold()
                if canonical_pt not in alias_folded.setdefault(fl, []):
                    alias_folded[fl].append(canonical_pt)
                sk = strip_spoken_station_suffix(clean_a).casefold()
                if sk and canonical_pt not in alias_stripped.setdefault(sk, []):
                    alias_stripped[sk].append(canonical_pt)

        for v in variants:
            if v in alias_exact:
                return alias_exact[v]
        for v in variants:
            cands = alias_folded.get(v.casefold()) or []
            if len(cands) == 1:
                return cands[0]
        for v in variants:
            cands = alias_stripped.get(v.casefold()) or []
            if len(cands) == 1:
                return cands[0]
    return None


def is_standby_spoken(name: str) -> bool:
    """判断口语目标名是否为「待机点/待机/standby」等待机点表达。"""
    raw = str(name or "").strip()
    return bool(raw and _STANDBY_SPOKEN_RE.fullmatch(raw))


def resolve_goal_point_name(
    name: str,
    map_names: list[str] | None,
    standby_point: str = "",
    aliases: dict[str, list[str]] | None = None,
) -> str | None:
    """解析导航目标点名：优先按地图正式名与别名严格匹配；若口语为待机点表达，支持配置别名与常见待机点名兜底。"""
    hit = find_path_point_name(name, map_names, aliases=aliases)
    if hit:
        return hit
    if is_standby_spoken(name):
        cfg_sb = str(standby_point or "").strip()
        if cfg_sb:
            hit = find_path_point_name(cfg_sb, map_names, aliases=aliases)
            if hit:
                return hit
        for alias in _STANDBY_MAP_ALIASES:
            hit = find_path_point_name(alias, map_names, aliases=aliases)
            if hit:
                return hit
    return None


def resolve_station_name(
    name: str,
    map_names: list[str] | None = None,
    aliases: dict[str, list[str]] | None = None,
) -> str:
    """把口语站名收成地图名。匹配失败时：待机点口语词原样保留，其余返回剥后缀后的启发式结果。"""
    raw = str(name or "").strip()
    if not raw:
        return raw
    hit = find_path_point_name(raw, map_names, aliases=aliases)
    if hit:
        return hit
    if is_standby_spoken(raw):
        return raw
    variants = _variants(raw)
    bare = variants[-1] if variants else raw
    if _ASCII_STATION.fullmatch(bare):
        return bare.lower()
    return bare


def resolve_station_fields(params: dict, map_names: list[str] | None = None) -> dict:
    """复制 params，对起止点/goal（非 auto）做站点归一。不改入参。"""
    out = dict(params or {})
    for key in _STATION_KEYS:
        v = out.get(key)
        if v is None or v == "" or v == "auto":
            continue
        out[key] = resolve_station_name(str(v), map_names)
    return out
