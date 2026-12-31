"""具身实时感知上下文与多轮安全滑动短记忆（供闲聊自然承接与真实自感知使用）。

设计原则：
- 零阻塞、零外部网络：仅读本机时间、jarvis._state_cache 内存缓存与当日历史文件 mtime 缓存。
- 短记忆按 client_id 隔离，默认保留最近 3 轮、60 秒过期，且仅记录非运动只读/闲聊轮，
  彻底杜绝历史轮运动指令被重放的风险。
"""
from __future__ import annotations

import datetime as dt
import json
import time
from typing import Any

from ..jarvis.auto_mode import is_manual_mode

_WEEKDAYS_ZH = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
_MODE_SHORT_ZH = {
    "Idle": "空闲待命",
    "Stop": "已停止",
    "Stopped": "已停止",
    "Wait": "等待中",
    "ModeWait": "等待中",
    "ModeCharge": "充电中",
    "ModeAutoDrive": "导航行驶中",
    "ModeFocklift": "货叉作业中",
    "ModeFockExtend": "货叉伸缩中",
    "ModeAutoGetPallet": "栈板识别取货中",
    "ModeFollowBack": "搬运任务中",
    "ModeHead": "原地旋转中",
    "ModeResetTask": "复位中",
}
_ALARM_SHORT_ZH = {"normal": "正常", "estop": "急停", "lost": "定位丢失", "stuck": "避障受阻"}

# 轻量 mtime 缓存，避免每轮对话重复解析当日历史 JSONL
_TODAY_COUNT_CACHE: dict[str, tuple[str, float, int, int]] = {}


def _time_period_zh(hour: int) -> str:
    if hour < 6:
        return "凌晨"
    if hour < 9:
        return "早上"
    if hour < 12:
        return "上午"
    if hour < 14:
        return "中午"
    if hour < 18:
        return "下午"
    if hour < 20:
        return "傍晚"
    return "晚上"


def _read_today_task_counts(flow_history, today_str: str) -> tuple[int, int] | None:
    """低开销读取今日任务总数与成功数（按文件 mtime 缓存）。"""
    if flow_history is None or not hasattr(flow_history, "_day_file"):
        return None
    try:
        fp = flow_history._day_file(today_str)
    except Exception:
        return None
    if not fp.is_file():
        return 0, 0
    try:
        mtime = fp.stat().st_mtime
    except OSError:
        return None
    key = str(fp)
    cached = _TODAY_COUNT_CACHE.get(key)
    if cached and cached[0] == today_str and cached[1] == mtime:
        return cached[2], cached[3]

    total = 0
    succeeded = 0
    try:
        with open(fp, "r", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                try:
                    rec = json.loads(s)
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, dict):
                    continue
                total += 1
                if str(rec.get("status") or "").lower() in ("succeeded", "done", "ok"):
                    succeeded += 1
    except OSError:
        return None
    _TODAY_COUNT_CACHE[key] = (today_str, mtime, total, succeeded)
    return total, succeeded


def build_embodied_context(
    jarvis=None,
    flow_history=None,
    *,
    now_dt: dt.datetime | None = None,
) -> dict[str, Any]:
    """采集 0ms 本地具身状态快照：实时时间/星期、缓存电量/充电/模式/载货态、今日任务数。"""
    now = now_dt or dt.datetime.now().astimezone()
    wd = _WEEKDAYS_ZH[now.weekday()]
    period = _time_period_zh(now.hour)
    ctx: dict[str, Any] = {
        "timeStr": f"{now.strftime('%Y-%m-%d')} {wd} {period}{now.strftime('%H:%M')}",
    }

    st = getattr(jarvis, "_state_cache", None) if jarvis is not None else None
    if isinstance(st, dict) and st:
        bat = st.get("battery")
        if isinstance(bat, (int, float)) and not isinstance(bat, bool):
            ctx["battery"] = int(round(bat))
        if "charing" in st or "charging" in st:
            ctx["charging"] = bool(st.get("charing")) if "charing" in st else bool(st.get("charging"))
        manual = is_manual_mode(st)
        raw_mode = str(st.get("mode") or "").strip()
        if manual:
            ctx["mode"] = "手动模式"
        elif ctx.get("charging"):
            ctx["mode"] = "充电中"
        elif raw_mode:
            ctx["mode"] = _MODE_SHORT_ZH.get(raw_mode, raw_mode)
        raw_alarm = str(st.get("alarm") or "").strip().lower()
        if raw_alarm:
            ctx["alarm"] = _ALARM_SHORT_ZH.get(raw_alarm, raw_alarm)
        fork_info = st.get("fork_info")
        if isinstance(fork_info, dict) and isinstance(fork_info.get("loaded"), bool):
            ctx["loaded"] = fork_info["loaded"]

    counts = _read_today_task_counts(flow_history, now.strftime("%Y-%m-%d"))
    if counts is not None:
        ctx["todayTotal"], ctx["todaySucceeded"] = counts

    return ctx


class ShortTermMemory:
    """按 client_id 隔离的 2~3 轮滑动短记忆（TTL 默认 60s，仅存只读/闲聊轮）。"""

    def __init__(self, *, max_turns: int = 3, ttl_s: float = 60.0):
        self._max_turns = max(1, min(5, int(max_turns)))
        self._ttl_s = max(5.0, float(ttl_s))
        self._by_client: dict[str, tuple[float, list[dict[str, str]]]] = {}

    def get(self, client_id: str, *, now_mono: float | None = None) -> list[dict[str, str]]:
        if not client_id:
            return []
        item = self._by_client.get(client_id)
        if item is None:
            return []
        last_ts, turns = item
        now_m = time.monotonic() if now_mono is None else float(now_mono)
        if now_m - last_ts > self._ttl_s:
            self._by_client.pop(client_id, None)
            return []
        return [dict(t) for t in turns]

    def record(
        self,
        client_id: str,
        user_text: str,
        assistant_text: str,
        *,
        kind: str = "chitchat",
        now_mono: float | None = None,
    ) -> None:
        if not client_id:
            return
        u = str(user_text or "").strip()[:60]
        a = str(assistant_text or "").strip()[:80]
        if not u or not a:
            return
        now_m = time.monotonic() if now_mono is None else float(now_mono)
        turns = self.get(client_id, now_mono=now_m)
        turns.append({"user": u, "assistant": a, "kind": str(kind or "chitchat")})
        if len(turns) > self._max_turns:
            turns = turns[-self._max_turns :]
        self._by_client[client_id] = (now_m, turns)

    def clear(self, client_id: str) -> None:
        if client_id:
            self._by_client.pop(client_id, None)
