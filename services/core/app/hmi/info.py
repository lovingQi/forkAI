"""车载屏本机信息。版本取仓库 package.json，提交号启动时取一次。"""
import asyncio
import json
import subprocess

from ..config import CORE_ROOT

_REPO = CORE_ROOT.parent.parent
_commit: str | None = None


def core_version() -> str:
    try:
        data = json.loads((_REPO / "package.json").read_text(encoding="utf-8"))
        return str(data.get("version") or "")
    except Exception:
        return ""


def git_commit() -> str:
    global _commit
    if _commit is None:
        try:
            out = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=str(_REPO),
                capture_output=True,
                text=True,
                timeout=2,
            )
            _commit = out.stdout.strip() if out.returncode == 0 else ""
        except Exception:
            _commit = ""
    return _commit


async def collect_info(app) -> dict:
    cfg = app.state.cfg
    robot = {"name": "", "robotType": "", "ip": "", "liveIp": "", "mapName": ""}
    try:
        state = await asyncio.wait_for(app.state.jarvis.get_state(), timeout=2)
        if isinstance(state, dict):
            robot = {
                "name": state.get("name") or "",
                "robotType": state.get("robot_type") or "",
                "ip": state.get("ip") or "",
                "liveIp": "",
                "mapName": state.get("map_name") or "",
            }
    except Exception:
        pass
    live_net = {"ip": "", "interface": ""}
    net_svc = getattr(app.state, "network", None)
    if net_svc is not None and hasattr(net_svc, "live_network_summary"):
        try:
            summary = await asyncio.wait_for(asyncio.to_thread(net_svc.live_network_summary), timeout=2)
            if isinstance(summary, dict):
                live_net = {
                    "ip": str(summary.get("ip") or "").strip(),
                    "interface": str(summary.get("interface") or "").strip(),
                }
        except Exception:
            pass
    robot["liveIp"] = live_net["ip"]
    mapping_ok = False
    base = str((cfg.get("mapping") or {}).get("baseUrl") or "").rstrip("/")
    if base:
        try:
            res = await asyncio.wait_for(
                app.state.mapping_http.get(f"{base}/api/v1/mapping/status"), timeout=2
            )
            mapping_ok = 200 <= res.status_code < 300
        except Exception:
            mapping_ok = False
    return {
        "vehicleId": cfg.get("vehicleId") or "",
        "coreVersion": core_version(),
        "gitCommit": git_commit(),
        "robot": robot,
        "network": {"liveIp": live_net["ip"], "interface": live_net["interface"]},
        "mapping": {"available": mapping_ok},
    }
