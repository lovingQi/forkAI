#!/usr/bin/env python3
"""ROS 底层驱动直连旁路单元测试（不依赖 ROS 或外部服务）。

用法（services/core 目录下）：.venv/bin/python scripts/driver_direct_test.py
"""
import sys
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.safety.driver_direct import DirectDriverMonitor  # noqa: E402


class _FakeBus:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def broadcast(self, event_type: str, payload: dict):
        self.events.append((event_type, payload))


def main() -> int:
    bus = _FakeBus()
    mon = DirectDriverMonitor({}, bus, stale_seconds=6.0)

    # 1. 初始未连接
    s0 = mon.snapshot()
    assert s0["connected"] is False
    assert s0["battery"] is None
    assert s0["active_faults"] == []

    # 2. 收到正常 /jrobot_status 帧（含 EQ=68）
    s1 = mon.apply_frame(
        {
            "system_status": "Normal...",
            "system_error_code": 0,
            "battery": 68,
            "fault_system": 0,
            "fault_driver": 0,
            "ts": 1700000000000,
        },
        now_mono=100.0,
    )
    assert s1["connected"] is True
    assert s1["battery"] == 68
    assert s1["system_status"] == "Normal..."
    assert s1["active_faults"] == []
    assert len(bus.events) == 1 and bus.events[-1][0] == "direct_driver_status"

    # 3. 相同心跳帧不重复广播
    mon.apply_frame(
        {
            "system_status": "Normal...",
            "system_error_code": 0,
            "battery": 68,
            "fault_system": 0,
            "fault_driver": 0,
            "ts": 1700000001000,
        },
        now_mono=101.0,
    )
    assert len(bus.events) == 1

    # 4. 驱动错误码 + /jfault 故障码同时上报，映射为 driver(0xXXXX) + ucore(E0XXX)
    s2 = mon.apply_frame(
        {
            "system_status": "Lift driver overcurrent",
            "system_error_code": 0x0102,
            "battery": 67,
            "fault_system": 0x001A,
            "fault_driver": 0x2310,
            "ts": 1700000002000,
        },
        now_mono=102.0,
    )
    assert len(bus.events) == 2
    assert s2["battery"] == 67
    codes = [(f["source"], f["code"], f["level"]) for f in s2["active_faults"]]
    assert codes == [
        ("driver", "0x0102", 2),
        ("ucore", "E001A", 1),
        ("ucore", "E2310", 2),
    ], f"unexpected codes: {codes}"

    # 5. 非法电量被安全忽略（不污染为越界值）
    s3 = mon.apply_frame(
        {
            "system_status": "Normal...",
            "system_error_code": 0,
            "battery": 255,
            "fault_system": 0,
            "fault_driver": 0,
            "ts": 1700000003000,
        },
        now_mono=103.0,
    )
    assert s3["battery"] is None
    assert s3["active_faults"] == []

    # 6. 超过 6 秒无新帧后自动判离线并清空活跃故障
    assert mon.check_stale(now_mono=108.0) is False
    assert mon.check_stale(now_mono=110.0) is True
    s4 = mon.snapshot()
    assert s4["connected"] is False
    assert s4["battery"] is None
    assert s4["active_faults"] == []

    print("[DIRECT] PASS  所有 ROS 底层驱动直连旁路单元测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
