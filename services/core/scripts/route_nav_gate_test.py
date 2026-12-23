#!/usr/bin/env python3
"""自由导航请求体、放行判断和任务栏说明回归。"""
import sys
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.jarvis.route_nav import (  # noqa: E402
    autodrive_mission,
    route_nav_block_reason,
    route_nav_mission,
    route_nav_payload,
    voice_task_mission,
)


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
    ok &= check("ActiveMode Stop zero vel", route_nav_block_reason("idle", "ActiveMode", mode="Stop", vel="0.00,0.00,0.00"), None)
    ok &= check("ActiveMode moving blocked", route_nav_block_reason("idle", "ActiveMode", mode="Stop", vel="120,0,0"), "route_busy")
    ok &= check("ActiveMode ModeAutoDrive blocked", route_nav_block_reason("idle", "ActiveMode", mode="ModeAutoDrive", vel="0,0,0"), "route_busy")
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
    ok &= check(
        "pose mission",
        route_nav_mission(route_nav_payload({"target": "pose", "poseX": 10.2, "poseY": 20.6, "poseTh": -1.2})),
        {
            "source": "route",
            "title": "自由导航",
            "steps": [
                {
                    "id": "route",
                    "call": "route_nav(x=10, y=21, th=-1)",
                    "label": "前往 10, 21，朝向 -1",
                    "status": "running",
                    "inserted": False,
                    "note": None,
                }
            ],
        },
    )
    ok &= check(
        "slot mission",
        route_nav_mission(route_nav_payload({"target": "slot", "goal_name": " p72 "})),
        {
            "source": "route",
            "title": "规划入库",
            "steps": [
                {
                    "id": "route",
                    "call": "route_nav(goal=p72)",
                    "label": "规划入库 p72",
                    "status": "running",
                    "inserted": False,
                    "note": None,
                }
            ],
        },
    )
    ok &= check("bad mission", route_nav_mission({"target": "goal"}), None)
    ok &= check("empty mission", route_nav_mission({"target": "slot", "goal_name": "  "}), None)
    ok &= check(
        "autodrive mission",
        autodrive_mission(" p1 "),
        {
            "source": "route",
            "title": "前往 p1",
            "steps": [
                {
                    "id": "route",
                    "call": "autodrive(goal=p1)",
                    "label": "自动导航前往 p1",
                    "status": "running",
                    "inserted": False,
                    "note": None,
                }
            ],
        },
    )
    ok &= check("empty autodrive mission", autodrive_mission("  "), None)
    ok &= check(
        "voice_task_mission follow_back",
        (voice_task_mission("TASK_FOLLOW_BACK", {"start_name": "p1", "target_name": "p4", "get_pallet": True}) or {}).get("title"),
        "盲叉取货 p1→p4",
    )
    ok &= check(
        "voice_task_mission charge auto",
        (voice_task_mission("TASK_CHARGE", {"goal": "auto"}) or {}).get("title"),
        "前往最近充电桩充电",
    )
    ok &= check(
        "voice_task_mission reset fork",
        (voice_task_mission("TASK_RESET", {"needforkreset": True}) or {}).get("title"),
        "任务复位（含货叉复位）",
    )
    ok &= check(
        "voice_task_mission head",
        (voice_task_mission("TASK_HEAD", {"angle": 90}) or {}).get("title"),
        "原地旋转 90°",
    )
    ok &= check(
        "voice_task_mission get_pallet",
        (voice_task_mission("TASK_GET_PALLET", {}) or {}).get("title"),
        "栈板识别取货",
    )
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
