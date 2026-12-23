"""车端正式地图管理（/usr/local/urobot/params/map）。

职责：
- 读取车端地图目录中的所有 *.json 地图（排除 map.json、隐藏文件与临时文件）
- 读取与原子更新 map.json（{"name": "<map>.json"}），并保留其中可能存在的扩展字段
- 按 (path, mtime_ns, size) 缓存地图元数据与高对比度彩色 PNG 缩略图（纯 stdlib，零 Pillow 依赖）
- 原地保存（写入前在 core 数据目录做滚动备份，不污染车端地图目录）与另存为
- 禁止直接删除车端正式地图（防现场误删）
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import shutil
import stat
import struct
import threading
import time
import uuid
import zipfile
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..config import CORE_ROOT

THUMB_W = 420
THUMB_H = 260
THUMB_PAD = 14
_MAX_MAP_NAME_LEN = 128
_DIR_LOCKS_GUARD = threading.Lock()
_DIR_LOCKS: dict[str, threading.Lock] = {}


def _dir_lock_for(directory: Path) -> threading.Lock:
    key = str(directory.resolve(strict=False))
    with _DIR_LOCKS_GUARD:
        lock = _DIR_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _DIR_LOCKS[key] = lock
        return lock
_MAX_META_CACHE = 256
_MAX_THUMB_FILES = 200
_MAX_MAP_JSON_BYTES = 50 * 1024 * 1024
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")

# 安全区与业务区域类型（统计用，编辑器无损保留全部未知组）
_AREA_GROUPS = {
    "AvoidArea",
    "AvoidFixArea",
    "ForbiddenArea",
    "ForbiddenLine",
    "LaserShrinkArea",
    "IOSheildArea",
    "OutPalletArea",
    "DevComArea",
    "VelLimitArea",
    "NoIOArea",
    "NoSonarArea",
    "NoReplanArea",
    "NoLostArea",
    "NoLostSector",
    "TurntableArea",
    "NoTaskArea",
    "LocateFixArea",
    "NoRotateExitArea",
    "DetourArea",
    "VIOArea",
    "FrozenIOArea",
    "IOArea",
    "Door",
}


class VehicleMapError(Exception):
    def __init__(self, code: str, message: str = "", status: int = 400):
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.status = status


_RESERVED_MAP_FILES = {"map.json", "map_mode.json"}
_COMPAT_3D_MAP_PREFIX = "__3d_map_2d__"
_VALID_LOCALIZATION_MODES = {"2d", "3d"}


def normalize_localization_mode(raw: Any) -> str:
    mode = str(raw or "").strip().lower()
    if mode not in _VALID_LOCALIZATION_MODES:
        raise VehicleMapError("invalid_localization_mode", "定位模式仅支持 2d 或 3d", 400)
    return mode


def normalize_map_name(raw: str, auto_suffix: bool = False) -> str:
    name = str(raw or "").strip()
    if auto_suffix and name and not name.lower().endswith(".json"):
        name = f"{name}.json"
    if not name or len(name) > _MAX_MAP_NAME_LEN:
        raise VehicleMapError("invalid_map_name", "地图文件名无效或过长", 400)
    if _CTRL_RE.search(name):
        raise VehicleMapError("invalid_map_name", "地图文件名包含非法字符", 400)
    if "/" in name or "\\" in name or ".." in name or name.startswith("."):
        raise VehicleMapError("invalid_map_name", "地图文件名不允许包含路径或隐藏前缀", 400)
    if name.lower() in _RESERVED_MAP_FILES or name.lower().startswith(_COMPAT_3D_MAP_PREFIX):
        raise VehicleMapError("invalid_map_name", f"不能使用保留配置文件名 {name}", 400)
    if not name.lower().endswith(".json"):
        raise VehicleMapError("invalid_map_name", "地图文件必须以 .json 结尾", 400)
    return name


def validate_umcl_data(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise VehicleMapError("invalid_map_data", "地图数据必须是 JSON 对象", 400)
    header = data.get("Header")
    if not isinstance(header, str) or not header.strip():
        raise VehicleMapError("invalid_map_data", "地图缺少有效 Header 字段", 400)
    try:
        res = float(data.get("MapRes"))
    except (TypeError, ValueError):
        raise VehicleMapError("invalid_map_data", "地图缺少有效 MapRes 字段", 400)
    if not math.isfinite(res) or res <= 0:
        raise VehicleMapError("invalid_map_data", "地图 MapRes 必须大于 0", 400)
    obs = data.get("ObsPoints")
    if obs is not None and not isinstance(obs, list):
        raise VehicleMapError("invalid_map_data", "地图 ObsPoints 必须是数组", 400)
    objs = data.get("Objs")
    if objs is not None and not isinstance(objs, dict):
        raise VehicleMapError("invalid_map_data", "地图 Objs 必须是对象", 400)
    return data


def normalize_draft_umcl(doc: dict[str, Any]) -> dict[str, Any]:
    """将建图草稿文档规范为车端 UMCL 毫米分辨率口径（如 MapRes=0.05 → 50）。"""
    out = dict(doc)
    try:
        res = float(out.get("MapRes"))
    except (TypeError, ValueError):
        return out
    if math.isfinite(res) and 0.0 < res < 1.0:
        out["MapRes"] = max(1, int(round(res * 1000.0)))
    return out


def _parse_xy(raw: Any) -> tuple[float, float] | None:
    if not isinstance(raw, str):
        return None
    parts = raw.strip().split()
    if len(parts) < 2:
        return None
    try:
        x = float(parts[0])
        y = float(parts[1])
    except ValueError:
        return None
    if math.isfinite(x) and math.isfinite(y):
        return x, y
    return None


def _parse_pose_xy(raw: Any) -> tuple[float, float] | None:
    if not isinstance(raw, str):
        return None
    parts = raw.strip().split()
    if len(parts) < 2:
        return None
    try:
        x = float(parts[0])
        y = float(parts[1])
    except ValueError:
        return None
    if math.isfinite(x) and math.isfinite(y):
        return x, y
    return None


def _parse_area_corners(item: dict[str, Any], grp_name: str) -> list[tuple[float, float]]:
    """解析 UMCL 区域几何：优先 points ("x1 y1 x2 y2" 矩形或线段)，兼容多边形。"""
    raw = item.get("points")
    if isinstance(raw, str):
        parts = raw.strip().split()
        vals: list[float] = []
        for tok in parts:
            try:
                v = float(tok)
            except ValueError:
                continue
            if math.isfinite(v):
                vals.append(v)
        if len(vals) == 4:
            x1, y1, x2, y2 = vals
            if grp_name == "ForbiddenLine":
                return [(x1, y1), (x2, y2)]
            return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        if len(vals) >= 6:
            return [(vals[i], vals[i + 1]) for i in range(0, len(vals) - 1, 2)]
    return []


def _extract_bounds(data: dict[str, Any]) -> tuple[float, float, float, float]:
    p_min = _parse_xy(data.get("MinPose"))
    p_max = _parse_xy(data.get("MaxPose"))
    if p_min and p_max and p_max[0] > p_min[0] and p_max[1] > p_min[1]:
        return p_min[0], p_min[1], p_max[0], p_max[1]

    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")
    obs = data.get("ObsPoints")
    if isinstance(obs, list):
        for row in obs:
            if not isinstance(row, list) or len(row) < 2:
                continue
            try:
                x = float(row[0])
            except (TypeError, ValueError):
                continue
            if x < min_x:
                min_x = x
            if x > max_x:
                max_x = x
            for v in row[1:]:
                try:
                    y = float(v)
                except (TypeError, ValueError):
                    continue
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    objs = data.get("Objs")
    if isinstance(objs, dict):
        for grp in objs.values():
            if not isinstance(grp, list):
                continue
            for item in grp:
                if not isinstance(item, dict):
                    continue
                pt = _parse_pose_xy(item.get("pose"))
                if pt:
                    min_x = min(min_x, pt[0])
                    max_x = max(max_x, pt[0])
                    min_y = min(min_y, pt[1])
                    max_y = max(max_y, pt[1])
    if not math.isfinite(min_x) or max_x <= min_x or max_y <= min_y:
        return -5000.0, -5000.0, 5000.0, 5000.0
    return min_x, min_y, max_x, max_y


def _encode_rgb8_png(width: int, height: int, rgb: bytearray) -> bytes:
    """将 RGB8 像素缓冲编码为 PNG（纯 stdlib，不依赖 Pillow）。"""
    stride = width * 3
    raw = bytearray((stride + 1) * height)
    dst = 0
    for row in range(height):
        raw[dst] = 0  # filter=None
        dst += 1
        src = row * stride
        raw[dst:dst + stride] = rgb[src:src + stride]
        dst += stride

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # color_type=2 (RGB)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )


def _draw_line(buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int, r: int, g: int, b: int) -> None:
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    while True:
        if 0 <= x0 < w and 0 <= y0 < h:
            idx = (y0 * w + x0) * 3
            buf[idx] = r
            buf[idx + 1] = g
            buf[idx + 2] = b
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy


def _draw_dot(buf: bytearray, w: int, h: int, cx: int, cy: int, radius: int, r: int, g: int, b: int) -> None:
    r2 = radius * radius
    y_min = max(0, cy - radius)
    y_max = min(h - 1, cy + radius)
    x_min = max(0, cx - radius)
    x_max = min(w - 1, cx + radius)
    for y in range(y_min, y_max + 1):
        dy = y - cy
        dy2 = dy * dy
        row_off = y * w
        for x in range(x_min, x_max + 1):
            dx = x - cx
            if dx * dx + dy2 <= r2:
                idx = (row_off + x) * 3
                buf[idx] = r
                buf[idx + 1] = g
                buf[idx + 2] = b


def render_umcl_thumbnail_png(data: dict[str, Any], theme: str = "dark", width: int = THUMB_W, height: int = THUMB_H) -> bytes:
    """将 UMCL JSON 渲染为高对比度 RGB8 PNG 缩略图。"""
    light = theme == "light"
    bg = (244, 247, 251) if light else (15, 23, 35)
    grid = (224, 232, 240) if light else (28, 41, 58)
    obs_c = (28, 42, 58) if light else (218, 232, 245)
    area_c = (225, 130, 62) if light else (214, 128, 56)
    edge_c = (2, 132, 199) if light else (56, 189, 248)
    pp_c = (13, 148, 136) if light else (45, 212, 191)
    goal_c = (37, 99, 235) if light else (96, 165, 250)
    dock_c = (217, 119, 6) if light else (251, 191, 36)

    buf = bytearray(bytes(bg) * (width * height))

    # 细腻背景网格
    gr, gg, gb = grid
    for gx in range(28, width, 28):
        for y in range(0, height, 2):
            idx = (y * width + gx) * 3
            buf[idx] = gr
            buf[idx + 1] = gg
            buf[idx + 2] = gb
    for gy in range(28, height, 28):
        row_off = gy * width
        for x in range(0, width, 2):
            idx = (row_off + x) * 3
            buf[idx] = gr
            buf[idx + 1] = gg
            buf[idx + 2] = gb

    min_x, min_y, max_x, max_y = _extract_bounds(data)
    span_x = max(1e-6, max_x - min_x)
    span_y = max(1e-6, max_y - min_y)
    usable_w = max(1, width - THUMB_PAD * 2)
    usable_h = max(1, height - THUMB_PAD * 2)
    scale = min(usable_w / span_x, usable_h / span_y)
    ox = THUMB_PAD + (usable_w - span_x * scale) * 0.5
    oy = THUMB_PAD + (usable_h - span_y * scale) * 0.5

    def to_px(wx: float, wy: float) -> tuple[int, int]:
        px = int(round(ox + (wx - min_x) * scale))
        py = int(round(oy + (max_y - wy) * scale))
        return px, py

    objs = data.get("Objs") if isinstance(data.get("Objs"), dict) else {}

    # 1. 安全区/禁行区外框（UMCL JMapObj.points: x1 y1 x2 y2 矩形或线段）
    ar, ag, ab = area_c
    for grp_name, items in objs.items():
        if grp_name not in _AREA_GROUPS or not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            poly = _parse_area_corners(item, grp_name)
            if len(poly) == 2:
                p0 = to_px(poly[0][0], poly[0][1])
                p1 = to_px(poly[1][0], poly[1][1])
                _draw_line(buf, width, height, p0[0], p0[1], p1[0], p1[1], ar, ag, ab)
            elif len(poly) >= 3:
                pts = [to_px(x, y) for x, y in poly]
                for i in range(len(pts)):
                    p0 = pts[i]
                    p1 = pts[(i + 1) % len(pts)]
                    _draw_line(buf, width, height, p0[0], p0[1], p1[0], p1[1], ar, ag, ab)

    # 2. 障碍点云（直接写 bytearray，支持 28 万点快速渲染）
    obs = data.get("ObsPoints")
    if isinstance(obs, list):
        or_, og, ob = obs_c
        w_lim = width
        h_lim = height
        for row in obs:
            if not isinstance(row, list) or len(row) < 2:
                continue
            try:
                px = int(ox + (float(row[0]) - min_x) * scale + 0.5)
            except (TypeError, ValueError):
                continue
            if px < 0 or px >= w_lim:
                continue
            for v in row[1:]:
                try:
                    py = int(oy + (max_y - float(v)) * scale + 0.5)
                except (TypeError, ValueError):
                    continue
                if 0 <= py < h_lim:
                    idx = (py * w_lim + px) * 3
                    buf[idx] = or_
                    buf[idx + 1] = og
                    buf[idx + 2] = ob

    # 3. 路径点与拓扑连线
    pp_coords: dict[str, tuple[int, int]] = {}
    path_points = objs.get("PathPoint")
    if isinstance(path_points, list):
        for pp in path_points:
            if not isinstance(pp, dict):
                continue
            nm = str(pp.get("name") or "").strip()
            pt = _parse_pose_xy(pp.get("pose"))
            if nm and pt:
                pp_coords[nm] = to_px(pt[0], pt[1])

        er, eg, eb = edge_c
        for pp in path_points:
            if not isinstance(pp, dict):
                continue
            nm = str(pp.get("name") or "").strip()
            a = pp_coords.get(nm)
            if not a:
                continue
            conns = pp.get("connections")
            if isinstance(conns, list) and conns:
                for con in conns:
                    if not isinstance(con, dict):
                        continue
                    b = pp_coords.get(str(con.get("name") or "").strip())
                    if b:
                        _draw_line(buf, width, height, a[0], a[1], b[0], b[1], er, eg, eb)
            elif isinstance(pp.get("vertex"), str):
                for nb in pp["vertex"].strip().split():
                    b = pp_coords.get(nb)
                    if b:
                        _draw_line(buf, width, height, a[0], a[1], b[0], b[1], er, eg, eb)

        pr, pg, pb = pp_c
        for px, py in pp_coords.values():
            _draw_dot(buf, width, height, px, py, 3, pr, pg, pb)

    # 4. 目标点 / 停靠点 / 充电点
    for grp_name, color in (("GoalWithHeading", goal_c), ("Dock", dock_c), ("ChargingPoint", dock_c)):
        items = objs.get(grp_name)
        if not isinstance(items, list):
            continue
        cr, cg, cb = color
        for item in items:
            if not isinstance(item, dict):
                continue
            pt = _parse_pose_xy(item.get("pose"))
            if pt:
                px, py = to_px(pt[0], pt[1])
                _draw_dot(buf, width, height, px, py, 4, cr, cg, cb)

    return _encode_rgb8_png(width, height, buf)


def _atomic_write_json(path: Path, payload: Any, max_bytes: int = 0) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    if max_bytes > 0 and len(encoded) > max_bytes:
        raise VehicleMapError("map_too_large", "地图体积超出上限（50 MB）", 413)
    tmp = path.parent / f".forkai_tmp_{path.name}.{os.getpid()}.{time.time_ns()}.{uuid.uuid4().hex[:6]}"
    try:
        with open(tmp, "wb") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        dfd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


class VehicleMapService:
    """车端 /usr/local/urobot/params/map 目录读写、缩略图缓存与备份服务。"""

    def __init__(self, cfg: dict[str, Any], data_root: Path | None = None):
        maps_cfg = cfg.get("maps") or {}
        raw_dir = str(maps_cfg.get("jarvisMapDir") or "/usr/local/urobot/params/map").strip()
        self._dir = Path(raw_dir)
        try:
            self._backup_keep = max(1, min(200, int(maps_cfg.get("backupKeep", 20))))
        except (TypeError, ValueError):
            self._backup_keep = 20
        base_data = data_root or (CORE_ROOT / "data")
        self._thumb_dir = base_data / "hmi_map_thumbs"
        self._backup_dir = base_data / "hmi_map_backups"
        self._pending_3d_path = base_data / "hmi_map_pending_3d_reload.json"
        self._pending_3d_lock = threading.Lock()
        self._pending_3d_entries: dict[str, dict[str, Any]] = self._load_pending_3d_reload()
        self._meta_cache: dict[str, tuple[int, int, dict[str, Any]]] = {}
        self._write_lock = _dir_lock_for(self._dir)

    def _load_pending_3d_reload(self) -> dict[str, dict[str, Any]]:
        path = self._pending_3d_path
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if not isinstance(raw, dict):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for key, item in raw.items():
            if not isinstance(key, str) or not key.endswith("/project.json") or not isinstance(item, dict):
                continue
            tf = item.get("transform")
            try:
                clean_tf = _validate_map2d_transform(tf) if tf is not None else None
            except VehicleMapError:
                clean_tf = None
            in_tf = item.get("inflightTransform")
            try:
                clean_in_tf = _validate_map2d_transform(in_tf) if in_tf is not None else None
            except VehicleMapError:
                clean_in_tf = None
            raw_epoch = item.get("baselineEpoch")
            baseline_epoch = int(raw_epoch) if isinstance(raw_epoch, int) and not isinstance(raw_epoch, bool) else None
            out[key] = {
                "transform": clean_tf,
                "baselineEpoch": baseline_epoch,
                "baselinePath": str(item.get("baselinePath") or ""),
                "inflightSwitchId": str(item.get("inflightSwitchId") or ""),
                "inflightTransform": clean_in_tf,
                "updatedAt": int(item.get("updatedAt") or 0),
            }
        return out

    def _save_pending_3d_reload_locked(self) -> None:
        try:
            self._pending_3d_path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(self._pending_3d_path, self._pending_3d_entries)
        except Exception:
            pass

    def mark_pending_loc3d_reload(
        self,
        map_entry: str,
        transform: dict[str, float] | None,
        loc_state: dict[str, Any] | None = None,
    ) -> None:
        if not map_entry or not map_entry.endswith("/project.json"):
            return
        with self._pending_3d_lock:
            prev = self._pending_3d_entries.get(map_entry) or {}
            baseline_epoch = prev.get("baselineEpoch")
            baseline_path = str(prev.get("baselinePath") or "")
            if isinstance(loc_state, dict) and loc_state.get("available"):
                raw_ep = loc_state.get("map_epoch")
                if isinstance(raw_ep, int) and not isinstance(raw_ep, bool):
                    baseline_epoch = raw_ep if baseline_epoch is None else baseline_epoch
                live_path = str(loc_state.get("active_map_path") or "")
                if live_path and not baseline_path:
                    baseline_path = live_path
            self._pending_3d_entries[map_entry] = {
                "transform": dict(transform) if isinstance(transform, dict) else None,
                "baselineEpoch": baseline_epoch,
                "baselinePath": baseline_path,
                "inflightSwitchId": "",
                "inflightTransform": None,
                "updatedAt": int(time.time() * 1000),
            }
            self._save_pending_3d_reload_locked()

    def record_loc3d_inflight(
        self,
        map_entry: str,
        switch_id: str,
        *,
        old_epoch: int | None = None,
        baseline_path: str = "",
    ) -> None:
        """持久化本次已受理的 3D 重载 switch_id、old_epoch 与当前变换快照，防止 core 重启或离线补载丢失关联。"""
        if not map_entry or not switch_id:
            return
        with self._pending_3d_lock:
            rec = self._pending_3d_entries.get(map_entry)
            if rec is None:
                return
            if rec.get("baselineEpoch") is None and isinstance(old_epoch, int) and not isinstance(old_epoch, bool):
                rec["baselineEpoch"] = old_epoch
            if not rec.get("baselinePath") and baseline_path:
                rec["baselinePath"] = baseline_path
            rec["inflightSwitchId"] = switch_id
            tf = rec.get("transform")
            rec["inflightTransform"] = dict(tf) if isinstance(tf, dict) else None
            rec["updatedAt"] = int(time.time() * 1000)
            self._save_pending_3d_reload_locked()

    def complete_loc3d_switch(self, switch_id: str) -> None:
        """仅当 switch_id 精确匹配已登记的 inflightSwitchId 且磁盘变换未在加载期间被新保存覆盖时清除待重载标记。"""
        if not switch_id:
            return
        with self._pending_3d_lock:
            to_remove: list[str] = []
            for key, rec in self._pending_3d_entries.items():
                if rec.get("inflightSwitchId") != switch_id:
                    continue
                if _transforms_equal(rec.get("transform"), rec.get("inflightTransform")):
                    to_remove.append(key)
                else:
                    rec["inflightSwitchId"] = ""
                    rec["inflightTransform"] = None
            if to_remove:
                for key in to_remove:
                    self._pending_3d_entries.pop(key, None)
                self._save_pending_3d_reload_locked()

    def needs_loc3d_reload(self, map_entry: str) -> bool:
        if not map_entry:
            return False
        with self._pending_3d_lock:
            return map_entry in self._pending_3d_entries

    def get_pending_loc3d_transform(self, map_entry: str) -> dict[str, float] | None:
        if not map_entry:
            return None
        with self._pending_3d_lock:
            rec = self._pending_3d_entries.get(map_entry)
            tf = rec.get("transform") if isinstance(rec, dict) else None
            return dict(tf) if isinstance(tf, dict) else None

    def clear_pending_loc3d_reload(
        self,
        map_entry: str | None = None,
        *,
        expected_transform: dict[str, float] | None = None,
    ) -> None:
        with self._pending_3d_lock:
            if map_entry is None:
                if not self._pending_3d_entries:
                    return
                self._pending_3d_entries.clear()
                self._save_pending_3d_reload_locked()
                return
            rec = self._pending_3d_entries.get(map_entry)
            if rec is None:
                return
            if expected_transform is not None and not _transforms_equal(rec.get("transform"), expected_transform):
                return
            self._pending_3d_entries.pop(map_entry, None)
            self._save_pending_3d_reload_locked()

    def reconcile_pending_loc3d_reload(
        self,
        loc_state: dict[str, Any] | None = None,
        *,
        loaded_name: str = "",
    ) -> None:
        """结合最新车端 3D 定位状态与当前活动图，收敛已由车端重新载入或已切走的待重载标记。"""
        configured_name, _ = self.read_configured_map()
        live_ready = False
        live_epoch: int | None = None
        live_path = ""
        if isinstance(loc_state, dict) and loc_state.get("available"):
            phase_name = str(loc_state.get("phase_name") or "").strip().upper()
            last_err = str(loc_state.get("last_map_error") or "").strip()
            if (
                not loc_state.get("map_loading")
                and loc_state.get("map_ready")
                and phase_name != "ERROR"
                and not last_err
            ):
                live_ready = True
                raw_ep = loc_state.get("map_epoch")
                if isinstance(raw_ep, int) and not isinstance(raw_ep, bool):
                    live_epoch = raw_ep
                live_path = str(loc_state.get("active_map_path") or "")

        with self._pending_3d_lock:
            if not self._pending_3d_entries:
                return
            to_remove: list[str] = []
            for entry_key, rec in self._pending_3d_entries.items():
                if loaded_name and entry_key != loaded_name and entry_key != configured_name:
                    to_remove.append(entry_key)
                    continue
                if live_ready:
                    base_epoch = rec.get("baselineEpoch")
                    base_path = str(rec.get("baselinePath") or "")
                    if base_epoch is not None and live_epoch is not None and live_epoch != base_epoch:
                        to_remove.append(entry_key)
                        continue
                    if base_path and live_path and live_path != base_path:
                        to_remove.append(entry_key)
                        continue
            if to_remove:
                for key in to_remove:
                    self._pending_3d_entries.pop(key, None)
                self._save_pending_3d_reload_locked()

    @property
    def map_dir(self) -> Path:
        return self._dir

    def dir_available(self) -> bool:
        return self._dir.is_dir()

    def _ensure_dir(self) -> Path:
        if not self._dir.is_dir():
            raise VehicleMapError(
                "map_dir_not_found",
                f"车端地图目录不存在：{self._dir}",
                503,
            )
        return self._dir

    def _resolve_map_path(self, name: str, *, auto_suffix: bool = False) -> tuple[str, Path]:
        clean = normalize_map_name(name, auto_suffix=auto_suffix)
        root = self._ensure_dir().resolve()
        raw_target = root / clean
        if raw_target.is_symlink():
            raise VehicleMapError("invalid_map_name", "禁止加载符号链接地图文件", 400)
        target = raw_target.resolve()
        if target.parent != root:
            raise VehicleMapError("invalid_map_name", "地图路径越界", 400)
        return clean, target

    def _inspect_3d_package_dir(self, root: Path, asset_id: str) -> dict[str, Any]:
        pkg_raw = root / asset_id
        if pkg_raw.is_symlink() or not pkg_raw.is_dir():
            raise VehicleMapError("map_not_found", f"3D 地图包不存在：{asset_id}", 404)
        pkg_dir = pkg_raw.resolve()
        if pkg_dir.parent != root:
            raise VehicleMapError("invalid_asset_id", "地图包路径越界", 400)
        proj_raw = pkg_dir / "project.json"
        if proj_raw.is_symlink() or not proj_raw.is_file():
            raise VehicleMapError("map_not_found", f"3D 地图包缺少 project.json：{asset_id}", 404)
        try:
            proj = json.loads(proj_raw.read_text(encoding="utf-8"))
        except Exception as exc:
            raise VehicleMapError("invalid_3d_runtime", f"project.json 解析失败：{exc}", 422) from exc
        _validate_runtime_3d_project(proj)
        nav_rep = next(item for item in proj["representations"] if item["role"] == "navigation-map-2d")
        cloud_rep = next(item for item in proj["representations"] if item["role"] == "localization-map-3d")
        nav_raw = pkg_dir / nav_rep["path"]
        cloud_raw = pkg_dir / cloud_rep["path"]
        if nav_raw.is_symlink() or not nav_raw.is_file():
            raise VehicleMapError("invalid_3d_runtime", f"3D 地图包缺少 2D 导航地图：{asset_id}", 422)
        if cloud_raw.is_symlink() or not cloud_raw.is_file():
            raise VehicleMapError("invalid_3d_runtime", f"3D 地图包缺少 3D 点云文件：{asset_id}", 422)
        nav_path = nav_raw.resolve()
        cloud_path = cloud_raw.resolve()
        if pkg_dir not in nav_path.parents or pkg_dir not in cloud_path.parents:
            raise VehicleMapError("invalid_3d_runtime", "3D 地图包内部路径越界", 422)
        return {
            "id": asset_id,
            "name": asset_id,
            "mapEntry": f"{asset_id}/project.json",
            "dimension": "3d",
            "format": "schema2-3d",
            "displayName": asset_id,
            "projectName": str(proj["name"]),
            "projectId": str(proj["projectId"]),
            "projectPath": proj_raw.resolve(),
            "map2dPath": nav_path,
            "pointcloudPath": cloud_path,
            "localization": proj["localization"],
            "map2dFromLocalization": {
                "txMm": float(proj["map2dFromLocalization"]["txMm"]),
                "tyMm": float(proj["map2dFromLocalization"]["tyMm"]),
                "yawRad": float(proj["map2dFromLocalization"]["yawRad"]),
            },
            "pointcloudSizeBytes": cloud_path.stat().st_size,
        }

    def resolve_map_entry(self, name_or_id: str, *, auto_suffix: bool = False) -> dict[str, Any]:
        """统一解析 2D 单文件 (*.json) 或 3D 地图包 (<asset-id> 或 <asset-id>/project.json)。"""
        raw = str(name_or_id or "").strip()
        if not raw or len(raw) > _MAX_MAP_NAME_LEN or _CTRL_RE.search(raw) or "\\" in raw or ".." in raw:
            raise VehicleMapError("invalid_map_name", "地图标识无效", 400)
        root = self._ensure_dir().resolve()
        if "/" in raw:
            parts = raw.split("/")
            if len(parts) != 2 or parts[1] != "project.json":
                raise VehicleMapError("invalid_map_name", "地图包入口必须为 <asset-id>/project.json", 400)
            asset_id = normalize_traverse_asset_id(parts[0])
            return self._inspect_3d_package_dir(root, asset_id)

        # 无斜杠：优先判断是否已存在同名 3D 地图包目录
        if _ASSET_ID_RE.fullmatch(raw) and raw.lower() not in _RESERVED_MAP_FILES:
            cand_dir = root / raw
            if not cand_dir.is_symlink() and cand_dir.is_dir() and (cand_dir / "project.json").is_file():
                return self._inspect_3d_package_dir(root, raw)

        clean, target = self._resolve_map_path(raw, auto_suffix=auto_suffix)
        return {
            "id": clean,
            "name": clean,
            "mapEntry": clean,
            "dimension": "2d",
            "format": "legacy-2d",
            "displayName": target.stem,
            "projectId": "",
            "projectPath": None,
            "map2dPath": target,
            "pointcloudPath": None,
            "localization": None,
            "map2dFromLocalization": None,
            "pointcloudSizeBytes": 0,
        }

    def read_localization_mode(self) -> str:
        """读取 /usr/local/urobot/params/map/map_mode.json（缺省返回 '2d'）。"""
        if not self._dir.is_dir():
            return "2d"
        mode_path = self._dir / "map_mode.json"
        if mode_path.is_symlink() or not mode_path.is_file():
            return "2d"
        try:
            raw = json.loads(mode_path.read_text(encoding="utf-8"))
        except Exception:
            return "2d"
        if isinstance(raw, dict) and str(raw.get("mode") or "").strip().lower() == "3d":
            return "3d"
        return "2d"

    def write_localization_mode(self, mode: str) -> str:
        """原子写入 /usr/local/urobot/params/map/map_mode.json。"""
        clean_mode = normalize_localization_mode(mode)
        with self._write_lock:
            root = self._ensure_dir().resolve()
            _atomic_write_json(root / "map_mode.json", {"mode": clean_mode})
            dfd = os.open(str(root), os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
            return clean_mode

    def read_configured_map(self) -> tuple[str, bool]:
        """读取 map.json 中的当前配置地图入口（*.json 或 <asset-id>/project.json）。"""
        if not self._dir.is_dir():
            return "", False
        cfg_path = self._dir / "map.json"
        if cfg_path.is_symlink() or not cfg_path.is_file():
            return "", False
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            return "", False
        if not isinstance(raw, dict):
            return "", False
        name = _parse_map_index_entry(raw)
        return name, bool(name)

    def write_configured_map(self, name: str) -> str:
        """原子更新 map.json（严格只写规范字段，不残留多余字段）：
        - 2D 单文件：{"name": "<file>.json"}（清理旧 3D 兼容镜像）
        - 3D 地图包：先同步扁平 2D 镜像，再写 {"name": "__3d_map_2d__<id>.json", "project": "<id>/project.json"}
        """
        with self._write_lock:
            entry = self.resolve_map_entry(name)
            map_entry = entry["mapEntry"]
            if not entry["map2dPath"].is_file():
                raise VehicleMapError("map_not_found", f"目标地图不存在：{map_entry}", 404)
            root = self._ensure_dir().resolve()
            cfg_path = root / "map.json"
            if entry["dimension"] == "3d":
                compat_name = _sync_compat_3d_mirror(root, entry["id"], entry["map2dPath"], create_if_missing=True)
                payload: dict[str, Any] = {
                    "name": compat_name or f"{_COMPAT_3D_MAP_PREFIX}{entry['id']}.json",
                    "project": map_entry,
                }
            else:
                _cleanup_compat_3d_mirrors(root)
                existing: dict[str, Any] = {}
                if cfg_path.is_file():
                    try:
                        loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            existing = loaded
                    except Exception:
                        existing = {}
                existing["name"] = map_entry
                existing.pop("project", None)
                payload = existing
            _atomic_write_json(cfg_path, payload)
            dfd = os.open(str(root), os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
            return map_entry

    def _inspect_file(self, name: str, path: Path) -> dict[str, Any]:
        st = path.stat()
        cache_key = str(path)
        cached = self._meta_cache.get(cache_key)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return dict(cached[2])

        info: dict[str, Any] = {
            "name": name,
            "displayName": path.stem,
            "sizeBytes": st.st_size,
            "updatedAt": int(st.st_mtime * 1000),
            "mtimeNs": st.st_mtime_ns,
            "header": "",
            "mapRes": 0,
            "unit": "mm",
            "widthM": 0.0,
            "heightM": 0.0,
            "numPoints": 0,
            "pointCount": 0,
            "pathPointCount": 0,
            "goalCount": 0,
            "dockCount": 0,
            "chargeCount": 0,
            "areaCount": 0,
            "valid": False,
        }
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            validate_umcl_data(raw)
            res = float(raw.get("MapRes"))
            unit = "mm" if res >= 1.0 else "m"
            min_x, min_y, max_x, max_y = _extract_bounds(raw)
            # UMCL 坐标统一为毫米（即使 MapRes 为 0.05 米口径，ObsPoints/MinPose/MaxPose 仍为毫米）
            width_m = round(max(0.0, (max_x - min_x) / 1000.0), 1)
            height_m = round(max(0.0, (max_y - min_y) / 1000.0), 1)
            obs = raw.get("ObsPoints") if isinstance(raw.get("ObsPoints"), list) else []
            counted_obs = sum(max(0, len(row) - 1) for row in obs if isinstance(row, list))
            num_pts = int(raw.get("NumPoints") or counted_obs)
            objs = raw.get("Objs") if isinstance(raw.get("Objs"), dict) else {}
            pp_n = len(objs.get("PathPoint") or []) if isinstance(objs.get("PathPoint"), list) else 0
            goal_n = len(objs.get("GoalWithHeading") or []) if isinstance(objs.get("GoalWithHeading"), list) else 0
            dock_n = len(objs.get("Dock") or []) if isinstance(objs.get("Dock"), list) else 0
            charge_n = len(objs.get("ChargingPoint") or []) if isinstance(objs.get("ChargingPoint"), list) else 0
            area_n = sum(
                len(v) for k, v in objs.items()
                if k in _AREA_GROUPS and isinstance(v, list)
            )
            info.update({
                "header": str(raw.get("Header") or ""),
                "mapRes": int(res) if res.is_integer() else res,
                "unit": unit,
                "widthM": width_m,
                "heightM": height_m,
                "numPoints": num_pts,
                "pointCount": pp_n + goal_n + dock_n + charge_n,
                "pathPointCount": pp_n,
                "goalCount": goal_n,
                "dockCount": dock_n,
                "chargeCount": charge_n,
                "areaCount": area_n,
                "valid": True,
            })
        except Exception:
            info["valid"] = False

        self._meta_cache[cache_key] = (st.st_mtime_ns, st.st_size, dict(info))
        if len(self._meta_cache) > _MAX_META_CACHE:
            oldest = next(iter(self._meta_cache))
            self._meta_cache.pop(oldest, None)
        return info

    def list_maps(
        self,
        loaded_name: str = "",
        vehicle_online: bool = False,
        localization_mode: str | None = None,
    ) -> dict[str, Any]:
        loc_mode = (
            localization_mode.lower()
            if isinstance(localization_mode, str) and localization_mode.lower() in _VALID_LOCALIZATION_MODES
            else self.read_localization_mode()
        )
        if not self._dir.is_dir():
            return {
                "available": False,
                "reason": "map_dir_not_found",
                "dir": str(self._dir),
                "configuredName": "",
                "loadedName": loaded_name,
                "localizationMode": loc_mode,
                "configuredCompatible": True,
                "syncState": "unknown",
                "vehicleOnline": vehicle_online,
                "items": [],
            }

        root = self._dir.resolve()
        configured_name, _ = self.read_configured_map()
        items: list[dict[str, Any]] = []
        configured_dimension = ""
        for entry in sorted(self._dir.iterdir(), key=lambda p: p.name.lower()):
            fname = entry.name
            if fname.startswith(".") or entry.is_symlink():
                continue
            if entry.is_file():
                if (
                    not fname.lower().endswith(".json")
                    or fname.lower() in _RESERVED_MAP_FILES
                    or fname.lower().startswith(_COMPAT_3D_MAP_PREFIX)
                ):
                    continue
                meta = self._inspect_file(fname, entry)
                mtime_ns = meta.pop("mtimeNs", 0)
                is_cfg = fname == configured_name
                is_loaded = bool(loaded_name) and fname == loaded_name
                if is_cfg:
                    configured_dimension = "2d"
                meta["id"] = fname
                meta["mapEntry"] = fname
                meta["dimension"] = "2d"
                meta["format"] = "legacy-2d"
                meta["compatible"] = loc_mode == "2d"
                meta["isConfigured"] = is_cfg
                meta["isLoaded"] = is_loaded
                meta["needsLoc3dReload"] = False
                meta["thumbUrl"] = f"/api/hmi/maps/{quote(fname, safe='')}/thumbnail?v={mtime_ns}"
                items.append(meta)
            elif entry.is_dir() and _ASSET_ID_RE.fullmatch(fname) and fname.lower() not in _RESERVED_MAP_FILES:
                if not (entry / "project.json").is_file():
                    continue
                try:
                    pkg = self._inspect_3d_package_dir(root, fname)
                except VehicleMapError:
                    continue
                meta = self._inspect_file(fname, pkg["map2dPath"])
                mtime_ns = meta.pop("mtimeNs", 0)
                map_entry = pkg["mapEntry"]
                is_cfg = map_entry == configured_name
                is_loaded = bool(loaded_name) and map_entry == loaded_name
                if is_cfg:
                    configured_dimension = "3d"
                meta["id"] = fname
                meta["name"] = fname
                meta["mapEntry"] = map_entry
                meta["displayName"] = fname
                meta["projectName"] = pkg["projectName"]
                meta["dimension"] = "3d"
                meta["format"] = "schema2-3d"
                meta["projectId"] = pkg["projectId"]
                meta["localization"] = pkg["localization"]
                meta["pointcloudSizeBytes"] = pkg["pointcloudSizeBytes"]
                meta["compatible"] = loc_mode == "3d"
                meta["isConfigured"] = is_cfg
                meta["isLoaded"] = is_loaded
                meta["needsLoc3dReload"] = bool(
                    loc_mode == "3d" and (is_cfg or is_loaded) and self.needs_loc3d_reload(map_entry)
                )
                meta["thumbUrl"] = f"/api/hmi/maps/{quote(fname, safe='')}/thumbnail?v={mtime_ns}"
                items.append(meta)

        # 当前生效地图置顶，兼容当前模式优先，其余按更新时间倒序
        items.sort(key=lambda m: (
            0 if (m["isConfigured"] or m["isLoaded"]) else 1,
            0 if m["compatible"] else 1,
            -int(m["updatedAt"]),
            str(m["name"]).lower(),
        ))

        if vehicle_online:
            if configured_name and loaded_name and configured_name == loaded_name:
                sync_state = "synced"
            elif configured_name and loaded_name and configured_name != loaded_name:
                sync_state = "mismatch"
            elif loaded_name or configured_name:
                sync_state = "partial"
            else:
                sync_state = "unknown"
        else:
            sync_state = "config_only" if configured_name else "unknown"

        configured_compatible = (not configured_name) or (configured_dimension == loc_mode)
        return {
            "available": True,
            "reason": "",
            "dir": str(self._dir),
            "configuredName": configured_name,
            "loadedName": loaded_name,
            "localizationMode": loc_mode,
            "configuredCompatible": configured_compatible,
            "syncState": sync_state,
            "vehicleOnline": vehicle_online,
            "items": items,
        }

    def read_map_document(self, name: str, loaded_name: str = "") -> dict[str, Any]:
        entry = self.resolve_map_entry(name)
        path = entry["map2dPath"]
        map_entry = entry["mapEntry"]
        if not path.is_file():
            raise VehicleMapError("map_not_found", f"地图不存在：{entry['id']}", 404)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise VehicleMapError("invalid_map_data", f"地图 JSON 解析失败：{exc}", 400) from exc
        validate_umcl_data(raw)
        st = path.stat()
        configured_name, _ = self.read_configured_map()
        out: dict[str, Any] = {
            "id": entry["id"],
            "name": entry["name"],
            "mapEntry": map_entry,
            "dimension": entry["dimension"],
            "format": entry["format"],
            "displayName": entry["displayName"],
            "updatedAt": int(st.st_mtime * 1000),
            "sizeBytes": st.st_size,
            "isConfigured": map_entry == configured_name,
            "isLoaded": bool(loaded_name) and map_entry == loaded_name,
            "data": raw,
        }
        if entry["dimension"] == "3d":
            out["projectName"] = str(entry.get("projectName") or "")
            if entry.get("map2dFromLocalization") is not None:
                out["map2dFromLocalization"] = dict(entry["map2dFromLocalization"])
            out["needsLoc3dReload"] = bool(
                (out["isConfigured"] or out["isLoaded"]) and self.needs_loc3d_reload(map_entry)
            )
        else:
            out["needsLoc3dReload"] = False
        return out

    def render_thumbnail(self, name: str, theme: str = "dark") -> bytes:
        entry = self.resolve_map_entry(name)
        path = entry["map2dPath"]
        if not path.is_file():
            raise VehicleMapError("map_not_found", f"地图不存在：{entry['id']}", 404)
        theme_key = "light" if theme == "light" else "dark"
        st = path.stat()
        sig = hashlib.sha256(f"{path}:{st.st_mtime_ns}:{st.st_size}:{theme_key}".encode("utf-8")).hexdigest()[:24]
        self._thumb_dir.mkdir(parents=True, exist_ok=True)
        cache_file = self._thumb_dir / f"{sig}.png"
        if cache_file.is_file():
            return cache_file.read_bytes()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise VehicleMapError("invalid_map_data", f"地图 JSON 解析失败：{exc}", 400) from exc
        validate_umcl_data(raw)
        png = render_umcl_thumbnail_png(raw, theme=theme_key)
        tmp = cache_file.with_suffix(f".tmp.{os.getpid()}.{uuid.uuid4().hex[:6]}")
        try:
            tmp.write_bytes(png)
            os.replace(tmp, cache_file)
            self._prune_thumbnails()
        except OSError:
            pass
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        return png

    def _prune_thumbnails(self) -> None:
        try:
            files = list(self._thumb_dir.glob("*.png"))
            if len(files) <= _MAX_THUMB_FILES:
                return
            files.sort(key=lambda p: p.stat().st_mtime_ns, reverse=True)
            for stale in files[_MAX_THUMB_FILES:]:
                try:
                    stale.unlink()
                except OSError:
                    pass
        except OSError:
            pass

    def _backup_existing(self, clean: str, path: Path, subdir_name: str | None = None) -> str:
        if not path.is_file():
            return ""
        folder = (subdir_name or path.stem).strip() or path.stem
        sub = self._backup_dir / folder
        sub.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S", time.localtime())
        ms = int((time.time() % 1) * 1000)
        dst = sub / f"{ts}_{ms:03d}_{uuid.uuid4().hex[:6]}_{clean}"
        tmp = sub / f".tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}.json"
        try:
            tmp.write_bytes(path.read_bytes())
            os.replace(tmp, dst)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        # 滚动清理旧备份
        backups = sorted(sub.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for stale in backups[self._backup_keep:]:
            try:
                stale.unlink()
            except OSError:
                pass
        return str(dst)

    def save_map(
        self,
        name: str,
        data: Any,
        *,
        create: bool = False,
        overwrite: bool = True,
        loaded_name: str = "",
        map2d_from_localization: Any = None,
        loc_state: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._write_lock:
            if create:
                clean, path = self._resolve_map_path(name, auto_suffix=True)
                if path.is_dir():
                    raise VehicleMapError("map_exists", f"存在同名地图目录：{clean}", 409)
                entry = {
                    "id": clean,
                    "name": clean,
                    "mapEntry": clean,
                    "dimension": "2d",
                    "format": "legacy-2d",
                    "displayName": path.stem,
                    "map2dPath": path,
                    "projectPath": None,
                    "map2dFromLocalization": None,
                }
            else:
                entry = self.resolve_map_entry(name, auto_suffix=False)
                path = entry["map2dPath"]

            validated = validate_umcl_data(data)
            if "Objs" not in validated:
                validated["Objs"] = {}
            existed = path.is_file()
            if not create and not existed:
                raise VehicleMapError("map_not_found", f"待保存地图不存在：{entry['id']}", 404)
            if create and existed and not overwrite:
                raise VehicleMapError("map_exists", f"地图 {entry['id']} 已存在，请换一个名称或确认覆盖", 409)

            updated_proj: dict[str, Any] | None = None
            prev_transform = entry.get("map2dFromLocalization")
            saved_transform = prev_transform
            transform_changed = False
            if entry["dimension"] == "3d" and map2d_from_localization is not None:
                next_transform = _validate_map2d_transform(map2d_from_localization)
                proj_path = entry.get("projectPath")
                if proj_path is None or not proj_path.is_file():
                    raise VehicleMapError("invalid_3d_runtime", f"3D 地图包缺少 project.json：{entry['id']}", 422)
                try:
                    proj_doc = json.loads(proj_path.read_text(encoding="utf-8"))
                except Exception as exc:
                    raise VehicleMapError("invalid_3d_runtime", f"project.json 解析失败：{exc}", 422) from exc
                transform_changed = not _transforms_equal(prev_transform, next_transform)
                proj_doc["map2dFromLocalization"] = next_transform
                _validate_runtime_3d_project(proj_doc)
                updated_proj = proj_doc
                saved_transform = next_transform

            backup_label = f"{entry['id']}_{path.name}" if entry["dimension"] == "3d" else entry["id"]
            backup_subdir = entry["id"] if entry["dimension"] == "3d" else path.stem
            backup_path = self._backup_existing(backup_label, path, subdir_name=backup_subdir) if existed else ""
            if updated_proj is not None and entry.get("projectPath") is not None:
                self._backup_existing(f"{entry['id']}_project.json", entry["projectPath"], subdir_name=backup_subdir)
            _atomic_write_json(path, validated, max_bytes=_MAX_MAP_JSON_BYTES)
            if updated_proj is not None and entry.get("projectPath") is not None:
                _atomic_write_json(entry["projectPath"], updated_proj, max_bytes=_MAX_3D_PROJECT_JSON_BYTES)
            if entry["dimension"] == "3d":
                _refresh_compat_3d_mirror(self._dir, entry["id"], path)
            self._meta_cache.pop(str(path), None)
            st = path.stat()
            configured_name, _ = self.read_configured_map()
            loc_mode_now = self.read_localization_mode()
            map_entry = entry["mapEntry"]
            is_active = (map_entry == configured_name) or (bool(loaded_name) and map_entry == loaded_name)
            if entry["dimension"] == "3d" and loc_mode_now == "3d" and is_active and transform_changed:
                self.mark_pending_loc3d_reload(map_entry, saved_transform, loc_state=loc_state)
            needs_loc3d_reload = bool(
                entry["dimension"] == "3d"
                and loc_mode_now == "3d"
                and is_active
                and self.needs_loc3d_reload(map_entry)
            )
            result: dict[str, Any] = {
                "succeed": True,
                "id": entry["id"],
                "name": entry["name"],
                "mapEntry": map_entry,
                "dimension": entry["dimension"],
                "format": entry["format"],
                "displayName": entry["displayName"],
                "updatedAt": int(st.st_mtime * 1000),
                "sizeBytes": st.st_size,
                "backupCreated": bool(backup_path),
                "isActive": is_active,
                "isConfigured": map_entry == configured_name,
                "isLoaded": bool(loaded_name) and map_entry == loaded_name,
                "transformChanged": transform_changed,
                "needsLoc3dReload": needs_loc3d_reload,
            }
            if entry["dimension"] == "3d" and saved_transform is not None:
                result["map2dFromLocalization"] = dict(saved_transform)
            return result


def _parse_map_index_entry(raw: dict[str, Any]) -> str:
    """从 map.json 解析规范地图入口（*.json 或 <asset-id>/project.json），兼容新双字段与旧单字段格式。"""
    raw_name = str(raw.get("name") or "").strip()
    raw_project = str(raw.get("project") or "").strip()
    low_name = raw_name.lower()
    if low_name.startswith(_COMPAT_3D_MAP_PREFIX) and low_name.endswith(".json"):
        if raw_project:
            return raw_project
        asset_id = raw_name[len(_COMPAT_3D_MAP_PREFIX):-5]
        if asset_id and _ASSET_ID_RE.fullmatch(asset_id):
            return f"{asset_id}/project.json"
    if raw_name:
        return raw_name
    return raw_project


def _cleanup_compat_3d_mirrors(root_dir: Path, keep_name: str = "") -> None:
    try:
        for child in root_dir.iterdir():
            fname = child.name
            if fname == keep_name:
                continue
            low = fname.lower()
            if low.startswith(_COMPAT_3D_MAP_PREFIX) and low.endswith(".json"):
                if child.is_file() or child.is_symlink():
                    try:
                        child.unlink()
                    except OSError:
                        pass
    except OSError:
        pass


def _sync_compat_3d_mirror(
    root_dir: Path,
    asset_id: str,
    map2d_path: Path,
    *,
    create_if_missing: bool = True,
) -> str:
    """原子同步根目录下的扁平 2D 兼容文件 __3d_map_2d__<asset_id>.json，确保包含 Objs 字段。"""
    compat_name = f"{_COMPAT_3D_MAP_PREFIX}{asset_id}.json"
    compat_path = root_dir / compat_name
    if not create_if_missing and not compat_path.exists() and not compat_path.is_symlink():
        return ""
    if not map2d_path.is_file():
        return ""
    tmp = root_dir / f".compat_2d.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        raw_bytes = map2d_path.read_bytes()
        src_st = map2d_path.stat()
        has_objs = b'"Objs"' in raw_bytes
        if has_objs:
            try:
                os.link(map2d_path, tmp)
            except OSError:
                shutil.copy2(map2d_path, tmp)
        else:
            parsed = json.loads(raw_bytes.decode("utf-8"))
            if isinstance(parsed, dict) and "Objs" not in parsed:
                parsed["Objs"] = {}
            payload = (json.dumps(parsed, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            with open(tmp, "wb") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.utime(tmp, ns=(src_st.st_atime_ns, src_st.st_mtime_ns))
        os.replace(tmp, compat_path)
        if create_if_missing:
            _cleanup_compat_3d_mirrors(root_dir, keep_name=compat_name)
        return compat_name
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return ""


def _refresh_compat_3d_mirror(root_dir: Path, asset_id: str, map2d_path: Path) -> None:
    """若根目录下存在 7273/SFTP 兼容 2D 镜像 __3d_map_2d__<asset_id>.json，则原子刷新到最新 map_2d.json。"""
    _sync_compat_3d_mirror(root_dir, asset_id, map2d_path, create_if_missing=False)


_ASSET_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_MAX_3D_RUNTIME_ZIP_BYTES = 512 * 1024 * 1024
_MAX_3D_RUNTIME_EXTRACTED_BYTES = 1024 * 1024 * 1024
_MAX_3D_PROJECT_JSON_BYTES = 1024 * 1024
_MAX_3D_NAV_JSON_BYTES = 128 * 1024 * 1024


_RESERVED_ASSET_IDS = {
    "map.json",
    "map_mode.json",
    "mode",
    "3d",
    "publish-draft",
    "publish-3d",
    "localization-state",
    "save-index",
}


def normalize_traverse_asset_id(raw: str) -> str:
    value = str(raw or "").strip()
    low = value.lower()
    if (
        not value
        or not _ASSET_ID_RE.fullmatch(value)
        or ".." in value
        or low in _RESERVED_ASSET_IDS
        or low.endswith(".json")
    ):
        raise VehicleMapError(
            "invalid_asset_id",
            "3D 地图部署编号无效（仅允许字母、数字、._-，长度 1~64，且不能使用保留词或 .json 后缀）",
            400,
        )
    return value


def _safe_rel_path(rel: Any) -> bool:
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or _CTRL_RE.search(rel):
        return False
    return all(part not in ("", ".", "..") for part in rel.split("/"))


def _fsync_dir_tree(root: Path) -> None:
    for base, _dirs, files in os.walk(root):
        for fname in files:
            fd = os.open(os.path.join(base, fname), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        dfd = os.open(base, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)


def _georeference_valid(value: Any) -> bool:
    if not isinstance(value, dict) or value.get("status") not in {"unavailable", "diagnostic", "valid"}:
        return False
    origin = value.get("local_enu_origin")
    matrix = value.get("T_earth_map")
    if not isinstance(origin, list) or len(origin) != 3:
        return False
    if not isinstance(matrix, list) or len(matrix) != 16:
        return False
    return all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))
        for v in (*origin, *matrix)
    )


def _transforms_equal(a: dict[str, float] | None, b: dict[str, float] | None) -> bool:
    if a is None or b is None:
        return a is b
    try:
        return (
            abs(float(a["txMm"]) - float(b["txMm"])) <= 1e-6
            and abs(float(a["tyMm"]) - float(b["tyMm"])) <= 1e-6
            and abs(float(a["yawRad"]) - float(b["yawRad"])) <= 1e-9
        )
    except (KeyError, TypeError, ValueError):
        return False


def _validate_map2d_transform(raw: Any) -> dict[str, float]:
    if not isinstance(raw, dict) or set(raw.keys()) != {"txMm", "tyMm", "yawRad"}:
        raise VehicleMapError("invalid_map_transform", "map2dFromLocalization 字段无效", 400)
    out: dict[str, float] = {}
    for key in ("txMm", "tyMm", "yawRad"):
        val = raw.get(key)
        if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(float(val)):
            raise VehicleMapError("invalid_map_transform", f"map2dFromLocalization.{key} 必须是有限数字", 400)
        out[key] = float(val)
    return out


def _validate_runtime_3d_project(project: Any) -> dict[str, Any]:
    if not isinstance(project, dict) or type(project.get("schemaVersion")) is not int or project.get("schemaVersion") != 2:
        raise VehicleMapError("invalid_3d_runtime", "3D 运行地图必须是 schemaVersion 2", 422)
    allowed_top = {"schemaVersion", "projectId", "name", "localization", "representations", "map2dFromLocalization"}
    if set(project.keys()) - allowed_top:
        raise VehicleMapError("invalid_3d_runtime", "3D 运行地图 project.json 包含多余字段", 422)
    if not isinstance(project.get("projectId"), str) or not project["projectId"].strip():
        raise VehicleMapError("invalid_3d_runtime", "3D 运行地图缺少有效的 projectId", 422)
    if not isinstance(project.get("name"), str) or not project["name"].strip():
        raise VehicleMapError("invalid_3d_runtime", "3D 运行地图缺少有效的 name", 422)
    loc = project.get("localization")
    allowed_loc = {"format_version", "map_id", "version", "coordinate_frame", "georeference"}
    if (
        not isinstance(loc, dict)
        or (set(loc.keys()) - allowed_loc)
        or type(loc.get("format_version")) is not int
        or loc.get("format_version") != 13
        or not isinstance(loc.get("map_id"), str)
        or not loc["map_id"].strip()
        or type(loc.get("version")) is not int
        or loc["version"] < 1
        or loc.get("coordinate_frame") != "map"
        or ("georeference" in loc and not _georeference_valid(loc["georeference"]))
    ):
        raise VehicleMapError("invalid_3d_runtime", "3D 运行地图缺少有效的 localization 身份", 422)
    t = project.get("map2dFromLocalization")
    if (
        not isinstance(t, dict)
        or set(t.keys()) != {"txMm", "tyMm", "yawRad"}
        or not all(isinstance(t.get(k), (int, float)) and not isinstance(t.get(k), bool) and math.isfinite(float(t[k])) for k in ("txMm", "tyMm", "yawRad"))
    ):
        raise VehicleMapError("invalid_3d_runtime", "3D 运行地图 map2dFromLocalization 无效", 422)
    reps = project.get("representations")
    if not isinstance(reps, list) or len(reps) != 2:
        raise VehicleMapError("invalid_3d_runtime", "3D 运行地图必须只包含二维导航图与三维点云（不能含 engine-state）", 422)
    seen_roles: set[str] = set()
    seen_paths: set[str] = set()
    for item in reps:
        if not isinstance(item, dict) or set(item.keys()) != {"role", "kind", "path"}:
            raise VehicleMapError("invalid_3d_runtime", "3D 运行地图 representation 字段无效", 422)
        if not _safe_rel_path(item["path"]) or item["role"] in seen_roles or item["path"] in seen_paths:
            raise VehicleMapError("invalid_3d_runtime", "3D 运行地图 representation 路径或角色重复/非法", 422)
        seen_roles.add(item["role"])
        seen_paths.add(item["path"])
    pairs = {(item["role"], item["kind"]) for item in reps}
    if pairs != {("navigation-map-2d", "localization-map-2d"), ("localization-map-3d", "point-cloud")}:
        raise VehicleMapError("invalid_3d_runtime", "3D 运行地图 representation 集合不符合部署合同", 422)
    return project


class TraverseMapDeployService:
    """车端 3D 运行地图发布服务（默认写入 jarvisMapDir 下的 <asset-id>/ + 统一 map.json）。

    只发布不含 MCAP 的 schema 2 运行地图；不改动 localization.json 或 localization3d.enable。
    """

    def __init__(self, cfg: dict[str, Any]):
        maps_cfg = cfg.get("maps") or {}
        raw_dir = str(
            maps_cfg.get("traverseProjectsDir")
            or maps_cfg.get("jarvisMapDir")
            or "/usr/local/urobot/params/map"
        ).strip()
        self._dir = Path(raw_dir)
        self._write_lock = _dir_lock_for(self._dir)

    @property
    def projects_dir(self) -> Path:
        return self._dir

    def read_selected(self) -> tuple[str, bool]:
        if not self._dir.is_dir():
            return "", False
        idx = self._dir / "map.json"
        if not idx.is_file():
            return "", False
        try:
            raw = json.loads(idx.read_text(encoding="utf-8"))
        except Exception:
            return "", False
        if not isinstance(raw, dict):
            return "", False
        name = _parse_map_index_entry(raw)
        if not _safe_rel_path(name) or not name.endswith("/project.json"):
            return "", False
        return name, True

    def list_deployed(self) -> dict[str, Any]:
        selected_name, selected_valid = self.read_selected()
        items: list[dict[str, Any]] = []
        if self._dir.is_dir():
            for child in sorted(self._dir.iterdir(), key=lambda p: p.name.lower()):
                if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
                    continue
                proj_path = child / "project.json"
                if proj_path.is_symlink() or not proj_path.is_file():
                    continue
                try:
                    proj = json.loads(proj_path.read_text(encoding="utf-8"))
                    _validate_runtime_3d_project(proj)
                    st = proj_path.stat()
                    rel_entry = f"{child.name}/project.json"
                    items.append({
                        "assetId": child.name,
                        "name": proj["name"],
                        "projectId": proj["projectId"],
                        "projectFile": str(proj_path),
                        "relativeEntry": rel_entry,
                        "isSelected": selected_valid and selected_name == rel_entry,
                        "updatedAt": int(st.st_mtime * 1000),
                        "localization": proj["localization"],
                    })
                except Exception:
                    continue
        items.sort(key=lambda item: (0 if item["isSelected"] else 1, -int(item["updatedAt"]), item["assetId"]))
        return {
            "available": self._dir.is_dir(),
            "dir": str(self._dir),
            "indexFile": str(self._dir / "map.json"),
            "selectedName": selected_name if selected_valid else "",
            "items": items,
        }

    def preflight_deploy(self, asset_id: str, *, overwrite: bool = False) -> str:
        """在向建图服务拉取大包前先做编号、冲突与当前选中不可覆写校验。"""
        clean_id = normalize_traverse_asset_id(asset_id)
        sel, sel_ok = self.read_selected()
        if sel_ok and sel == f"{clean_id}/project.json":
            raise VehicleMapError(
                "active_map_immutable",
                f"不能原地覆盖当前已选中的 3D 运行地图 {clean_id}，请使用新编号发布以原子切换",
                409,
            )
        if self._dir.is_dir():
            root_resolved = self._dir.resolve()
            raw_final = root_resolved / clean_id
            if raw_final.is_symlink():
                raise VehicleMapError("invalid_asset_id", "禁止向符号链接路径发布 3D 运行地图", 400)
            final_dir = raw_final.resolve()
            if final_dir.parent != root_resolved:
                raise VehicleMapError("invalid_asset_id", "部署路径越界", 400)
            if final_dir.exists() and not overwrite:
                raise VehicleMapError("map_exists", f"3D 运行地图 {clean_id} 已存在，请更换编号或允许覆盖", 409)
        return clean_id

    def deploy_runtime_zip(
        self,
        asset_id: str,
        zip_bytes: bytes,
        *,
        overwrite: bool = False,
        activate: bool = False,
        loaded_name: str = "",
    ) -> dict[str, Any]:
        clean_id = normalize_traverse_asset_id(asset_id)
        if not zip_bytes or len(zip_bytes) > _MAX_3D_RUNTIME_ZIP_BYTES:
            raise VehicleMapError("invalid_3d_runtime", "3D 运行地图 ZIP 为空或超出上限", 400)
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
        except zipfile.BadZipFile as exc:
            raise VehicleMapError("invalid_3d_runtime", "3D 运行地图不是合法 ZIP", 422) from exc

        with self._write_lock:
            sel, sel_ok = self.read_selected()
            rel_entry_check = f"{clean_id}/project.json"
            if (sel_ok and sel == rel_entry_check) or (loaded_name and loaded_name == rel_entry_check):
                raise VehicleMapError(
                    "active_map_immutable",
                    f"不能原地覆盖当前已选中或车端已加载的 3D 运行地图 {clean_id}，请使用新编号发布以原子切换",
                    409,
                )
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise VehicleMapError("deploy_dir_error", f"无法创建 3D 部署目录：{exc}", 503) from exc

            root_resolved = self._dir.resolve()
            raw_final = root_resolved / clean_id
            if raw_final.is_symlink():
                raise VehicleMapError("invalid_asset_id", "禁止向符号链接路径发布 3D 运行地图", 400)
            final_dir = raw_final.resolve()
            if final_dir.parent != root_resolved:
                raise VehicleMapError("invalid_asset_id", "部署路径越界", 400)
            if final_dir.exists() and not overwrite:
                raise VehicleMapError("map_exists", f"3D 运行地图 {clean_id} 已存在，请更换编号或允许覆盖", 409)

            staging = root_resolved / f".staging-{clean_id}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
            staging.mkdir(parents=True, exist_ok=False)
            backup_old: Path | None = None
            try:
                try:
                    with zf:
                        infos = zf.infolist()
                        if not infos or len(infos) > 16:
                            raise VehicleMapError("invalid_3d_runtime", "3D 运行地图 ZIP 文件数量无效", 422)
                        seen: set[str] = set()
                        total_bytes = 0
                        for info in infos:
                            fname = info.filename
                            if info.is_dir() or fname.endswith("/") or stat.S_ISLNK(info.external_attr >> 16):
                                raise VehicleMapError("invalid_3d_runtime", "3D 运行地图 ZIP 包含目录或符号链接", 422)
                            if not _safe_rel_path(fname) or fname in seen:
                                raise VehicleMapError("invalid_3d_runtime", f"3D 运行地图 ZIP 包含非法或重复路径：{fname}", 422)
                            seen.add(fname)
                            dst = (staging / fname).resolve()
                            if staging.resolve() not in dst.parents:
                                raise VehicleMapError("invalid_3d_runtime", "3D 运行地图 ZIP 路径越界", 422)
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            with zf.open(info, "r") as src, open(dst, "wb") as out:
                                while True:
                                    chunk = src.read(1 << 20)
                                    if not chunk:
                                        break
                                    total_bytes += len(chunk)
                                    if total_bytes > _MAX_3D_RUNTIME_EXTRACTED_BYTES:
                                        raise VehicleMapError("invalid_3d_runtime", "3D 运行地图解压体积超限", 413)
                                    out.write(chunk)
                except (zipfile.BadZipFile, zlib.error, FileExistsError, IsADirectoryError) as exc:
                    raise VehicleMapError("invalid_3d_runtime", "3D 运行地图 ZIP 解压失败或已损坏", 422) from exc

                proj_path = staging / "project.json"
                if not proj_path.is_file() or proj_path.stat().st_size > _MAX_3D_PROJECT_JSON_BYTES:
                    raise VehicleMapError("invalid_3d_runtime", "3D 运行地图缺少有效的 project.json", 422)
                try:
                    proj = json.loads(proj_path.read_text(encoding="utf-8"))
                except Exception as exc:
                    raise VehicleMapError("invalid_3d_runtime", "project.json 解析失败", 422) from exc
                _validate_runtime_3d_project(proj)

                expected = {"project.json"} | {item["path"] for item in proj["representations"]}
                if seen != expected:
                    raise VehicleMapError("invalid_3d_runtime", "3D 运行地图文件清单与 project.json 不一致", 422)

                nav_rep = next(item for item in proj["representations"] if item["role"] == "navigation-map-2d")
                cloud_rep = next(item for item in proj["representations"] if item["role"] == "localization-map-3d")
                nav_file = staging / nav_rep["path"]
                if nav_file.stat().st_size > _MAX_3D_NAV_JSON_BYTES:
                    raise VehicleMapError("invalid_3d_runtime", "3D 运行地图中的二维导航图超出体积上限", 413)
                try:
                    nav_doc = validate_umcl_data(json.loads(nav_file.read_text(encoding="utf-8")))
                    if "Objs" not in nav_doc:
                        nav_doc["Objs"] = {}
                        _atomic_write_json(nav_file, nav_doc, max_bytes=_MAX_3D_NAV_JSON_BYTES)
                except VehicleMapError:
                    raise
                except Exception as exc:
                    raise VehicleMapError("invalid_3d_runtime", "3D 运行地图中的二维导航图无效", 422) from exc
                if (staging / cloud_rep["path"]).stat().st_size <= 0:
                    raise VehicleMapError("invalid_3d_runtime", "3D 运行地图中的点云文件为空", 422)

                _fsync_dir_tree(staging)

                # 先完整发布运行地图目录，再（可选）原子更新选择索引 projects/map.json
                if final_dir.exists():
                    backup_old = root_resolved / f".old-{clean_id}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
                    os.rename(final_dir, backup_old)
                try:
                    os.rename(staging, final_dir)
                except Exception:
                    if backup_old is not None and backup_old.exists() and not final_dir.exists():
                        os.rename(backup_old, final_dir)
                    raise
                if backup_old is not None and backup_old.exists():
                    shutil.rmtree(backup_old, ignore_errors=True)

                dfd = os.open(str(root_resolved), os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)

                rel_entry = f"{clean_id}/project.json"
                if activate:
                    if not (final_dir / "project.json").is_file():
                        raise VehicleMapError("deploy_failed", "发布目录缺少 project.json，拒绝更新索引", 500)
                    compat_name = _sync_compat_3d_mirror(
                        root_resolved, clean_id, final_dir / nav_rep["path"], create_if_missing=True
                    )
                    idx_path = root_resolved / "map.json"
                    idx_payload: dict[str, Any] = {
                        "name": compat_name or f"{_COMPAT_3D_MAP_PREFIX}{clean_id}.json",
                        "project": rel_entry,
                    }
                    _atomic_write_json(idx_path, idx_payload)
                    selected_name = rel_entry
                else:
                    _refresh_compat_3d_mirror(root_resolved, clean_id, final_dir / nav_rep["path"])
                    sel, ok = self.read_selected()
                    selected_name = sel if ok else ""

                return {
                    "succeed": True,
                    "assetId": clean_id,
                    "name": proj["name"],
                    "projectId": proj["projectId"],
                    "projectFile": str(final_dir / "project.json"),
                    "indexFile": str(root_resolved / "map.json"),
                    "relativeEntry": rel_entry,
                    "activated": bool(activate),
                    "selectedName": selected_name,
                    "localization": proj["localization"],
                    "files": sorted(expected),
                }
            finally:
                if staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)
