"""一键自动定位（主激光 laser 轮廓比对 + 状态闭环验证）单元与对抗集成测试。

无需启动 mock-jarvis 或 forkai-core 进程；直接测试算法内核 + FastAPI 路由与安全门控。
运行方式：cd services/core && .venv/bin/python scripts/auto_localize_test.py
"""
from __future__ import annotations

import asyncio
import json
import math
import sys
import tempfile
from pathlib import Path

import httpx
import numpy as np
from fastapi import FastAPI

CORE_DIR = Path(__file__).resolve().parents[1]
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from app.api import routes_hmi
from app.api.deps import auth
from app.hmi.auto_localize import (
    AutoLocalizeCoordinator,
    AutoLocalizeError,
    extract_main_laser_local,
    match_main_laser_to_map,
    normalize_score_pct,
)
from app.hmi.maps import VehicleMapService

MOCK_MAP_PATH = CORE_DIR.parent / "mock-jarvis" / "maps" / "umcl-map3.json"

passed = 0
failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}" + (f" :: {detail}" if detail else ""))


def _synth_scan_from_map(
    map_data: dict,
    true_pose: tuple[float, float, float],
    reported_pose: tuple[float, float, float],
    *,
    noise_mm: float = 10.0,
    seed: int = 42,
    bins: int = 180,
) -> str:
    rng = np.random.default_rng(seed)
    obs = []
    for row in map_data["ObsPoints"]:
        x = float(row[0])
        for y in row[1:]:
            obs.append((x, float(y)))
    obs_arr = np.asarray(obs, dtype=np.float32)

    tx, ty, tth = true_pose
    trad = math.radians(tth)
    tc, ts = math.cos(trad), math.sin(trad)
    dx = obs_arr[:, 0] - tx
    dy = obs_arr[:, 1] - ty
    r2 = dx * dx + dy * dy
    mask = (r2 >= 300.0 ** 2) & (r2 <= 14000.0 ** 2)
    lx = dx[mask] * tc + dy[mask] * ts
    ly = -dx[mask] * ts + dy[mask] * tc
    ang = np.arctan2(ly, lx)
    bidx = np.clip(((ang + math.pi) / (2.0 * math.pi) * bins).astype(int), 0, bins - 1)

    rx, ry, rth = reported_pose
    rrad = math.radians(rth)
    rc, rs = math.cos(rrad), math.sin(rrad)

    tokens: list[str] = []
    for b in range(bins):
        idx = np.where(bidx == b)[0]
        if idx.size == 0:
            continue
        best = idx[int(np.argmin(lx[idx] ** 2 + ly[idx] ** 2))]
        px = float(lx[best] + rng.normal(0.0, noise_mm))
        py = float(ly[best] + rng.normal(0.0, noise_mm))
        gx = rx + px * rc - py * rs
        gy = ry + px * rs + py * rc
        tokens.append(f"{int(round(gx))} {int(round(gy))}")
    return " ".join(tokens)


def test_algorithm_unit() -> None:
    print("\n=== 1. 算法内核单元测试（纯 NumPy 主激光轮廓比对 + 对抗场景）===")
    map_data = json.loads(MOCK_MAP_PATH.read_text(encoding="utf-8"))

    # 1.0 评分归一化：真车整型 score=1 严禁误判 100%，浮点 0.98 -> 98%
    check(
        "评分归一化：int(1)->0%, int(938)->94%, float(0.98)->98%, int(0)->0%",
        normalize_score_pct(1) == 0
        and normalize_score_pct(938) == 94
        and normalize_score_pct(0.98) == 98
        and normalize_score_pct(0) == 0,
        f"1={normalize_score_pct(1)}, 938={normalize_score_pct(938)}, 0.98={normalize_score_pct(0.98)}",
    )

    # 1.1 仅使用主激光 `laser`，忽略辅助激光 `laser1`/`laser_back`
    true_pose = (-11696.0, -624.0, 90.0)
    wrong_pose = (-7200.0, -3400.0, -47.0)
    main_pts = _synth_scan_from_map(map_data, true_pose, wrong_pose)
    junk_pts = " ".join(f"{10000 + i * 50} {10000 + i * 20}" for i in range(60))
    state = {
        "pose": f"{wrong_pose[0]},{wrong_pose[1]},{wrong_pose[2]}",
        "laser_data": {
            "data": [
                {"name": "laser1", "points": junk_pts},
                {"name": "laser", "points": main_pts},
                {"name": "laser_back", "points": junk_pts},
            ]
        },
    }
    local_pts, raw_cnt = extract_main_laser_local(state)
    check("仅提取主激光 laser 点云并逆变换成功", raw_cnt >= 80 and local_pts.shape[0] >= 50, f"raw={raw_cnt}, down={local_pts.shape}")

    # 1.2 缺少主激光 laser 必须报错
    missing_state = {
        "pose": "0,0,0",
        "laser_data": {"data": [{"name": "laser1", "points": main_pts}]},
    }
    err_code = ""
    try:
        extract_main_laser_local(missing_state)
    except AutoLocalizeError as exc:
        err_code = exc.code
    check("缺少主激光 laser 时拒绝使用辅激光（main_laser_missing）", err_code == "main_laser_missing", err_code)

    # 1.3 大位姿偏移（~5.3m + 137°）全局召回真实位姿并判定 auto_apply
    res = match_main_laser_to_map(state, "umcl-map3.json", map_data)
    top1 = res["candidates"][0] if res["candidates"] else {}
    pos_err = math.hypot(top1.get("poseX", 0) - true_pose[0], top1.get("poseY", 0) - true_pose[1])
    ang_err = abs(((top1.get("poseTh", 0) - true_pose[2] + 180) % 360) - 180)
    check(
        "大偏移全局召回精度 (<80mm, <3°) 且 auto_apply",
        res["matched"] and res["decision"] == "auto_apply" and pos_err < 80.0 and ang_err <= 3.0 and top1.get("clearanceOk"),
        f"decision={res.get('decision')} pos_err={pos_err:.1f}mm ang_err={ang_err:.1f}deg top1={top1}",
    )

    # 1.4 120m×120m 大仓库地图非格点位姿召回（验证动态 Stage 2 覆盖半径不漏峰）
    big_rows: list[list[int]] = []
    for x in range(0, 120001, 200):
        ys = [0, 120000] if 0 < x < 120000 else list(range(0, 120001, 200))
        if 10000 <= x <= 22000:
            ys.extend([8000, 16000])
        if x == 10000:
            ys.extend(list(range(8000, 16001, 200)))
        if x == 18000:
            ys.extend(list(range(12000, 16001, 200)))
        big_rows.append([x] + sorted(set(ys)))
    big_map = {"Header": "umcl-map3", "MapRes": 50, "ObsPoints": big_rows}
    big_true = (14297.0, 10484.0, 33.0)
    big_pts = _synth_scan_from_map(big_map, big_true, (50000.0, 50000.0, -120.0), noise_mm=8.0)
    big_state = {"pose": "50000,50000,-120", "laser_data": {"data": [{"name": "laser", "points": big_pts}]}}
    big_res = match_main_laser_to_map(big_state, "big-120m.json", big_map)
    bt1 = big_res["candidates"][0] if big_res["candidates"] else {}
    big_pos_err = math.hypot(bt1.get("poseX", 0) - big_true[0], bt1.get("poseY", 0) - big_true[1])
    big_ang_err = abs(((bt1.get("poseTh", 0) - big_true[2] + 180) % 360) - 180)
    check(
        "120m×120m 大地图非格点位姿准确召回 (<150mm, <3°)",
        big_res["matched"] and big_pos_err < 150.0 and big_ang_err <= 3.0,
        f"pos_err={big_pos_err:.1f}mm ang_err={big_ang_err:.1f}deg bt1=({bt1.get('poseX')},{bt1.get('poseY')},{bt1.get('poseTh')}) elapsed={big_res.get('elapsedMs')}ms",
    )

    # 1.5 完全对称矩形房间（180° 歧义）→ 必须转 needs_confirm 预览待确认
    sym_rows = []
    for x in range(-5000, 5001, 100):
        if x in (-5000, 5000):
            sym_rows.append([x] + list(range(-3000, 3001, 100)))
        else:
            sym_rows.append([x, -3000, 3000])
    sym_map = {"Header": "umcl-map3", "MapRes": 50, "ObsPoints": sym_rows}
    sym_pts = []
    for row in sym_rows:
        x = row[0]
        for y in row[1:]:
            sym_pts.append((x - 1500, y - 500))
    sym_str = " ".join(f"{int(x)} {int(y)}" for x, y in sym_pts[::3])
    sym_state = {"pose": "0,0,0", "laser_data": {"data": [{"name": "laser", "points": sym_str}]}}
    sym_res = match_main_laser_to_map(sym_state, "sym-room.json", sym_map)
    check(
        "对称房间识别 180° 歧义并转 needs_confirm",
        sym_res["matched"] and sym_res["decision"] == "needs_confirm" and len(sym_res["candidates"]) >= 2 and sym_res["margin"] < 0.08,
        f"decision={sym_res.get('decision')} margin={sym_res.get('margin')}",
    )

    # 1.6 平行双墙长走廊（4m 宽 × 30m 长）→ 必须识别 corridorAmbiguous 并转 needs_confirm
    corr_rows = [[x, -2000, 2000] for x in range(-15000, 15001, 100)]
    corr_map = {"Header": "umcl-map3", "MapRes": 50, "ObsPoints": corr_rows}
    corr_pts = " ".join(f"{x} {y}" for x in range(-6000, 6001, 200) for y in (-2000, 2000))
    corr_state = {"pose": "0,0,0", "laser_data": {"data": [{"name": "laser", "points": corr_pts}]}}
    corr_res = match_main_laser_to_map(corr_state, "corridor.json", corr_map)
    check(
        "平行双墙长走廊触发滑移歧义（corridorAmbiguous）转 needs_confirm",
        corr_res["decision"] == "needs_confirm" and bool(corr_res["candidates"] and corr_res["candidates"][0]["corridorAmbiguous"]),
        f"decision={corr_res.get('decision')} corr={corr_res['candidates'][0].get('corridorAmbiguous') if corr_res['candidates'] else None}",
    )

    # 1.7 无关圆形扫描在仓库底图上绝不误判 auto_apply
    bad_pts = " ".join(f"{int(4000 * math.cos(a))} {int(4000 * math.sin(a))}" for a in np.linspace(0, 2 * math.pi, 90, endpoint=False))
    bad_state = {"pose": "0,0,0", "laser_data": {"data": [{"name": "laser", "points": bad_pts}]}}
    bad_res = match_main_laser_to_map(bad_state, "umcl-map3.json", map_data)
    check("无关圆形扫描不误判 auto_apply", bad_res["decision"] != "auto_apply", f"decision={bad_res.get('decision')}")


class _FakeSessions:
    def __init__(self, *, local: bool = True, has_site: bool = True):
        self.local = local
        self.site = has_site

    def is_local(self, _cid: str) -> bool:
        return self.local

    def has_site(self, _cid: str) -> bool:
        return self.site


class _FakeJarvis:
    def __init__(self, map_data: dict, map_name: str = "yard3d/project.json"):
        self.map_data = map_data
        self.map_name = map_name
        self.localization_mode = "3d"
        self.pose = [-7200.0, -3400.0, -47.0]
        self.true_pose = [-11696.0, -624.0, 90.0]
        self.vel: object = "0.0,0.0,0.0"
        self.wheel_speed: float | None = 0.0
        self.mode = "Idle"
        self.routes: object = "TEMP_DEFAULT"
        self.cognition: dict | None = None
        self.alarm = "normal"
        self.score: int | float = 0
        self.loc3d = {
            "available": True,
            "phase": 3,
            "phase_name": "WAITING_INITIAL_POSE",
            "scan_seen": True,
            "odom_available": True,
            "map_loading": False,
            "map_ready": True,
            "initialized": False,
            "health_available": False,
            "map_epoch": 2,
            "active_map_name": "yard3d",
            "active_map_path": "/tmp/yard3d/project.json",
            "last_map_error": "",
            "detail": "waiting initial pose",
            "updated_at_ms": 1700000000000,
            "switch_state": "succeeded",
            "switch_id": "",
            "index_saved": True,
        }
        self.converge_on_localize = True
        self.apply_pose_on_localize = True
        self.advance_updated_at = True
        self.error_on_localize = False
        self.loc_rpc_raises = False
        self.localize_calls: list[dict] = []

    async def get_state(self):
        pts = _synth_scan_from_map(self.map_data, tuple(self.true_pose), tuple(self.pose))
        st = {
            "map_name": self.map_name,
            "localization_mode": self.localization_mode,
            "mode": self.mode,
            "vel": self.vel,
            "pose": f"{self.pose[0]},{self.pose[1]},{self.pose[2]}",
            "alarm": self.alarm,
            "score": self.score,
            "current_routes": {"routes": self.routes} if self.routes is not None else {},
            "localization_state": dict(self.loc3d),
            "laser_data": {"data": [{"name": "laser", "points": pts}]},
        }
        if self.wheel_speed is not None:
            st["wheel_speed"] = self.wheel_speed
        if self.cognition is not None:
            st["cognition"] = self.cognition
        return st

    async def get_map(self):
        return {"name": self.map_name, "data": self.map_data}

    async def get_localization_state(self, refresh: bool = False):
        if self.loc_rpc_raises:
            raise RuntimeError("loc3d rpc timeout")
        return {
            "succeed": True,
            "map_name": self.map_name,
            "localization_mode": self.localization_mode,
            **self.loc3d,
        }

    async def control(self, action: str, payload: dict | None = None, timeout: float | None = None):
        if action == "localize" and isinstance(payload, dict):
            self.localize_calls.append(dict(payload))
            if self.apply_pose_on_localize:
                self.pose = [float(payload["poseX"]), float(payload["poseY"]), float(payload["poseTh"])]
            if self.advance_updated_at:
                self.loc3d["updated_at_ms"] = int(self.loc3d["updated_at_ms"]) + 500
            if self.error_on_localize:
                self.loc3d.update({"phase": 100, "phase_name": "ERROR", "detail": "ndt crashed"})
            elif self.converge_on_localize:
                self.loc3d.update({
                    "phase": 5,
                    "phase_name": "TRACKING",
                    "initialized": True,
                    "health_available": True,
                    "detail": "localization health is available",
                })
                self.score = 940
                self.alarm = "normal"
            return {"succeed": True}
        return {"succeed": True}


class _FakeFlowEngine:
    def __init__(self):
        self.flow_status = "idle"

    def status(self):
        return {"flowStatus": self.flow_status}

    def is_busy(self):
        return self.flow_status in ("running", "paused")


async def test_api_integration() -> None:
    print("\n=== 2. FastAPI 路由、安全门控、TOCTOU 与防假成功集成测试 ===")
    map_data = json.loads(MOCK_MAP_PATH.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        app = FastAPI()
        app.include_router(routes_hmi.router)
        app.dependency_overrides[auth] = lambda: "test-client"

        jarvis = _FakeJarvis(map_data)
        flow_engine = _FakeFlowEngine()
        sessions = _FakeSessions(local=True, has_site=True)
        app.state.jarvis = jarvis
        app.state.flow_engine = flow_engine
        app.state.sessions = sessions
        app.state.cfg = {"maps": {"jarvisMapDir": tmp}}
        app.state.vehicle_maps = VehicleMapService(app.state.cfg, data_root=Path(tmp))
        app.state.auto_localize = AutoLocalizeCoordinator()

        orig_apply = app.state.auto_localize.apply_and_verify

        async def fast_apply(**kwargs):
            kwargs["verify_timeout_s"] = 0.8
            kwargs["poll_interval_s"] = 0.1
            kwargs["settle_delay_s"] = 0.05
            return await orig_apply(**kwargs)

        app.state.auto_localize.apply_and_verify = fast_apply  # type: ignore[method-assign]

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 2.1 权限：远程未持有现场锁 -> auto 403 no_site，但 preview 放行
            sessions.local = False
            sessions.site = False
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("远程无现场锁拦截 auto -> 403 no_site", r.status_code == 403 and r.json().get("error") == "no_site", r.text)
            r_prev = await client.post("/api/hmi/localize/auto", json={"mode": "preview"})
            check("远程无现场锁允许只读 preview", r_prev.status_code == 200 and r_prev.json().get("status") == "needs_confirm", r_prev.text)
            sessions.local = True
            sessions.site = True

            # 2.2 安全门控矩阵：flow_running/flow_paused/角速度字符串/缺失vel/cognition/route_unknown
            flow_engine.flow_status = "paused"
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("任务流暂停中拦截 409 flow_paused", r.status_code == 409 and r.json().get("error") == "flow_paused", r.text)
            flow_engine.flow_status = "idle"

            jarvis.vel = "0.00,5.00,0.00"  # 真车字符串仅角速度 5 deg/s
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("真车字符串角速度 vel='0,5,0' 拦截 409 robot_moving", r.status_code == 409 and r.json().get("error") == "robot_moving", r.text)
            jarvis.vel = ""
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("缺失 vel 严格 fail-closed -> 409 motion_state_unknown", r.status_code == 409 and r.json().get("error") == "motion_state_unknown", r.text)
            jarvis.vel = "0.0,0.0,0.0"

            jarvis.cognition = {"mission": {"status": "running"}}
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("认知任务运行中拦截 409 mission_busy", r.status_code == 409 and r.json().get("error") == "mission_busy", r.text)
            jarvis.cognition = None

            jarvis.routes = None
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("路线未知拦截 409 route_unknown", r.status_code == 409 and r.json().get("error") == "route_unknown", r.text)
            jarvis.routes = "TEMP_DEFAULT"

            # 2.3 3D 安全门控严格 fail-closed（available=False / RPC 异常 / WAITING_SENSORS / map_ready=False / LOADING_MAP / ERROR）
            jarvis.loc3d["available"] = False
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("3D available=False 严格 fail-closed -> 503 loc3d_unavailable", r.status_code == 503 and r.json().get("error") == "loc3d_unavailable", r.text)
            jarvis.loc3d["available"] = True

            jarvis.loc_rpc_raises = True
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("3D RPC 异常严格 fail-closed -> 503 loc3d_unavailable", r.status_code == 503 and r.json().get("error") == "loc3d_unavailable", r.text)
            jarvis.loc_rpc_raises = False

            jarvis.loc3d.update({"phase": 0, "phase_name": "WAITING_SENSORS", "scan_seen": False})
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("3D WAITING_SENSORS 拦截 409 loc3d_waiting_sensors", r.status_code == 409 and r.json().get("error") == "loc3d_waiting_sensors", r.text)
            jarvis.loc3d.update({"phase": 3, "phase_name": "WAITING_INITIAL_POSE", "scan_seen": True})

            jarvis.loc3d["map_ready"] = False
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("3D map_ready=False 拦截 409 loc3d_map_not_ready", r.status_code == 409 and r.json().get("error") == "loc3d_map_not_ready", r.text)
            jarvis.loc3d["map_ready"] = True

            # 2.4 3D 高置信自动匹配并闭环成功
            jarvis.localize_calls.clear()
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            body = r.json()
            check(
                "3D 高置信自动匹配并闭环成功（succeeded）",
                r.status_code == 200 and body.get("status") == "succeeded" and body.get("verification", {}).get("scorePct") == 94,
                f"status={body.get('status')} msg={body.get('message')}",
            )

            # 2.5 严防假成功：已在 TRACKING 但车端丢弃 localize（pose 未收敛 + updated_at_ms 不推进）-> 绝不报 succeeded
            jarvis.pose = [-7200.0, -3400.0, -47.0]
            jarvis.apply_pose_on_localize = False
            jarvis.advance_updated_at = False
            r = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            body = r.json()
            check(
                "防旧 TRACKING / 位姿未生效假成功 -> 退回 needs_confirm",
                body.get("status") == "needs_confirm" and body.get("verifyFailed") is True,
                f"status={body.get('status')} ver={body.get('verification')}",
            )
            jarvis.apply_pose_on_localize = True
            jarvis.advance_updated_at = True

            # 2.6 预览→确认 TOCTOU：预览后车体真实位移 -> confirm 拦截 409 pose_stale_rescan_required
            jarvis.pose = [-7200.0, -3400.0, -47.0]
            jarvis.loc3d.update({"phase": 3, "phase_name": "WAITING_INITIAL_POSE", "health_available": False})
            r_p = await client.post("/api/hmi/localize/auto", json={"mode": "preview"})
            sid = r_p.json().get("sessionId") or ""
            jarvis.true_pose = [-4000.0, -9500.0, 0.0]  # 模拟预览期间车被手动开走数米
            r_c = await client.post("/api/hmi/localize/auto/confirm", json={"sessionId": sid, "candidateIndex": 0})
            check(
                "预览窗口车体移动 TOCTOU -> confirm 拦截 409 pose_stale_rescan_required",
                r_c.status_code == 409 and r_c.json().get("error") == "pose_stale_rescan_required",
                r_c.text,
            )
            jarvis.true_pose = [-11696.0, -624.0, 90.0]

            # 2.7 预览后同图重载导致 map_epoch 变更 -> confirm 拦截 409 map_changed
            r_p2 = await client.post("/api/hmi/localize/auto", json={"mode": "preview"})
            sid2 = r_p2.json().get("sessionId") or ""
            jarvis.loc3d["map_epoch"] = 3
            r_c2 = await client.post("/api/hmi/localize/auto/confirm", json={"sessionId": sid2, "candidateIndex": 0})
            check("map_epoch 变更拦截 409 map_changed", r_c2.status_code == 409 and r_c2.json().get("error") == "map_changed", r_c2.text)

            # 2.8 正常 confirm 闭环成功并销毁会话
            r_p3 = await client.post("/api/hmi/localize/auto", json={"mode": "preview"})
            sid3 = r_p3.json().get("sessionId") or ""
            r_c3 = await client.post("/api/hmi/localize/auto/confirm", json={"sessionId": sid3, "candidateIndex": 0})
            check("正常 confirm 实时复核通过并闭环 succeeded", r_c3.status_code == 200 and r_c3.json().get("status") == "succeeded", r_c3.text)
            r_c3_dup = await client.post("/api/hmi/localize/auto/confirm", json={"sessionId": sid3, "candidateIndex": 0})
            check("已消费会话返回 410 session_expired", r_c3_dup.status_code == 410, r_c3_dup.text)

            # 2.9 2D 防假成功：score=1（真车 0.1%）严禁通过；正常 score=920（92%）连续稳定通过
            jarvis.localization_mode = "2d"
            jarvis.map_name = "umcl-map3.json"
            jarvis.pose = [-7200.0, -3400.0, -47.0]
            jarvis.converge_on_localize = False
            jarvis.score = 1  # 真车整型 1 -> 0%
            r_2d_bad = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check(
                "2D 真车极低分 score=1 严禁误判 succeeded",
                r_2d_bad.json().get("status") == "needs_confirm" and r_2d_bad.json().get("verifyFailed") is True,
                r_2d_bad.text,
            )
            jarvis.converge_on_localize = True
            jarvis.pose = [-7200.0, -3400.0, -47.0]
            r_2d_ok = await client.post("/api/hmi/localize/auto", json={"mode": "auto"})
            check("2D 模式位姿收敛+连续健康采样通过", r_2d_ok.status_code == 200 and r_2d_ok.json().get("status") == "succeeded", r_2d_ok.text)


def main() -> int:
    test_algorithm_unit()
    asyncio.run(test_api_integration())
    print(f"\n总计: {passed} 通过, {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
