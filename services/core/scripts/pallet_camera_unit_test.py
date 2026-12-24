#!/usr/bin/env python3
"""栈板相机第一视角单元测试（E1，无外网/无 ROS 依赖）。

验证：
1. ros_pallet_cam_watcher._decode_rgb / _decode_depth（bgr8/rgb8/mono8、16UC1 大小端、32FC1）
2. PalletCameraService Fail-Closed 门控（get_state 异常 -> 503，活跃任务 -> 409 并复位归属标记）
3. _delayed_stop 在车端异常或任务运行中绝不误发 enable(False)
4. render_mock_camera_png 输出合法 PNG（rgb 与 depth）
"""
import asyncio
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.console import pallet_camera as pc  # noqa: E402
from app.console import ros_pallet_cam_watcher as watcher  # noqa: E402


class _FakeCv2:
    COLOR_RGB2BGR = 1
    COLOR_RGBA2BGR = 2
    COLOR_BGRA2BGR = 3
    COLOR_GRAY2BGR = 4
    COLORMAP_TURBO = 20
    COLORMAP_JET = 2

    @staticmethod
    def cvtColor(arr, code):
        if code == _FakeCv2.COLOR_RGB2BGR:
            return arr[:, :, ::-1].copy()
        if code == _FakeCv2.COLOR_GRAY2BGR:
            return np.stack([arr, arr, arr], axis=-1)
        return arr[:, :, :3].copy()

    @staticmethod
    def applyColorMap(norm, _cmap):
        return np.stack([norm, norm, norm], axis=-1)


def test_decoders() -> None:
    # rgb8 -> bgr8
    rgb = np.array([[[10, 20, 30], [40, 50, 60]]], dtype=np.uint8)
    msg_rgb = SimpleNamespace(encoding="rgb8", height=1, width=2, step=6, data=rgb.tobytes())
    out_bgr = watcher._decode_rgb(msg_rgb, np, _FakeCv2)
    assert out_bgr is not None and tuple(out_bgr[0, 0]) == (30, 20, 10), f"bad rgb decode: {out_bgr}"

    # mono8
    mono = np.array([[128, 255]], dtype=np.uint8)
    msg_mono = SimpleNamespace(encoding="mono8", height=1, width=2, step=2, data=mono.tobytes())
    out_mono = watcher._decode_rgb(msg_mono, np, _FakeCv2)
    assert out_mono is not None and tuple(out_mono[0, 1]) == (255, 255, 255)

    # 16UC1 little-endian & big-endian (500mm near vs 0 invalid)
    d_le = struct.pack("<HH", 500, 0)
    msg_le = SimpleNamespace(encoding="16UC1", height=1, width=2, step=4, is_bigendian=0, data=d_le)
    out_le = watcher._decode_depth(msg_le, np, _FakeCv2)
    assert out_le is not None and int(out_le[0, 0, 0]) > 200 and tuple(out_le[0, 1]) == (14, 18, 22)

    d_be = struct.pack(">HH", 500, 0)
    msg_be = SimpleNamespace(encoding="16UC1", height=1, width=2, step=4, is_bigendian=1, data=d_be)
    out_be = watcher._decode_depth(msg_be, np, _FakeCv2)
    assert out_be is not None and int(out_be[0, 0, 0]) == int(out_le[0, 0, 0])

    # 32FC1
    d_f32 = struct.pack("<ff", 1.0, float("nan"))
    msg_f32 = SimpleNamespace(encoding="32FC1", height=1, width=2, step=8, is_bigendian=0, data=d_f32)
    out_f32 = watcher._decode_depth(msg_f32, np, _FakeCv2)
    assert out_f32 is not None and int(out_f32[0, 0, 0]) > 150 and tuple(out_f32[0, 1]) == (14, 18, 22)
    print("[PALLET-CAM-UNIT] PASS  1. ROS RGB/Depth(含大小端) 解码", flush=True)


async def test_fail_closed_and_ownership() -> None:
    class _StubJarvis:
        def __init__(self):
            self.mode = "raise"
            self.state = {}

        async def get_state(self, max_age_s: float = 0.0):
            if self.mode == "raise":
                raise RuntimeError("jarvis timeout")
            return self.state

    jarvis = _StubJarvis()
    svc = pc.PalletCameraService({}, jarvis)
    svc._use_ros = lambda: False

    # 1) 车端通信异常 -> Fail-Closed 503
    res_unknown = await svc.set_camera_enable(True)
    assert res_unknown["ok"] is False and res_unknown["status"] == 503 and res_unknown["error"] == "vehicle_state_unknown"

    # 2) ModeAutoGetPallet 运行中 -> 409 并复位 _preview_enabled_by_us
    svc._preview_enabled_by_us = True
    jarvis.mode = "ok"
    jarvis.state = {"mode": "ModeAutoGetPallet"}
    res_busy = await svc.set_camera_enable(False)
    assert res_busy["ok"] is False and res_busy["status"] == 409 and res_busy["error"] == "pallet_task_active"
    assert svc._preview_enabled_by_us is False

    # 3) _delayed_stop 在状态未知时绝不调用 _send_ros_enable_locked(False)
    called_disable = []

    async def _fake_disable(en: bool):
        called_disable.append(en)
        return {"ok": True}

    svc._send_ros_enable_locked = _fake_disable
    svc._preview_enabled_by_us = True
    svc._proc = SimpleNamespace(stdin=object(), returncode=None)
    jarvis.mode = "raise"
    await svc._delayed_stop(grace_s=0.01)
    assert called_disable == [], f"must not disable on unknown state: {called_disable}"

    # 4) 模拟 PNG 渲染
    png_rgb = pc.render_mock_camera_png("rgb", {"raw_local": {"x": -1800, "y": 30, "th": 1.2}, "pallet_width": 1000})
    png_dep = pc.render_mock_camera_png("depth", None)
    assert png_rgb.startswith(b"\x89PNG\r\n\x1a\n") and len(png_rgb) > 200
    assert png_dep.startswith(b"\x89PNG\r\n\x1a\n") and len(png_dep) > 200
    print("[PALLET-CAM-UNIT] PASS  2. Fail-Closed 门控、任务接管归属复位与 PNG 渲染", flush=True)


async def test_flow_engine_and_orphan_ttl() -> None:
    class _StubJarvis:
        async def get_state(self, max_age_s: float = 0.0):
            return {"mode": "ModeIdle"}

    class _StubFlow:
        def __init__(self, running: bool, node_type: str):
            self._running = running
            self._flow = {"nodes": [{"id": "n1", "type": node_type}]}

        def status(self):
            return {
                "flowStatus": "running" if self._running else "idle",
                "currentNodeId": "n1" if self._running else None,
                "nodeStates": {"n1": "running" if self._running else "done"},
            }

    # 1) FlowEngine 正在执行 get_pallet 节点 -> 即使车端仍 ModeIdle 也拦截 409
    fe = _StubFlow(True, "get_pallet")
    svc = pc.PalletCameraService({}, _StubJarvis(), flow_engine=fe)
    svc._use_ros = lambda: False
    res_flow = await svc.set_camera_enable(True)
    assert res_flow["ok"] is False and res_flow["status"] == 409 and res_flow["error"] == "pallet_task_active"

    # 2) FlowEngine 执行非栈板节点（如 head）-> 允许 ROS 分支开启预览，且无订阅者时挂载孤儿回收任务
    fe_head = _StubFlow(True, "head")
    svc2 = pc.PalletCameraService({}, _StubJarvis(), flow_engine=fe_head)
    svc2._use_ros = lambda: True

    async def _fake_ros_enable(en: bool):
        svc2._preview_enabled_by_us = en
        return {"ok": True, "enable": en, "message": "ok"}

    svc2._send_ros_enable_locked = _fake_ros_enable
    res_ok = await svc2.set_camera_enable(True)
    assert res_ok["ok"] is True and svc2._preview_enabled_by_us is True
    assert svc2._idle_stop_task is not None and not svc2._idle_stop_task.done()
    await svc2.stop()
    print("[PALLET-CAM-UNIT] PASS  3. FlowEngine 节点类型兜底拦截与孤儿预览回收调度", flush=True)


def main() -> int:
    test_decoders()
    asyncio.run(test_fail_closed_and_ownership())
    asyncio.run(test_flow_engine_and_orphan_ttl())
    print("[PALLET-CAM-UNIT] ===== 3/3 PASS =====", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
