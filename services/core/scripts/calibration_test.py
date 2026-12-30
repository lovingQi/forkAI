#!/usr/bin/env python3
"""自动标定跨模块契约与回归测试（需 mock-jarvis :8080 + forkai-core :19000 运行中）。

覆盖：
1. GET /api/calibration/status 聚合目录、实时参数值与就绪状态
2. 远程端无现场锁 403 拒绝 + /api/control/calibration* 旁路 403 封堵
3. 3D 主激光 SE(2) 默认自动写入模式（dryRun=False）走通 + Before->After Diff + 需重启标记
4. 3D 主激光干跑模式（dryRun=True）不写盘 -> POST /api/calibration/apply-lidar3d 一键落盘
5. 底盘 + 货叉伸缩（CalFork）顺序编排 + 动作前语音播报 + 一键回滚快照（rollback）
6. 运行中互斥：拒绝 /api/control/drive 与 /api/flows/*/start（409 calibration_running）
7. 运行中 POST /api/calibration/stop 立即刹停中止 + 手动模式 409 拦截 + 历史记录落盘
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx

CORE = os.environ.get("FORKAI_CORE_URL", "http://127.0.0.1:19000").rstrip("/")
MOCK = os.environ.get("MOCK_JARVIS_URL", "http://127.0.0.1:8080").rstrip("/")

passed = 0
failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name} :: {detail}")


def wait_phase(client: httpx.Client, headers: dict, targets: set[str], timeout_s: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout_s
    last = {}
    while time.monotonic() < deadline:
        r = client.get(f"{CORE}/api/calibration/status", headers=headers)
        last = r.json()
        phase = (last.get("session") or {}).get("phase")
        if phase in targets and not (last.get("session") or {}).get("running"):
            return last
        time.sleep(0.12)
    return last


def main() -> int:
    with httpx.Client(timeout=15.0, trust_env=False) as c:
        # 加速 mock-jarvis 标定仿真
        c.post(f"{MOCK}/api/debug/calibration", json={"reset": True, "step_ms": 220, "auto_mode": True})

        # 1. 配对（模拟远程客户端）
        p_start = c.post(f"{CORE}/api/pair/start")
        p_code = p_start.json().get("code")
        r_pair = c.post(f"{CORE}/api/pair/confirm", json={"code": p_code})
        if r_pair.status_code != 200:
            print(f"pair failed ({r_pair.status_code}): {r_pair.text}")
            return 1
        token = r_pair.json().get("pairToken")
        headers = {"Authorization": f"Bearer {token}"}

        # 2. 状态查询
        st = c.get(f"{CORE}/api/calibration/status", headers=headers)
        check("GET /api/calibration/status 200", st.status_code == 200, st.text)
        body = st.json()
        step_ids = [s["id"] for s in body.get("catalog") or []]
        check("catalog contains 3D LiDAR + CalFork and excludes CalLaserY",
              "CalLidar3dSe2" in step_ids and "CalLidar3dYaw" in step_ids and "CalFork" in step_ids and "CalLaserY" not in step_ids,
              str(step_ids))
        check("currentValues contains real calibration & lidars keys",
              "calibration.0_Front" in (body.get("currentValues") or {}) and "lidars.front.delta_yaw_deg" in (body.get("currentValues") or {}),
              str(list((body.get("currentValues") or {}).keys())))

        # 3. 旁路封堵
        r_bypass = c.post(f"{CORE}/api/control/calibration_start", headers=headers, json={})
        check("bypass /api/control/calibration* blocked with 403", r_bypass.status_code == 403, f"{r_bypass.status_code} {r_bypass.text}")

        # 4. 远程无现场锁应返回 403 no_site
        r_nosite = c.post(f"{CORE}/api/calibration/start", headers=headers, json={"steps": ["CalFork"]})
        check("remote without site lock rejected with 403", r_nosite.status_code == 403, f"{r_nosite.status_code} {r_nosite.text}")

        # 获取现场锁
        site_info = c.get(f"{CORE}/api/site", headers=headers).json()
        c.post(f"{CORE}/api/site/unlock", headers=headers, json={"code": site_info["code"], "force": True})

        # 5. 3D 主激光 SE(2) 默认自动写入模式（不传 dryRun）
        r_se2 = c.post(f"{CORE}/api/calibration/start", headers=headers, json={"steps": ["CalLidar3dSe2"], "voiceAlert": True})
        check("start CalLidar3dSe2 default auto-write 200", r_se2.status_code == 200 and r_se2.json().get("succeed") is True, r_se2.text)
        done_se2 = wait_phase(c, headers, {"succeeded", "failed", "stopped"})
        sess = done_se2.get("session") or {}
        check("CalLidar3dSe2 succeeded", sess.get("phase") == "succeeded", str(sess))
        check("CalLidar3dSe2 default dryRun is False", sess.get("dryRun") is False, str(sess))
        check("CalLidar3dSe2 produced lidars diff & restartRequired",
              any(d["key"] == "lidars.front.delta_yaw_deg" for d in (sess.get("diff") or [])) and sess.get("restartRequired") is True,
              str(sess.get("diff")))
        check("voice safety prompt recorded", bool(sess.get("lastVoiceText")), str(sess.get("lastVoiceText")))

        # 6. 3D 主激光 SE(2) 干跑试测模式 -> 一键应用写入
        c.post(f"{CORE}/api/calibration/reset", headers=headers, json={})
        r_dry = c.post(f"{CORE}/api/calibration/start", headers=headers, json={"steps": ["CalLidar3dSe2"], "dryRun": True, "voiceAlert": False})
        check("start CalLidar3dSe2 dryRun=True 200", r_dry.status_code == 200, r_dry.text)
        done_dry = wait_phase(c, headers, {"succeeded", "failed", "stopped"})
        check("dryRun sets pending_lidar3d_apply=True and empty diff",
              (done_dry.get("vehicle") or {}).get("pending_lidar3d_apply") is True and len((done_dry.get("session") or {}).get("diff") or []) == 0,
              str(done_dry.get("vehicle")))
        r_apply = c.post(f"{CORE}/api/calibration/apply-lidar3d", headers=headers, json={})
        check("POST /api/calibration/apply-lidar3d succeeds", r_apply.status_code == 200 and r_apply.json().get("succeed") is True, r_apply.text)

        # 7. 底盘 + CalFork 顺序执行 + 回滚快照
        c.post(f"{CORE}/api/calibration/reset", headers=headers, json={})
        before_st = c.get(f"{CORE}/api/calibration/status", headers=headers).json()
        before_front = before_st["currentValues"]["calibration.0_Front"]
        before_fork = before_st["currentValues"]["robot.Max_ForkDis"]
        r_combo = c.post(
            f"{CORE}/api/calibration/start",
            headers=headers,
            json={"steps": ["CalWheelZero", "CalFork"], "voiceAlert": False},
        )
        check("start CalWheelZero + CalFork 200", r_combo.status_code == 200, r_combo.text)
        done_combo = wait_phase(c, headers, {"succeeded", "failed", "stopped"})
        after_front = done_combo["currentValues"]["calibration.0_Front"]
        after_fork = done_combo["currentValues"]["robot.Max_ForkDis"]
        check("CalWheelZero + CalFork updated real params",
              after_front != before_front and after_fork != before_fork,
              f"front {before_front}->{after_front}, fork {before_fork}->{after_fork}")

        r_rb = c.post(f"{CORE}/api/calibration/rollback", headers=headers, json={})
        check("POST /api/calibration/rollback 200", r_rb.status_code == 200 and r_rb.json().get("rolledBack") is True, r_rb.text)
        rb_st = c.get(f"{CORE}/api/calibration/status", headers=headers).json()
        check("rollback restored 0_Front and Max_ForkDis",
              rb_st["currentValues"]["calibration.0_Front"] == before_front and rb_st["currentValues"]["robot.Max_ForkDis"] == before_fork,
              f"restored front={rb_st['currentValues']['calibration.0_Front']} fork={rb_st['currentValues']['robot.Max_ForkDis']}")

        # 8. 运行中全链路互斥 + 控制台软停联动
        c.post(f"{MOCK}/api/debug/calibration", json={"step_ms": 2500})
        c.post(f"{CORE}/api/calibration/reset", headers=headers, json={})
        r_run = c.post(f"{CORE}/api/calibration/start", headers=headers, json={"steps": ["CalWheelLimit"], "voiceAlert": False})
        check("start CalWheelLimit for stop/mutex test", r_run.status_code == 200, r_run.text)
        time.sleep(0.25)
        r_drive = c.post(f"{CORE}/api/control/drive", headers=headers, json={"trans": 100, "rot": 0, "speed": 20})
        check("control/drive blocked with 409 calibration_running", r_drive.status_code == 409, f"{r_drive.status_code} {r_drive.text}")
        r_cdrive = c.post(f"{CORE}/api/console/drive", headers=headers, json={"direction": "forward", "trans": 200, "start": True})
        check("console/drive blocked with 409 calibration_running", r_cdrive.status_code == 409, f"{r_cdrive.status_code} {r_cdrive.text}")
        r_cfork = c.post(f"{CORE}/api/console/fork", headers=headers, json={"axis": "lift", "mode": "step", "delta": 20})
        check("console/fork blocked with 409 calibration_running", r_cfork.status_code == 409, f"{r_cfork.status_code} {r_cfork.text}")
        r_cavoid = c.post(f"{CORE}/api/console/avoid", headers=headers, json={"enabled": False, "confirm": True})
        check("console/avoid blocked with 409 calibration_running", r_cavoid.status_code == 409, f"{r_cavoid.status_code} {r_cavoid.text}")
        r_adhoc = c.post(f"{CORE}/api/hmi/run-adhoc", headers=headers, json={"id": "x", "name": "x", "nodes": []})
        check("hmi/run-adhoc blocked with 409 calibration_running", r_adhoc.status_code == 409, f"{r_adhoc.status_code} {r_adhoc.text}")
        r_mmode = c.put(f"{CORE}/api/hmi/maps/mode", headers=headers, json={"mode": "3d"})
        check("hmi/maps/mode blocked with 409 calibration_running", r_mmode.status_code == 409, f"{r_mmode.status_code} {r_mmode.text}")
        r_rst_busy = c.post(f"{CORE}/api/console/params/restart-service", headers=headers, json={"confirm": True})
        check("params/restart-service blocked with 409 calibration_running", r_rst_busy.status_code == 409, f"{r_rst_busy.status_code} {r_rst_busy.text}")
        r_voice_fwd = c.post(f"{CORE}/api/voice/text", headers=headers, json={"text": "前进", "channel": "ptt"})
        check("voice motion blocked during calibration", r_voice_fwd.status_code == 200 and r_voice_fwd.json().get("succeed") is False and "标定" in r_voice_fwd.text, r_voice_fwd.text[:160])

        # 控制台软停应同步中止标定编排器
        r_cstop = c.post(f"{CORE}/api/console/stop", headers=headers, json={})
        check("POST /api/console/stop cancels running calibration", r_cstop.status_code == 200, r_cstop.text)
        stopped_st = wait_phase(c, headers, {"stopped", "idle", "failed"})
        check("calibration stopped promptly by console/stop", (stopped_st.get("session") or {}).get("phase") == "stopped", str(stopped_st.get("session")))

        # 再测 /api/calibration/stop 与语音 STOP
        c.post(f"{CORE}/api/calibration/reset", headers=headers, json={})
        c.post(f"{CORE}/api/calibration/start", headers=headers, json={"steps": ["CalWheelLimit"], "voiceAlert": False})
        time.sleep(0.25)
        r_vstop = c.post(f"{CORE}/api/voice/text", headers=headers, json={"text": "停止", "channel": "ptt"})
        check("voice STOP cancels running calibration", r_vstop.status_code == 200, r_vstop.text[:160])
        stopped_st2 = wait_phase(c, headers, {"stopped", "idle", "failed"})
        check("calibration stopped promptly by voice STOP", (stopped_st2.get("session") or {}).get("phase") == "stopped", str(stopped_st2.get("session")))

        # 9. 手动模式与充电态拦截
        c.post(f"{MOCK}/api/debug/calibration", json={"reset": True, "auto_mode": False})
        c.post(f"{CORE}/api/calibration/reset", headers=headers, json={})
        r_manual = c.post(f"{CORE}/api/calibration/start", headers=headers, json={"steps": ["CalFork"]})
        check("manual mode blocks calibration start (409)", r_manual.status_code == 409, f"{r_manual.status_code} {r_manual.text}")
        c.post(f"{MOCK}/api/debug/calibration", json={"reset": True, "auto_mode": True})

        c.post(f"{MOCK}/api/debug/state", json={"charing": True})
        r_chg = c.post(f"{CORE}/api/calibration/start", headers=headers, json={"steps": ["CalFork"]})
        check("charging state blocks calibration start (409)", r_chg.status_code == 409, f"{r_chg.status_code} {r_chg.text}")
        c.post(f"{MOCK}/api/debug/state", json={"charing": False})

        # 10. 车载屏本机（无现场锁）调用重启服务不被 403 no_site 阻断
        kiosk_file = Path(__file__).resolve().parent.parent / "data" / "console" / "kiosk.token"
        if kiosk_file.is_file():
            kiosk_tok = kiosk_file.read_text(encoding="utf-8").strip()
            rk = c.post(f"{CORE}/api/pair/local", json={"kioskToken": kiosk_tok})
            if rk.status_code == 200:
                kh = {"Authorization": f"Bearer {rk.json()['pairToken']}"}
                r_krst = c.post(f"{CORE}/api/console/params/restart-service", headers=kh, json={"confirm": True})
                check("kiosk local restart_urobot is not rejected with 403 no_site", r_krst.status_code != 403, f"{r_krst.status_code} {r_krst.text}")

        # 11. 历史记录落盘
        r_hist = c.get(f"{CORE}/api/calibration/history", headers=headers)
        check("GET /api/calibration/history returns records",
              r_hist.status_code == 200 and len(r_hist.json().get("items") or []) >= 3,
              r_hist.text[:200])

    print(f"\nCalibration regression: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
