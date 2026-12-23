"""主激光轮廓比对与一键自动重定位闭环服务（纯 NumPy，零外部视觉/scipy 依赖）。

职责：
1. 仅提取车端主激光 `laser` 点云，按当前上报 pose 逆变换回机器人车体坐标系 base_link；
2. 对当前地图 2D 障碍点云 `ObsPoints` 构建并缓存双分辨率精确二维欧氏距离变换场（低峰值内存、全量指纹无碰撞）；
3. 执行全局由粗到精搜索（按空间格点防单峰吞噬 + 动态 Stage 2 搜索半径覆盖大地图步长 + 双线性插值精修 + 站点种子），
   计算重合率、平均误差、车体障碍净空、角域覆盖、走廊/平行双墙滑移敏感度与 Top-1/Top-2 对称歧义裕度；
4. 高置信且无歧义时自动触发 `/api/control/localize` 并基于车端新位姿收敛 + 定位状态/诊断/评分闭环验证；
   存在对称歧义、走廊滑移或置信度偏低时返回 Top-K 候选与对齐后主激光轮廓预览，人工确认前即时复核实时激光一致性消除 TOCTOU。
"""
from __future__ import annotations

import asyncio
import hashlib
import math
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator

import numpy as np

from ..config import now_ms

# ---- 匹配与安全阈值 ----
MIN_LASER_POINTS = 12
MIN_LASER_SPAN_MM = 300.0
LASER_MIN_RANGE_MM = 150.0
LASER_MAX_RANGE_MM = 25000.0
LOCAL_VOXEL_MM = 80.0
MAX_COARSE_PTS = 72
MAX_MED_PTS = 120
MAX_FINE_PTS = 240
MAX_PREVIEW_PTS = 180

# 高置信自动下发门槛（全部满足才 auto_apply，否则 needs_confirm 预览待人工确认）
AUTO_MIN_SCORE = 0.72
AUTO_MIN_INLIER_RATIO = 0.65
AUTO_MAX_MEAN_ERR_MM = 160.0
AUTO_MIN_MARGIN = 0.08
AUTO_MIN_COVERAGE = 0.22
AUTO_MIN_EIG_RATIO = 0.015
MIN_ROBOT_CLEARANCE_MM = 180.0
CORRIDOR_SLIP_SHIFT_MM = 400.0
CORRIDOR_MIN_SCORE_DROP = 0.035

# 闭环收敛容差
VERIFY_POSE_DIST_MM = 600.0
VERIFY_POSE_YAW_DEG = 15.0
VERIFY_MIN_SCORE_PCT = 60

# 缓存与会话参数
_MAX_FIELD_CACHE = 4
_SESSION_TTL_S = 60.0
_MAX_SESSIONS = 16


class AutoLocalizeError(Exception):
    def __init__(self, code: str, message: str = "", status: int = 400):
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.status = status


def normalize_angle_deg(deg: float) -> float:
    """归一化角度到 [-180, 180)。"""
    return (float(deg) + 180.0) % 360.0 - 180.0


def angle_diff_deg(a: float, b: float) -> float:
    """两角度最小绝对差值 [0, 180]。"""
    return abs(normalize_angle_deg(a - b))


def normalize_score_pct(raw: Any) -> int | None:
    """将车端定位分归一化为 0..100 整数百分比。

    - 真车口径：整型千分制 0..1000（如 938 -> 94%，1 -> 0%，0 -> 0%），禁止把整型 1 误判为 100%。
    - Mock 小数口径：浮点 (0.0, 1.0]（如 0.98 -> 98%）。
    """
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        if raw < 0:
            return None
        return max(0, min(100, int(round(raw / 10.0))))
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v < 0.0:
        return None
    if isinstance(raw, float) and 0.0 < v <= 1.0:
        pct = v * 100.0
    elif isinstance(raw, str) and "." in raw and 0.0 < v <= 1.0:
        pct = v * 100.0
    else:
        pct = v / 10.0
    return max(0, min(100, int(round(pct))))


def parse_pose(raw: Any) -> tuple[float, float, float] | None:
    """解析 /api/state 的 pose（'x,y,th' 或 [x, y, th]），返回 (x_mm, y_mm, th_deg)。"""
    vals: list[float] = []
    if isinstance(raw, (list, tuple)):
        if len(raw) < 3:
            return None
        for item in raw[:3]:
            try:
                vals.append(float(item))
            except (TypeError, ValueError):
                return None
    elif isinstance(raw, str):
        parts = [p.strip() for p in raw.replace(",", " ").split() if p.strip()]
        if len(parts) < 3:
            return None
        for item in parts[:3]:
            try:
                vals.append(float(item))
            except ValueError:
                return None
    else:
        return None
    if len(vals) < 3 or not all(math.isfinite(v) for v in vals):
        return None
    return vals[0], vals[1], vals[2]


def parse_laser_points_str(points_str: Any) -> np.ndarray:
    """解析 laser_data.data[i].points 空格分隔坐标串为 (N, 2) float32 数组（mm）。"""
    if not isinstance(points_str, str) or not points_str.strip():
        return np.empty((0, 2), dtype=np.float32)
    arr = np.fromstring(points_str, sep=" ", dtype=np.float32)
    n = (arr.size // 2) * 2
    if n < 2:
        return np.empty((0, 2), dtype=np.float32)
    pts = arr[:n].reshape(-1, 2)
    mask = np.isfinite(pts[:, 0]) & np.isfinite(pts[:, 1])
    return pts[mask]


def extract_main_laser_local(state: dict[str, Any]) -> tuple[np.ndarray, int]:
    """仅提取主激光 `laser` 并按当前 pose 逆变换回机器人车体坐标系 base_link（mm）。"""
    pose = parse_pose(state.get("pose"))
    if pose is None:
        raise AutoLocalizeError("invalid_robot_pose", "无法读取车端当前位姿，无法逆变换主激光轮廓", 422)
    laser_wrap = state.get("laser_data")
    groups = laser_wrap.get("data") if isinstance(laser_wrap, dict) else None
    if not isinstance(groups, list) or not groups:
        raise AutoLocalizeError("laser_unavailable", "未收到车端激光数据，请检查雷达是否在线", 422)

    main_group = None
    for grp in groups:
        if isinstance(grp, dict) and str(grp.get("name") or "").strip().lower() == "laser":
            main_group = grp
            break
    if main_group is None:
        raise AutoLocalizeError("main_laser_missing", "车端激光数据中缺少主激光（laser）分组", 422)

    pts_global = parse_laser_points_str(main_group.get("points"))
    if pts_global.shape[0] < MIN_LASER_POINTS:
        raise AutoLocalizeError(
            "insufficient_laser_points",
            f"主激光（laser）有效点数不足（当前 {pts_global.shape[0]} 点，至少需 {MIN_LASER_POINTS} 点）",
            422,
        )

    px, py, th_deg = pose
    rad = math.radians(th_deg)
    c = float(math.cos(rad))
    s = float(math.sin(rad))
    dx = pts_global[:, 0] - np.float32(px)
    dy = pts_global[:, 1] - np.float32(py)
    lx = dx * c + dy * s
    ly = -dx * s + dy * c

    r2 = lx * lx + ly * ly
    valid = (r2 >= LASER_MIN_RANGE_MM ** 2) & (r2 <= LASER_MAX_RANGE_MM ** 2)
    lx = lx[valid]
    ly = ly[valid]
    raw_count = int(lx.size)
    if raw_count < MIN_LASER_POINTS:
        raise AutoLocalizeError(
            "insufficient_laser_points",
            f"主激光（laser）过滤自车与远距噪点后仅剩 {raw_count} 点，无法进行轮廓比对",
            422,
        )

    local_pts = np.stack([lx, ly], axis=1).astype(np.float32)
    down = _voxel_downsample(local_pts, LOCAL_VOXEL_MM)
    if down.shape[0] < MIN_LASER_POINTS:
        down = local_pts
    span = float(max(np.ptp(down[:, 0]), np.ptp(down[:, 1])))
    if span < MIN_LASER_SPAN_MM:
        raise AutoLocalizeError(
            "insufficient_laser_points",
            "主激光有效轮廓跨度过小，请检查雷达是否被遮挡",
            422,
        )
    return down, raw_count


def _voxel_downsample(pts: np.ndarray, cell_mm: float) -> np.ndarray:
    """按均匀体素网格降采样并取体素均值，消除近处激光过密偏置。"""
    if pts.shape[0] <= 2:
        return pts
    inv = np.float32(1.0 / max(1.0, cell_mm))
    gx = np.floor(pts[:, 0] * inv).astype(np.int64)
    gy = np.floor(pts[:, 1] * inv).astype(np.int64)
    keys = (gx << 32) ^ (gy & 0xFFFFFFFF)
    order = np.argsort(keys, kind="mergesort")
    sorted_keys = keys[order]
    sorted_pts = pts[order]
    uniq_idx = np.empty(sorted_keys.size, dtype=bool)
    uniq_idx[0] = True
    uniq_idx[1:] = sorted_keys[1:] != sorted_keys[:-1]
    starts = np.flatnonzero(uniq_idx)
    counts = np.diff(np.append(starts, sorted_keys.size)).astype(np.float32)
    sx = np.add.reduceat(sorted_pts[:, 0], starts) / counts
    sy = np.add.reduceat(sorted_pts[:, 1], starts) / counts
    return np.stack([sx, sy], axis=1).astype(np.float32)


def _uniform_subsample(pts: np.ndarray, max_count: int) -> np.ndarray:
    """按极角排序后等距抽样，尽量保留 360° 轮廓特征。"""
    n = pts.shape[0]
    if n <= max_count:
        return pts
    angles = np.arctan2(pts[:, 1], pts[:, 0])
    order = np.argsort(angles)
    idx = np.linspace(0, n - 1, max_count, dtype=np.int32)
    return pts[order[idx]]


def _extract_map_obstacles(map_data: dict[str, Any]) -> tuple[np.ndarray, list[tuple[float, float, float]]]:
    """解析 UMCL 地图的 ObsPoints 与拓扑站点种子。"""
    obs_raw = map_data.get("ObsPoints")
    if not isinstance(obs_raw, list) or not obs_raw:
        raise AutoLocalizeError("map_no_obstacles", "当前地图缺少障碍轮廓点（ObsPoints），无法执行自动轮廓匹配", 422)

    xs_list: list[np.ndarray] = []
    ys_list: list[np.ndarray] = []
    for row in obs_raw:
        if not isinstance(row, list) or len(row) < 2:
            continue
        try:
            x = float(row[0])
            if not math.isfinite(x):
                continue
            ys = np.asarray(row[1:], dtype=np.float32)
            ys = ys[np.isfinite(ys)]
            if ys.size == 0:
                continue
            xs_list.append(np.full(ys.size, x, dtype=np.float32))
            ys_list.append(ys)
        except (TypeError, ValueError):
            continue
    if not xs_list:
        raise AutoLocalizeError("map_no_obstacles", "当前地图没有有效障碍轮廓点，无法执行自动轮廓匹配", 422)

    obs_pts = np.stack([np.concatenate(xs_list), np.concatenate(ys_list)], axis=1)

    seeds: list[tuple[float, float, float]] = []
    objs = map_data.get("Objs")
    if isinstance(objs, dict):
        for grp_name in ("PathPoint", "Dock", "GoalWithHeading", "ChargingPoint"):
            items = objs.get(grp_name)
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                raw_pose = item.get("pose")
                if not isinstance(raw_pose, str):
                    continue
                parts = raw_pose.strip().split()
                if len(parts) < 2:
                    continue
                try:
                    sx = float(parts[0])
                    sy = float(parts[1])
                    sth = float(parts[2]) if len(parts) >= 3 else 0.0
                except ValueError:
                    continue
                if math.isfinite(sx) and math.isfinite(sy) and math.isfinite(sth):
                    seeds.append((sx, sy, normalize_angle_deg(sth)))
    return obs_pts, seeds


def _exact_edt_2d(occ: np.ndarray, res_mm: float, max_dist_mm: float) -> np.ndarray:
    """纯 NumPy 可分离精确二维欧氏距离变换（预分配复用缓冲，低峰值内存）。"""
    h, w = occ.shape
    k_max = max(1, int(math.ceil(max_dist_mm / max(1.0, res_mm))))
    inf_val = np.float32((k_max + 2) ** 2 + 1)
    d1 = np.where(occ, np.float32(0.0), inf_val)

    tmp = d1.copy()
    scratch = np.empty_like(d1)
    kx_lim = min(k_max, max(0, w - 1))
    for k in range(1, kx_lim + 1):
        k2 = np.float32(k * k)
        np.add(d1[:, :-k], k2, out=scratch[:, k:])
        np.minimum(tmp[:, k:], scratch[:, k:], out=tmp[:, k:])
        np.add(d1[:, k:], k2, out=scratch[:, :-k])
        np.minimum(tmp[:, :-k], scratch[:, :-k], out=tmp[:, :-k])

    d2 = tmp.copy()
    ky_lim = min(k_max, max(0, h - 1))
    for k in range(1, ky_lim + 1):
        k2 = np.float32(k * k)
        np.add(tmp[:-k, :], k2, out=scratch[k:, :])
        np.minimum(d2[k:, :], scratch[k:, :], out=d2[k:, :])
        np.add(tmp[k:, :], k2, out=scratch[:-k, :])
        np.minimum(d2[:-k, :], scratch[:-k, :], out=d2[:-k, :])

    np.minimum(d2, np.float32(k_max * k_max), out=d2)
    np.sqrt(d2, out=d2)
    d2 *= np.float32(res_mm)
    np.minimum(d2, np.float32(max_dist_mm), out=d2)
    return d2


@dataclass
class _DistanceGrid:
    min_x: float
    min_y: float
    res_mm: float
    width: int
    height: int
    dist_mm: np.ndarray  # shape (H, W) float32
    like_pad: np.ndarray  # shape (H + 2, W + 2) float32，四边补 0
    max_dist_mm: float


@dataclass
class _MapFieldBundle:
    fingerprint: str
    coarse: _DistanceGrid
    fine: _DistanceGrid
    seed_poses: list[tuple[float, float, float]]
    obs_count: int


def _build_grid(
    obs_pts: np.ndarray,
    min_x: float,
    min_y: float,
    max_x: float,
    max_y: float,
    res_mm: float,
    max_dist_mm: float,
    sigma_mm: float,
) -> _DistanceGrid:
    w = max(2, int(math.ceil((max_x - min_x) / res_mm)) + 1)
    h = max(2, int(math.ceil((max_y - min_y) / res_mm)) + 1)
    occ = np.zeros((h, w), dtype=bool)
    ix = np.clip(np.rint((obs_pts[:, 0] - min_x) / res_mm).astype(np.int32), 0, w - 1)
    iy = np.clip(np.rint((obs_pts[:, 1] - min_y) / res_mm).astype(np.int32), 0, h - 1)
    occ[iy, ix] = True

    dist_mm = _exact_edt_2d(occ, res_mm, max_dist_mm)
    inv_2s2 = np.float32(-0.5 / (sigma_mm * sigma_mm))
    like = np.exp((dist_mm * dist_mm) * inv_2s2).astype(np.float32)
    like[dist_mm >= max_dist_mm - 1e-3] = np.float32(0.0)

    like_pad = np.zeros((h + 2, w + 2), dtype=np.float32)
    like_pad[1:-1, 1:-1] = like
    return _DistanceGrid(
        min_x=min_x,
        min_y=min_y,
        res_mm=res_mm,
        width=w,
        height=h,
        dist_mm=dist_mm,
        like_pad=like_pad,
        max_dist_mm=max_dist_mm,
    )


def _obs_fingerprint(map_name: str, obs_pts: np.ndarray) -> str:
    """对全量障碍点数组计算指纹，避免地图编辑后局部改动撞缓存。"""
    h = hashlib.md5()
    h.update(map_name.encode("utf-8", errors="ignore"))
    h.update(str(obs_pts.shape).encode("ascii"))
    if obs_pts.shape[0] > 0:
        h.update(np.ascontiguousarray(obs_pts, dtype=np.float32).tobytes())
    return h.hexdigest()


class _MapFieldCache:
    def __init__(self, max_items: int = _MAX_FIELD_CACHE):
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, _MapFieldBundle] = OrderedDict()
        self._max_items = max_items

    def get_or_build(self, map_name: str, map_data: dict[str, Any]) -> _MapFieldBundle:
        obs_pts, seed_poses = _extract_map_obstacles(map_data)
        fp = _obs_fingerprint(map_name, obs_pts)
        with self._lock:
            cached = self._cache.get(fp)
            if cached is not None:
                self._cache.move_to_end(fp)
                return cached

        margin = 1000.0
        min_x = float(np.min(obs_pts[:, 0])) - margin
        max_x = float(np.max(obs_pts[:, 0])) + margin
        min_y = float(np.min(obs_pts[:, 1])) - margin
        max_y = float(np.max(obs_pts[:, 1])) + margin
        span = max(max_x - min_x, max_y - min_y, 1000.0)

        res_c = max(250.0, span / 320.0)
        # 精网格常规上限 80mm，同时按单边 <=2400 格做硬上限防极端离群点 OOM
        res_f = max(50.0, min(80.0, span / 1600.0), span / 2400.0)

        # 预估粗搜索步长并相应放宽粗场平滑半径，确保大图非格点位姿仍落在粗峰吸引域内
        est_free_cells = max(1.0, ((max_x - min_x) / res_c) * ((max_y - min_y) / res_c) * 0.75)
        est_stride = max(1, int(math.ceil(math.sqrt(est_free_cells / 5500.0))))
        est_coarse_step = res_c * est_stride
        coarse_sigma = max(420.0, min(1100.0, 0.55 * est_coarse_step))
        coarse_max_d = max(1500.0, min(3200.0, coarse_sigma * 3.0))

        coarse = _build_grid(obs_pts, min_x, min_y, max_x, max_y, res_c, max_dist_mm=coarse_max_d, sigma_mm=coarse_sigma)
        fine = _build_grid(obs_pts, min_x, min_y, max_x, max_y, res_f, max_dist_mm=500.0, sigma_mm=140.0)
        bundle = _MapFieldBundle(
            fingerprint=fp,
            coarse=coarse,
            fine=fine,
            seed_poses=seed_poses,
            obs_count=int(obs_pts.shape[0]),
        )
        with self._lock:
            self._cache[fp] = bundle
            self._cache.move_to_end(fp)
            while len(self._cache) > self._max_items:
                self._cache.popitem(last=False)
        return bundle


_FIELD_CACHE = _MapFieldCache()


def _sample_like_bilinear(grid: _DistanceGrid, wx: np.ndarray, wy: np.ndarray) -> np.ndarray:
    """在带 1 圈零边界的 like_pad 上执行双线性插值，消除 50-80mm 网格量化抖动。"""
    fx = (wx - np.float32(grid.min_x)) * np.float32(1.0 / grid.res_mm) + np.float32(1.0)
    fy = (wy - np.float32(grid.min_y)) * np.float32(1.0 / grid.res_mm) + np.float32(1.0)
    max_x = float(grid.width)
    max_y = float(grid.height)
    fx = np.clip(fx, np.float32(0.0), np.float32(max_x))
    fy = np.clip(fy, np.float32(0.0), np.float32(max_y))

    x0 = np.floor(fx).astype(np.int32)
    y0 = np.floor(fy).astype(np.int32)
    dx = fx - x0
    dy = fy - y0
    x1 = x0 + 1
    y1 = y0 + 1

    lp = grid.like_pad
    v00 = lp[y0, x0]
    v10 = lp[y0, x1]
    v01 = lp[y1, x0]
    v11 = lp[y1, x1]
    return (v00 * (1.0 - dx) + v10 * dx) * (1.0 - dy) + (v01 * (1.0 - dx) + v11 * dx) * dy


def _eval_poses_on_grid(
    grid: _DistanceGrid,
    local_pts: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    yaws_deg: np.ndarray,
    *,
    clearance_min_mm: float = MIN_ROBOT_CLEARANCE_MM,
    bilinear: bool = False,
) -> np.ndarray:
    """批量评估一组 (xs[i], ys[i], yaws_deg[i]) 在似然场上的得分。"""
    n_poses = xs.size
    if n_poses == 0:
        return np.empty(0, dtype=np.float32)

    rads = np.deg2rad(yaws_deg.astype(np.float32))
    cos_a = np.cos(rads)
    sin_a = np.sin(rads)

    lx = local_pts[:, 0]
    ly = local_pts[:, 1]
    wx = xs[:, None] + cos_a[:, None] * lx[None, :] - sin_a[:, None] * ly[None, :]
    wy = ys[:, None] + sin_a[:, None] * lx[None, :] + cos_a[:, None] * ly[None, :]

    if bilinear:
        scores = _sample_like_bilinear(grid, wx, wy).mean(axis=1)
    else:
        inv_res = np.float32(1.0 / grid.res_mm)
        ix = np.clip(np.rint((wx - np.float32(grid.min_x)) * inv_res).astype(np.int32) + 1, 0, grid.width + 1)
        iy = np.clip(np.rint((wy - np.float32(grid.min_y)) * inv_res).astype(np.int32) + 1, 0, grid.height + 1)
        scores = grid.like_pad[iy, ix].mean(axis=1)

    if clearance_min_mm > 0:
        inv_res = np.float32(1.0 / grid.res_mm)
        cx = np.rint((xs - np.float32(grid.min_x)) * inv_res).astype(np.int32)
        cy = np.rint((ys - np.float32(grid.min_y)) * inv_res).astype(np.int32)
        inb = (cx >= 0) & (cx < grid.width) & (cy >= 0) & (cy < grid.height)
        clr = np.zeros(n_poses, dtype=np.float32)
        if np.any(inb):
            clr[inb] = grid.dist_mm[cy[inb], cx[inb]]
        scores = np.where((~inb) | (clr < clearance_min_mm), scores * np.float32(0.25), scores)
    return scores


def _nms_poses(
    poses: list[tuple[float, float, float, float]],
    *,
    min_dist_mm: float,
    min_yaw_deg: float,
    limit: int,
) -> list[tuple[float, float, float, float]]:
    """按得分降序执行位姿空间非极大值抑制，每个元素为 (score, x, y, yaw_deg)。"""
    ordered = sorted(poses, key=lambda t: t[0], reverse=True)
    kept: list[tuple[float, float, float, float]] = []
    d2_lim = min_dist_mm * min_dist_mm
    for item in ordered:
        _, x, y, yaw = item
        duplicate = False
        for _, kx, ky, kyaw in kept:
            dx = x - kx
            dy = y - ky
            if dx * dx + dy * dy < d2_lim and angle_diff_deg(yaw, kyaw) < min_yaw_deg:
                duplicate = True
                break
        if not duplicate:
            kept.append(item)
            if len(kept) >= limit:
                break
    return kept


def _corridor_slip_check(
    grid: _DistanceGrid,
    local_pts: np.ndarray,
    x_mm: float,
    y_mm: float,
    yaw_deg: float,
    base_score: float,
) -> tuple[bool, float]:
    """检测沿任意水平轴平移 ±400mm 时的最小得分下降量，识别平行双墙/长走廊滑移退化。"""
    shift = CORRIDOR_SLIP_SHIFT_MM
    axes = [(1.0, 0.0), (0.0, 1.0), (0.7071, 0.7071), (0.7071, -0.7071)]
    xs: list[float] = []
    ys: list[float] = []
    yaws: list[float] = []
    for ux, uy in axes:
        xs.extend([x_mm + ux * shift, x_mm - ux * shift])
        ys.extend([y_mm + uy * shift, y_mm - uy * shift])
        yaws.extend([yaw_deg, yaw_deg])
    sc = _eval_poses_on_grid(
        grid,
        local_pts,
        np.asarray(xs, dtype=np.float32),
        np.asarray(ys, dtype=np.float32),
        np.asarray(yaws, dtype=np.float32),
        clearance_min_mm=0.0,
        bilinear=True,
    )
    min_axis_drop = 1.0
    for i in range(len(axes)):
        s_pos = float(sc[2 * i])
        s_neg = float(sc[2 * i + 1])
        # 沿走廊轴双向平移均几乎无得分衰减 -> 强滑移歧义
        axis_drop = base_score - min(s_pos, s_neg)
        if axis_drop < min_axis_drop:
            min_axis_drop = axis_drop
    return min_axis_drop < CORRIDOR_MIN_SCORE_DROP, round(min_axis_drop, 4)


def _score_candidate_detail(
    grid: _DistanceGrid,
    local_pts: np.ndarray,
    x_mm: float,
    y_mm: float,
    yaw_deg: float,
    *,
    include_preview: bool = True,
) -> dict[str, Any]:
    rad = math.radians(yaw_deg)
    c = float(math.cos(rad))
    s = float(math.sin(rad))
    wx = x_mm + local_pts[:, 0] * c - local_pts[:, 1] * s
    wy = y_mm + local_pts[:, 0] * s + local_pts[:, 1] * c

    ix = np.rint((wx - grid.min_x) / grid.res_mm).astype(np.int32)
    iy = np.rint((wy - grid.min_y) / grid.res_mm).astype(np.int32)
    inb = (ix >= 0) & (ix < grid.width) & (iy >= 0) & (iy < grid.height)

    dists = np.full(local_pts.shape[0], grid.max_dist_mm, dtype=np.float32)
    if np.any(inb):
        dists[inb] = grid.dist_mm[iy[inb], ix[inb]]

    like = np.exp(-0.5 * (dists / np.float32(140.0)) ** 2)
    like[dists >= grid.max_dist_mm - 1e-3] = 0.0
    score = float(np.mean(like))

    inlier_mask = dists <= 200.0
    inlier_ratio = float(np.mean(inlier_mask))
    mean_err = float(np.mean(dists[inlier_mask])) if np.any(inlier_mask) else float(np.mean(dists))

    cx = int(round((x_mm - grid.min_x) / grid.res_mm))
    cy = int(round((y_mm - grid.min_y) / grid.res_mm))
    in_map_bounds = 0 <= cx < grid.width and 0 <= cy < grid.height
    clearance_mm = float(grid.dist_mm[cy, cx]) if in_map_bounds else 0.0
    clearance_ok = in_map_bounds and clearance_mm >= MIN_ROBOT_CLEARANCE_MM

    coverage = 0.0
    eig_ratio = 0.0
    if int(np.sum(inlier_mask)) >= 4:
        in_local = local_pts[inlier_mask]
        ang = np.arctan2(in_local[:, 1], in_local[:, 0])
        sectors = np.floor(((ang + math.pi) / (2.0 * math.pi)) * 18.0).astype(np.int32) % 18
        coverage = float(np.unique(sectors).size) / 18.0
        centered = in_local - np.mean(in_local, axis=0, keepdims=True)
        cov = (centered.T @ centered) / max(1, in_local.shape[0])
        evals = np.linalg.eigvalsh(cov)
        if evals[-1] > 1e-3:
            eig_ratio = float(max(0.0, evals[0]) / evals[-1])

    line_ambiguous = eig_ratio < AUTO_MIN_EIG_RATIO
    corridor_ambiguous, slip_drop = _corridor_slip_check(grid, local_pts, x_mm, y_mm, yaw_deg, score)

    preview_flat: list[int] = []
    if include_preview:
        preview_src = _uniform_subsample(local_pts, MAX_PREVIEW_PTS)
        pwx = x_mm + preview_src[:, 0] * c - preview_src[:, 1] * s
        pwy = y_mm + preview_src[:, 0] * s + preview_src[:, 1] * c
        for px_i, py_i in zip(pwx.tolist(), pwy.tolist()):
            preview_flat.append(int(round(px_i)))
            preview_flat.append(int(round(py_i)))

    return {
        "poseX": int(round(x_mm)),
        "poseY": int(round(y_mm)),
        "poseTh": int(round(normalize_angle_deg(yaw_deg))),
        "score": round(score, 4),
        "inlierRatio": round(inlier_ratio, 4),
        "meanErrorMm": round(mean_err, 1),
        "coverage": round(coverage, 3),
        "eigRatio": round(eig_ratio, 4),
        "clearanceMm": round(clearance_mm, 1),
        "clearanceOk": bool(clearance_ok),
        "lineAmbiguous": bool(line_ambiguous),
        "corridorAmbiguous": bool(corridor_ambiguous),
        "slipScoreDrop": slip_drop,
        "previewPoints": preview_flat,
    }


def verify_live_candidate_consistency(
    state: dict[str, Any],
    map_name: str,
    map_data: dict[str, Any],
    candidate: dict[str, Any],
) -> tuple[bool, dict[str, Any]]:
    """人工确认前使用最新主激光复验候选位姿一致性，防预览窗口内车体位移 TOCTOU。"""
    local_pts, _ = extract_main_laser_local(state)
    bundle = _FIELD_CACHE.get_or_build(map_name, map_data)
    fine_pts = _uniform_subsample(local_pts, MAX_FINE_PTS)
    live = _score_candidate_detail(
        bundle.fine,
        fine_pts,
        float(candidate["poseX"]),
        float(candidate["poseY"]),
        float(candidate["poseTh"]),
        include_preview=False,
    )
    prev_score = float(candidate.get("score") or 0.0)
    prev_inlier = float(candidate.get("inlierRatio") or 0.0)
    min_score = max(0.35, prev_score - 0.25)
    min_inlier = max(0.30, prev_inlier - 0.25)
    ok = live["score"] >= min_score and live["inlierRatio"] >= min_inlier
    return ok, live


def match_main_laser_to_map(
    state: dict[str, Any],
    map_name: str,
    map_data: dict[str, Any],
    *,
    top_k: int = 5,
) -> dict[str, Any]:
    """同步计算主激光 `laser` 与当前地图底图 `ObsPoints` 的 Top-K 匹配位姿。"""
    t0 = time.perf_counter()
    local_pts, raw_laser_count = extract_main_laser_local(state)
    bundle = _FIELD_CACHE.get_or_build(map_name, map_data)
    coarse = bundle.coarse
    fine = bundle.fine

    coarse_pts = _uniform_subsample(local_pts, MAX_COARSE_PTS)
    med_pts = _uniform_subsample(local_pts, MAX_MED_PTS)
    fine_pts = _uniform_subsample(local_pts, MAX_FINE_PTS)

    # ---- Stage 1: 全图粗搜索（按空间格点分散采峰，防止单个宽峰吞噬对称候选）----
    free_mask = coarse.dist_mm >= np.float32(MIN_ROBOT_CLEARANCE_MM)
    fy, fx = np.nonzero(free_mask)
    if fx.size == 0:
        fy, fx = np.mgrid[0:coarse.height, 0:coarse.width]
        fx = fx.ravel()
        fy = fy.ravel()

    stride = max(1, int(math.ceil(math.sqrt(max(1, fx.size) / 5500.0))))
    if stride > 1:
        keep = ((fx % stride) == 0) & ((fy % stride) == 0)
        if np.any(keep):
            fx = fx[keep]
            fy = fy[keep]

    coarse_step_mm = coarse.res_mm * stride
    cell_x = (fx + 1).astype(np.int32)
    cell_y = (fy + 1).astype(np.int32)
    n_cells = cell_x.size
    angles_deg = np.arange(-180.0, 180.0, 7.5, dtype=np.float32)  # 48 个航向角
    n_ang = angles_deg.size

    inv_res_c = np.float32(1.0 / coarse.res_mm)
    lx_c = coarse_pts[:, 0] * inv_res_c
    ly_c = coarse_pts[:, 1] * inv_res_c
    w_lim_c = coarse.width + 1
    h_lim_c = coarse.height + 1

    all_scores = np.empty((n_ang, n_cells), dtype=np.float32)
    chunk_size = 1024
    for a_idx, ang in enumerate(angles_deg):
        rad = math.radians(float(ang))
        ca = np.float32(math.cos(rad))
        sa = np.float32(math.sin(rad))
        rx = np.rint(lx_c * ca - ly_c * sa).astype(np.int32)
        ry = np.rint(lx_c * sa + ly_c * ca).astype(np.int32)
        row_out = all_scores[a_idx]
        for start in range(0, n_cells, chunk_size):
            end = min(n_cells, start + chunk_size)
            ix = np.clip(cell_x[start:end, None] + rx[None, :], 0, w_lim_c)
            iy = np.clip(cell_y[start:end, None] + ry[None, :], 0, h_lim_c)
            row_out[start:end] = coarse.like_pad[iy, ix].mean(axis=1)

    # 先按每个空间格点取最优角度，再取全图分散空间格点前 300 名 + 局部高分角度次峰，杜绝单宽峰挤掉对称峰
    best_ang_per_cell = np.argmax(all_scores, axis=0)
    cell_best_scores = all_scores[best_ang_per_cell, np.arange(n_cells)]
    k_cells = min(300, n_cells)
    top_cell_idx = np.argpartition(cell_best_scores, -k_cells)[-k_cells:]

    coarse_peaks: list[tuple[float, float, float, float]] = []
    for c_idx in top_cell_idx.tolist():
        wx = coarse.min_x + float(fx[c_idx]) * coarse.res_mm
        wy = coarse.min_y + float(fy[c_idx]) * coarse.res_mm
        a0 = int(best_ang_per_cell[c_idx])
        coarse_peaks.append((float(all_scores[a0, c_idx]), wx, wy, float(angles_deg[a0])))
        # 额外检查同位置 ±180° 附近的次优角度峰，防原地 180° 对称漏检
        a_opp = (a0 + n_ang // 2) % n_ang
        best_opp = a_opp
        best_opp_sc = float(all_scores[a_opp, c_idx])
        for delta in (-2, -1, 1, 2):
            aa = (a_opp + delta) % n_ang
            v = float(all_scores[aa, c_idx])
            if v > best_opp_sc:
                best_opp_sc = v
                best_opp = aa
        if best_opp_sc >= 0.45:
            coarse_peaks.append((best_opp_sc, wx, wy, float(angles_deg[best_opp])))

    seeds = _nms_poses(
        coarse_peaks,
        min_dist_mm=max(1000.0, coarse_step_mm * 0.9),
        min_yaw_deg=22.0,
        limit=28,
    )

    seed_list: list[tuple[float, float, float]] = [(x, y, yaw) for _, x, y, yaw in seeds]
    # 补充当前上报位姿（及其 ±180°）与地图关键站点作为附加精修种子
    cur_pose = parse_pose(state.get("pose"))
    if cur_pose is not None:
        seed_list.append((cur_pose[0], cur_pose[1], normalize_angle_deg(cur_pose[2])))
        seed_list.append((cur_pose[0], cur_pose[1], normalize_angle_deg(cur_pose[2] + 180.0)))
    if bundle.seed_poses:
        for spx, spy, spth in bundle.seed_poses[:8]:
            seed_list.append((spx, spy, spth))

    # ---- Stage 2 & 3: 动态覆盖半径的中/精/微三级向量化双线性精修 ----
    med_half = max(400.0, min(1400.0, 0.65 * coarse_step_mm))
    med_n = 7 if med_half <= 550.0 else 9
    med_dxy = np.linspace(-med_half, med_half, med_n, dtype=np.float32)
    med_dth = np.array([-8.0, -5.0, -2.0, 0.0, 2.0, 5.0, 8.0], dtype=np.float32)
    mdx_g, mdy_g, mdt_g = np.meshgrid(med_dxy, med_dxy, med_dth, indexing="ij")
    mdx_f, mdy_f, mdt_f = mdx_g.ravel(), mdy_g.ravel(), mdt_g.ravel()

    med_step = float((2.0 * med_half) / max(1, med_n - 1))
    fine_half = max(120.0, min(320.0, 0.8 * med_step))
    fine_dxy = np.linspace(-fine_half, fine_half, 7, dtype=np.float32)
    fine_dth = np.array([-3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0], dtype=np.float32)
    fdx_g, fdy_g, fdt_g = np.meshgrid(fine_dxy, fine_dxy, fine_dth, indexing="ij")
    fdx_f, fdy_f, fdt_f = fdx_g.ravel(), fdy_g.ravel(), fdt_g.ravel()

    micro_half = max(40.0, min(90.0, fine_half / 3.0))
    micro_dxy = np.linspace(-micro_half, micro_half, 5, dtype=np.float32)
    micro_dth = np.array([-1.0, -0.5, 0.0, 0.5, 1.0], dtype=np.float32)
    udx_g, udy_g, udt_g = np.meshgrid(micro_dxy, micro_dxy, micro_dth, indexing="ij")
    udx_f, udy_f, udt_f = udx_g.ravel(), udy_g.ravel(), udt_g.ravel()

    refined: list[tuple[float, float, float, float]] = []
    for sx, sy, syaw in seed_list:
        m_sc = _eval_poses_on_grid(fine, med_pts, sx + mdx_f, sy + mdy_f, syaw + mdt_f, bilinear=False)
        bi = int(np.argmax(m_sc))
        bx, by, byaw = float(sx + mdx_f[bi]), float(sy + mdy_f[bi]), float(syaw + mdt_f[bi])

        f_sc = _eval_poses_on_grid(fine, fine_pts, bx + fdx_f, by + fdy_f, byaw + fdt_f, bilinear=True)
        bi = int(np.argmax(f_sc))
        bx, by, byaw = float(bx + fdx_f[bi]), float(by + fdy_f[bi]), float(byaw + fdt_f[bi])

        u_sc = _eval_poses_on_grid(fine, fine_pts, bx + udx_f, by + udy_f, byaw + udt_f, bilinear=True)
        bi = int(np.argmax(u_sc))
        bx, by, byaw = float(bx + udx_f[bi]), float(by + udy_f[bi]), normalize_angle_deg(float(byaw + udt_f[bi]))
        refined.append((float(u_sc[bi]), bx, by, byaw))

    distinct = _nms_poses(refined, min_dist_mm=800.0, min_yaw_deg=20.0, limit=max(1, top_k))

    candidates: list[dict[str, Any]] = []
    for _, cx, cy, cyaw in distinct:
        detail = _score_candidate_detail(fine, fine_pts, cx, cy, cyaw, include_preview=True)
        candidates.append(detail)
    # 净空合格候选永远排在障碍物内部/越界候选之前
    candidates.sort(key=lambda c: (c["clearanceOk"], c["score"], c["inlierRatio"]), reverse=True)
    for idx, cand in enumerate(candidates, start=1):
        cand["rank"] = idx

    elapsed_ms = int(round((time.perf_counter() - t0) * 1000.0))
    if not candidates or candidates[0]["score"] < 0.25 or candidates[0]["inlierRatio"] < 0.20:
        return {
            "matched": False,
            "decision": "no_match",
            "decisionReason": "未能在当前地图底图中找到与主激光轮廓相符的候选位姿，请确认所选地图正确或改用手动重定位",
            "margin": 0.0,
            "mapFingerprint": bundle.fingerprint,
            "laserPointCount": raw_laser_count,
            "usedPointCount": int(fine_pts.shape[0]),
            "mapObsCount": bundle.obs_count,
            "elapsedMs": elapsed_ms,
            "candidates": candidates,
        }

    top1 = candidates[0]
    top2 = candidates[1] if len(candidates) >= 2 else None
    margin = round(float(top1["score"] - top2["score"]), 4) if top2 is not None else 1.0

    # ---- Stage 4: 高置信无歧义 vs 对称/走廊/低净空/低置信人工确认判定 ----
    reasons: list[str] = []
    if not top1["clearanceOk"]:
        reasons.append(f"候选车体中心距离障碍物过近（仅 {top1['clearanceMm']} mm）")
    if top2 is not None and margin < AUTO_MIN_MARGIN:
        reasons.append(
            f"检测到对称或相似轮廓候选（候选 #1 得分 {round(top1['score'] * 100)}%，候选 #2 得分 {round(top2['score'] * 100)}%，差距仅 {round(margin * 100)}%）"
        )
    if top1["score"] < AUTO_MIN_SCORE or top1["inlierRatio"] < AUTO_MIN_INLIER_RATIO:
        reasons.append(
            f"主激光与地图轮廓重合度偏低（匹配分 {round(top1['score'] * 100)}%，重合率 {round(top1['inlierRatio'] * 100)}%）"
        )
    if top1["meanErrorMm"] > AUTO_MAX_MEAN_ERR_MM:
        reasons.append(f"轮廓平均偏差偏大（{top1['meanErrorMm']} mm）")
    if top1["corridorAmbiguous"]:
        reasons.append("检测到疑似平行双墙/长走廊滑移歧义（沿轴向平移轮廓重合度几乎不变）")
    elif top1["lineAmbiguous"] or top1["coverage"] < AUTO_MIN_COVERAGE:
        reasons.append("主激光可见轮廓几何特征偏单一（存在沿直线墙体滑移风险）")

    if reasons:
        decision = "needs_confirm"
        decision_reason = "；".join(reasons) + "。请在地图上核对主激光轮廓预览后确认，或切换候选/改用手动重定位。"
    else:
        decision = "auto_apply"
        decision_reason = (
            f"主激光轮廓匹配高置信且无明显对称歧义（重合率 {round(top1['inlierRatio'] * 100)}%，平均误差 {top1['meanErrorMm']} mm）"
        )

    return {
        "matched": True,
        "decision": decision,
        "decisionReason": decision_reason,
        "margin": margin,
        "mapFingerprint": bundle.fingerprint,
        "laserPointCount": raw_laser_count,
        "usedPointCount": int(fine_pts.shape[0]),
        "mapObsCount": bundle.obs_count,
        "elapsedMs": elapsed_ms,
        "candidates": candidates,
    }


class AutoLocalizeCoordinator:
    """管理单飞互斥锁、短时预览会话以及下发 `/api/control/localize` 后的状态与位姿闭环验证。"""

    def __init__(self) -> None:
        self._op_lock = asyncio.Lock()
        self._sessions: OrderedDict[str, dict[str, Any]] = OrderedDict()

    @property
    def is_busy(self) -> bool:
        return self._op_lock.locked()

    @asynccontextmanager
    async def operation(self) -> AsyncIterator[None]:
        async with self._op_lock:
            yield

    def _prune_sessions(self) -> None:
        now = time.monotonic()
        expired = [k for k, v in self._sessions.items() if now - v["created_at"] > _SESSION_TTL_S]
        for k in expired:
            self._sessions.pop(k, None)
        while len(self._sessions) > _MAX_SESSIONS:
            self._sessions.popitem(last=False)

    def create_session(
        self,
        map_name: str,
        match_result: dict[str, Any],
        *,
        localization_mode: str = "2d",
        map_epoch: int = 0,
    ) -> str:
        self._prune_sessions()
        sid = f"aloc_{uuid.uuid4().hex[:12]}"
        self._sessions[sid] = {
            "id": sid,
            "map_name": map_name,
            "localization_mode": localization_mode,
            "map_epoch": int(map_epoch),
            "map_fingerprint": str(match_result.get("mapFingerprint") or ""),
            "created_at": time.monotonic(),
            "candidates": match_result.get("candidates") or [],
            "match": match_result,
        }
        return sid

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        self._prune_sessions()
        return self._sessions.get(session_id)

    def drop_session(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    async def apply_and_verify(
        self,
        *,
        jarvis: Any,
        pose: dict[str, int],
        localization_mode: str,
        safety_check: Any,
        motion_check: Any | None = None,
        pre_loc_state: dict[str, Any] | None = None,
        verify_timeout_s: float = 8.0,
        poll_interval_s: float = 0.4,
        settle_delay_s: float = 0.35,
        min_stable_2d_polls: int = 2,
    ) -> dict[str, Any]:
        """下发重定位位姿并严格基于新快照、位姿收敛、健康与评分闭环确认。"""
        t0 = time.perf_counter()
        gate_err = await safety_check()
        if gate_err is not None:
            raise AutoLocalizeError(gate_err[0], gate_err[1], gate_err[2])

        pre_updated_at_ms = int((pre_loc_state or {}).get("updated_at_ms") or 0)
        was_tracking_before = bool(
            isinstance(pre_loc_state, dict)
            and pre_loc_state.get("available")
            and (int(pre_loc_state.get("phase") or -1) == 5 or str(pre_loc_state.get("phase_name") or "") == "TRACKING")
        )

        payload = {
            "target": "pose",
            "poseX": int(pose["poseX"]),
            "poseY": int(pose["poseY"]),
            "poseTh": int(pose["poseTh"]),
        }
        res = await jarvis.control("localize", payload, timeout=10.0)
        if not isinstance(res, dict) or res.get("succeed") is not True:
            err_msg = str((res or {}).get("message") or (res or {}).get("error") or "车端拒绝重定位指令")
            raise AutoLocalizeError("localize_rejected", err_msg, 502)

        t_sent = time.monotonic()
        if settle_delay_s > 0:
            await asyncio.sleep(settle_delay_s)

        deadline = t_sent + max(0.6, verify_timeout_s)
        last_loc: dict[str, Any] | None = None
        last_state: dict[str, Any] | None = None
        last_score_pct: int | None = None
        last_alarm = ""
        last_pose_converged = False
        stable_2d_count = 0
        # 若下发前已处于 TRACKING，至少等待一个完整观测窗口以防旧快照假通过
        min_fresh_elapsed_s = max(settle_delay_s, min(1.1, verify_timeout_s * 0.45)) if was_tracking_before else settle_delay_s

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            req_timeout = min(2.5, max(0.3, remaining))

            # 严禁复用上一轮失败快照：每轮重新清空当轮读数
            st = None
            cur_score_pct: int | None = None
            cur_alarm = ""
            pose_converged = False
            try:
                st = await asyncio.wait_for(jarvis.get_state(), timeout=req_timeout)
            except Exception:
                st = None

            if isinstance(st, dict):
                last_state = st
                cur_score_pct = normalize_score_pct(st.get("score"))
                cur_alarm = str(st.get("alarm") or "")
                last_score_pct = cur_score_pct
                last_alarm = cur_alarm

                # 轮询期间一旦车辆开始运动或路线非空闲，立即中止闭环
                if motion_check is not None:
                    busy = motion_check(st)
                    if busy is not None:
                        return {
                            "converged": False,
                            "reason": busy[0],
                            "message": f"闭环等待期间检测到车辆状态变化（{busy[1]}），已中止自动定位验证",
                            "appliedPose": payload,
                            "localizationState": last_loc,
                            "score": st.get("score"),
                            "scorePct": cur_score_pct,
                            "alarm": cur_alarm,
                            "elapsedMs": int(round((time.perf_counter() - t0) * 1000.0)),
                            "ts": now_ms(),
                        }

                cur_pose = parse_pose(st.get("pose"))
                if cur_pose is not None:
                    dist_err = math.hypot(cur_pose[0] - payload["poseX"], cur_pose[1] - payload["poseY"])
                    yaw_err = angle_diff_deg(cur_pose[2], payload["poseTh"])
                    pose_converged = dist_err <= VERIFY_POSE_DIST_MM and yaw_err <= VERIFY_POSE_YAW_DEG
                last_pose_converged = pose_converged

            if localization_mode == "3d":
                loc_raw: dict[str, Any] | None = None
                rem_loc = deadline - time.monotonic()
                if rem_loc > 0.15:
                    try:
                        loc_resp = await asyncio.wait_for(
                            jarvis.get_localization_state(refresh=True),
                            timeout=min(2.5, rem_loc),
                        )
                        if isinstance(loc_resp, dict):
                            loc_raw = loc_resp
                    except Exception:
                        loc_raw = None
                if isinstance(loc_raw, dict):
                    last_loc = loc_raw
                    avail = bool(loc_raw.get("available"))
                    phase_val = loc_raw.get("phase")
                    phase = int(phase_val) if isinstance(phase_val, (int, float)) and not isinstance(phase_val, bool) else -1
                    phase_name = str(loc_raw.get("phase_name") or "")
                    health_ok = bool(loc_raw.get("health_available"))
                    map_loading = bool(loc_raw.get("map_loading"))
                    map_ready = bool(loc_raw.get("map_ready"))
                    initialized = bool(loc_raw.get("initialized"))
                    switch_state = str(loc_raw.get("switch_state") or "idle")
                    last_map_err = str(loc_raw.get("last_map_error") or "").strip()
                    updated_at_ms = int(loc_raw.get("updated_at_ms") or 0)

                    if avail and (phase == 100 or phase_name == "ERROR"):
                        detail = str(loc_raw.get("detail") or last_map_err or "定位节点报告 ERROR")
                        return {
                            "converged": False,
                            "reason": "loc3d_node_error",
                            "message": f"重定位后定位节点进入异常（ERROR）：{detail}",
                            "appliedPose": payload,
                            "localizationState": loc_raw,
                            "score": (last_state or {}).get("score"),
                            "scorePct": last_score_pct,
                            "alarm": last_alarm,
                            "elapsedMs": int(round((time.perf_counter() - t0) * 1000.0)),
                            "ts": now_ms(),
                        }
                    if avail and (map_loading or switch_state == "loading"):
                        return {
                            "converged": False,
                            "reason": "loc3d_loading",
                            "message": "3D 地图正在重新加载，已停止本次闭环等待",
                            "appliedPose": payload,
                            "localizationState": loc_raw,
                            "score": (last_state or {}).get("score"),
                            "scorePct": last_score_pct,
                            "alarm": last_alarm,
                            "elapsedMs": int(round((time.perf_counter() - t0) * 1000.0)),
                            "ts": now_ms(),
                        }

                    elapsed_since_send = time.monotonic() - t_sent
                    snapshot_fresh = (
                        (updated_at_ms > pre_updated_at_ms if pre_updated_at_ms > 0 else True)
                        and (not was_tracking_before or elapsed_since_send >= min_fresh_elapsed_s)
                    )
                    score_ok = cur_score_pct is not None and cur_score_pct >= VERIFY_MIN_SCORE_PCT
                    if (
                        isinstance(st, dict)
                        and avail
                        and map_ready
                        and initialized
                        and not map_loading
                        and switch_state != "loading"
                        and not last_map_err
                        and (phase == 5 or phase_name == "TRACKING")
                        and health_ok
                        and cur_alarm != "lost"
                        and score_ok
                        and pose_converged
                        and snapshot_fresh
                    ):
                        return {
                            "converged": True,
                            "reason": "tracking_verified",
                            "message": f"自动定位成功，已进入定位跟踪（定位分 {cur_score_pct}%）",
                            "appliedPose": payload,
                            "localizationState": loc_raw,
                            "score": st.get("score"),
                            "scorePct": cur_score_pct,
                            "alarm": cur_alarm,
                            "elapsedMs": int(round((time.perf_counter() - t0) * 1000.0)),
                            "ts": now_ms(),
                        }
            else:
                # 2D 模式严格闭环：位姿已跳变生效 + 无 lost + 明确有效评分 >= 60% + 连续稳定采样
                if (
                    isinstance(st, dict)
                    and pose_converged
                    and cur_alarm != "lost"
                    and cur_score_pct is not None
                    and cur_score_pct >= VERIFY_MIN_SCORE_PCT
                ):
                    stable_2d_count += 1
                    if stable_2d_count >= max(1, min_stable_2d_polls):
                        return {
                            "converged": True,
                            "reason": "pose_verified_2d",
                            "message": f"自动定位成功（2D 定位分 {cur_score_pct}%）",
                            "appliedPose": payload,
                            "localizationState": last_loc,
                            "score": st.get("score"),
                            "scorePct": cur_score_pct,
                            "alarm": cur_alarm,
                            "elapsedMs": int(round((time.perf_counter() - t0) * 1000.0)),
                            "ts": now_ms(),
                        }
                else:
                    stable_2d_count = 0

            rem_sleep = deadline - time.monotonic()
            if rem_sleep <= 0:
                break
            await asyncio.sleep(min(poll_interval_s, rem_sleep))

        # 未在窗口内收敛：给出明确诊断原因
        if localization_mode == "3d":
            if not last_loc or not last_loc.get("available"):
                msg = "已下发重定位位姿，但 3D 定位状态服务不可达，未能确认收敛"
                reason = "loc3d_unavailable"
            elif not last_pose_converged:
                msg = "已下发重定位位姿，但车端上报位姿未收敛至目标附近，请核对预览轮廓或手动微调"
                reason = "pose_not_converged"
            else:
                pname = str(last_loc.get("phase_name") or f"phase={last_loc.get('phase')}")
                detail = str(last_loc.get("detail") or "")
                last_map_err = str(last_loc.get("last_map_error") or "").strip()
                if last_map_err:
                    msg = f"已下发重定位位姿，但存在地图错误（{last_map_err}），未能确认定位健康"
                    reason = "map_error_present"
                elif pname == "TRACKING" and not last_loc.get("health_available"):
                    msg = "已下发重定位位姿，当前处于 TRACKING 但诊断未就绪（health_available=false），请核对轮廓或尝试其他候选"
                    reason = "health_unavailable"
                elif last_alarm == "lost" or last_score_pct is None or last_score_pct < VERIFY_MIN_SCORE_PCT:
                    msg = f"已下发重定位位姿，但定位尚未达标（告警={last_alarm or 'normal'}，定位分={last_score_pct if last_score_pct is not None else '-'}%），请切换候选或手动微调"
                    reason = "score_low_or_lost"
                else:
                    msg = f"已下发重定位位姿，等待超时仍停留在 {pname}" + (f"（{detail}）" if detail else "") + "，请核对预览轮廓或手动微调"
                    reason = "verify_timeout"
        else:
            if not last_pose_converged:
                msg = "已下发重定位位姿，但车端 2D 位姿未收敛至目标附近，请手动微调"
                reason = "pose_not_converged"
            else:
                msg = f"已下发重定位位姿，但 2D 定位未在规定时间内恢复正常（告警={last_alarm or 'normal'}，定位分={last_score_pct if last_score_pct is not None else '-'}%）"
                reason = "verify_timeout"

        return {
            "converged": False,
            "reason": reason,
            "message": msg,
            "appliedPose": payload,
            "localizationState": last_loc,
            "score": (last_state or {}).get("score"),
            "scorePct": last_score_pct,
            "alarm": last_alarm,
            "elapsedMs": int(round((time.perf_counter() - t0) * 1000.0)),
            "ts": now_ms(),
        }
