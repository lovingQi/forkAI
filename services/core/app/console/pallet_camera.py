"""栈板识别第一视角相机流管理器（按需懒启动，平时零开销）。

- 真车环境（存在 /opt/ros/noetic/setup.bash 与 /usr/bin/python3）：
  按需拉起只读 ROS Noetic 子进程 `ros_pallet_cam_watcher.py`，订阅
  `/vzense_camera_node/rgb/image_raw` 或 `/vzense_camera_node/depth/image_raw`，
  缩放并压缩 JPEG 后经 `/ws/console/pallet-camera` 推送给已鉴权客户端。
  默认被动订阅不干扰 `/pallet_camera_node`；空闲态允许用户显式调用
  `/api/console/pallet-camera/enable` 触发 `/vzense_camera_node/enable`（栈板识别任务运行中严格拒绝 409）。
- 无 ROS 环境（开发机 Mock 联调）：
  当有客户端打开第一视角时，根据 `jarvis.get_state().pallet_detect` 实时合成清晰的模拟第一视角 PNG 帧，
  方便在开发机完整验证 RGB/Depth 切换、预览开关与 HUD 叠层。
"""
import asyncio
import json
import math
import os
import shlex
import struct
import time
import uuid
import zlib
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np

_ROS_SETUP = Path("/opt/ros/noetic/setup.bash")
_JARVIS_SETUP = Path("/usr/local/urobot/jarvis/setup.bash")
_SYS_PYTHON = Path("/usr/bin/python3")
_WATCHER_SCRIPT = Path(__file__).resolve().with_name("ros_pallet_cam_watcher.py")

_IDLE_STOP_GRACE_S = 3.0
_ORPHAN_PREVIEW_TTL_S = 60.0
_FRAME_STALE_MS = 2500
_PALLET_ACTIVE_MODES = frozenset({"ModeAutoGetPallet", "ModeFollowBack"})
_DEFAULT_CALIB_FILE = "/usr/local/urobot/jarvis/share/pallet_detect/param/camera-pallet.json"
_DEFAULT_DETECT_DIR = "/usr/local/urobot/logs/pallet_camera_logs/detect"
_VALID_MODES = frozenset({"rgb", "depth", "detect"})


def _norm_mode(mode: str | None) -> str:
    m = str(mode or "rgb").strip().lower()
    return m if m in _VALID_MODES else "rgb"


def _parse_jpeg_size(data: bytes) -> tuple[int, int]:
    """轻量解析 JPEG SOF 帧尺寸（无需 Pillow/cv2），解析失败回退 (640, 480)。"""
    n = len(data)
    if n < 4 or data[0] != 0xFF or data[1] != 0xD8:
        return 640, 480
    i = 2
    while i + 4 <= n:
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
            continue
        if i + 2 > n:
            break
        seg_len = (data[i] << 8) | data[i + 1]
        if seg_len < 2 or i + seg_len > n:
            break
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if i + 7 <= n:
                h = (data[i + 3] << 8) | data[i + 4]
                w = (data[i + 5] << 8) | data[i + 6]
                if w > 0 and h > 0:
                    return w, h
            break
        i += seg_len
    return 640, 480


def read_latest_detect_jpeg(
    detect_dir: Path,
    last_dir_mtime_ns: int = -1,
    last_file_key: tuple[str, int, int] | None = None,
) -> tuple[int, tuple[str, int, int] | None, bytes | None, int]:
    """从 pallet_process_node 的 detect 目录读取最新一帧完整 *_rknn.jpg。

    利用目录 mtime 做快速短路（空闲期零目录遍历开销），并校验 JPEG 头尾 (FFD8..FFD9)
    防止读到 cv::imwrite 尚未写完的半帧（若最新帧未写完则回退到上一帧完整图）。
    返回 (dir_mtime_ns, file_key=(name, mtime_ns, size), jpeg_bytes_or_None, file_mtime_ms)。
    """
    try:
        dir_st = detect_dir.stat()
    except OSError:
        return -1, None, None, 0
    dir_mtime_ns = dir_st.st_mtime_ns
    if last_dir_mtime_ns == dir_mtime_ns and last_file_key is not None:
        return dir_mtime_ns, last_file_key, None, int(last_file_key[1] // 1_000_000)

    candidates: list[tuple[int, int, str, Path]] = []
    try:
        with os.scandir(detect_dir) as it:
            for entry in it:
                name = entry.name
                if not name.endswith("_rknn.jpg"):
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                if st.st_size < 1024:
                    continue
                candidates.append((st.st_mtime_ns, st.st_size, name, Path(entry.path)))
    except OSError:
        return dir_mtime_ns, last_file_key, None, 0

    if not candidates:
        return dir_mtime_ns, None, None, 0

    candidates.sort(key=lambda item: (item[0], item[2]), reverse=True)
    for mtime_ns, size, name, path in candidates[:3]:
        fkey = (name, mtime_ns, size)
        if fkey == last_file_key:
            return dir_mtime_ns, fkey, None, int(mtime_ns // 1_000_000)
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if len(raw) >= 1024 and raw[:2] == b"\xff\xd8" and raw[-2:] == b"\xff\xd9":
            return dir_mtime_ns, fkey, raw, int(mtime_ns // 1_000_000)
    return dir_mtime_ns, last_file_key, None, 0

_CALIB_KEY_MAP = {
    "fx": "fx",
    "fy": "fy",
    "cx": "cx",
    "cy": "cy",
    "pos_x": "posX",
    "pos_y": "posY",
    "pos_z": "posZ",
    "rot_x": "rotX",
    "rot_y": "rotY",
    "rot_z": "rotZ",
}


def normalize_calibration(raw: dict[str, Any] | None, *, default_source: str = "file") -> dict[str, Any] | None:
    """校验并规范化栈板相机内外参（fx/fy > 0 且所有数值有限）。"""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    for snake_k, camel_k in _CALIB_KEY_MAP.items():
        v = raw.get(camel_k)
        if v is None:
            v = raw.get(snake_k)
        try:
            fv = float(v)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(fv):
            return None
        out[camel_k] = fv
    if out["fx"] <= 0.0 or out["fy"] <= 0.0:
        return None
    cw = raw.get("calibWidth") or raw.get("calib_width") or 640
    ch = raw.get("calibHeight") or raw.get("calib_height") or 480
    try:
        cw_i, ch_i = int(cw), int(ch)
    except (TypeError, ValueError):
        cw_i, ch_i = 640, 480
    out["calibWidth"] = cw_i if cw_i > 0 else 640
    out["calibHeight"] = ch_i if ch_i > 0 else 480
    out["source"] = str(raw.get("source") or default_source)
    return out


def load_calibration_from_json(path: Path) -> dict[str, Any] | None:
    """从车端 camera-pallet.json（groups[].parameters[] 结构或扁平 dict）读取内外参。"""
    try:
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    flat: dict[str, Any] = {}
    groups = data.get("groups")
    if isinstance(groups, list):
        for g in groups:
            if not isinstance(g, dict):
                continue
            params = g.get("parameters")
            if not isinstance(params, list):
                continue
            for p in params:
                if not isinstance(p, dict):
                    continue
                name = p.get("name")
                if name in _CALIB_KEY_MAP and "value" in p:
                    flat[name] = p["value"]
    else:
        flat = data
    return normalize_calibration(flat, default_source="file")


def _mock_calibration() -> dict[str, Any]:
    return {
        "source": "mock",
        "fx": 444.36,
        "fy": 449.51,
        "cx": 333.11,
        "cy": 243.22,
        "posX": -46.6,
        "posY": -433.3,
        "posZ": -536.0,
        "rotX": 0.275,
        "rotY": 1.195,
        "rotZ": 0.033,
        "calibWidth": 640,
        "calibHeight": 480,
    }


def encode_binary_frame(meta: dict[str, Any], payload: bytes) -> bytes:
    """编码 [u32 大端头长度][UTF-8 头 JSON][图像字节] 二进制帧（同建图 live 帧格式）。"""
    head = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(head)) + head + payload


def _encode_png_rgb(rgb: np.ndarray) -> bytes:
    """将 H×W×3 uint8 RGB 数组编码为标准 PNG 字节（纯 stdlib zlib + numpy，无 Pillow 依赖）。"""
    h, w, _ = rgb.shape
    raw_rows = np.concatenate([np.zeros((h, 1), dtype=np.uint8), rgb.reshape(h, w * 3)], axis=1)
    compressed = zlib.compress(raw_rows.tobytes(), level=1)

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", compressed) + _chunk(b"IEND", b"")


def _draw_rect(img: np.ndarray, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]) -> None:
    h, w, _ = img.shape
    xa, xb = max(0, min(x0, x1)), min(w - 1, max(x0, x1))
    ya, yb = max(0, min(y0, y1)), min(h - 1, max(y0, y1))
    if xa <= xb and ya <= yb:
        img[ya : yb + 1, xa : xb + 1] = color


def _draw_border(img: np.ndarray, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int], t: int = 2) -> None:
    _draw_rect(img, x0, y0, x1, y0 + t - 1, color)
    _draw_rect(img, x0, y1 - t + 1, x1, y1, color)
    _draw_rect(img, x0, y0, x0 + t - 1, y1, color)
    _draw_rect(img, x1 - t + 1, y0, x1, y1, color)


def render_mock_camera_png(mode: str, pallet_detect: dict[str, Any] | None, *, width: int = 480, height: int = 360) -> bytes:
    """在无 ROS 的开发机/Mock 环境下生成模拟栈板相机第一视角 PNG 画面（4:3，与 Vzense 640×480 一致）。"""
    img = np.zeros((height, width, 3), dtype=np.uint8)
    is_depth = mode == "depth"

    # 背景渐变（地面透视感）
    horizon = int(height * 0.42)
    yy = np.arange(height, dtype=np.float32)[:, None]
    if is_depth:
        # 深度伪彩背景：上方深蓝（远）、下方青绿（近地面）
        r = np.clip((yy / height) * 28.0, 8, 42).astype(np.uint8)
        g = np.clip(22.0 + (yy / height) * 95.0, 22, 130).astype(np.uint8)
        b = np.clip(95.0 - (yy / height) * 25.0, 50, 120).astype(np.uint8)
    else:
        r = np.clip(14.0 + (yy / height) * 22.0, 14, 42).astype(np.uint8)
        g = np.clip(20.0 + (yy / height) * 26.0, 20, 50).astype(np.uint8)
        b = np.clip(24.0 + (yy / height) * 22.0, 24, 52).astype(np.uint8)
    img[:, :, 0] = r
    img[:, :, 1] = g
    img[:, :, 2] = b

    # 地平线与地面透视标线
    grid_c = (48, 120, 140) if is_depth else (44, 62, 54)
    img[horizon : horizon + 1, :] = grid_c
    for frac in (0.55, 0.70, 0.85):
        gy = int(height * frac)
        img[gy : gy + 1, :] = (32, 84, 96) if is_depth else (30, 44, 38)

    # 画面下方两根模拟货叉尖端（第一视角参考）
    fork_c = (230, 185, 60) if is_depth else (150, 165, 175)
    _draw_rect(img, int(width * 0.25), int(height * 0.82), int(width * 0.31), height - 1, fork_c)
    _draw_rect(img, int(width * 0.69), int(height * 0.82), int(width * 0.75), height - 1, fork_c)

    # 若存在栈板局部观测，则按近似针孔投影绘制第一视角栈板前沿面与双插孔
    raw_local = (pallet_detect or {}).get("raw_local") if isinstance(pallet_detect, dict) else None
    if isinstance(raw_local, dict):
        try:
            lx = abs(float(raw_local.get("x", 1800.0)))
            ly = float(raw_local.get("y", 0.0))
            lth = float(raw_local.get("th", 0.0))
        except (TypeError, ValueError):
            lx, ly, lth = 1800.0, 0.0, 0.0
    else:
        lx, ly, lth = 1950.0, 0.0, 0.0

    dist_mm = max(550.0, min(4200.0, lx if lx > 100 else 1950.0))
    pw_mm = float((pallet_detect or {}).get("pallet_width") or 1000.0) if isinstance(pallet_detect, dict) else 1000.0
    ph_mm = 150.0
    fx = width * 0.88
    cx = width * 0.5
    cy = height * 0.56

    # 相机朝车尾看：车体 +y 为左，投影到图像左侧或右侧做直观偏心示意
    px_center = int(round(cx - (ly / dist_mm) * fx))
    # 偏角轻微影响透视投影宽度
    proj_w = max(48, min(int(width * 0.84), int(round((pw_mm * math.cos(math.radians(max(-45.0, min(45.0, lth)))) / dist_mm) * fx))))
    proj_h = max(18, min(int(height * 0.34), int(round((ph_mm / dist_mm) * fx * 1.4))))
    py_bottom = int(round(cy + (480.0 / dist_mm) * (height * 0.38)))
    py_bottom = max(horizon + proj_h + 6, min(height - 16, py_bottom))
    x0 = px_center - proj_w // 2
    x1 = px_center + proj_w // 2
    y0 = py_bottom - proj_h
    y1 = py_bottom

    # 栈板前沿面本体 + 左右双插孔
    if is_depth:
        t = max(0.0, min(1.0, (4000.0 - dist_mm) / 3600.0))
        body_c = (int(80 + 170 * t), int(185 - 55 * t), int(60 + 40 * (1 - t)))
        edge_c = (255, 240, 120)
        pocket_c = (20, 32, 58)
    else:
        body_c = (158, 118, 66)
        edge_c = (251, 191, 36)
        pocket_c = (26, 22, 18)

    _draw_rect(img, x0, y0, x1, y1, body_c)
    _draw_border(img, x0, y0, x1, y1, edge_c, t=2)

    # 双插孔（中墩 + 左右墩留出两个进叉口）
    pocket_y0 = y0 + max(3, int(proj_h * 0.25))
    pocket_y1 = y1 - max(2, int(proj_h * 0.14))
    p_left_x0 = x0 + int(proj_w * 0.14)
    p_left_x1 = x0 + int(proj_w * 0.43)
    p_right_x0 = x0 + int(proj_w * 0.57)
    p_right_x1 = x0 + int(proj_w * 0.86)
    _draw_rect(img, p_left_x0, pocket_y0, p_left_x1, pocket_y1, pocket_c)
    _draw_rect(img, p_right_x0, pocket_y0, p_right_x1, pocket_y1, pocket_c)

    # 栈板前沿中心十字标（与算法前沿中点口径一致）
    mid_y = (y0 + y1) // 2
    _draw_rect(img, px_center - 8, mid_y - 1, px_center + 8, mid_y + 1, (34, 211, 238))
    _draw_rect(img, px_center - 1, mid_y - 8, px_center + 1, mid_y + 8, (34, 211, 238))

    # 检测图模式：叠加模拟 YOLO 红色检测框（对齐 pallet_process_node *_rknn.jpg）
    if mode == "detect":
        _draw_border(img, x0 - 6, y0 - 6, x1 + 6, y1 + 6, (239, 68, 68), t=3)
        _draw_rect(img, x0 - 6, max(0, y0 - 18), min(width - 1, x0 + 96), max(0, y0 - 6), (239, 68, 68))

    return _encode_png_rgb(img)


class _CamSub:
    __slots__ = ("queue", "mode")

    def __init__(self, mode: str = "rgb"):
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=2)
        self.mode = mode

    def push(self, item: Any) -> None:
        if self.queue.full():
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            self.queue.put_nowait(item)
        except asyncio.QueueFull:
            pass


class PalletCameraService:
    def __init__(self, cfg: dict, jarvis, flow_engine=None):
        self._cfg = cfg or {}
        self._jarvis = jarvis
        self._flow_engine = flow_engine

        cam_cfg = self._cfg.get("pallet_camera") or {}
        self._enabled_cfg = cam_cfg.get("enabled", True) is not False
        self._rgb_topic = str(cam_cfg.get("rgb_topic") or "/vzense_camera_node/rgb/image_raw")
        self._depth_topic = str(cam_cfg.get("depth_topic") or "/vzense_camera_node/depth/image_raw")
        self._info_topic = str(cam_cfg.get("info_topic") or "/vzense_camera_node/rgb/camera_info")
        self._enable_service = str(cam_cfg.get("enable_service") or "/vzense_camera_node/enable")
        self._calib_topic = str(cam_cfg.get("calib_topic") or "/pallet_calibration_topic")
        self._calib_param_ns = str(cam_cfg.get("calib_param_ns") or "/pallet_process_node")
        self._calib_file = Path(str(cam_cfg.get("calib_file") or _DEFAULT_CALIB_FILE))
        self._detect_dir = Path(str(cam_cfg.get("detect_dir") or _DEFAULT_DETECT_DIR))
        self._fork_spacing_mm = max(100.0, min(1500.0, float(cam_cfg.get("fork_spacing_mm") or 560.0)))
        self._fork_y_mm = float(cam_cfg.get("fork_y_mm") or 0.0)
        self._fps = max(1.0, min(15.0, float(cam_cfg.get("fps") or 8.0)))
        self._max_width = max(160, min(1280, int(cam_cfg.get("max_width") or 640)))
        self._quality = max(35, min(95, int(cam_cfg.get("jpeg_quality") or 75)))

        self._lock = asyncio.Lock()
        self._enable_lock = asyncio.Lock()
        self._ready_event = asyncio.Event()
        self._subs: set[_CamSub] = set()
        self._mode: str = "rgb"
        self._proc: asyncio.subprocess.Process | None = None
        self._runner_task: asyncio.Task | None = None
        self._detect_task: asyncio.Task | None = None
        self._idle_stop_task: asyncio.Task | None = None
        self._enable_futures: dict[str, asyncio.Future] = {}

        self._preview_enabled_by_us = False
        self._mock_preview_enabled = False
        self._passive_active = False
        self._last_frame_ts = 0
        self._last_meta: dict[str, Any] = {}
        self._last_detect_packet: bytes | None = None
        self._last_rgb_frame: tuple[bytes, int, int, int, str] | None = None
        self._last_error = ""
        self._ros_unavailable_reason = ""
        self._ros_calib: dict[str, Any] | None = None
        self._file_calib_cache: tuple[str, int, dict[str, Any] | None] | None = None

    def _get_file_calibration(self) -> dict[str, Any] | None:
        path = self._calib_file
        try:
            st = path.stat()
            mtime_ns = st.st_mtime_ns
        except OSError:
            self._file_calib_cache = None
            return None
        key = str(path)
        if self._file_calib_cache and self._file_calib_cache[0] == key and self._file_calib_cache[1] == mtime_ns:
            return self._file_calib_cache[2]
        loaded = load_calibration_from_json(path)
        self._file_calib_cache = (key, mtime_ns, loaded)
        return loaded

    def _resolve_calibration(self, backend: str) -> dict[str, Any] | None:
        if backend == "ros":
            base = self._ros_calib or self._get_file_calibration()
        else:
            base = self._get_file_calibration() or _mock_calibration()
        if base is None:
            return None
        out = dict(base)
        orig_w = int(self._last_meta.get("origWidth") or 0)
        orig_h = int(self._last_meta.get("origHeight") or 0)
        if orig_w > 0 and orig_h > 0 and "calibWidth" not in base:
            out["calibWidth"] = orig_w
            out["calibHeight"] = orig_h
        out["forkSpacingMm"] = self._fork_spacing_mm
        out["forkYmm"] = self._fork_y_mm
        return out

    def get_calibration(self) -> dict[str, Any] | None:
        return self._resolve_calibration("ros" if self._use_ros() else "mock")

    def get_recent_rgb_frame(self, started_ts: int, ended_ts: int) -> tuple[bytes, int, int, int, str] | None:
        """返回任务执行窗口 [started_ts - 3s, ended_ts + 5s] 内缓存的最新一帧第一视角原图。"""
        frame = self._last_rgb_frame
        if frame is None:
            return None
        _raw, ts_ms, _w, _h, _mime = frame
        if started_ts > 0 and not (max(0, started_ts - 3000) <= ts_ms <= ended_ts + 5000):
            return None
        return frame

    async def set_passive_capture(self, active: bool) -> None:
        """栈板识别任务运行期间按需被动只读缓存 RGB 末帧（绝不调 enable），保障漏检/失败也能留快照。"""
        if not self._enabled_cfg:
            return
        want = bool(active)
        async with self._lock:
            if self._passive_active == want:
                return
            self._passive_active = want
            if want:
                if self._idle_stop_task is not None and not self._idle_stop_task.done():
                    self._idle_stop_task.cancel()
                    self._idle_stop_task = None
                if not self._subs:
                    self._mode = "rgb"
                    need_start = self._runner_task is None or self._runner_task.done()
                    if need_start:
                        self._last_error = ""
                        self._ros_unavailable_reason = ""
                        self._ready_event.clear()
                        if self._use_ros():
                            self._runner_task = asyncio.create_task(self._ros_loop())
                        else:
                            self._runner_task = asyncio.create_task(self._mock_loop())
                    else:
                        await self._send_watcher_cmd({"cmd": "mode", "mode": "rgb"})
            else:
                if not self._subs:
                    if self._idle_stop_task is not None and not self._idle_stop_task.done():
                        self._idle_stop_task.cancel()
                    self._idle_stop_task = asyncio.create_task(self._delayed_stop())

    def _use_ros(self) -> bool:
        if not self._enabled_cfg:
            return False
        if os.environ.get("FORKAI_DISABLE_ROS_DIRECT", "").strip() in ("1", "true", "yes"):
            return False
        if os.environ.get("FORKAI_MOCK_PALLET_CAMERA", "").strip() in ("1", "true", "yes"):
            return False
        return _ROS_SETUP.is_file() and _SYS_PYTHON.is_file() and _WATCHER_SCRIPT.is_file()

    def _current_topic(self) -> str:
        if self._mode == "detect":
            return str(self._detect_dir)
        return self._depth_topic if self._mode == "depth" else self._rgb_topic

    def _use_detect_dir(self) -> bool:
        return self._detect_dir.is_dir()

    def _flow_has_pallet_running(self) -> bool:
        fe = self._flow_engine
        if fe is None:
            return False
        try:
            st = fe.status()
            if st.get("flowStatus") != "running":
                return False
            running_ids: set[str] = set()
            cur_id = st.get("currentNodeId")
            if cur_id:
                running_ids.add(str(cur_id))
            node_states = st.get("nodeStates") or {}
            if isinstance(node_states, dict):
                for nid, nst in node_states.items():
                    if nst == "running":
                        running_ids.add(str(nid))
            if not running_ids:
                return False
            flow = getattr(fe, "_flow", None)
            nodes = (flow.get("nodes") if isinstance(flow, dict) else None) or []
            for n in nodes:
                if not isinstance(n, dict):
                    continue
                if str(n.get("id") or "") in running_ids and str(n.get("type") or "") in ("get_pallet", "follow_back"):
                    return True
        except Exception:
            return False
        return False

    async def _check_pallet_task_state(self, *, fresh: bool = False) -> tuple[str, dict[str, Any] | None]:
        """检查车端栈板任务三态：'active' | 'idle' | 'unknown'（通信异常严格 Fail-Closed 返回 'unknown'）。"""
        if self._flow_has_pallet_running():
            self._preview_enabled_by_us = False
            return "active", None
        try:
            state = await self._jarvis.get_state(max_age_s=0.0 if fresh else 0.35)
        except Exception:
            return "unknown", None
        if not isinstance(state, dict):
            return "unknown", None
        pd = state.get("pallet_detect") if isinstance(state.get("pallet_detect"), dict) else None
        mode = str(state.get("mode") or "").strip()
        active = bool((pd and pd.get("active")) or mode in _PALLET_ACTIVE_MODES)
        if active:
            self._preview_enabled_by_us = False
            return "active", pd
        return "idle", pd

    async def status(self) -> dict[str, Any]:
        task_state, _pd = await self._check_pallet_task_state(fresh=False)
        pallet_active = task_state == "active"
        now_ms = int(time.time() * 1000)
        has_live = self._last_frame_ts > 0 and (now_ms - self._last_frame_ts) <= _FRAME_STALE_MS
        backend = "ros" if self._use_ros() else "mock"
        return {
            "enabled": self._enabled_cfg,
            "backend": backend,
            "available": self._enabled_cfg and (backend == "mock" or not self._ros_unavailable_reason),
            "streaming": bool(self._subs) and (self._runner_task is not None and not self._runner_task.done()),
            "mode": self._mode,
            "topic": self._current_topic(),
            "enableService": self._enable_service,
            "subscribers": len(self._subs),
            "hasFrame": has_live,
            "lastFrameTs": self._last_frame_ts,
            "width": int(self._last_meta.get("width") or 0),
            "height": int(self._last_meta.get("height") or 0),
            "fps": float(self._last_meta.get("fps") or 0.0),
            "previewEnabled": self._preview_enabled_by_us if backend == "ros" else self._mock_preview_enabled,
            "palletTaskActive": pallet_active,
            "calibration": self._resolve_calibration(backend),
            "error": self._last_error or self._ros_unavailable_reason,
        }

    def _broadcast_status_nowait(self) -> None:
        if not self._subs:
            return
        asyncio.create_task(self._broadcast_status())

    async def _broadcast_status(self) -> None:
        st = await self.status()
        msg = {"type": "status", **st}
        for s in list(self._subs):
            s.push(msg)

    async def subscribe(self, mode: str = "rgb") -> _CamSub:
        m = _norm_mode(mode)
        sub = _CamSub(mode=m)
        replay_detect: bytes | None = None
        async with self._lock:
            if self._idle_stop_task is not None and not self._idle_stop_task.done():
                self._idle_stop_task.cancel()
                self._idle_stop_task = None
            self._subs.add(sub)
            self._mode = m
            need_start = self._runner_task is None or self._runner_task.done()
            if need_start:
                self._last_error = ""
                self._ros_unavailable_reason = ""
                self._ready_event.clear()
                if self._use_ros():
                    self._runner_task = asyncio.create_task(self._ros_loop())
                else:
                    self._runner_task = asyncio.create_task(self._mock_loop())
            else:
                await self._send_watcher_cmd({"cmd": "mode", "mode": m})
            self._sync_detect_task_locked()
            if m == "detect" and self._last_detect_packet is not None:
                replay_detect = self._last_detect_packet
        sub.push({"type": "status", **(await self.status())})
        if replay_detect is not None:
            sub.push(replay_detect)
        return sub

    async def unsubscribe(self, sub: _CamSub) -> None:
        async with self._lock:
            self._subs.discard(sub)
            if not self._subs and not self._passive_active:
                if self._idle_stop_task is not None and not self._idle_stop_task.done():
                    self._idle_stop_task.cancel()
                self._idle_stop_task = asyncio.create_task(self._delayed_stop())
            elif not self._subs and self._passive_active:
                self._mode = "rgb"
                self._sync_detect_task_locked()
                await self._send_watcher_cmd({"cmd": "mode", "mode": "rgb"})

    async def set_mode(self, mode: str) -> dict[str, Any]:
        m = _norm_mode(mode)
        replay_detect: bytes | None = None
        async with self._lock:
            self._mode = m
            await self._send_watcher_cmd({"cmd": "mode", "mode": m})
            self._sync_detect_task_locked()
            if m == "detect" and self._last_detect_packet is not None:
                replay_detect = self._last_detect_packet
        st = await self.status()
        await self._broadcast_status()
        if replay_detect is not None:
            for s in list(self._subs):
                s.push(replay_detect)
        return st

    def _sync_detect_task_locked(self) -> None:
        """在 detect 模式且存在本地 detect 目录时启动轻量目录监听，切回 rgb/depth 时立即停掉。"""
        want = bool(self._subs) and self._mode == "detect" and (self._use_ros() or self._use_detect_dir())
        if want:
            if self._detect_task is None or self._detect_task.done():
                self._detect_task = asyncio.create_task(self._detect_loop())
        else:
            if self._detect_task is not None and not self._detect_task.done():
                self._detect_task.cancel()
            self._detect_task = None

    async def _send_ros_enable_locked(self, enable: bool) -> dict[str, Any]:
        """在已持有 self._enable_lock 的前提下，等待 watcher ready、二次实时核验后下发 enable。"""
        async with self._lock:
            need_start = self._runner_task is None or self._runner_task.done()
            if need_start:
                self._last_error = ""
                self._ros_unavailable_reason = ""
                self._ready_event.clear()
                self._runner_task = asyncio.create_task(self._ros_loop())

        try:
            await asyncio.wait_for(self._ready_event.wait(), timeout=5.0)
        except asyncio.TimeoutError:
            return {
                "ok": False,
                "status": 503,
                "error": "ros_camera_unavailable",
                "message": self._ros_unavailable_reason or self._last_error or "相机采集进程启动超时",
            }

        if self._ros_unavailable_reason or self._proc is None or self._proc.stdin is None:
            return {
                "ok": False,
                "status": 503,
                "error": "ros_camera_unavailable",
                "message": self._ros_unavailable_reason or self._last_error or "相机采集进程未就绪",
            }

        task_state, _ = await self._check_pallet_task_state(fresh=True)
        if task_state == "active":
            return {
                "ok": False,
                "status": 409,
                "error": "pallet_task_active",
                "message": "栈板识别任务运行中，相机由识别节点独占管理，禁止手动开关",
            }
        if task_state == "unknown":
            return {
                "ok": False,
                "status": 503,
                "error": "vehicle_state_unknown",
                "message": "无法确认车端任务状态，为安全起见禁止切换相机开关",
            }

        req_id = uuid.uuid4().hex[:8]
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._enable_futures[req_id] = fut
        try:
            await self._send_watcher_cmd({"cmd": "enable", "enable": bool(enable), "req_id": req_id})
            res = await asyncio.wait_for(fut, timeout=4.0)
        except asyncio.TimeoutError:
            return {"ok": False, "status": 504, "error": "camera_enable_timeout", "message": "调用相机开关服务超时"}
        finally:
            self._enable_futures.pop(req_id, None)

        if not res.get("ok"):
            return {
                "ok": False,
                "status": 502,
                "error": "camera_enable_failed",
                "message": str(res.get("message") or "相机开关调用失败"),
            }
        self._preview_enabled_by_us = bool(enable)
        return {"ok": True, "enable": bool(enable), "message": str(res.get("message") or "ok")}

    async def set_camera_enable(self, enable: bool) -> dict[str, Any]:
        if not self._enabled_cfg:
            return {"ok": False, "status": 503, "error": "camera_disabled", "message": "栈板相机预览已禁用"}

        async with self._enable_lock:
            task_state, _pd = await self._check_pallet_task_state(fresh=True)
            if task_state == "active":
                return {
                    "ok": False,
                    "status": 409,
                    "error": "pallet_task_active",
                    "message": "栈板识别任务运行中，相机由识别节点独占管理，禁止手动开关",
                }
            if task_state == "unknown":
                return {
                    "ok": False,
                    "status": 503,
                    "error": "vehicle_state_unknown",
                    "message": "无法确认车端任务状态，为安全起见禁止切换相机开关",
                }

            if not self._use_ros():
                self._mock_preview_enabled = bool(enable)
                st = await self.status()
                await self._broadcast_status()
                return {"ok": True, "enable": bool(enable), "message": "模拟相机预览已切换", "statusInfo": st}

            res = await self._send_ros_enable_locked(bool(enable))
            if not res.get("ok"):
                return res

            if not self._subs:
                if not self._preview_enabled_by_us:
                    await self.shutdown_worker()
                else:
                    if self._idle_stop_task is not None and not self._idle_stop_task.done():
                        self._idle_stop_task.cancel()
                    self._idle_stop_task = asyncio.create_task(self._delayed_stop(_ORPHAN_PREVIEW_TTL_S))

        st = await self.status()
        await self._broadcast_status()
        return {"ok": True, "enable": bool(enable), "message": str(res.get("message") or "ok"), "statusInfo": st}

    async def _delayed_stop(self, grace_s: float = _IDLE_STOP_GRACE_S) -> None:
        try:
            await asyncio.sleep(grace_s)
            if self._subs or self._passive_active:
                return
            async with self._enable_lock:
                if self._subs or self._passive_active:
                    return
                if self._preview_enabled_by_us:
                    task_state, _ = await self._check_pallet_task_state(fresh=True)
                    if task_state == "idle" and self._proc is not None and self._proc.stdin is not None:
                        try:
                            await self._send_ros_enable_locked(False)
                        except Exception:
                            pass
                    elif task_state == "active":
                        self._preview_enabled_by_us = False
                self._mock_preview_enabled = False
                await self.shutdown_worker()
        except asyncio.CancelledError:
            pass

    async def shutdown_worker(self) -> None:
        async with self._lock:
            task = self._runner_task
            self._runner_task = None
            detect_task = self._detect_task
            self._detect_task = None
            self._last_detect_packet = None
            await self._send_watcher_cmd({"cmd": "stop"})
            proc = self._proc
            self._proc = None
        if detect_task is not None and not detect_task.done():
            detect_task.cancel()
            try:
                await detect_task
            except (asyncio.CancelledError, Exception):
                pass
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        for fut in list(self._enable_futures.values()):
            if not fut.done():
                fut.set_result({"ok": False, "message": "worker_stopped"})
        self._enable_futures.clear()

    async def stop(self) -> None:
        if self._idle_stop_task is not None and not self._idle_stop_task.done():
            self._idle_stop_task.cancel()
        self._idle_stop_task = None
        self._subs.clear()
        self._passive_active = False
        async with self._enable_lock:
            if self._preview_enabled_by_us:
                task_state, _ = await self._check_pallet_task_state(fresh=True)
                if task_state == "idle" and self._proc is not None and self._proc.stdin is not None:
                    try:
                        await self._send_ros_enable_locked(False)
                    except Exception:
                        pass
                self._preview_enabled_by_us = False
            await self.shutdown_worker()

    async def _send_watcher_cmd(self, obj: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.returncode is not None:
            return
        try:
            proc.stdin.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
            await proc.stdin.drain()
        except Exception:
            pass

    async def _ros_loop(self) -> None:
        setup_parts = [f"source {shlex.quote(str(_ROS_SETUP))}"]
        if _JARVIS_SETUP.is_file():
            setup_parts.append(f"source {shlex.quote(str(_JARVIS_SETUP))}")
        exec_argv = [
            str(_SYS_PYTHON),
            "-u",
            str(_WATCHER_SCRIPT),
            "--rgb-topic",
            self._rgb_topic,
            "--depth-topic",
            self._depth_topic,
            "--info-topic",
            self._info_topic,
            "--enable-service",
            self._enable_service,
            "--calib-topic",
            self._calib_topic,
            "--calib-param-ns",
            self._calib_param_ns,
            "--mode",
            self._mode,
            "--fps",
            str(self._fps),
            "--max-width",
            str(self._max_width),
            "--quality",
            str(self._quality),
        ]
        setup_parts.append("exec " + " ".join(shlex.quote(a) for a in exec_argv))
        shell_cmd = " && ".join(setup_parts)

        proc: asyncio.subprocess.Process | None = None
        stderr_lines: deque[str] = deque(maxlen=20)
        stderr_task: asyncio.Task | None = None

        async def _drain_stderr(stream: asyncio.StreamReader) -> None:
            try:
                while True:
                    raw = await stream.readline()
                    if not raw:
                        break
                    text = raw.decode("utf-8", errors="ignore").strip()
                    if text:
                        stderr_lines.append(text[:240])
            except asyncio.CancelledError:
                pass
            except Exception:
                pass

        try:
            proc = await asyncio.create_subprocess_exec(
                "bash",
                "-c",
                shell_cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            self._proc = proc
            if proc.stderr is not None:
                stderr_task = asyncio.create_task(_drain_stderr(proc.stderr))
            assert proc.stdout is not None
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                if line.startswith(b"J "):
                    try:
                        obj = json.loads(line[2:].decode("utf-8", errors="ignore"))
                    except Exception:
                        continue
                    ev = obj.get("event")
                    if ev == "unavailable":
                        self._ros_unavailable_reason = str(obj.get("reason") or "ros_unavailable")
                        self._ready_event.set()
                        self._broadcast_status_nowait()
                        break
                    if ev == "enable_result":
                        rid = str(obj.get("req_id") or "")
                        fut = self._enable_futures.get(rid)
                        if fut is not None and not fut.done():
                            fut.set_result(obj)
                    elif ev == "ready":
                        self._ready_event.set()
                        self._broadcast_status_nowait()
                    elif ev == "calibration":
                        norm = normalize_calibration(obj.get("calibration"), default_source="ros_param")
                        if norm is not None:
                            self._ros_calib = norm
                            self._broadcast_status_nowait()
                    elif ev == "subscribed":
                        self._broadcast_status_nowait()
                elif line.startswith(b"F "):
                    try:
                        meta = json.loads(line[2:].decode("utf-8", errors="ignore"))
                        n = int(meta.get("len") or 0)
                    except Exception:
                        continue
                    if n <= 0 or n > 4 * 1024 * 1024:
                        continue
                    try:
                        payload = await proc.stdout.readexactly(n)
                    except asyncio.IncompleteReadError:
                        break
                    self._last_frame_ts = int(meta.get("tsMs") or int(time.time() * 1000))
                    self._last_meta = meta
                    if meta.get("mode") == "rgb":
                        self._last_rgb_frame = (
                            payload,
                            self._last_frame_ts,
                            int(meta.get("width") or 640),
                            int(meta.get("height") or 480),
                            str(meta.get("mime") or "image/jpeg"),
                        )
                    packet = encode_binary_frame(meta, payload)
                    for s in list(self._subs):
                        s.push(packet)
            if stderr_task is not None:
                try:
                    await asyncio.wait_for(asyncio.shield(stderr_task), timeout=0.3)
                except Exception:
                    pass
            if stderr_lines and not self._ros_unavailable_reason:
                self._last_error = stderr_lines[-1]
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._last_error = str(exc)
            self._broadcast_status_nowait()
        finally:
            self._ready_event.set()
            if stderr_task is not None and not stderr_task.done():
                stderr_task.cancel()
            if stderr_task is not None:
                try:
                    await stderr_task
                except Exception:
                    pass
            if proc is not None and proc.returncode is None:
                try:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), timeout=1.5)
                except Exception:
                    try:
                        proc.kill()
                        await proc.wait()
                    except Exception:
                        pass
            if self._proc is proc:
                self._proc = None
            self._ros_calib = None

    async def _detect_loop(self) -> None:
        """监听 pallet_process_node 保存的 *_rknn.jpg 检测结果图（实时推流 + 任务后末帧保留）。"""
        last_dir_mtime_ns = -1
        last_file_key: tuple[str, int, int] | None = None
        fps_win: deque[float] = deque(maxlen=16)
        try:
            while self._subs and self._mode == "detect":
                dir_mtime, fkey, raw, file_mtime_ms = await asyncio.to_thread(
                    read_latest_detect_jpeg,
                    self._detect_dir,
                    last_dir_mtime_ns,
                    last_file_key,
                )
                last_dir_mtime_ns = dir_mtime
                if raw is not None and fkey is not None:
                    last_file_key = fkey
                    w, h = _parse_jpeg_size(raw)
                    now_mono = time.monotonic()
                    fps_win.append(now_mono)
                    while len(fps_win) > 1 and now_mono - fps_win[0] > 2.5:
                        fps_win.popleft()
                    fps = round((len(fps_win) - 1) / max(0.25, fps_win[-1] - fps_win[0]), 1) if len(fps_win) >= 2 else 0.0
                    now_ms = int(time.time() * 1000)
                    meta = {
                        "mime": "image/jpeg",
                        "mode": "detect",
                        "width": w,
                        "height": h,
                        "origWidth": w,
                        "origHeight": h,
                        "encoding": "jpeg",
                        "fileName": fkey[0],
                        "fileMtimeMs": file_mtime_ms,
                        "fps": fps,
                        "tsMs": now_ms,
                        "mock": False,
                    }
                    self._last_frame_ts = now_ms
                    self._last_meta = meta
                    packet = encode_binary_frame(meta, raw)
                    self._last_detect_packet = packet
                    for s in list(self._subs):
                        s.push(packet)
                await asyncio.sleep(0.12)
        except asyncio.CancelledError:
            pass

    async def _mock_loop(self) -> None:
        """开发机/Mock 模式：当栈板任务运行中或用户开启模拟预览时，以 5 FPS 推送模拟第一视角 PNG 帧。"""
        interval = 1.0 / min(6.0, self._fps)
        last_active: bool | None = None
        try:
            while self._subs or self._passive_active:
                task_state, pd = await self._check_pallet_task_state(fresh=False)
                pallet_active = task_state == "active"
                if last_active is not None and pallet_active != last_active:
                    self._broadcast_status_nowait()
                last_active = pallet_active
                mode = self._mode
                if mode == "detect" and self._use_detect_dir():
                    await asyncio.sleep(interval)
                    continue
                if pallet_active or self._mock_preview_enabled or (mode == "detect" and pd is not None):
                    png = await asyncio.to_thread(render_mock_camera_png, mode, pd)
                    now_ms = int(time.time() * 1000)
                    meta = {
                        "mime": "image/png",
                        "mode": mode,
                        "width": 480,
                        "height": 360,
                        "origWidth": 640,
                        "origHeight": 480,
                        "encoding": "16UC1" if mode == "depth" else "rgb8",
                        "fps": round(1.0 / interval, 1),
                        "tsMs": now_ms,
                        "mock": True,
                    }
                    if mode == "detect":
                        meta["fileName"] = "mock_rknn.jpg"
                        meta["fileMtimeMs"] = now_ms
                    if mode == "rgb":
                        self._last_rgb_frame = (png, now_ms, 480, 360, "image/png")
                    self._last_frame_ts = now_ms
                    self._last_meta = meta
                    packet = encode_binary_frame(meta, png)
                    for s in list(self._subs):
                        s.push(packet)
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            pass
