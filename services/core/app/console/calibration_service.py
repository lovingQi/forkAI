"""车辆自动标定编排服务（统一底盘运动 + 2D 激光 + 3D 主激光 SE(2)/Yaw + 货叉伸缩 cal_fork）。

职责：
- 汇总车端 JAutoCalibration / JModeForkCalibration 状态与实时真实参数（calibration/robot/laser + lidars.json）
- 发车前红绿灯体检、与任务流/自动定位/切图互斥门控、自动创建全量标定前快照
- 按步顺序编排：每步发车前先经车载 TTS 播报简短安全提醒（断网自动回退 Piper），播完再下发该步启动
- 步内关键子阶段（60s 回稳、顺时针旋转前、3D SE(2) 进入 Stage 2 旋转前）触发非阻塞语音提醒
- 结束生成 Before -> After 参数 Diff、异常幅值预警、一键回滚快照与历史记录落盘
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import struct
import time
import uuid
from pathlib import Path
from typing import Any

from ..config import CORE_ROOT, now_ms
from ..jarvis.client import JarvisError
from ..speak import render as render_utterance
from ..tts.service import synthesize

# 全部受支持的标定步骤（顺序固定；严禁暴露空实现的 CalLaserY）
CALIBRATION_STEPS: list[dict[str, Any]] = [
    {
        "id": "CalWheelZero",
        "group": "chassis",
        "name": "舵轮零位标定",
        "short": "零位",
        "utterance": "cal_wheel_zero",
        "params": ["calibration.0_Front", "calibration.0_Back"],
        "effect": "immediate",
        "estSec": 110,
        "space": "前后直道 ≥ 4.5m",
        "summary": "前进 4m + 后退 4m，迭代修正舵轮前后零偏至 < 0.10°",
    },
    {
        "id": "CalWheelRadius",
        "group": "chassis",
        "name": "舵轮轮径标定",
        "short": "轮径",
        "utterance": "cal_wheel_radius",
        "params": ["calibration.wheel_radius"],
        "effect": "auto_cal_enable",
        "estSec": 50,
        "space": "前后直道 ≥ 2.0m",
        "summary": "往返行驶 1m，比对定位与里程计位移误差至 < 10mm",
    },
    {
        "id": "CalWheelBase",
        "group": "chassis",
        "name": "低位轴距标定",
        "short": "轴距",
        "utterance": "cal_wheel_base",
        "params": ["calibration.wheel_base_K", "robot.size_zhoujk"],
        "effect": "auto_cal_enable",
        "estSec": 185,
        "space": "原地旋转净空 R ≥ 2.5m",
        "summary": "舵轮打满 90° 原地旋转 5 圈（1800°），解算底盘轴距 K",
    },
    {
        "id": "CalWheelBaseHigh",
        "group": "chassis",
        "name": "高位轴距标定",
        "short": "高位轴距",
        "onlyModel": "P1500",
        "utterance": "cal_wheel_base_high",
        "params": ["calibration.wheel_base_M", "robot.size_zhoujm"],
        "effect": "auto_cal_enable",
        "estSec": 200,
        "space": "旋转净空 + 升叉 210mm",
        "summary": "仅 P1500 执行：升叉至 210mm → 原地转 5 圈 → 落叉至 75mm",
    },
    {
        "id": "CalWheelLimit",
        "group": "chassis",
        "name": "±90° 转向极限",
        "short": "转向极限",
        "utterance": "cal_wheel_limit_left",
        "params": [
            "calibration.AntiClockwise_limit90_left",
            "calibration.Clockwise_limit90_right",
        ],
        "effect": "auto_cal_enable",
        "estSec": 110,
        "space": "原地旋转净空 R ≥ 2.5m",
        "summary": "逆时针转 180° → 静置 60s 机械回稳 → 顺时针转 -180°",
    },
    {
        "id": "CalResetLocation",
        "group": "laser2d",
        "name": "对准三面墙朝向",
        "short": "对准墙面",
        "utterance": "cal_reset_loc",
        "params": [],
        "effect": "immediate",
        "estSec": 25,
        "space": "三面墙标定区",
        "summary": "原地旋转至 180° 航向，使车头 2D 主激光正对三面墙",
    },
    {
        "id": "CalLaserYaw",
        "group": "laser2d",
        "name": "2D 激光 Yaw 标定",
        "short": "2D 激光 Yaw",
        "needsLaser2dNode": True,
        "utterance": "cal_laser_yaw",
        "params": ["laser.pos_th"],
        "effect": "restart_urobot",
        "estSec": 45,
        "space": "三面墙前直道 ≥ 3.5m",
        "summary": "直线前进 3m 采集墙面点云，ROS 节点解算 2D 激光偏航角",
    },
    {
        "id": "CalLaserX",
        "group": "laser2d",
        "name": "2D 激光 X 标定",
        "short": "2D 激光 X",
        "needsLaser2dNode": True,
        "utterance": "cal_laser_x",
        "params": ["laser.pos_x"],
        "effect": "restart_urobot",
        "estSec": 45,
        "space": "三面墙原地旋转 180°",
        "summary": "在三面墙前原地旋转 180°，解算 2D 激光纵向偏移 X",
    },
    {
        "id": "CalLidar3dYaw",
        "group": "lidar3d",
        "name": "3D 主激光 Yaw 标定",
        "short": "3D 激光 Yaw",
        "needsLidar3dPose": True,
        "utterance": "cal_lidar3d_yaw",
        "params": ["lidars.front.delta_yaw_deg"],
        "effect": "restart_urobot",
        "estSec": 90,
        "space": "前方直道 ≥ 5.5m（3D 特征丰富）",
        "summary": "Mid-360 往返直行运动轴对齐，标定 front.delta_yaw_deg",
    },
    {
        "id": "CalLidar3dSe2",
        "group": "lidar3d",
        "name": "3D 主激光 SE(2) 三参数",
        "short": "3D 激光 SE(2)",
        "needsLidar3dPose": True,
        "utterance": "cal_lidar3d_se2_straight",
        "params": [
            "lidars.front.delta_x_m",
            "lidars.front.delta_y_m",
            "lidars.front.delta_yaw_deg",
        ],
        "effect": "restart_urobot",
        "estSec": 140,
        "space": "前方直道 ≥ 5.5m + 原地旋转净空 R ≥ 2.5m",
        "summary": "Stage 1 往返直行 + Stage 2 原地正反转，精确解耦标定 delta_x / delta_y / delta_yaw",
    },
    {
        "id": "CalFork",
        "group": "fork",
        "name": "货叉伸缩行程标定",
        "short": "货叉伸缩",
        "utterance": "cal_fork",
        "params": ["robot.Zero_encoder", "robot.Max_ForkDis"],
        "effect": "immediate",
        "estSec": 95,
        "space": "货叉前方净空 ≥ 1.2m（空载）",
        "summary": "独立模块 cal_fork：空载前移/收回往复 10 轮，更新零点编码器与最大伸出行程",
    },
]

STEP_MAP: dict[str, dict[str, Any]] = {s["id"]: s for s in CALIBRATION_STEPS}

PARAM_META: dict[str, dict[str, Any]] = {
    "calibration.0_Front": {"label": "前舵轮零位 (0_Front)", "unit": "°", "warnDelta": 2.5, "effect": "immediate", "stepId": "CalWheelZero"},
    "calibration.0_Back": {"label": "后舵轮零位 (0_Back)", "unit": "°", "warnDelta": 2.5, "effect": "immediate", "stepId": "CalWheelZero"},
    "calibration.wheel_radius": {"label": "舵轮轮径 (wheel_radius)", "unit": "0.1mm", "warnDelta": 150, "effect": "auto_cal_enable", "stepId": "CalWheelRadius"},
    "calibration.wheel_base_K": {"label": "低位轴距 (wheel_base_K)", "unit": "mm", "warnDelta": 80, "effect": "auto_cal_enable", "stepId": "CalWheelBase"},
    "calibration.wheel_base_M": {"label": "高位轴距 (wheel_base_M)", "unit": "mm", "warnDelta": 80, "effect": "auto_cal_enable", "stepId": "CalWheelBaseHigh"},
    "calibration.AntiClockwise_limit90_left": {"label": "逆时针 +90° 补偿", "unit": "°", "warnDelta": 3.0, "effect": "auto_cal_enable", "stepId": "CalWheelLimit"},
    "calibration.Clockwise_limit90_right": {"label": "顺时针 -90° 补偿", "unit": "°", "warnDelta": 3.0, "effect": "auto_cal_enable", "stepId": "CalWheelLimit"},
    "robot.size_zhoujk": {"label": "底盘空载轴距 (size_zhoujk)", "unit": "mm", "warnDelta": 80, "effect": "auto_cal_enable", "stepId": "CalWheelBase"},
    "robot.size_zhoujm": {"label": "底盘高位轴距 (size_zhoujm)", "unit": "mm", "warnDelta": 80, "effect": "auto_cal_enable", "stepId": "CalWheelBaseHigh"},
    "laser.pos_th": {"label": "2D 主激光偏航角 (laser.pos_th)", "unit": "°", "warnDelta": 2.0, "effect": "restart_urobot", "stepId": "CalLaserYaw"},
    "laser.pos_x": {"label": "2D 主激光 X 偏移 (laser.pos_x)", "unit": "mm", "warnDelta": 60, "effect": "restart_urobot", "stepId": "CalLaserX"},
    "lidars.front.delta_x_m": {"label": "3D 主激光纵向微调 (delta_x_m)", "unit": "m", "warnDelta": 0.12, "effect": "restart_urobot", "stepId": "CalLidar3dSe2"},
    "lidars.front.delta_y_m": {"label": "3D 主激光横向微调 (delta_y_m)", "unit": "m", "warnDelta": 0.12, "effect": "restart_urobot", "stepId": "CalLidar3dSe2"},
    "lidars.front.delta_yaw_deg": {"label": "3D 主激光偏航微调 (delta_yaw_deg)", "unit": "°", "warnDelta": 5.0, "effect": "restart_urobot", "stepId": "CalLidar3dSe2"},
    "robot.Zero_encoder": {"label": "货叉零点编码器 (Zero_encoder)", "unit": "cnt", "warnDelta": 5000, "effect": "immediate", "stepId": "CalFork"},
    "robot.Max_ForkDis": {"label": "货叉最大伸出 (Max_ForkDis)", "unit": "mm", "warnDelta": 30, "effect": "immediate", "stepId": "CalFork"},
}

# 3D 激光外参失败原因中文化（对齐 doc/lidar3d-extrinsic-calibration.md §4.4）
LIDAR3D_REJECT_ZH: dict[str, str] = {
    "static_pos_unstable": "起终点静止位置抖动过大：请增大刹车稳定时长或避开退化长走廊/动态障碍物",
    "static_yaw_unstable": "起终点静止航向抖动过大：请确认 3D 定位稳定后再试",
    "distance_too_short": "单趟有效位移过短：可能途中触发避障提前停车，请清理前方障碍",
    "yaw_drift_exceeded": "直行偏航漂移超限（>2°）：请先执行「舵轮零位标定」再标 3D 激光",
    "fwd_bwd_mismatch": "前进与后退均值不一致：请检查地面打滑并尝试降低直行速度至 200mm/s",
    "rot_span_too_small": "原地旋转角度不足：请检查旋转中途是否遇障或触发限位",
    "rot_observability_too_low": "旋转可观性不足：请确保旋转角度 ≥ 150°",
    "rot_rms_exceeded": "旋转拟合残差超限：请降低旋转角速度（如 6~8°/s）并确认地面无打滑",
    "rot_ccw_cw_mismatch": "正反转圆心偏差过大：请先执行「±90° 转向极限标定」再重跑 3D SE(2)",
    "trans_change_exceeded": "单次平移修正超安全上限（>0.20m）：请核对 lidars.json 名义安装坐标",
    "delta_exceeded": "单次偏航修正超安全上限（>10°）：请核对 lidars.json 名义偏航角方向",
    "wheel_zero_max_retry": "舵轮零位连续 5 轮未收敛（<0.10°），请检查地面打滑与主激光视野",
    "estop_or_motor_disabled": "检测到急停或电机失能，已安全中止标定",
    "manual_mode": "车辆处于手动模式，已安全中止标定",
    "manner_charge": "车辆处于手推充电模式，禁止标定",
    "vehicle_charging": "车辆正在充电中，禁止执行标定",
    "stopped_by_user": "操作员已安全停止标定",
    "console_stop": "控制台触发停止，已安全中止标定",
    "console_estop": "控制台触发软件急停，已安全中止标定",
    "voice_stop": "语音触发停止，已安全中止标定",
    "estop": "检测到车端急停，已安全中止标定",
}


def _wav_duration_s(audio_b64: str | None) -> float:
    if not audio_b64:
        return 0.0
    try:
        raw = base64.b64decode(audio_b64)
        if len(raw) >= 44 and raw[:4] == b"RIFF":
            byte_rate = struct.unpack("<I", raw[28:32])[0]
            data_size = len(raw) - 44
            if byte_rate > 0:
                return max(0.3, min(6.0, data_size / float(byte_rate)))
    except Exception:
        pass
    return 1.8


def translate_fail_reason(code: str, fallback: str = "") -> str:
    c = (code or "").strip()
    if c in LIDAR3D_REJECT_ZH:
        return LIDAR3D_REJECT_ZH[c]
    for k, v in LIDAR3D_REJECT_ZH.items():
        if k and k in c:
            return v
    return fallback or c or "标定异常中断"


class CalibrationService:
    def __init__(self, cfg: dict, jarvis, bus, params_svc, sessions, flow_engine=None, data_dir: Path | None = None):
        self._cfg = cfg
        self._jarvis = jarvis
        self._bus = bus
        self._params_svc = params_svc
        self._sessions = sessions
        self._flow_engine = flow_engine
        self._dir = data_dir or (CORE_ROOT / "data" / "calibration")
        self._history_path = self._dir / "history.jsonl"

        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._cancel_event = asyncio.Event()

        # 当前编排会话状态
        self._session_id: str = ""
        self._phase: str = "idle"  # idle | running | succeeded | stopped | failed
        self._steps: list[str] = []
        self._step_states: dict[str, str] = {}
        self._current_step: str = ""
        self._current_index: int = -1
        self._voice_alert: bool = True
        self._dry_run: bool = False  # 默认直接自动写入（用户决策 #1）
        self._options: dict[str, Any] = {}
        self._started_at_ms: int = 0
        self._finished_at_ms: int = 0
        self._last_voice_text: str = ""
        self._last_voice_at_ms: int = 0
        self._fail_code: str = ""
        self._fail_reason: str = ""
        self._snapshot_params: dict[str, Any] = {}
        self._snapshot_lidars_raw: str | None = None
        self._diff_items: list[dict[str, Any]] = []
        self._rolled_back: bool = False
        self._restart_required: bool = False
        self._client_id: str = ""
        self._spoken_subphases: set[str] = set()

    @property
    def is_busy(self) -> bool:
        return self._phase == "running" or (self._task is not None and not self._task.done())

    # ---- 参数读取与快照 ----
    def _lidars_file_path(self) -> Path | None:
        root = getattr(self._params_svc, "_params_root", None)
        if not root:
            return None
        p = Path(root) / "jarvis" / "sensors" / "lidars.json"
        return p if p.exists() and p.is_file() else None

    def _read_lidars_front_file(self) -> tuple[dict[str, Any], str | None]:
        p = self._lidars_file_path()
        if not p:
            return {}, None
        try:
            raw = p.read_text(encoding="utf-8")
            obj = json.loads(raw)
            front = obj.get("front") if isinstance(obj, dict) else None
            return (dict(front) if isinstance(front, dict) else {}), raw
        except Exception:
            return {}, None

    async def _read_current_values(self, vehicle_cal: dict | None = None) -> tuple[dict[str, Any], dict[str, Any], str]:
        """读取车端实时参数值 + 车型子型号。"""
        values: dict[str, Any] = {}
        raw_sections: dict[str, Any] = {}
        sub_type = "R1500"
        try:
            resp = await self._jarvis.get_params()
            params = resp.get("params") if isinstance(resp, dict) else {}
            if isinstance(params, dict):
                for sec in ("calibration", "robot", "laser"):
                    sec_obj = params.get(sec)
                    if isinstance(sec_obj, dict):
                        raw_sections[sec] = {}
                        for k, meta in sec_obj.items():
                            val = meta.get("default") if isinstance(meta, dict) else meta
                            raw_sections[sec][k] = val
                            full = f"{sec}.{k}"
                            if full in PARAM_META:
                                values[full] = val
                st = raw_sections.get("robot", {}).get("robot_sub_type")
                if isinstance(st, str) and st.strip():
                    sub_type = st.strip()
        except Exception:
            pass

        # 读取 3D 激光外参（优先车端 calibration.metrics.lidar3d，其次磁盘 lidars.json）
        l3d_file, _ = self._read_lidars_front_file()
        l3d_state = {}
        if isinstance(vehicle_cal, dict):
            m = vehicle_cal.get("metrics")
            if isinstance(m, dict) and isinstance(m.get("lidar3d"), dict):
                l3d_state = m["lidar3d"]

        def _pick_l3d(state_key: str, file_key: str, default: float = 0.0) -> float:
            if state_key in l3d_state and l3d_state[state_key] is not None:
                try:
                    return float(l3d_state[state_key])
                except (TypeError, ValueError):
                    pass
            if file_key in l3d_file and l3d_file[file_key] is not None:
                try:
                    return float(l3d_file[file_key])
                except (TypeError, ValueError):
                    pass
            return default

        values["lidars.front.delta_x_m"] = round(_pick_l3d("cur_delta_x_m", "delta_x_m", 0.0), 4)
        values["lidars.front.delta_y_m"] = round(_pick_l3d("cur_delta_y_m", "delta_y_m", 0.0), 4)
        values["lidars.front.delta_yaw_deg"] = round(_pick_l3d("cur_delta_yaw_deg", "delta_yaw_deg", 0.0), 4)
        return values, raw_sections, sub_type

    def _compute_diff(self, before: dict[str, Any], after: dict[str, Any], auto_cal_enable: bool) -> list[dict[str, Any]]:
        diffs: list[dict[str, Any]] = []
        for key, meta in PARAM_META.items():
            if key not in before or key not in after:
                continue
            b = before.get(key)
            a = after.get(key)
            if not isinstance(b, (int, float)) or not isinstance(a, (int, float)):
                continue
            delta = round(float(a) - float(b), 4)
            if abs(delta) < 1e-6:
                continue
            warn = abs(delta) > float(meta.get("warnDelta") or 1e9)
            eff = meta.get("effect", "immediate")
            if eff == "auto_cal_enable" and not auto_cal_enable:
                eff_label = "仅存文件（未自动下发驱动）"
            elif eff == "restart_urobot":
                eff_label = "需重启导航服务生效"
            else:
                eff_label = "已实时生效"
            diffs.append(
                {
                    "key": key,
                    "label": meta["label"],
                    "unit": meta["unit"],
                    "before": b,
                    "after": a,
                    "delta": delta,
                    "warn": warn,
                    "effect": eff,
                    "effectLabel": eff_label,
                    "stepId": meta["stepId"],
                }
            )
        return diffs

    # ---- 语音安全播报 ----
    async def _speak_safety(self, utterance_key: str, *, wait_finish: bool = True) -> None:
        if not self._voice_alert:
            return
        text = render_utterance(utterance_key)
        if not text:
            return
        self._last_voice_text = text
        self._last_voice_at_ms = now_ms()
        spoken: dict[str, Any] = {}
        try:
            spoken = await asyncio.wait_for(synthesize(text, "info", self._cfg), timeout=4.0)
        except Exception:
            spoken = {}
        audio = spoken.get("audio_base64")
        self._bus.broadcast(
            "tts",
            {
                "text": text,
                "style": "info",
                "target": "both",
                "audioBase64": audio,
                "ttsEngine": spoken.get("engine"),
                "ttsMs": spoken.get("ms"),
                "clientId": None,
            },
        )
        self._bus.broadcast(
            "calibration_voice",
            {"sessionId": self._session_id, "step": self._current_step, "text": text, "ts": self._last_voice_at_ms},
        )
        if wait_finish:
            # 真实 WAV 时长等待（mock/无音频时短停顿 0.35s，避免阻塞单测，同时真机保证先播完再动车）
            wait_s = _wav_duration_s(audio) if audio else 0.35
            try:
                await asyncio.wait_for(self._cancel_event.wait(), timeout=wait_s)
            except asyncio.TimeoutError:
                pass

    def _broadcast_snapshot(self, vehicle_cal: dict | None = None) -> None:
        self._bus.broadcast(
            "calibration_status",
            {
                "sessionId": self._session_id,
                "phase": self._phase,
                "steps": list(self._steps),
                "stepStates": dict(self._step_states),
                "currentStep": self._current_step,
                "currentIndex": self._current_index,
                "dryRun": self._dry_run,
                "voiceAlert": self._voice_alert,
                "lastVoiceText": self._last_voice_text,
                "lastVoiceAtMs": self._last_voice_at_ms,
                "failCode": self._fail_code,
                "failReason": self._fail_reason,
                "restartRequired": self._restart_required,
                "rolledBack": self._rolled_back,
                "vehicle": vehicle_cal or {},
            },
        )

    # ---- 对外状态聚合 ----
    async def get_status(self) -> dict[str, Any]:
        vehicle_online = True
        vehicle_cal: dict[str, Any] = {}
        vehicle_state: dict[str, Any] = {}
        try:
            vehicle_state = await self._jarvis.get_state(max_age_s=0.3)
            if isinstance(vehicle_state, dict) and isinstance(vehicle_state.get("calibration"), dict):
                vehicle_cal = dict(vehicle_state["calibration"])
            else:
                vehicle_cal = await self._jarvis.get_calibration_status()
        except Exception:
            vehicle_online = False

        values, _sections, sub_type = await self._read_current_values(vehicle_cal)
        loc_mode = str(vehicle_state.get("localization_mode") or "2d").lower() if isinstance(vehicle_state, dict) else "2d"
        fork_info = vehicle_state.get("fork_info") if isinstance(vehicle_state, dict) else {}
        auto_mode = fork_info.get("auto_mode") if isinstance(fork_info, dict) else None
        alarm = str(vehicle_state.get("alarm") or "normal") if isinstance(vehicle_state, dict) else "offline"
        motor = bool(vehicle_state.get("motor", True)) if isinstance(vehicle_state, dict) else False
        charing = bool(vehicle_state.get("charing", False)) if isinstance(vehicle_state, dict) else False
        loaded = bool(fork_info.get("loaded", False)) if isinstance(fork_info, dict) else False
        flow_status = str(self._flow_engine.status().get("flowStatus") or "idle") if self._flow_engine else "idle"

        return {
            "vehicleOnline": vehicle_online,
            "robotSubType": sub_type,
            "localizationMode": "3d" if loc_mode == "3d" else "2d",
            "autoMode": auto_mode,
            "alarm": alarm,
            "motor": motor,
            "charing": charing,
            "loaded": loaded,
            "flowStatus": flow_status,
            "catalog": CALIBRATION_STEPS,
            "paramMeta": PARAM_META,
            "currentValues": values,
            "vehicle": vehicle_cal,
            "session": {
                "sessionId": self._session_id,
                "phase": self._phase,
                "running": self.is_busy,
                "steps": list(self._steps),
                "stepStates": dict(self._step_states),
                "currentStep": self._current_step,
                "currentIndex": self._current_index,
                "voiceAlert": self._voice_alert,
                "dryRun": self._dry_run,
                "startedAtMs": self._started_at_ms,
                "finishedAtMs": self._finished_at_ms,
                "lastVoiceText": self._last_voice_text,
                "lastVoiceAtMs": self._last_voice_at_ms,
                "failCode": self._fail_code,
                "failReason": self._fail_reason,
                "diff": list(self._diff_items),
                "canRollback": bool(self._snapshot_params) and not self._rolled_back and not self.is_busy,
                "rolledBack": self._rolled_back,
                "restartRequired": self._restart_required,
            },
        }

    # ---- 启动与编排主循环 ----
    async def start(
        self,
        *,
        client_id: str,
        steps: list[str],
        voice_alert: bool = True,
        dry_run: bool = False,
        options: dict[str, Any] | None = None,
        auto_localize=None,
    ) -> tuple[int, dict[str, Any]]:
        async with self._lock:
            if self.is_busy:
                return 409, {"succeed": False, "error": "calibration_running", "message": "已有标定任务正在运行"}
            if self._flow_engine is not None:
                fs = str(self._flow_engine.status().get("flowStatus") or "idle")
                if fs in ("running", "paused"):
                    return 409, {"succeed": False, "error": "flow_running", "message": "任务流执行或暂停中，禁止启动标定"}
            if auto_localize is not None and getattr(auto_localize, "is_busy", False):
                return 409, {"succeed": False, "error": "auto_localize_busy", "message": "自动定位进行中，禁止启动标定"}

            try:
                st = await self._jarvis.get_state()
            except JarvisError as e:
                return 502, {"succeed": False, "error": "vehicle_offline", "message": str(e)}

            if not st.get("motor", True) or str(st.get("alarm") or "") == "estop":
                return 409, {"succeed": False, "error": "estop_active", "message": "急停已触发或电机失能，无法启动标定"}
            if bool(st.get("charing", False)):
                return 409, {"succeed": False, "error": "vehicle_charging", "message": "车辆正在充电中，请先退出充电状态"}
            fi = st.get("fork_info")
            if isinstance(fi, dict) and fi.get("auto_mode") is False:
                return 409, {"succeed": False, "error": "manual_mode", "message": "当前处于手动模式，请先切回自动模式"}
            loc_st = st.get("localization_state")
            if isinstance(loc_st, dict) and (loc_st.get("map_loading") or loc_st.get("switch_state") == "loading"):
                return 409, {"succeed": False, "error": "loc3d_map_loading", "message": "3D 地图切换中，请稍后再试"}

            cal_snap = st.get("calibration") if isinstance(st.get("calibration"), dict) else {}
            if cal_snap.get("running"):
                return 409, {"succeed": False, "error": "calibration_running", "message": "车端标定正在运行中"}

            cur_vals, _secs, sub_type = await self._read_current_values(cal_snap)
            cleaned: list[str] = []
            for s in steps or []:
                sid = str(s).strip()
                if sid not in STEP_MAP:
                    return 400, {"succeed": False, "error": "invalid_step", "message": f"不支持的标定步骤: {sid}"}
                meta = STEP_MAP[sid]
                if meta.get("onlyModel") and meta["onlyModel"] != sub_type:
                    continue
                if sid not in cleaned:
                    cleaned.append(sid)
            if not cleaned:
                return 400, {"succeed": False, "error": "empty_steps", "message": "当前车型无可执行标定步骤"}

            # 节点就绪预检（2D 激光节点 / 3D 定位位姿话题）
            readiness = cal_snap.get("readiness") if isinstance(cal_snap.get("readiness"), dict) else {}
            if any(STEP_MAP[s].get("needsLaser2dNode") for s in cleaned) and readiness.get("laser2d_node_ready") is False:
                return 409, {"succeed": False, "error": "laser2d_node_offline", "message": "未检测到 2D 激光外参标定 ROS 节点"}
            if any(STEP_MAP[s].get("needsLidar3dPose") for s in cleaned) and readiness.get("lidar3d_pose_ready") is False:
                return 409, {"succeed": False, "error": "lidar3d_pose_offline", "message": "未收到 3D 定位位姿话题 /traverse/localization_pose"}

            # 自动记录标定前全量快照（参数值 + lidars.json 原始内容）
            _, lidars_raw = self._read_lidars_front_file()
            self._snapshot_params = dict(cur_vals)
            self._snapshot_lidars_raw = lidars_raw
            self._rolled_back = False
            self._diff_items = []
            self._restart_required = False

            self._session_id = f"cal-{uuid.uuid4().hex[:8]}"
            self._client_id = client_id
            self._phase = "running"
            self._steps = cleaned
            self._step_states = {s: "pending" for s in cleaned}
            self._current_step = cleaned[0]
            self._current_index = 0
            self._voice_alert = bool(voice_alert)
            self._dry_run = bool(dry_run)
            self._options = dict(options or {})
            self._started_at_ms = now_ms()
            self._finished_at_ms = 0
            self._fail_code = ""
            self._fail_reason = ""
            self._last_voice_text = ""
            self._cancel_event.clear()

            self._task = asyncio.create_task(self._run_sequence())
            self._broadcast_snapshot(cal_snap)
            return 200, {"succeed": True, "sessionId": self._session_id, "steps": list(cleaned)}

    async def _run_sequence(self) -> None:
        final_phase = "succeeded"
        try:
            for idx, step_id in enumerate(self._steps):
                if self._cancel_event.is_set():
                    final_phase = "stopped"
                    break

                self._current_index = idx
                self._current_step = step_id
                self._step_states[step_id] = "running"
                self._spoken_subphases.clear()
                self._broadcast_snapshot()

                # 1. 动作前先播完车载 TTS 安全提醒，再发车执行该步（用户决策 #2）
                meta = STEP_MAP[step_id]
                await self._speak_safety(meta["utterance"], wait_finish=True)
                if self._cancel_event.is_set():
                    self._step_states[step_id] = "stopped"
                    final_phase = "stopped"
                    break

                # 2. 下发车端单步启动（3D 激光默认 write_config=True，dry_run=True 时设为 False）
                step_opts = dict(self._options)
                step_opts["write_config"] = not self._dry_run
                step_opts["dry_run"] = self._dry_run
                try:
                    res = await self._jarvis.post_calibration("start", {"step": step_id, "options": step_opts})
                except JarvisError as e:
                    self._step_states[step_id] = "failed"
                    self._fail_code = "vehicle_unreachable"
                    self._fail_reason = f"车端通信失败：{e}"
                    final_phase = "failed"
                    break

                if not isinstance(res, dict) or not res.get("succeed"):
                    err_code = str((res or {}).get("error") or "start_failed")
                    self._step_states[step_id] = "failed"
                    self._fail_code = err_code
                    self._fail_reason = translate_fail_reason(err_code)
                    final_phase = "failed"
                    break

                # 3. 轮询车端标定状态直到该步收敛 / 失败 / 中止
                step_ok = await self._wait_step_done(step_id)
                if not step_ok:
                    final_phase = "stopped" if self._cancel_event.is_set() or self._fail_code == "stopped" else "failed"
                    break
                self._step_states[step_id] = "done"
                self._broadcast_snapshot()

        except asyncio.CancelledError:
            final_phase = "stopped"
            if self._current_step and self._step_states.get(self._current_step) == "running":
                self._step_states[self._current_step] = "stopped"
        except Exception as e:
            final_phase = "failed"
            self._fail_code = "internal_error"
            self._fail_reason = str(e)
        finally:
            self._phase = final_phase
            self._finished_at_ms = now_ms()
            await self._finalize_session(final_phase)

    async def _wait_step_done(self, step_id: str) -> bool:
        while not self._cancel_event.is_set():
            try:
                vcal = await self._jarvis.get_calibration_status()
            except JarvisError as e:
                self._step_states[step_id] = "failed"
                self._fail_code = "vehicle_unreachable"
                self._fail_reason = f"标定中途车端断连：{e}"
                return False

            self._broadcast_snapshot(vcal)
            sub = str(vcal.get("sub_phase") or "")
            countdown = int(vcal.get("countdown_sec") or 0)

            # 步内关键子阶段安全语音提醒（非阻塞）
            if step_id == "CalWheelLimit":
                if sub == "wait_60s" and "wait_60s" not in self._spoken_subphases:
                    self._spoken_subphases.add("wait_60s")
                    asyncio.create_task(self._speak_safety("cal_wheel_limit_wait60", wait_finish=False))
                elif sub == "wait_60s" and 0 < countdown <= 3 and "wait_60s_end" not in self._spoken_subphases:
                    self._spoken_subphases.add("wait_60s_end")
                    asyncio.create_task(self._speak_safety("cal_wheel_limit_right", wait_finish=False))
            elif step_id == "CalLidar3dSe2" and sub == "se2_rotation" and "se2_rot" not in self._spoken_subphases:
                self._spoken_subphases.add("se2_rot")
                asyncio.create_task(self._speak_safety("cal_lidar3d_se2_rot", wait_finish=False))

            running = bool(vcal.get("running"))
            vphase = str(vcal.get("phase") or "")
            if not running:
                if vphase == "succeeded":
                    return True
                if vphase == "stopped":
                    self._step_states[step_id] = "stopped"
                    self._fail_code = str(vcal.get("fail_code") or "stopped")
                    self._fail_reason = translate_fail_reason(self._fail_code, str(vcal.get("fail_reason") or ""))
                    return False
                # failed or unexpected idle
                self._step_states[step_id] = "failed"
                l3d = (vcal.get("metrics") or {}).get("lidar3d") if isinstance(vcal.get("metrics"), dict) else {}
                raw_code = str(vcal.get("fail_code") or (l3d.get("reject_reason") if isinstance(l3d, dict) else "") or "calibration_failed")
                self._fail_code = raw_code
                self._fail_reason = translate_fail_reason(raw_code, str(vcal.get("fail_reason") or ""))
                return False

            try:
                await asyncio.wait_for(self._cancel_event.wait(), timeout=0.2)
            except asyncio.TimeoutError:
                pass

        self._step_states[step_id] = "stopped"
        return False

    async def _finalize_session(self, final_phase: str) -> None:
        vcal = {}
        try:
            vcal = await self._jarvis.get_calibration_status()
        except Exception:
            pass
        after_vals, _secs, sub_type = await self._read_current_values(vcal)
        auto_cal_enable = bool((vcal.get("readiness") or {}).get("auto_cal_enable", True))
        self._diff_items = self._compute_diff(self._snapshot_params, after_vals, auto_cal_enable)
        self._restart_required = any(item["effect"] == "restart_urobot" for item in self._diff_items)
        if self._restart_required and self._params_svc is not None:
            # 标记 ConsoleStore 的 pendingRestart，与「车端参数」页横幅联动
            store = getattr(self._params_svc, "_store", None)
            if store is not None and hasattr(store, "mark_pending_restart"):
                for d in self._diff_items:
                    if d["effect"] == "restart_urobot":
                        t = "jarvis/sensors/lidars.json" if d["key"].startswith("lidars.") else f"jarvis-g:{d['key'].split('.', 1)[0]}"
                        try:
                            store.mark_pending_restart(t)
                        except Exception:
                            pass

        if final_phase == "succeeded":
            await self._speak_safety("cal_done", wait_finish=False)
        elif final_phase == "stopped":
            await self._speak_safety("cal_stopped", wait_finish=False)
        else:
            await self._speak_safety("cal_failed", wait_finish=False)

        self._append_history(
            {
                "id": self._session_id,
                "ts": self._finished_at_ms,
                "startedAt": self._started_at_ms,
                "durationSec": max(0, round((self._finished_at_ms - self._started_at_ms) / 1000.0, 1)),
                "robotSubType": sub_type,
                "phase": final_phase,
                "dryRun": self._dry_run,
                "steps": list(self._steps),
                "stepStates": dict(self._step_states),
                "failCode": self._fail_code,
                "failReason": self._fail_reason,
                "diff": list(self._diff_items),
                "restartRequired": self._restart_required,
            }
        )
        self._broadcast_snapshot(vcal)

    # ---- 停止、应用干跑结果、撤销回滚、历史 ----
    async def stop(self, reason: str = "stopped_by_user") -> dict[str, Any]:
        self._cancel_event.set()
        if not self._fail_code:
            self._fail_code = "stopped"
            self._fail_reason = translate_fail_reason(reason, reason)
        try:
            await self._jarvis.post_calibration("stop", {"reason": reason})
        except Exception:
            pass
        try:
            await self._jarvis.control("stop", {})
        except Exception:
            pass
        t = self._task
        if t is not None and not t.done():
            try:
                await asyncio.wait_for(asyncio.shield(t), timeout=2.0)
            except Exception:
                t.cancel()
        if self._phase == "running":
            self._phase = "stopped"
            self._finished_at_ms = now_ms()
        self._broadcast_snapshot()
        return {"succeed": True, "phase": self._phase}

    async def reset(self) -> tuple[int, dict[str, Any]]:
        async with self._lock:
            if self.is_busy:
                return 409, {"succeed": False, "error": "calibration_running", "message": "标定运行中无法重置"}
            try:
                await self._jarvis.post_calibration("reset", {})
            except Exception:
                pass
            self._phase = "idle"
            self._fail_code = ""
            self._fail_reason = ""
            self._broadcast_snapshot()
            return 200, {"succeed": True}

    async def apply_lidar3d(self) -> tuple[int, dict[str, Any]]:
        async with self._lock:
            if self.is_busy:
                return 409, {"succeed": False, "error": "calibration_running", "message": "标定运行中"}
            try:
                res = await self._jarvis.post_calibration("apply_lidar3d", {})
            except JarvisError as e:
                return 502, {"succeed": False, "error": "vehicle_unreachable", "message": str(e)}
            if not isinstance(res, dict) or not res.get("succeed"):
                return 409, {"succeed": False, "error": str((res or {}).get("error") or "apply_failed"), "message": "写入 3D 激光外参失败"}
            vcal = res.get("status") if isinstance(res.get("status"), dict) else {}
            after_vals, _, _ = await self._read_current_values(vcal)
            auto_cal_enable = bool((vcal.get("readiness") or {}).get("auto_cal_enable", True))
            if self._snapshot_params:
                self._diff_items = self._compute_diff(self._snapshot_params, after_vals, auto_cal_enable)
            self._restart_required = True
            store = getattr(self._params_svc, "_store", None) if self._params_svc is not None else None
            if store is not None and hasattr(store, "mark_pending_restart"):
                try:
                    store.mark_pending_restart("jarvis/sensors/lidars.json")
                except Exception:
                    pass
            self._broadcast_snapshot(vcal)
            return 200, {"succeed": True, "restartRequired": True, "diff": list(self._diff_items)}

    async def rollback(self) -> tuple[int, dict[str, Any]]:
        async with self._lock:
            if self.is_busy:
                return 409, {"succeed": False, "error": "calibration_running", "message": "标定运行中禁止回滚"}
            if not self._snapshot_params or self._rolled_back:
                return 409, {"succeed": False, "error": "no_snapshot", "message": "当前没有可撤销的标定前快照"}

            # 静止门控：写回任何参数或 lidars.json 前校验车辆静止
            if self._params_svc is not None and hasattr(self._params_svc, "robot_moving"):
                try:
                    if await self._params_svc.robot_moving():
                        return 409, {"succeed": False, "error": "robot_moving", "message": "车辆运动中，禁止撤销恢复参数快照"}
                except JarvisError:
                    pass

            lidars_changed = any(d["key"].startswith("lidars.") for d in self._diff_items)
            lidars_path = self._lidars_file_path()
            if lidars_changed and (self._snapshot_lidars_raw is None or lidars_path is None):
                return 409, {
                    "succeed": False,
                    "error": "lidars_rollback_unavailable",
                    "message": "缺少本地 lidars.json 路径或标定前文件快照，无法安全回滚 3D 外参",
                }

            # 1. 恢复 calibration / robot / laser 运行段中被本次改动过的参数
            sections_patch: dict[str, dict[str, Any]] = {}
            chassis_drive_rolled_back = False
            for item in self._diff_items:
                key = item["key"]
                if key.startswith("lidars."):
                    continue
                if item.get("effect") == "auto_cal_enable":
                    chassis_drive_rolled_back = True
                sec, field = key.split(".", 1)
                sections_patch.setdefault(sec, {})[field] = self._snapshot_params[key]

            if sections_patch:
                try:
                    res = await self._jarvis.post_config({"data": sections_patch})
                    if isinstance(res, dict) and res.get("succeed") is False:
                        return 409, {"succeed": False, "error": str(res.get("error") or "rollback_failed"), "message": "车端拒绝恢复配置"}
                except JarvisError as e:
                    return 502, {"succeed": False, "error": "vehicle_unreachable", "message": str(e)}

            # 2. 若本次修改了 3D lidars.json，原子还原原始文件快照（失败则显式报错，绝不静默吞错）
            if lidars_changed and self._snapshot_lidars_raw is not None and lidars_path is not None:
                tmp = lidars_path.with_suffix(".json.rollback.tmp")
                try:
                    tmp.write_text(self._snapshot_lidars_raw, encoding="utf-8")
                    os.replace(tmp, lidars_path)
                except OSError as e:
                    try:
                        if tmp.exists():
                            tmp.unlink()
                    except OSError:
                        pass
                    return 500, {
                        "succeed": False,
                        "error": "lidars_restore_failed",
                        "message": f"恢复 lidars.json 失败: {e}",
                    }

            # 3. 同步 pendingRestart 状态：若回滚了经 CAN 下发的底盘补偿值，则提示需重启导航服务重新下发驱动
            self._rolled_back = True
            self._restart_required = chassis_drive_rolled_back
            store = getattr(self._params_svc, "_store", None) if self._params_svc is not None else None
            if store is not None:
                try:
                    if not chassis_drive_rolled_back and hasattr(store, "clear_pending_restart"):
                        store.clear_pending_restart()
                    elif chassis_drive_rolled_back and hasattr(store, "mark_pending_restart"):
                        store.mark_pending_restart("calibration:wheel_cmps_rollback")
                except Exception:
                    pass
            self._broadcast_snapshot()
            return 200, {
                "succeed": True,
                "rolledBack": True,
                "restartRequired": self._restart_required,
            }

    def _append_history(self, record: dict[str, Any]) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            with self._history_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def list_history(self, limit: int = 30) -> list[dict[str, Any]]:
        if not self._history_path.exists():
            return []
        rows: list[dict[str, Any]] = []
        try:
            for line in self._history_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
        except Exception:
            return []
        rows.reverse()
        return rows[: max(1, min(200, limit))]
