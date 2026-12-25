"""地图点位取/放货工艺配置旁路存储（不修改车端原地图 JSON）。

存储位置：默认 services/core/data/map_profiles/<safe_key>.json（可通过 maps.pointProfilesDir 覆盖）。
兼容 2D 单文件（<name>.json）与 3D 运行地图包（<asset-id>/project.json）。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from pathlib import Path
from typing import Any

from ..config import CORE_ROOT, now_ms
from ..jarvis.station_names import strip_spoken_station_suffix

_COMPAT_3D_MAP_PREFIX = "__3d_map_2d__"
_ASSET_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,96}$")
_VALID_PICK_MODES = {"blind", "vision"}
_MAX_ALIASES_PER_POINT = 10
_MAX_ALIAS_LEN = 40
_ALIAS_SPLIT_RE = re.compile(r"[,，、;；\n]+")


class PointProfileError(Exception):
    def __init__(self, code: str, message: str = "", status: int = 422):
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.status = status


def canonical_map_key(raw: str) -> str:
    """将 2D/3D 地图名或 3D 兼容镜像名规范为统一键（<name>.json 或 <asset-id>/project.json）。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low.startswith(_COMPAT_3D_MAP_PREFIX) and low.endswith(".json"):
        asset_id = s[len(_COMPAT_3D_MAP_PREFIX):-5]
        if asset_id and _ASSET_ID_RE.fullmatch(asset_id):
            return f"{asset_id}/project.json"
    return s


def _safe_profile_filename(canonical_key: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", canonical_key).strip("._") or "map"
    if len(slug) > 48:
        slug = slug[:48].rstrip("._") or "map"
    digest = hashlib.sha256(canonical_key.encode("utf-8")).hexdigest()[:12]
    return f"{slug}_{digest}.json"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    tmp = path.parent / f".{path.name}.tmp.{os.getpid()}"
    try:
        with open(tmp, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _parse_optional_nonneg_int(raw: Any, field_label: str, point_name: str) -> int | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        raise PointProfileError("invalid_number", f"点位 {point_name} 的{field_label}必须是有效数字", 422)
    try:
        v = float(raw)
    except (TypeError, ValueError) as exc:
        raise PointProfileError("invalid_number", f"点位 {point_name} 的{field_label}必须是有效数字", 422) from exc
    if not math.isfinite(v) or v < 0:
        raise PointProfileError("invalid_number", f"点位 {point_name} 的{field_label}不能为负数", 422)
    return int(round(v))


def _match_point_ci(name: str, valid_names: list[str] | None) -> str | None:
    if not valid_names:
        return name
    for cand in valid_names:
        if cand == name:
            return cand
    low = name.lower()
    for cand in valid_names:
        if cand.lower() == low:
            return cand
    return None


def _default_pick() -> dict[str, Any]:
    return {
        "enabled": False,
        "mode": "blind",
        "approach_point": None,
        "observe_height": None,
        "entry_height": None,
        "extend_pos": None,
        "post_lift_height": None,
    }


def _default_place() -> dict[str, Any]:
    return {
        "enabled": False,
        "approach_point": None,
        "pre_drop_height": None,
        "extend_pos": None,
        "drop_height": None,
    }


def _parse_aliases(raw: Any, point_name: str) -> list[str]:
    if raw is None or raw == "":
        return []
    if isinstance(raw, str):
        items = [s.strip() for s in _ALIAS_SPLIT_RE.split(raw) if s.strip()]
    elif isinstance(raw, list):
        items = []
        for item in raw:
            if not isinstance(item, str):
                raise PointProfileError("invalid_alias", f"点位 {point_name} 的别名必须是字符串", 422)
            s = item.strip()
            if s:
                items.append(s)
    else:
        raise PointProfileError("invalid_alias", f"点位 {point_name} 的 aliases 必须是字符串数组", 422)

    out: list[str] = []
    seen_norm: set[str] = set()
    for a in items:
        if len(a) > _MAX_ALIAS_LEN:
            raise PointProfileError(
                "invalid_alias",
                f"点位 {point_name} 的别名「{a[:12]}…」过长（最多 {_MAX_ALIAS_LEN} 个字符）",
                422,
            )
        norm_k = strip_spoken_station_suffix(a).casefold()
        if not norm_k:
            continue
        if norm_k in seen_norm:
            continue
        seen_norm.add(norm_k)
        out.append(a)
    if len(out) > _MAX_ALIASES_PER_POINT:
        raise PointProfileError(
            "invalid_alias",
            f"点位 {point_name} 最多配置 {_MAX_ALIASES_PER_POINT} 个别名",
            422,
        )
    return out


def validate_point_profiles(
    points_raw: Any,
    *,
    valid_point_names: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """校验并规范化点位别名与取/放货工艺配置字典。"""
    if points_raw is None:
        return {}
    if not isinstance(points_raw, dict):
        raise PointProfileError("invalid_payload", "points 必须是对象映射", 422)

    cleaned: dict[str, dict[str, Any]] = {}
    seen_lower: dict[str, str] = {}
    seen_alias_norm: dict[str, str] = {}

    # 建立地图正式点名索引，防止别名与其他正式点名冲突
    official_by_norm: dict[str, str] = {}
    if valid_point_names:
        for vp in valid_point_names:
            s = str(vp or "").strip()
            if not s:
                continue
            official_by_norm.setdefault(s.casefold(), s)
            official_by_norm.setdefault(strip_spoken_station_suffix(s).casefold(), s)

    for raw_pt, raw_cfg in points_raw.items():
        pt = str(raw_pt or "").strip()
        if not pt:
            raise PointProfileError("invalid_point_name", "点位名称不能为空", 422)
        if not isinstance(raw_cfg, dict):
            raise PointProfileError("invalid_point_config", f"点位 {pt} 的配置必须是对象", 422)

        aliases = _parse_aliases(raw_cfg.get("aliases"), pt)
        pick_raw = raw_cfg.get("pick") if isinstance(raw_cfg.get("pick"), dict) else {}
        place_raw = raw_cfg.get("place") if isinstance(raw_cfg.get("place"), dict) else {}
        pick_enabled = bool(pick_raw.get("enabled", False))
        place_enabled = bool(place_raw.get("enabled", False))

        if not aliases and not pick_enabled and not place_enabled:
            continue

        canonical_pt = _match_point_ci(pt, valid_point_names)
        if canonical_pt is None:
            raise PointProfileError("point_not_found", f"点位 {pt} 不存在于当前地图的 PathPoint 中", 422)

        low_pt = canonical_pt.lower()
        if low_pt in seen_lower:
            raise PointProfileError("duplicate_point", f"存在重复点位配置：{canonical_pt}", 422)
        seen_lower[low_pt] = canonical_pt

        # ---- 校验别名全图唯一且不与其他点位正式名冲突 ----
        for alias in aliases:
            for key_norm in {alias.casefold(), strip_spoken_station_suffix(alias).casefold()}:
                if not key_norm:
                    continue
                other_official = official_by_norm.get(key_norm)
                if other_official and other_official.lower() != low_pt:
                    raise PointProfileError(
                        "alias_conflict",
                        f"点位 {canonical_pt} 的别名「{alias}」与地图点位 {other_official} 冲突",
                        422,
                    )
                prev_owner = seen_alias_norm.get(key_norm)
                if prev_owner and prev_owner.lower() != low_pt:
                    raise PointProfileError(
                        "alias_conflict",
                        f"点位 {canonical_pt} 的别名「{alias}」与点位 {prev_owner} 的别名冲突",
                        422,
                    )
                seen_alias_norm[key_norm] = canonical_pt

        # ---- 校验取货工艺 ----
        if pick_enabled:
            mode = str(pick_raw.get("mode") or "").strip().lower()
            if mode not in _VALID_PICK_MODES:
                raise PointProfileError(
                    "invalid_pick_mode",
                    f"点位 {canonical_pt} 的取货方式必须是盲叉(blind)或栈板识别(vision)",
                    422,
                )
            raw_ap = str(pick_raw.get("approach_point") or "").strip()
            approach_point: str | None = raw_ap or None
            observe_height = _parse_optional_nonneg_int(pick_raw.get("observe_height"), "观察高度", canonical_pt)
            entry_height = _parse_optional_nonneg_int(pick_raw.get("entry_height"), "入叉高度", canonical_pt)
            extend_pos = _parse_optional_nonneg_int(pick_raw.get("extend_pos"), "取货伸出距离", canonical_pt)
            post_lift_height = _parse_optional_nonneg_int(pick_raw.get("post_lift_height"), "取后抬升高度", canonical_pt)

            if entry_height is None:
                raise PointProfileError("missing_entry_height", f"点位 {canonical_pt} 开启取货时必须配置入叉高度", 422)
            if post_lift_height is None:
                raise PointProfileError("missing_post_lift_height", f"点位 {canonical_pt} 开启取货时必须配置取后抬升高度", 422)
            if post_lift_height < entry_height:
                raise PointProfileError(
                    "invalid_height_order",
                    f"点位 {canonical_pt} 取后抬升高度({post_lift_height}毫米)不能低于入叉高度({entry_height}毫米)",
                    422,
                )

            if not approach_point:
                mode_zh = "盲叉取货" if mode == "blind" else "栈板识别取货"
                raise PointProfileError("missing_approach_point", f"点位 {canonical_pt} {mode_zh}必须配置前置点", 422)
            matched_ap = _match_point_ci(approach_point, valid_point_names)
            if matched_ap is None:
                raise PointProfileError(
                    "approach_point_not_found",
                    f"点位 {canonical_pt} 的取货前置点 {approach_point} 不存在于当前地图中",
                    422,
                )
            if matched_ap.lower() == low_pt:
                raise PointProfileError(
                    "invalid_approach_point",
                    f"点位 {canonical_pt} 的取货前置点不能与目标点自身相同",
                    422,
                )
            approach_point = matched_ap

            if mode == "blind":
                observe_height = None
            else:
                if observe_height is None:
                    raise PointProfileError(
                        "missing_observe_height",
                        f"点位 {canonical_pt} 栈板识别取货必须配置观察高度",
                        422,
                    )

            pick_clean = {
                "enabled": True,
                "mode": mode,
                "approach_point": approach_point,
                "observe_height": observe_height,
                "entry_height": entry_height,
                "extend_pos": extend_pos,
                "post_lift_height": post_lift_height,
            }
        else:
            pick_clean = _default_pick()

        # ---- 校验放货工艺 ----
        if place_enabled:
            raw_ap = str(place_raw.get("approach_point") or "").strip()
            place_ap: str | None = raw_ap or None
            pre_drop_height = _parse_optional_nonneg_int(place_raw.get("pre_drop_height"), "放货前对位高度", canonical_pt)
            place_extend_pos = _parse_optional_nonneg_int(place_raw.get("extend_pos"), "放货伸出距离", canonical_pt)
            drop_height = _parse_optional_nonneg_int(place_raw.get("drop_height"), "放货高度", canonical_pt)

            if pre_drop_height is None:
                raise PointProfileError(
                    "missing_pre_drop_height",
                    f"点位 {canonical_pt} 开启放货时必须配置放货前对位高度",
                    422,
                )
            if drop_height is None:
                raise PointProfileError("missing_drop_height", f"点位 {canonical_pt} 开启放货时必须配置放货高度", 422)
            if pre_drop_height < drop_height:
                raise PointProfileError(
                    "invalid_height_order",
                    f"点位 {canonical_pt} 放货前对位高度({pre_drop_height}毫米)不能低于放货高度({drop_height}毫米)",
                    422,
                )
            if not place_ap:
                raise PointProfileError("missing_approach_point", f"点位 {canonical_pt} 开启放货时必须配置前置点", 422)
            matched_ap = _match_point_ci(place_ap, valid_point_names)
            if matched_ap is None:
                raise PointProfileError(
                    "approach_point_not_found",
                    f"点位 {canonical_pt} 的放货前置点 {place_ap} 不存在于当前地图中",
                    422,
                )
            if matched_ap.lower() == low_pt:
                raise PointProfileError(
                    "invalid_approach_point",
                    f"点位 {canonical_pt} 的放货前置点不能与目标点自身相同",
                    422,
                )
            place_ap = matched_ap

            place_clean = {
                "enabled": True,
                "approach_point": place_ap,
                "pre_drop_height": pre_drop_height,
                "extend_pos": place_extend_pos,
                "drop_height": drop_height,
            }
        else:
            place_clean = _default_place()

        cleaned[canonical_pt] = {"aliases": aliases, "pick": pick_clean, "place": place_clean}

    return cleaned


class PointProfileStore:
    """线程安全的地图点位工艺旁路存储。"""

    def __init__(self, base_dir: Path | None = None, cfg: dict[str, Any] | None = None):
        if base_dir is not None:
            self._dir = Path(base_dir)
        else:
            maps_cfg = (cfg or {}).get("maps") or {}
            raw = str(maps_cfg.get("pointProfilesDir") or "").strip()
            if raw:
                p = Path(raw)
                self._dir = p if p.is_absolute() else (CORE_ROOT / p)
            else:
                self._dir = CORE_ROOT / "data" / "map_profiles"
        self._lock = threading.Lock()

    @property
    def root(self) -> Path:
        return self._dir

    def _path_for(self, map_entry: str) -> tuple[str, Path]:
        key = canonical_map_key(map_entry)
        if not key:
            raise PointProfileError("invalid_map_name", "地图名称不能为空", 400)
        return key, self._dir / _safe_profile_filename(key)

    def get(self, map_entry: str) -> dict[str, Any]:
        key, path = self._path_for(map_entry)
        with self._lock:
            if not path.is_file():
                return {"version": 1, "mapName": key, "updatedAtMs": 0, "points": {}}
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return {"version": 1, "mapName": key, "updatedAtMs": 0, "points": {}}
        if not isinstance(doc, dict):
            return {"version": 1, "mapName": key, "updatedAtMs": 0, "points": {}}
        pts = doc.get("points")
        return {
            "version": int(doc.get("version") or 1),
            "mapName": str(doc.get("mapName") or key),
            "updatedAtMs": int(doc.get("updatedAtMs") or 0),
            "points": pts if isinstance(pts, dict) else {},
        }

    def save(
        self,
        map_entry: str,
        points_raw: Any,
        *,
        valid_point_names: list[str] | None = None,
    ) -> dict[str, Any]:
        key, path = self._path_for(map_entry)
        cleaned = validate_point_profiles(points_raw, valid_point_names=valid_point_names)
        payload = {
            "version": 1,
            "mapName": key,
            "updatedAtMs": now_ms(),
            "points": cleaned,
        }
        with self._lock:
            _atomic_write_json(path, payload)
        return payload

    def copy(self, src_map_entry: str, dst_map_entry: str) -> bool:
        src_key, src_path = self._path_for(src_map_entry)
        dst_key, dst_path = self._path_for(dst_map_entry)
        if src_key == dst_key:
            return False
        with self._lock:
            if not src_path.is_file():
                return False
            try:
                doc = json.loads(src_path.read_text(encoding="utf-8"))
            except Exception:
                return False
            if not isinstance(doc, dict):
                return False
            pts = doc.get("points")
            if not isinstance(pts, dict) or not pts:
                return False
            copied = {
                "version": int(doc.get("version") or 1),
                "mapName": dst_key,
                "updatedAtMs": now_ms(),
                "points": pts,
            }
            _atomic_write_json(dst_path, copied)
            return True

    def get_point(self, map_entry: str, point_name: str) -> dict[str, Any] | None:
        if not map_entry or not point_name:
            return None
        doc = self.get(map_entry)
        points = doc.get("points") or {}
        if point_name in points and isinstance(points[point_name], dict):
            return points[point_name]
        low = point_name.lower()
        for k, v in points.items():
            if k.lower() == low and isinstance(v, dict):
                return v
        return None

    def get_aliases(self, map_entry: str) -> dict[str, list[str]]:
        """返回指定地图的点位别名映射：{点位名: [别名1, ...]}。"""
        if not map_entry:
            return {}
        doc = self.get(map_entry)
        points = doc.get("points") or {}
        out: dict[str, list[str]] = {}
        for pt, cfg in points.items():
            if not isinstance(cfg, dict):
                continue
            raw_aliases = cfg.get("aliases")
            if isinstance(raw_aliases, list):
                cleaned = [str(a).strip() for a in raw_aliases if isinstance(a, str) and str(a).strip()]
                if cleaned:
                    out[pt] = cleaned
        return out


def resolve_active_map_entry(vehicle_maps: Any = None, state_map_name: str = "") -> str:
    """解析当前激活地图规范键：优先车端实时 map_name，其次本地 map.json。"""
    raw = canonical_map_key(state_map_name)
    if raw:
        if vehicle_maps is not None:
            try:
                entry = vehicle_maps.resolve_map_entry(raw, auto_suffix=True)
                return canonical_map_key(entry["mapEntry"])
            except Exception:
                pass
        if "/" not in raw and not raw.lower().endswith(".json"):
            return f"{raw}.json"
        return raw
    if vehicle_maps is not None:
        try:
            configured, ok = vehicle_maps.read_configured_map()
            if ok and configured:
                return canonical_map_key(configured)
        except Exception:
            pass
    return ""
