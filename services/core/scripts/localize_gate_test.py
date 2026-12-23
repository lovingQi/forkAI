#!/usr/bin/env python3
"""重定位放行判断与位姿 body 回归。

只导入纯函数，不依赖 mock、core 或真车。

用法（在 services/core 目录下）：
    .venv/bin/python scripts/localize_gate_test.py
退出码：0=全过，1=有失败。
"""
import sys
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.jarvis.localize import localize_block_reason, localize_pose_payload  # noqa: E402


def check(name: str, got, expect) -> bool:
    if got == expect:
        print(f"  ok  {name}")
        return True
    print(f"  FAIL {name}: got {got!r} expect {expect!r}")
    return False


def main() -> int:
    ok = True
    ok &= check("running", localize_block_reason("running", "TEMP_DEFAULT"), "flow_running")
    ok &= check("paused", localize_block_reason("paused", ""), "flow_paused")
    ok &= check("idle empty", localize_block_reason("idle", ""), None)
    ok &= check("idle default", localize_block_reason("idle", "TEMP_DEFAULT"), None)
    ok &= check("route busy", localize_block_reason("idle", "goto-1"), "route_busy")
    ok &= check("ActiveMode Stop zero vel", localize_block_reason("idle", "ActiveMode", mode="Stop", vel="0.00,0.00,0.00"), None)
    ok &= check("ActiveMode Idle list zero vel", localize_block_reason("idle", "ActiveMode", mode="Idle", vel=[0, 0, 0]), None)
    ok &= check("ActiveMode AutoDrive blocked", localize_block_reason("idle", "ActiveMode", mode="ModeAutoDrive", vel="0.00,0.00,0.00"), "route_busy")
    ok &= check("ActiveMode Stop moving blocked", localize_block_reason("idle", "ActiveMode", mode="Stop", vel="250.0,0.0,0.0"), "route_busy")
    ok &= check("ActiveMode Stop rotating blocked", localize_block_reason("idle", "ActiveMode", mode="Stop", vel="0.0,5.0,0.0"), "route_busy")
    ok &= check("ActiveMode Stop missing vel blocked", localize_block_reason("idle", "ActiveMode", mode="Stop", vel=None), "route_busy")
    ok &= check("route missing", localize_block_reason("idle", None), "route_unknown")
    ok &= check("succeeded flow", localize_block_reason("succeeded", "TEMP_DEFAULT"), None)
    ok &= check(
        "round pose",
        localize_pose_payload({"target": "pose", "poseX": 1.6, "poseY": -2.2, "poseTh": 90.4}),
        {"target": "pose", "poseX": 2, "poseY": -2, "poseTh": 90},
    )
    ok &= check("goal rejected", localize_pose_payload({"target": "goal", "goal": "A"}), None)
    ok &= check("missing th", localize_pose_payload({"target": "pose", "poseX": 1, "poseY": 2}), None)
    ok &= check("bad number", localize_pose_payload({"target": "pose", "poseX": "x", "poseY": 0, "poseTh": 0}), None)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
