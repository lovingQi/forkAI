"""ROS 底层驱动状态与故障直连旁路管理器（不依赖 jarvis-g）。

在真车开机早期（jarvis-g 尚未完成 sleep 35 启动）或 jarvis-g 异常离线期间，
由 forkai-core 托管系统 Python 3.8 + ROS Noetic 的只读子进程订阅 /jrobot_status 与 /jfault，
将底层驱动错误码、系统状态与电池电量（EQ）通过内存快照和 /ws/events 实时推送给前端。

开发机或未安装 ROS Noetic 的环境自动静默降级为未连接状态，不影响 Mock 与本地回归。
"""
import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

_ROS_SETUP = Path("/opt/ros/noetic/setup.bash")
_JARVIS_SETUP = Path("/usr/local/urobot/jarvis/setup.bash")
_SYS_PYTHON = Path("/usr/bin/python3")
_WATCHER_SCRIPT = Path(__file__).resolve().with_name("ros_driver_watcher.py")

_STALE_SECONDS = 6.0
_RESTART_BACKOFF_S = 3.0


def _fmt_hex_driver(code: int) -> str:
    return f"0x{code:04X}"


def _fmt_hex_ucore(code: int) -> str:
    return f"E{code:04X}"


def _build_active_faults(
    system_status: str,
    system_error_code: int,
    fault_system: int,
    fault_driver: int,
    ts_str: str,
) -> list[dict[str, Any]]:
    """构造与 JWebService::AppendFaults / RobotRosForklift::SetFault 同构的活跃故障列表。"""
    items: list[dict[str, Any]] = []
    if system_error_code > 0:
        items.append(
            {
                "code": _fmt_hex_driver(system_error_code),
                "source": "driver",
                "level": 2,
                "detail": system_status,
                "ts": ts_str,
            }
        )
    if fault_system > 0:
        items.append(
            {
                "code": _fmt_hex_ucore(fault_system),
                "source": "ucore",
                "level": 1,
                "detail": "",
                "ts": ts_str,
            }
        )
    if fault_driver > 0:
        items.append(
            {
                "code": _fmt_hex_ucore(fault_driver),
                "source": "ucore",
                "level": 2,
                "detail": "",
                "ts": ts_str,
            }
        )
    return items


class DirectDriverMonitor:
    def __init__(self, cfg: dict, bus, *, stale_seconds: float = _STALE_SECONDS):
        self._cfg = cfg or {}
        self._bus = bus
        self._stale_seconds = float(stale_seconds)
        self._runner_task: asyncio.Task | None = None
        self._stale_task: asyncio.Task | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._stopping = False

        self._connected = False
        self._system_status = ""
        self._system_error_code = 0
        self._battery: int | None = None
        self._fault_system = 0
        self._fault_driver = 0
        self._last_ts_ms = 0
        self._last_rx_mono = 0.0
        self._last_broadcast_sig: tuple | None = None

    def _is_enabled(self) -> bool:
        if os.environ.get("FORKAI_DISABLE_ROS_DIRECT", "").strip() in ("1", "true", "yes"):
            return False
        sec = self._cfg.get("ros_direct") or {}
        if sec.get("enabled") is False:
            return False
        return _ROS_SETUP.is_file() and _SYS_PYTHON.is_file() and _WATCHER_SCRIPT.is_file()

    def _signature(self, snap: dict[str, Any]) -> tuple:
        return (
            snap["connected"],
            snap["system_status"],
            snap["system_error_code"],
            snap["battery"],
            snap["fault_system"],
            snap["fault_driver"],
        )

    def snapshot(self) -> dict[str, Any]:
        ts_str = ""
        if self._last_ts_ms > 0:
            ts_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._last_ts_ms / 1000.0))
        active = (
            _build_active_faults(
                self._system_status,
                self._system_error_code,
                self._fault_system,
                self._fault_driver,
                ts_str,
            )
            if self._connected
            else []
        )
        return {
            "connected": self._connected,
            "source": "ros_direct",
            "system_status": self._system_status if self._connected else "",
            "system_error_code": self._system_error_code if self._connected else 0,
            "battery": self._battery if self._connected else None,
            "fault_system": self._fault_system if self._connected else 0,
            "fault_driver": self._fault_driver if self._connected else 0,
            "active_faults": active,
            "ts": self._last_ts_ms,
        }

    def _maybe_broadcast(self, force: bool = False) -> None:
        snap = self.snapshot()
        sig = self._signature(snap)
        if not force and sig == self._last_broadcast_sig:
            return
        self._last_broadcast_sig = sig
        if self._bus is not None:
            self._bus.broadcast("direct_driver_status", snap)

    def apply_frame(self, data: dict[str, Any], *, now_mono: float | None = None) -> dict[str, Any]:
        """解析一条来自旁路子进程的状态帧并按变更广播。"""
        sys_status = str(data.get("system_status") or "").strip()
        try:
            err_code = max(0, int(data.get("system_error_code") or 0))
        except (TypeError, ValueError):
            err_code = 0
        raw_bat = data.get("battery")
        battery: int | None = None
        if isinstance(raw_bat, (int, float)) and not isinstance(raw_bat, bool):
            iv = int(round(raw_bat))
            if 0 <= iv <= 100:
                battery = iv
        try:
            f_sys = max(0, int(data.get("fault_system") or 0))
        except (TypeError, ValueError):
            f_sys = 0
        try:
            f_drv = max(0, int(data.get("fault_driver") or 0))
        except (TypeError, ValueError):
            f_drv = 0
        try:
            ts_ms = int(data.get("ts") or 0)
        except (TypeError, ValueError):
            ts_ms = 0
        if ts_ms <= 0:
            ts_ms = int(time.time() * 1000)

        self._connected = True
        self._system_status = sys_status
        self._system_error_code = err_code
        self._battery = battery
        self._fault_system = f_sys
        self._fault_driver = f_drv
        self._last_ts_ms = ts_ms
        self._last_rx_mono = time.monotonic() if now_mono is None else float(now_mono)
        self._maybe_broadcast()
        return self.snapshot()

    def check_stale(self, *, now_mono: float | None = None) -> bool:
        """若超过阈值未收到新帧则置离线并广播；返回是否发生离线翻转。"""
        if not self._connected:
            return False
        now = time.monotonic() if now_mono is None else float(now_mono)
        if (now - self._last_rx_mono) > self._stale_seconds:
            self._connected = False
            self._maybe_broadcast()
            return True
        return False

    async def start(self) -> None:
        self._stopping = False
        if not self._is_enabled():
            return
        self._stale_task = asyncio.create_task(self._stale_loop())
        self._runner_task = asyncio.create_task(self._supervise_loop())

    async def stop(self) -> None:
        self._stopping = True
        for task in (self._stale_task, self._runner_task):
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self._stale_task = None
        self._runner_task = None
        await self._terminate_proc()

    async def _terminate_proc(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None or proc.returncode is not None:
            return
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        except Exception:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass

    async def _stale_loop(self) -> None:
        try:
            while not self._stopping:
                await asyncio.sleep(2.0)
                self.check_stale()
        except asyncio.CancelledError:
            pass

    async def _supervise_loop(self) -> None:
        setup_parts = [f"source '{_ROS_SETUP}'"]
        if _JARVIS_SETUP.is_file():
            setup_parts.append(f"source '{_JARVIS_SETUP}'")
        setup_parts.append(f"exec '{_SYS_PYTHON}' -u '{_WATCHER_SCRIPT}'")
        shell_cmd = " && ".join(setup_parts)

        try:
            while not self._stopping:
                try:
                    proc = await asyncio.create_subprocess_exec(
                        "bash",
                        "-c",
                        shell_cmd,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                    self._proc = proc
                    assert proc.stdout is not None
                    unavailable = False
                    while not self._stopping:
                        raw = await proc.stdout.readline()
                        if not raw:
                            break
                        line = raw.decode("utf-8", errors="ignore").strip()
                        if not line or not line.startswith("{"):
                            continue
                        try:
                            obj = json.loads(line)
                        except Exception:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        ev = obj.get("event")
                        if ev == "unavailable":
                            print(f"[forkai-core] ROS 底层驱动旁路不可用: {obj.get('reason')}", flush=True)
                            unavailable = True
                            break
                        if ev == "frame":
                            self.apply_frame(obj)
                    await self._terminate_proc()
                    if unavailable:
                        return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    print(f"[forkai-core] ROS 底层驱动旁路异常: {exc}", flush=True)
                    await self._terminate_proc()

                if self._connected:
                    self._connected = False
                    self._maybe_broadcast()
                await asyncio.sleep(_RESTART_BACKOFF_S)
        except asyncio.CancelledError:
            await self._terminate_proc()
