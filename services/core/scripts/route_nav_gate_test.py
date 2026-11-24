#!/usr/bin/env python3
"""自由导航请求体与放行判断回归。"""
import sys
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.jarvis.route_nav import route_nav_block_reason, route_nav_payload  # noqa: E402


def check(name: str, got, expect) -> bool:
    if got == expect:
        print(f"  ok  {name}")
        return True
    print(f"  FAIL {name}: got {got!r} expect {expect!r}")
    return False


def main() -> int:
    ok = True
    ok &= check("running", route_nav_block_reason("running", ""), "flow_running")
    ok &= check("idle", route_nav_block_reason("idle", "TEMP_DEFAULT"), None)
    ok &= check("busy", route_nav_block_reason("idle", "route_nav"), "route_busy")
    ok &= check(
        "pose",
        route_nav_payload({"target": "pose", "poseX": 10.2, "poseY": 20.6, "poseTh": -1.2}),
        {"target": "pose", "poseX": 10, "poseY": 21, "poseTh": -1},
    )
    ok &= check(
        "slot",
        route_nav_payload({"target": "slot", "goal_name": " p72 "}),
        {"target": "slot", "goal_name": "p72"},
    )
    ok &= check("empty slot", route_nav_payload({"target": "slot", "goal_name": "  "}), None)
    ok &= check("bad target", route_nav_payload({"target": "goal"}), None)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
