#!/usr/bin/env python3
"""只读 ROS 底层驱动状态与故障旁路监听器（运行于系统 Python 3.8 + ROS Noetic 环境）。

不依赖 jarvis-g，直接只读订阅 /rosserial_ethernet 发布的：
- /jrobot_status (jarvis_msgs/RobotStatus)：system_status / system_error_code / EQ(电量)
- /jfault (jarvis_msgs/Fault)：system / driver

以 JSON Lines 输出到 stdout 供 forkai-core 消费；绝不发布任何控制指令。
"""
import json
import signal
import sys
import threading
import time

_STOP = threading.Event()


def _on_signal(_signum, _frame):
    _STOP.set()


def _emit(obj: dict) -> bool:
    try:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()
        return True
    except BrokenPipeError:
        return False


def main() -> int:
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    try:
        import rosgraph
        import rospy
        from jarvis_msgs.msg import Fault, RobotStatus
    except Exception as exc:
        _emit({"event": "unavailable", "reason": str(exc)})
        return 2

    # 等待 rosmaster 上线（开机 T+6s 左右就绪，早于 jarvis-g 35s+）
    while not _STOP.is_set():
        try:
            rosgraph.Master("/forkai_driver_watcher").getPid()
            break
        except Exception:
            time.sleep(1.0)

    if _STOP.is_set():
        return 0

    rospy.init_node("forkai_driver_watcher", anonymous=True, disable_signals=True)

    lock = threading.Lock()
    state = {
        "has_status": False,
        "has_fault": False,
        "system_status": "",
        "system_error_code": 0,
        "battery": None,
        "fault_system": 0,
        "fault_driver": 0,
        "last_rx_ts": 0,
    }
    dirty = threading.Event()

    def on_robot_status(msg):
        now_ms = int(time.time() * 1000)
        sys_status = str(getattr(msg, "system_status", "") or "").strip()
        try:
            err_code = int(getattr(msg, "system_error_code", 0) or 0)
            if err_code < 0:
                err_code = 0
        except Exception:
            err_code = 0
        eq = getattr(msg, "EQ", None)
        bat = None
        if isinstance(eq, (int, float)) and not isinstance(eq, bool):
            iv = int(round(eq))
            if 0 <= iv <= 100:
                bat = iv
        with lock:
            changed = (
                not state["has_status"]
                or state["system_status"] != sys_status
                or state["system_error_code"] != err_code
                or state["battery"] != bat
            )
            state["has_status"] = True
            state["system_status"] = sys_status
            state["system_error_code"] = err_code
            state["battery"] = bat
            state["last_rx_ts"] = now_ms
        if changed:
            dirty.set()

    def on_fault(msg):
        now_ms = int(time.time() * 1000)
        try:
            f_sys = max(0, int(getattr(msg, "system", 0) or 0))
        except Exception:
            f_sys = 0
        try:
            f_drv = max(0, int(getattr(msg, "driver", 0) or 0))
        except Exception:
            f_drv = 0
        with lock:
            changed = (
                not state["has_fault"]
                or state["fault_system"] != f_sys
                or state["fault_driver"] != f_drv
            )
            state["has_fault"] = True
            state["fault_system"] = f_sys
            state["fault_driver"] = f_drv
            state["last_rx_ts"] = now_ms
        if changed:
            dirty.set()

    sub_status = rospy.Subscriber("/jrobot_status", RobotStatus, on_robot_status, queue_size=10)
    sub_fault = rospy.Subscriber("/jfault", Fault, on_fault, queue_size=10)

    try:
        while not _STOP.is_set() and not rospy.is_shutdown():
            dirty.wait(timeout=1.0)
            dirty.clear()
            with lock:
                has_any = state["has_status"] or state["has_fault"]
                if not has_any:
                    continue
                payload = {
                    "event": "frame",
                    "system_status": state["system_status"],
                    "system_error_code": state["system_error_code"],
                    "battery": state["battery"],
                    "fault_system": state["fault_system"],
                    "fault_driver": state["fault_driver"],
                    "ts": state["last_rx_ts"],
                }
            if not _emit(payload):
                break
    finally:
        try:
            sub_status.unregister()
            sub_fault.unregister()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
