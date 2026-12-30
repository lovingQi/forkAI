"""任务执行记录：按天归档（data/flows/history/YYYY-MM-DD.jsonl）、自动迁移、筛选、统计与清理。"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import os
import re
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any

from ..config import CORE_ROOT, now_ms
from ..console.pallet_camera import _DEFAULT_DETECT_DIR, _parse_jpeg_size, read_latest_detect_jpeg

_DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.jsonl$")
_RUN_ID_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})-")

CATEGORY_LABELS: dict[str, str] = {
    "pallet": "搬运取放",
    "nav": "点位导航",
    "charge": "自动充电",
    "workflow": "复合流程",
    "external": "外部调度",
    "assist": "辅助复位",
}

SOURCE_LABELS: dict[str, str] = {
    "hmi": "车载屏",
    "voice": "语音",
    "backend": "后台",
    "external": "外部调度",
}

CANCEL_REASON_LABELS: dict[str, str] = {
    "user_cancel": "人工取消",
    "voice_stop": "语音停止",
    "manual_mode": "切入手动模式",
    "estop": "急停中止",
    "shutdown": "系统关闭中断",
    "external_interrupt": "外部调度中断",
    "interrupted": "任务中断",
}


def _to_int(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return None


def _to_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        v = float(val)
    except (TypeError, ValueError):
        return None
    return v


def _ts_to_local_dt(ts_ms: int | None) -> dt.datetime:
    if ts_ms and ts_ms > 0:
        try:
            return dt.datetime.fromtimestamp(ts_ms / 1000.0).astimezone()
        except (OSError, OverflowError, ValueError):
            pass
    return dt.datetime.now().astimezone()


def _ts_to_date_str(ts_ms: int | None) -> str:
    return _ts_to_local_dt(ts_ms).strftime("%Y-%m-%d")


def _parse_date(date_str: str | None) -> dt.date | None:
    if not date_str:
        return None
    try:
        return dt.date.fromisoformat(str(date_str).strip()[:10])
    except ValueError:
        return None


def _normalize_source(src: Any) -> str:
    s = str(src or "").strip().lower()
    if s in ("hmi", "kiosk"):
        return "hmi"
    if s == "voice":
        return "voice"
    if s == "external":
        return "external"
    return "backend"


def infer_category(record: dict) -> str:
    explicit = str(record.get("category") or "").strip().lower()
    if explicit in CATEGORY_LABELS:
        return explicit

    src = _normalize_source(record.get("source"))
    fid = str(record.get("flowId") or "").strip().lower()
    fname = str(record.get("flowName") or "").strip()
    fname_l = fname.lower()

    if src == "external" or fid.startswith("external:"):
        return "external"

    steps = record.get("steps")
    if isinstance(steps, list) and steps:
        types = [str(s.get("type") or "").strip().lower() for s in steps if isinstance(s, dict)]
        calls = [str(s.get("call") or "").strip().lower() for s in steps if isinstance(s, dict)]
        joined = " ".join(types + calls)
        if any(t in ("get_pallet", "follow_back") for t in types) or "get_pallet" in joined or "follow_back" in joined:
            return "pallet"
        if types and all(t == "charge" for t in types):
            return "charge"
        if len(steps) == 1:
            t0 = types[0] if types else ""
            c0 = calls[0] if calls else ""
            if t0 in ("charge",) or c0.startswith("charge("):
                return "charge"
            if t0 in ("auto_drive", "route_nav", "autodrive", "goto") or c0.startswith(("auto_drive(", "autodrive(", "route_nav(")):
                return "nav"
            if t0 in ("reset_task", "head") or c0.startswith(("reset_task(", "head(")):
                return "assist"
        if len(steps) > 1:
            return "workflow"

    if any(k in fname_l for k in ("充电", "charge")):
        return "charge"
    if any(k in fname_l for k in ("取货", "取板", "栈板", "插齿", "盲叉", "点到点", "pallet", "follow_back")):
        return "pallet"
    if any(k in fname_l for k in ("前往", "导航", "入库", "待机", "auto_drive")) or fid.startswith("route:"):
        return "nav"
    if any(k in fname_l for k in ("复位", "旋转", "reset", "head")):
        return "assist"
    return "workflow"


def _normalize_step(step: dict, idx: int) -> dict:
    st_raw = str(step.get("status") or "pending").strip().lower()
    if st_raw in ("done", "sent", "succeeded"):
        st = "succeeded"
    elif st_raw in ("failed",):
        st = "failed"
    elif st_raw in ("cancelled",):
        st = "cancelled"
    elif st_raw in ("skipped", "pending", "queued"):
        st = "skipped"
    else:
        st = st_raw
    s_ts = _to_int(step.get("startedTs"))
    e_ts = _to_int(step.get("endedTs"))
    dur = _to_int(step.get("durMs"))
    if dur is None and s_ts and e_ts:
        dur = max(0, e_ts - s_ts)
    return {
        "id": str(step.get("id") or f"s{idx + 1}"),
        "type": str(step.get("type") or ""),
        "label": str(step.get("label") or step.get("call") or step.get("id") or f"步骤 {idx + 1}"),
        "call": str(step.get("call") or ""),
        "status": st,
        "startedTs": s_ts,
        "endedTs": e_ts,
        "durMs": dur,
        "errorCode": str(step.get("errorCode") or "") or None,
    }


def _summarize_steps(steps: list[dict]) -> dict:
    total = len(steps)
    succeeded = sum(1 for s in steps if s.get("status") == "succeeded")
    failed = sum(1 for s in steps if s.get("status") == "failed")
    skipped = sum(1 for s in steps if s.get("status") in ("skipped", "cancelled"))
    return {
        "total": total,
        "succeeded": succeeded,
        "failed": failed,
        "skipped": skipped,
    }


def _make_run_id(started_ts: int | None, flow_id: str | None = None, deterministic: bool = False) -> str:
    d = _ts_to_local_dt(started_ts)
    prefix = d.strftime("%Y%m%d-%H%M%S")
    if deterministic:
        suffix = f"{abs(hash((started_ts, flow_id or ''))) % 0xFFFFFF:06x}"
        return f"{prefix}-legacy{suffix}"
    return f"{prefix}-{uuid.uuid4().hex[:6]}"


def normalize_record(raw: dict, *, include_trace: bool = True) -> dict:
    rec = dict(raw) if isinstance(raw, dict) else {}
    started_ts = _to_int(rec.get("startedTs")) or now_ms()
    ended_ts = _to_int(rec.get("endedTs")) or started_ts
    dur_ms = _to_int(rec.get("durMs"))
    if dur_ms is None:
        dur_ms = max(0, ended_ts - started_ts)

    flow_id = str(rec.get("flowId") or "")
    run_id = str(rec.get("runId") or "").strip() or _make_run_id(started_ts, flow_id, deterministic=True)
    source = _normalize_source(rec.get("source"))
    status = str(rec.get("status") or "cancelled").strip().lower()
    if status not in ("succeeded", "failed", "cancelled"):
        status = "cancelled"

    raw_steps = rec.get("steps")
    steps = [
        _normalize_step(s, i)
        for i, s in enumerate(raw_steps)
        if isinstance(s, dict)
    ] if isinstance(raw_steps, list) else []

    category = infer_category({**rec, "source": source, "steps": steps})

    cancel_reason = str(rec.get("cancelReason") or "").strip() or None
    cancel_text = str(rec.get("cancelReasonText") or "").strip() or None
    if cancel_reason and not cancel_text:
        cancel_text = CANCEL_REASON_LABELS.get(cancel_reason, cancel_reason)

    loop_raw = rec.get("loop")
    loop_info = None
    if isinstance(loop_raw, dict) and loop_raw.get("isLoop"):
        loop_info = {
            "isLoop": True,
            "completedRounds": max(0, _to_int(loop_raw.get("completedRounds")) or 0),
            "maxIterations": max(0, _to_int(loop_raw.get("maxIterations")) or 0),
        }

    trace_snap_raw = rec.get("traceSnapshot")
    trace_snap = [e for e in trace_snap_raw if isinstance(e, dict)] if isinstance(trace_snap_raw, list) else []

    bat_start = _to_float(rec.get("batteryStart"))
    bat_end = _to_float(rec.get("batteryEnd"))

    out: dict[str, Any] = {
        "runId": run_id,
        "flowId": flow_id,
        "flowName": str(rec.get("flowName") or flow_id or "未命名任务"),
        "source": source,
        "sourceLabel": SOURCE_LABELS.get(source, source),
        "clientIp": str(rec.get("clientIp") or "").strip() or None,
        "stopClientIp": str(rec.get("stopClientIp") or "").strip() or None,
        "category": category,
        "categoryLabel": CATEGORY_LABELS.get(category, category),
        "startedTs": started_ts,
        "endedTs": ended_ts,
        "durMs": dur_ms,
        "date": _ts_to_date_str(started_ts),
        "status": status,
        "cancelReason": cancel_reason,
        "cancelReasonText": cancel_text,
        "mapName": str(rec.get("mapName") or "").strip() or None,
        "batteryStart": round(bat_start, 1) if bat_start is not None else None,
        "batteryEnd": round(bat_end, 1) if bat_end is not None else None,
        "loop": loop_info,
        "steps": steps,
        "stepSummary": _summarize_steps(steps),
        "failedNodeId": rec.get("failedNodeId"),
        "routeName": str(rec.get("routeName") or "").strip() or None,
        "routeId": str(rec.get("routeId") or "").strip() or None,
        "traceId": str(rec.get("traceId") or "").strip() or None,
        "traceCount": len(trace_snap),
    }
    if isinstance(rec.get("failure"), dict):
        out["failure"] = rec["failure"]
    ps = rec.get("palletSnapshot")
    if isinstance(ps, dict) and ps.get("file"):
        ps_out: dict[str, Any] = {
            "capturedAt": _to_int(ps.get("capturedAt")) or ended_ts,
            "sourceFile": str(ps.get("sourceFile") or ""),
            "imageKind": str(ps.get("imageKind") or "yolo_detect"),
            "width": _to_int(ps.get("width")) or 640,
            "height": _to_int(ps.get("height")) or 480,
            "size": _to_int(ps.get("size")) or 0,
            "url": f"/api/history/{run_id}/pallet-snapshot",
        }
        if isinstance(ps.get("calibration"), dict):
            ps_out["calibration"] = ps["calibration"]
        out["palletSnapshot"] = ps_out
    if isinstance(rec.get("palletDiag"), dict):
        out["palletDiag"] = rec["palletDiag"]
    if include_trace:
        out["traceSnapshot"] = trace_snap
    return out


_PALLET_NAME_KEYWORDS = ("get_pallet", "follow_back", "pallet", "栈板", "取货", "取板")


_PALLET_STEP_TYPES = frozenset({"get_pallet", "follow_back"})
_PALLET_POST_VISION_STAGES = frozenset(
    {"ForkLift", "ForkExtend", "PalletReach", "FinalApproach", "ScanBarcode", "PalletActive", "Succeed"}
)


def _is_pallet_step(step: dict) -> bool:
    st = str(step.get("type") or "").strip().lower()
    sc = str(step.get("call") or "").strip().lower()
    return st in _PALLET_STEP_TYPES or "get_pallet" in sc or "follow_back" in sc


def _is_pallet_record(rec: dict) -> bool:
    if str(rec.get("category") or "").strip().lower() == "pallet":
        return True
    steps = rec.get("steps")
    if isinstance(steps, list):
        for s in steps:
            if isinstance(s, dict) and _is_pallet_step(s):
                return True
    text = " ".join(
        str(rec.get(k) or "") for k in ("flowName", "flowId", "routeName")
    ).lower()
    return any(kw in text for kw in _PALLET_NAME_KEYWORDS)


def _should_prefer_live_rgb_on_failure(rec: dict) -> bool:
    """判断失败任务是否应以失败瞬间的 live_rgb 覆盖已有 YOLO 检测图。

    仅当栈板识别步骤本身失败且终止在视觉识别/对准阶段（如 PalletObserve/PalletFocus/GotoForward）
    时才优先使用 live_rgb 排查漏检/跟丢；若 get_pallet 步骤已成功（后续升降/回退步骤失败）或已进入
    货叉伸出/入叉逼近/挡板压实等近距贴脸阶段，则保留标准 YOLO 检测图，避免拍到贴着托盘的过近画面。
    """
    if str(rec.get("status") or "").strip().lower() != "failed":
        return False
    steps = rec.get("steps")
    if isinstance(steps, list):
        pallet_steps = [s for s in steps if isinstance(s, dict) and _is_pallet_step(s)]
        if pallet_steps and not any(str(s.get("status") or "").strip().lower() == "failed" for s in pallet_steps):
            return False
    diag = rec.get("palletDiag")
    if isinstance(diag, dict):
        stage = str(diag.get("lastActiveStage") or diag.get("finalStage") or "").strip()
        if stage in _PALLET_POST_VISION_STAGES:
            return False
    return True


class FlowHistory:
    def __init__(self, path: Path | None = None, *, cfg: dict | None = None):
        hcfg = ((cfg or {}).get("history") or {}) if isinstance(cfg, dict) else {}
        self._retain_days = max(1, min(3650, _to_int(hcfg.get("retainDays")) or 90))
        self._max_total_bytes = max(5, _to_int(hcfg.get("maxTotalMb")) or 200) * 1024 * 1024
        self._trace_snapshot_cap = max(0, min(200, _to_int(hcfg.get("traceSnapshotCap")) or 60))
        cam_cfg = ((cfg or {}).get("pallet_camera") or {}) if isinstance(cfg, dict) else {}
        env_detect_dir = os.environ.get("FORKAI_PALLET_DETECT_DIR", "").strip()
        self._detect_dir = Path(env_detect_dir or str(cam_cfg.get("detect_dir") or _DEFAULT_DETECT_DIR))

        self._legacy_path: Path | None = None
        if path is None:
            self._dir = CORE_ROOT / "data" / "flows" / "history"
            self._legacy_path = CORE_ROOT / "data" / "flows" / "history.jsonl"
        else:
            p = Path(path)
            if p.suffix == ".jsonl":
                self._legacy_path = p
                self._dir = p.parent / ("history" if p.name == "history.jsonl" else p.stem)
            else:
                self._dir = p

        self._snapshots_dir = self._dir / "snapshots"
        self._pallet_camera = None
        self._diag_provider = None
        self._lock = threading.RLock()
        # {date_str: (mtime_ns, size, list[raw_dict])}
        self._day_cache: dict[str, tuple[int, int, list[dict]]] = {}
        self._last_prune_day: str = ""

        self._dir.mkdir(parents=True, exist_ok=True)
        self._migrate_legacy()
        self.prune()

    def set_pallet_providers(self, *, pallet_camera=None, diag_provider=None) -> None:
        self._pallet_camera = pallet_camera
        self._diag_provider = diag_provider

    @property
    def archive_dir(self) -> Path:
        return self._dir

    @property
    def retain_days(self) -> int:
        return self._retain_days

    @property
    def trace_snapshot_cap(self) -> int:
        return self._trace_snapshot_cap

    def _day_file(self, date_str: str) -> Path:
        return self._dir / f"{date_str}.jsonl"

    def _day_snapshot_dir(self, date_str: str) -> Path:
        return self._snapshots_dir / date_str

    def _dir_size(self, d: Path) -> int:
        if not d.is_dir():
            return 0
        total = 0
        try:
            for entry in d.iterdir():
                if entry.is_file():
                    try:
                        total += entry.stat().st_size
                    except OSError:
                        pass
        except OSError:
            pass
        return total

    def _remove_day_snapshots(self, date_str: str) -> None:
        sdir = self._day_snapshot_dir(date_str)
        if sdir.is_dir():
            try:
                shutil.rmtree(sdir, ignore_errors=True)
            except OSError:
                pass

    def _safe_snapshot_path(self, rel_file: str) -> Path | None:
        rel = str(rel_file or "").strip().lstrip("/")
        if not rel or ".." in Path(rel).parts:
            return None
        try:
            root = self._snapshots_dir.resolve()
            target = (self._snapshots_dir / rel).resolve()
            if root == target or root not in target.parents:
                return None
            return target
        except OSError:
            return None

    def _capture_pallet_snapshot(self, rec: dict, day: str) -> dict | None:
        """为栈板识别相关任务（无论成功/失败/取消）归档末帧第一视角快照。

        优先取执行窗口内最新的完整 YOLO 检测图（*_rknn.jpg）；若模型完全漏检未产出检测图，
        或失败瞬间实时相机原图明显更新于末次 YOLO 图（>1.5s，说明失败前已跟丢目标），
        则回退归档任务期间被动缓存的第一视角相机原图，并同步附带相机标定外参以便回放叠加 3D 引导线。
        """
        if not _is_pallet_record(rec):
            return None
        started_ts = _to_int(rec.get("startedTs")) or 0
        ended_ts = _to_int(rec.get("endedTs")) or started_ts
        win_start = max(0, started_ts - 3000)
        win_end = ended_ts + 5000

        yolo_bytes: bytes | None = None
        yolo_ts = 0
        yolo_name = ""
        if self._detect_dir.is_dir():
            try:
                _dm, fkey, raw, file_mtime_ms = read_latest_detect_jpeg(self._detect_dir)
                if raw is not None and fkey is not None and (started_ts <= 0 or win_start <= file_mtime_ms <= win_end):
                    yolo_bytes = raw
                    yolo_ts = file_mtime_ms
                    yolo_name = fkey[0]
            except Exception:
                pass

        rgb_frame = None
        if self._pallet_camera is not None:
            try:
                rgb_frame = self._pallet_camera.get_recent_rgb_frame(started_ts, ended_ts)
            except Exception:
                rgb_frame = None

        chosen_bytes: bytes | None = None
        chosen_ts = 0
        chosen_name = ""
        image_kind = "yolo_detect"
        w, h = 640, 480
        ext = ".jpg"

        use_live_rgb = False
        if yolo_bytes is None and rgb_frame is not None:
            use_live_rgb = True
        elif _should_prefer_live_rgb_on_failure(rec) and yolo_bytes is not None and rgb_frame is not None:
            if int(rgb_frame[1]) > yolo_ts + 1500:
                use_live_rgb = True

        if use_live_rgb and rgb_frame is not None:
            chosen_bytes, chosen_ts, w, h, mime = rgb_frame
            image_kind = "live_rgb"
            chosen_name = "live_rgb.png" if mime == "image/png" else "live_rgb.jpg"
            ext = ".png" if mime == "image/png" else ".jpg"
        elif yolo_bytes is not None:
            chosen_bytes = yolo_bytes
            chosen_ts = yolo_ts
            chosen_name = yolo_name
            image_kind = "yolo_detect"
            w, h = _parse_jpeg_size(yolo_bytes)
            ext = ".jpg"

        if chosen_bytes is None:
            return None

        run_id = re.sub(r"[^A-Za-z0-9._-]", "_", str(rec.get("runId") or ""))
        if not run_id:
            return None
        rel = f"{day}/{run_id}{ext}"
        dst = self._safe_snapshot_path(rel)
        if dst is None:
            return None
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(ext + ".tmp")
            tmp.write_bytes(chosen_bytes)
            tmp.replace(dst)
        except OSError:
            return None
        meta: dict[str, Any] = {
            "file": rel,
            "capturedAt": chosen_ts or ended_ts,
            "sourceFile": chosen_name,
            "imageKind": image_kind,
            "width": w,
            "height": h,
            "size": len(chosen_bytes),
        }
        if self._pallet_camera is not None:
            try:
                calib = self._pallet_camera.get_calibration()
                if isinstance(calib, dict):
                    meta["calibration"] = calib
            except Exception:
                pass
        return meta

    def _capture_pallet_diag(self, rec: dict) -> dict | None:
        if not _is_pallet_record(rec) or self._diag_provider is None:
            return None
        started_ts = _to_int(rec.get("startedTs")) or 0
        ended_ts = _to_int(rec.get("endedTs")) or started_ts
        try:
            diag = self._diag_provider(started_ts, ended_ts)
            return diag if isinstance(diag, dict) else None
        except Exception:
            return None

    def get_pallet_snapshot_bytes(self, run_id: str) -> tuple[bytes, dict] | None:
        rid = str(run_id or "").strip()
        if not rid:
            return None
        with self._lock:
            m = _RUN_ID_DATE_RE.match(rid)
            candidates: list[tuple[str, Path]] = []
            if m:
                day_hint = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
                fp = self._day_file(day_hint)
                if fp.is_file():
                    candidates.append((day_hint, fp))
            for day_str, fp in reversed(self._list_day_files()):
                if not candidates or candidates[0][0] != day_str:
                    candidates.append((day_str, fp))
            for _day_str, fp in candidates:
                for raw in reversed(self._read_day_raw(_day_str, fp)):
                    item_rid = str(raw.get("runId") or "").strip() or _make_run_id(
                        _to_int(raw.get("startedTs")), str(raw.get("flowId") or ""), deterministic=True
                    )
                    if item_rid != rid:
                        continue
                    ps = raw.get("palletSnapshot")
                    if not isinstance(ps, dict) or not ps.get("file"):
                        return None
                    sp = self._safe_snapshot_path(str(ps["file"]))
                    if sp is None or not sp.is_file():
                        return None
                    try:
                        return sp.read_bytes(), ps
                    except OSError:
                        return None
        return None

    def _list_day_files(self) -> list[tuple[str, Path]]:
        if not self._dir.is_dir():
            return []
        found: list[tuple[str, Path]] = []
        for entry in self._dir.iterdir():
            if not entry.is_file():
                continue
            m = _DATE_FILE_RE.match(entry.name)
            if m:
                found.append((m.group(1), entry))
        found.sort(key=lambda x: x[0])
        return found

    def _migrate_legacy(self) -> None:
        legacy = self._legacy_path
        if legacy is None or not legacy.is_file():
            return
        with self._lock:
            if not legacy.is_file():
                return
            try:
                lines = legacy.read_text(encoding="utf-8").splitlines()
            except OSError:
                return
            buckets: dict[str, list[str]] = {}
            for ln in lines:
                if not ln.strip():
                    continue
                try:
                    raw = json.loads(ln)
                except Exception:
                    continue
                if not isinstance(raw, dict):
                    continue
                ts = _to_int(raw.get("startedTs")) or _to_int(raw.get("endedTs")) or now_ms()
                if not raw.get("runId"):
                    raw["runId"] = _make_run_id(ts, str(raw.get("flowId") or ""), deterministic=True)
                day = _ts_to_date_str(ts)
                buckets.setdefault(day, []).append(json.dumps(raw, ensure_ascii=False))
            for day, items in buckets.items():
                fp = self._day_file(day)
                with fp.open("a", encoding="utf-8") as f:
                    f.write("\n".join(items) + "\n")
                self._day_cache.pop(day, None)
            migrated = legacy.with_suffix(".jsonl.migrated")
            try:
                if migrated.exists():
                    legacy.unlink()
                else:
                    legacy.replace(migrated)
            except OSError:
                pass

    def _read_day_raw(self, date_str: str, path: Path | None = None) -> list[dict]:
        fp = path or self._day_file(date_str)
        try:
            st = fp.stat()
        except OSError:
            self._day_cache.pop(date_str, None)
            return []
        cached = self._day_cache.get(date_str)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]
        rows: list[dict] = []
        try:
            text = fp.read_text(encoding="utf-8")
        except OSError:
            return []
        for ln in text.splitlines():
            if not ln.strip():
                continue
            try:
                obj = json.loads(ln)
                if isinstance(obj, dict):
                    rows.append(obj)
            except Exception:
                continue
        self._day_cache[date_str] = (st.st_mtime_ns, st.st_size, rows)
        return rows

    def prune(self, *, today: dt.date | None = None) -> dict:
        ref_today = today or dt.datetime.now().astimezone().date()
        cutoff = ref_today - dt.timedelta(days=self._retain_days - 1)
        removed_days = 0
        with self._lock:
            files = self._list_day_files()
            remaining: list[tuple[str, Path, int]] = []
            for day_str, fp in files:
                d = _parse_date(day_str)
                if d is not None and d < cutoff:
                    try:
                        fp.unlink()
                        removed_days += 1
                    except OSError:
                        pass
                    self._remove_day_snapshots(day_str)
                    self._day_cache.pop(day_str, None)
                    continue
                try:
                    sz = fp.stat().st_size + self._dir_size(self._day_snapshot_dir(day_str))
                except OSError:
                    continue
                remaining.append((day_str, fp, sz))

            total_bytes = sum(x[2] for x in remaining)
            while total_bytes > self._max_total_bytes and len(remaining) > 1:
                day_str, fp, sz = remaining.pop(0)
                try:
                    fp.unlink()
                    removed_days += 1
                    total_bytes -= sz
                except OSError:
                    pass
                self._remove_day_snapshots(day_str)
                self._day_cache.pop(day_str, None)

            # 清理无对应 jsonl 的孤立过期快照目录
            if self._snapshots_dir.is_dir():
                valid_days = {x[0] for x in remaining}
                for entry in list(self._snapshots_dir.iterdir()):
                    if entry.is_dir() and entry.name not in valid_days:
                        d = _parse_date(entry.name)
                        if d is not None and d < cutoff:
                            shutil.rmtree(entry, ignore_errors=True)

            self._last_prune_day = ref_today.isoformat()
        return {"removedDays": removed_days}

    def append(self, record: dict) -> dict:
        rec = dict(record or {})
        started_ts = _to_int(rec.get("startedTs")) or now_ms()
        ended_ts = _to_int(rec.get("endedTs")) or started_ts
        rec["startedTs"] = started_ts
        rec["endedTs"] = ended_ts
        rec["durMs"] = max(0, _to_int(rec.get("durMs")) if _to_int(rec.get("durMs")) is not None else (ended_ts - started_ts))
        if not rec.get("runId"):
            rec["runId"] = _make_run_id(started_ts, str(rec.get("flowId") or ""))
        rec["source"] = _normalize_source(rec.get("source"))
        rec["category"] = infer_category(rec)

        snap = rec.get("traceSnapshot")
        if isinstance(snap, list):
            if self._trace_snapshot_cap <= 0:
                rec["traceSnapshot"] = []
            elif len(snap) > self._trace_snapshot_cap:
                rec["traceSnapshot"] = snap[-self._trace_snapshot_cap :]

        day = _ts_to_date_str(started_ts)
        if not isinstance(rec.get("palletDiag"), dict):
            diag_meta = self._capture_pallet_diag(rec)
            if diag_meta is not None:
                rec["palletDiag"] = diag_meta
        if not isinstance(rec.get("palletSnapshot"), dict):
            snap_meta = self._capture_pallet_snapshot(rec, day)
            if snap_meta is not None:
                rec["palletSnapshot"] = snap_meta
        with self._lock:
            self._dir.mkdir(parents=True, exist_ok=True)
            fp = self._day_file(day)
            with fp.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._day_cache.pop(day, None)
            today_str = dt.datetime.now().astimezone().date().isoformat()
            if self._last_prune_day != today_str:
                self.prune()
        return normalize_record(rec, include_trace=False)

    def recent(self, limit: int = 50) -> list[dict]:
        res = self.query(limit=limit, offset=0, include_trace=False)
        return res["items"]

    def _matches(
        self,
        item: dict,
        *,
        status: str | None = None,
        source: str | None = None,
        category: str | None = None,
        map_name: str | None = None,
        q: str | None = None,
        hour: int | None = None,
    ) -> bool:
        if status and item.get("status") != status:
            return False
        if source and item.get("source") != source:
            return False
        if category and item.get("category") != category:
            return False
        if map_name and (item.get("mapName") or "") != map_name:
            return False
        if hour is not None:
            if _ts_to_local_dt(item.get("startedTs")).hour != hour:
                return False
        if q:
            needle = q.strip().lower()
            if needle:
                hay_parts = [
                    str(item.get("flowName") or ""),
                    str(item.get("flowId") or ""),
                    str(item.get("runId") or ""),
                    str(item.get("routeName") or ""),
                    str(item.get("mapName") or ""),
                    str(item.get("cancelReasonText") or ""),
                ]
                failure = item.get("failure")
                if isinstance(failure, dict):
                    hay_parts.extend([
                        str(failure.get("code") or ""),
                        str(failure.get("title") or ""),
                        str(failure.get("detail") or ""),
                        str(failure.get("nodeLabel") or ""),
                    ])
                for step in item.get("steps") or []:
                    if isinstance(step, dict):
                        hay_parts.append(str(step.get("label") or ""))
                if needle not in " ".join(hay_parts).lower():
                    return False
        return True

    def query(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
        source: str | None = None,
        category: str | None = None,
        map_name: str | None = None,
        q: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        hour: int | None = None,
        include_trace: bool = False,
    ) -> dict:
        lim = max(1, min(500, _to_int(limit) or 50))
        off = max(0, _to_int(offset) or 0)
        d_from = _parse_date(from_date)
        d_to = _parse_date(to_date)

        matched: list[dict] = []
        maps_seen: set[str] = set()

        with self._lock:
            files = self._list_day_files()
            for day_str, fp in reversed(files):
                d = _parse_date(day_str)
                if d is not None:
                    if d_from and d < d_from:
                        continue
                    if d_to and d > d_to:
                        continue
                rows = self._read_day_raw(day_str, fp)
                for raw in reversed(rows):
                    item = normalize_record(raw, include_trace=include_trace)
                    if item.get("mapName"):
                        maps_seen.add(item["mapName"])
                    if self._matches(
                        item,
                        status=status,
                        source=source,
                        category=category,
                        map_name=map_name,
                        q=q,
                        hour=hour,
                    ):
                        matched.append(item)

        matched.sort(key=lambda x: int(x.get("startedTs") or 0), reverse=True)
        total = len(matched)
        page = matched[off : off + lim]
        return {
            "items": page,
            "total": total,
            "offset": off,
            "limit": lim,
            "hasMore": (off + len(page)) < total,
            "maps": sorted(maps_seen),
        }

    def get_by_id(self, run_id: str) -> dict | None:
        rid = str(run_id or "").strip()
        if not rid:
            return None
        with self._lock:
            m = _RUN_ID_DATE_RE.match(rid)
            candidates: list[tuple[str, Path]] = []
            if m:
                day_hint = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
                fp = self._day_file(day_hint)
                if fp.is_file():
                    candidates.append((day_hint, fp))
            for day_str, fp in reversed(self._list_day_files()):
                if not candidates or candidates[0][0] != day_str:
                    candidates.append((day_str, fp))
            for day_str, fp in candidates:
                for raw in reversed(self._read_day_raw(day_str, fp)):
                    item = normalize_record(raw, include_trace=True)
                    if item["runId"] == rid:
                        return item
        return None

    def delete_run(self, run_id: str) -> bool:
        rid = str(run_id or "").strip()
        if not rid:
            return False
        with self._lock:
            for day_str, fp in reversed(self._list_day_files()):
                rows = self._read_day_raw(day_str, fp)
                kept: list[dict] = []
                removed = False
                removed_snap_file = ""
                for raw in rows:
                    item = normalize_record(raw, include_trace=False)
                    if not removed and item["runId"] == rid:
                        removed = True
                        ps = raw.get("palletSnapshot")
                        if isinstance(ps, dict) and ps.get("file"):
                            removed_snap_file = str(ps["file"])
                        continue
                    kept.append(raw)
                if removed:
                    if removed_snap_file:
                        sp = self._safe_snapshot_path(removed_snap_file)
                        if sp is not None and sp.is_file():
                            try:
                                sp.unlink()
                            except OSError:
                                pass
                    if kept:
                        tmp = fp.with_suffix(".jsonl.tmp")
                        tmp.write_text(
                            "\n".join(json.dumps(r, ensure_ascii=False) for r in kept) + "\n",
                            encoding="utf-8",
                        )
                        tmp.replace(fp)
                    else:
                        try:
                            fp.unlink()
                        except OSError:
                            pass
                    self._day_cache.pop(day_str, None)
                    return True
        return False

    def cleanup(self, *, mode: str, date_str: str | None = None) -> dict:
        m = str(mode or "").strip().lower()
        deleted_records = 0
        deleted_days = 0
        with self._lock:
            files = self._list_day_files()
            target_date = _parse_date(date_str)
            for day_str, fp in files:
                d = _parse_date(day_str)
                should_delete = False
                if m == "all":
                    should_delete = True
                elif m == "day" and target_date is not None and d == target_date:
                    should_delete = True
                elif m == "before_date" and target_date is not None and d is not None and d < target_date:
                    should_delete = True
                if should_delete:
                    deleted_records += len(self._read_day_raw(day_str, fp))
                    try:
                        fp.unlink()
                        deleted_days += 1
                    except OSError:
                        pass
                    self._remove_day_snapshots(day_str)
                    self._day_cache.pop(day_str, None)
            if m == "all" and self._snapshots_dir.is_dir():
                shutil.rmtree(self._snapshots_dir, ignore_errors=True)
        return {"deletedRecords": deleted_records, "deletedDays": deleted_days}

    def _period_bounds(self, range_type: str, anchor: str | None) -> tuple[dt.date, dt.date, dt.date, dt.date, str]:
        today = dt.datetime.now().astimezone().date()
        base = _parse_date(anchor) or today
        rt = str(range_type or "day").strip().lower()
        if rt == "week":
            start = base - dt.timedelta(days=base.weekday())
            end = start + dt.timedelta(days=6)
            prev_start = start - dt.timedelta(days=7)
            prev_end = start - dt.timedelta(days=1)
            label = f"{start.strftime('%m/%d')} – {end.strftime('%m/%d')}"
            return start, end, prev_start, prev_end, label
        if rt == "month":
            start = base.replace(day=1)
            last_day = calendar.monthrange(base.year, base.month)[1]
            end = base.replace(day=last_day)
            prev_end = start - dt.timedelta(days=1)
            prev_start = prev_end.replace(day=1)
            label = f"{base.year}年{base.month}月"
            return start, end, prev_start, prev_end, label
        # default: day
        start = base
        end = base
        prev_start = base - dt.timedelta(days=1)
        prev_end = prev_start
        label = base.strftime("%Y-%m-%d")
        return start, end, prev_start, prev_end, label

    def _collect_range(
        self,
        start: dt.date,
        end: dt.date,
        *,
        source: str | None = None,
        category: str | None = None,
        map_name: str | None = None,
    ) -> tuple[list[dict], list[str]]:
        items: list[dict] = []
        maps_seen: set[str] = set()
        with self._lock:
            for day_str, fp in self._list_day_files():
                d = _parse_date(day_str)
                if d is None or d < start or d > end:
                    continue
                for raw in self._read_day_raw(day_str, fp):
                    item = normalize_record(raw, include_trace=False)
                    if item.get("mapName"):
                        maps_seen.add(item["mapName"])
                    if self._matches(item, source=source, category=category, map_name=map_name):
                        items.append(item)
        return items, sorted(maps_seen)

    @staticmethod
    def _calc_kpi(items: list[dict]) -> dict:
        total = len(items)
        succeeded = sum(1 for x in items if x["status"] == "succeeded")
        failed = sum(1 for x in items if x["status"] == "failed")
        cancelled = sum(1 for x in items if x["status"] == "cancelled")
        total_dur_ms = sum(int(x.get("durMs") or 0) for x in items)
        avg_dur_ms = round(total_dur_ms / total) if total else 0
        success_rate = round((succeeded / total) * 100.0, 1) if total else 0.0

        loop_rounds = 0
        battery_used = 0.0
        for x in items:
            lp = x.get("loop")
            if isinstance(lp, dict) and lp.get("isLoop"):
                loop_rounds += int(lp.get("completedRounds") or 0)
            bs, be = x.get("batteryStart"), x.get("batteryEnd")
            if isinstance(bs, (int, float)) and isinstance(be, (int, float)) and bs > be:
                battery_used += (bs - be)

        return {
            "total": total,
            "succeeded": succeeded,
            "failed": failed,
            "cancelled": cancelled,
            "successRate": success_rate,
            "totalDurMs": total_dur_ms,
            "avgDurMs": avg_dur_ms,
            "loopRounds": loop_rounds,
            "batteryUsedPct": round(battery_used, 1),
        }

    def stats(
        self,
        *,
        range_type: str = "day",
        anchor: str | None = None,
        source: str | None = None,
        category: str | None = None,
        map_name: str | None = None,
    ) -> dict:
        rt = str(range_type or "day").strip().lower()
        if rt not in ("day", "week", "month"):
            rt = "day"
        start, end, prev_start, prev_end, label = self._period_bounds(rt, anchor)
        items, maps = self._collect_range(start, end, source=source, category=category, map_name=map_name)
        prev_items, _ = self._collect_range(prev_start, prev_end, source=source, category=category, map_name=map_name)

        kpi = self._calc_kpi(items)
        prev_kpi = self._calc_kpi(prev_items)
        total_delta = kpi["total"] - prev_kpi["total"]
        total_delta_pct = (
            round((total_delta / prev_kpi["total"]) * 100.0, 1)
            if prev_kpi["total"] > 0
            else (100.0 if kpi["total"] > 0 else 0.0)
        )
        kpi["delta"] = {
            "total": total_delta,
            "totalPct": total_delta_pct,
            "successRate": round(kpi["successRate"] - prev_kpi["successRate"], 1) if (kpi["total"] and prev_kpi["total"]) else None,
            "failed": kpi["failed"] - prev_kpi["failed"],
            "prevTotal": prev_kpi["total"],
        }

        # 时间分桶
        buckets: list[dict] = []
        if rt == "day":
            by_hour = {h: {"succeeded": 0, "failed": 0, "cancelled": 0} for h in range(24)}
            for x in items:
                h = _ts_to_local_dt(x["startedTs"]).hour
                by_hour[h][x["status"]] += 1
            for h in range(24):
                c = by_hour[h]
                tot = c["succeeded"] + c["failed"] + c["cancelled"]
                buckets.append({
                    "key": f"{h:02d}",
                    "label": f"{h:02d}:00",
                    "shortLabel": f"{h:02d}",
                    "date": start.isoformat(),
                    "hour": h,
                    **c,
                    "total": tot,
                    "successRate": round((c["succeeded"] / tot) * 100.0, 1) if tot else None,
                })
        else:
            weekday_zh = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
            by_day: dict[str, dict[str, int]] = {}
            cur = start
            while cur <= end:
                by_day[cur.isoformat()] = {"succeeded": 0, "failed": 0, "cancelled": 0}
                cur += dt.timedelta(days=1)
            for x in items:
                ds = x.get("date") or _ts_to_date_str(x["startedTs"])
                if ds in by_day:
                    by_day[ds][x["status"]] += 1
            cur = start
            while cur <= end:
                ds = cur.isoformat()
                c = by_day[ds]
                tot = c["succeeded"] + c["failed"] + c["cancelled"]
                buckets.append({
                    "key": ds,
                    "label": f"{cur.month}/{cur.day} {weekday_zh[cur.weekday()]}" if rt == "week" else f"{cur.month}/{cur.day}",
                    "shortLabel": weekday_zh[cur.weekday()] if rt == "week" else str(cur.day),
                    "date": ds,
                    "hour": None,
                    "weekday": cur.weekday(),
                    **c,
                    "total": tot,
                    "successRate": round((c["succeeded"] / tot) * 100.0, 1) if tot else None,
                })
                cur += dt.timedelta(days=1)

        # 按任务分类统计
        cat_acc: dict[str, dict[str, int]] = {
            k: {"total": 0, "succeeded": 0, "failed": 0, "cancelled": 0}
            for k in CATEGORY_LABELS
        }
        for x in items:
            ck = x.get("category") or "workflow"
            if ck not in cat_acc:
                cat_acc[ck] = {"total": 0, "succeeded": 0, "failed": 0, "cancelled": 0}
            cat_acc[ck]["total"] += 1
            cat_acc[ck][x["status"]] += 1

        by_category = []
        for ck, c in cat_acc.items():
            if c["total"] == 0:
                continue
            by_category.append({
                "key": ck,
                "label": CATEGORY_LABELS.get(ck, ck),
                **c,
                "ratio": round((c["total"] / kpi["total"]) * 100.0, 1) if kpi["total"] else 0.0,
                "successRate": round((c["succeeded"] / c["total"]) * 100.0, 1) if c["total"] else 0.0,
            })
        by_category.sort(key=lambda x: x["total"], reverse=True)

        # 按来源统计
        src_acc: dict[str, int] = {k: 0 for k in SOURCE_LABELS}
        for x in items:
            sk = x.get("source") or "backend"
            src_acc[sk] = src_acc.get(sk, 0) + 1
        by_source = [
            {
                "key": sk,
                "label": SOURCE_LABELS.get(sk, sk),
                "total": cnt,
                "ratio": round((cnt / kpi["total"]) * 100.0, 1) if kpi["total"] else 0.0,
            }
            for sk, cnt in src_acc.items()
            if cnt > 0
        ]
        by_source.sort(key=lambda x: x["total"], reverse=True)

        # Top 5 失败原因
        fail_acc: dict[str, dict[str, Any]] = {}
        for x in items:
            if x["status"] != "failed":
                continue
            f = x.get("failure") if isinstance(x.get("failure"), dict) else {}
            code = str(f.get("code") or "UNKNOWN").strip() or "UNKNOWN"
            title = str(f.get("title") or code).strip()
            if code not in fail_acc:
                fail_acc[code] = {"code": code, "title": title, "category": str(f.get("category") or "任务执行"), "count": 0}
            fail_acc[code]["count"] += 1
        top_failures = sorted(fail_acc.values(), key=lambda x: x["count"], reverse=True)[:5]
        for tf in top_failures:
            tf["ratio"] = round((tf["count"] / kpi["failed"]) * 100.0, 1) if kpi["failed"] else 0.0

        # Top 5 高频任务
        flow_acc: dict[str, dict[str, Any]] = {}
        for x in items:
            name = x.get("flowName") or x.get("flowId") or "未命名任务"
            if name not in flow_acc:
                flow_acc[name] = {
                    "flowName": name,
                    "category": x.get("category") or "workflow",
                    "total": 0,
                    "succeeded": 0,
                    "failed": 0,
                    "cancelled": 0,
                    "totalDurMs": 0,
                }
            fa = flow_acc[name]
            fa["total"] += 1
            fa[x["status"]] += 1
            fa["totalDurMs"] += int(x.get("durMs") or 0)
        top_flows = []
        for fa in sorted(flow_acc.values(), key=lambda x: x["total"], reverse=True)[:5]:
            top_flows.append({
                "flowName": fa["flowName"],
                "category": fa["category"],
                "categoryLabel": CATEGORY_LABELS.get(fa["category"], fa["category"]),
                "total": fa["total"],
                "succeeded": fa["succeeded"],
                "failed": fa["failed"],
                "cancelled": fa["cancelled"],
                "successRate": round((fa["succeeded"] / fa["total"]) * 100.0, 1) if fa["total"] else 0.0,
                "avgDurMs": round(fa["totalDurMs"] / fa["total"]) if fa["total"] else 0,
            })

        return {
            "range": rt,
            "anchor": (start if rt != "month" else start).isoformat(),
            "period": {
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
                "prevStartDate": prev_start.isoformat(),
                "prevEndDate": prev_end.isoformat(),
                "label": label,
            },
            "retainDays": self._retain_days,
            "kpi": kpi,
            "buckets": buckets,
            "byCategory": by_category,
            "bySource": by_source,
            "topFailures": top_failures,
            "topFlows": top_flows,
            "maps": maps,
        }
