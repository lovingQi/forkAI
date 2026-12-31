"""语音复杂指令诊断审计日志（按天 JSONL 落盘，供批量实测后分析调优 ASR/NLU/LLM/编排）。

目录：默认 services/core/data/voice_audit/YYYY-MM-DD.jsonl（可通过 voice_audit.dir 覆盖）。
设计原则：
- 写盘加线程锁并严格异常隔离，任何 IO 异常只打印警告，绝不阻塞或影响语音主链路。
- 自动按 retainDays（默认 30 天）与 maxTotalMb（默认 100 MB）做低频清理。
- 记录每轮完整上下文、ASR、NLU/LLM 原文与被丢弃意图、编译节点及确认/取消反馈。
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .config import CORE_ROOT, now_ms

_DEFAULT_RETAIN_DAYS = 30
_DEFAULT_MAX_MB = 100
_PRUNE_INTERVAL_S = 600.0


def _local_day_str(ts_ms: int | None = None) -> str:
    sec = (ts_ms / 1000.0) if ts_ms is not None else time.time()
    return datetime.fromtimestamp(sec).strftime("%Y-%m-%d")


def _iso_local(ts_ms: int | None = None) -> str:
    sec = (ts_ms / 1000.0) if ts_ms is not None else time.time()
    return datetime.fromtimestamp(sec).astimezone().isoformat(timespec="milliseconds")


def is_problem_record(rec: dict[str, Any]) -> bool:
    """判定一条审计记录是否属于需要重点排查的异常/待优化样本。"""
    if not isinstance(rec, dict):
        return False
    asr = rec.get("asr") or {}
    if asr.get("error"):
        return True
    nlu = rec.get("nlu") or {}
    if nlu.get("via") in ("llm_fail", "llm_empty") or nlu.get("error"):
        return True
    if nlu.get("droppedIntents"):
        return True
    res = rec.get("result") or {}
    if res.get("succeed") is False or res.get("errorCode"):
        return True
    if rec.get("userDecision") == "cancelled":
        return True
    return False


class VoiceAuditLog:
    def __init__(self, base_dir: Path | None = None, cfg: dict[str, Any] | None = None):
        va_cfg = (cfg or {}).get("voice_audit") or {}
        if base_dir is not None:
            self._dir = Path(base_dir)
        else:
            raw = str(va_cfg.get("dir") or "").strip()
            if raw:
                p = Path(raw)
                self._dir = p if p.is_absolute() else (CORE_ROOT / p)
            else:
                self._dir = CORE_ROOT / "data" / "voice_audit"
        self._enabled = bool(va_cfg.get("enabled", True))
        try:
            self._retain_days = max(1, int(va_cfg.get("retainDays", _DEFAULT_RETAIN_DAYS)))
        except (TypeError, ValueError):
            self._retain_days = _DEFAULT_RETAIN_DAYS
        try:
            self._max_bytes = max(1, int(va_cfg.get("maxTotalMb", _DEFAULT_MAX_MB))) * 1024 * 1024
        except (TypeError, ValueError):
            self._max_bytes = _DEFAULT_MAX_MB * 1024 * 1024
        self._lock = threading.Lock()
        self._last_prune_mono = 0.0
        # client_id -> 最近一次进入 awaiting（confirm/collect）的 traceId 与摘要，便于关联用户确认/取消反馈
        self._pending_by_client: dict[str, dict[str, Any]] = {}

    @property
    def root(self) -> Path:
        return self._dir

    @property
    def enabled(self) -> bool:
        return self._enabled

    def mark_awaiting(self, client_id: str, trace_id: str | None, text: str, utterance: str) -> None:
        if not client_id:
            return
        with self._lock:
            self._pending_by_client[client_id] = {
                "traceId": trace_id,
                "text": text,
                "utterance": utterance,
                "ts": now_ms(),
            }

    def pop_pending(self, client_id: str) -> dict[str, Any] | None:
        if not client_id:
            return None
        with self._lock:
            return self._pending_by_client.pop(client_id, None)

    def clear_pending(self, client_id: str) -> None:
        if not client_id:
            return
        with self._lock:
            self._pending_by_client.pop(client_id, None)

    def record(self, entry: dict[str, Any]) -> None:
        if not self._enabled or not isinstance(entry, dict):
            return
        ts = int(entry.get("ts") or now_ms())
        payload = {"ts": ts, "isoTime": _iso_local(ts), **entry}
        day = _local_day_str(ts)
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        try:
            with self._lock:
                self._dir.mkdir(parents=True, exist_ok=True)
                path = self._dir / f"{day}.jsonl"
                with open(path, "a", encoding="utf-8") as f:
                    f.write(line)
                now_mono = time.monotonic()
                if now_mono - self._last_prune_mono >= _PRUNE_INTERVAL_S:
                    self._last_prune_mono = now_mono
                    self._prune_locked()
        except Exception as exc:
            print(f"[forkai-core] voice_audit 写入失败: {exc}", flush=True)

    def _prune_locked(self) -> None:
        if not self._dir.is_dir():
            return
        cutoff = (datetime.now() - timedelta(days=self._retain_days)).strftime("%Y-%m-%d")
        files = sorted(self._dir.glob("*.jsonl"))
        kept: list[Path] = []
        for fp in files:
            if fp.stem < cutoff:
                try:
                    fp.unlink()
                except OSError:
                    pass
            else:
                kept.append(fp)
        total = 0
        sized: list[tuple[Path, int]] = []
        for fp in kept:
            try:
                sz = fp.stat().st_size
            except OSError:
                continue
            total += sz
            sized.append((fp, sz))
        # 超总容量上限时从最早一天起删除（保留当天文件）
        for fp, sz in sized[:-1]:
            if total <= self._max_bytes:
                break
            try:
                fp.unlink()
                total -= sz
            except OSError:
                pass

    def list_days(self) -> list[dict[str, Any]]:
        if not self._dir.is_dir():
            return []
        out: list[dict[str, Any]] = []
        for fp in sorted(self._dir.glob("*.jsonl"), reverse=True):
            try:
                st = fp.stat()
            except OSError:
                continue
            out.append({"date": fp.stem, "sizeBytes": st.st_size, "updatedAtMs": int(st.st_mtime * 1000)})
        return out

    def file_for_day(self, day: str | None = None) -> Path:
        clean = str(day or "").strip() or _local_day_str()
        if not (len(clean) == 10 and clean[4] == "-" and clean[7] == "-" and clean.replace("-", "").isdigit()):
            raise ValueError(f"日期格式必须为 YYYY-MM-DD: {clean!r}")
        return self._dir / f"{clean}.jsonl"

    def query(
        self,
        *,
        day: str | None = None,
        limit: int = 200,
        only_problems: bool = False,
    ) -> dict[str, Any]:
        clean_day = str(day or "").strip() or _local_day_str()
        path = self.file_for_day(clean_day)
        rows: list[dict[str, Any]] = []
        if path.is_file():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    for line in f:
                        s = line.strip()
                        if not s:
                            continue
                        try:
                            obj = json.loads(s)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(obj, dict):
                            rows.append(obj)
            except OSError:
                rows = []

        summary = summarize_audit_records(rows)
        filtered = [r for r in rows if is_problem_record(r)] if only_problems else rows
        cap = max(1, min(2000, int(limit or 200)))
        items = filtered[-cap:]
        items.reverse()  # 最新在前
        return {
            "date": clean_day,
            "total": len(rows),
            "matched": len(filtered),
            "summary": summary,
            "items": items,
            "availableDates": [d["date"] for d in self.list_days()[:30]],
        }


def summarize_audit_records(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """汇总一批审计记录的核心质量与耗时指标。"""
    total = len(rows)
    asr_fail = 0
    asr_corrected = 0
    via_counts: dict[str, int] = {}
    llm_latencies: list[int] = []
    asr_latencies: list[int] = []
    dropped_total = 0
    failed_exec = 0
    confirmed = 0
    cancelled = 0
    problem_count = 0
    error_codes: dict[str, int] = {}

    for r in rows:
        if is_problem_record(r):
            problem_count += 1
        asr = r.get("asr") or {}
        if asr.get("error"):
            asr_fail += 1
        if isinstance(asr.get("ms"), (int, float)) and not isinstance(asr.get("ms"), bool):
            asr_latencies.append(int(asr["ms"]))
        if r.get("asrChanged"):
            asr_corrected += 1

        nlu = r.get("nlu") or {}
        via = str(nlu.get("via") or "unknown")
        via_counts[via] = via_counts.get(via, 0) + 1
        if via in ("llm", "llm_chitchat", "llm_empty", "llm_fail") and isinstance(nlu.get("ms"), (int, float)):
            llm_latencies.append(int(nlu["ms"]))
        dropped = nlu.get("droppedIntents") or []
        if isinstance(dropped, list):
            dropped_total += len(dropped)

        res = r.get("result") or {}
        if res.get("succeed") is False:
            failed_exec += 1
        ec = res.get("errorCode")
        if ec:
            error_codes[str(ec)] = error_codes.get(str(ec), 0) + 1

        dec = r.get("userDecision")
        if dec == "confirmed":
            confirmed += 1
        elif dec == "cancelled":
            cancelled += 1

    def _pct(vals: list[int], q: float) -> int | None:
        if not vals:
            return None
        sv = sorted(vals)
        idx = min(len(sv) - 1, max(0, int(round((len(sv) - 1) * q))))
        return sv[idx]

    return {
        "total": total,
        "problemCount": problem_count,
        "asrFail": asr_fail,
        "asrCorrected": asr_corrected,
        "viaCounts": via_counts,
        "droppedIntents": dropped_total,
        "failedExec": failed_exec,
        "confirmed": confirmed,
        "cancelled": cancelled,
        "errorCodes": error_codes,
        "asrMsP50": _pct(asr_latencies, 0.50),
        "asrMsP95": _pct(asr_latencies, 0.95),
        "llmMsP50": _pct(llm_latencies, 0.50),
        "llmMsP95": _pct(llm_latencies, 0.95),
    }
