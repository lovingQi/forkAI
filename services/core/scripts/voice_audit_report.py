#!/usr/bin/env python3
"""语音复杂指令审计日志离线分析报告工具。

用法（在 services/core 目录下）：
    .venv/bin/python scripts/voice_audit_report.py                     # 分析最近一天日志
    .venv/bin/python scripts/voice_audit_report.py --date 2026-12-25   # 分析指定日期
    .venv/bin/python scripts/voice_audit_report.py --file /path/to/voice_audit.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.voice_audit import VoiceAuditLog, is_problem_record, summarize_audit_records  # noqa: E402


def _load_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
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
    return rows


def format_report(rows: list[dict], source_label: str) -> str:
    s = summarize_audit_records(rows)
    lines: list[str] = [
        f"# 语音指令诊断报告（{source_label}）",
        "",
        "## 1. 总览指标",
        f"- 总指令数：{s['total']}（重点待排查样本：{s['problemCount']}）",
        f"- ASR 失败：{s['asrFail']} ｜ 同音纠偏触发：{s['asrCorrected']}",
        f"- NLU 路由分布：{s['viaCounts']}",
        f"- 被校验丢弃的 LLM 原始意图数：{s['droppedIntents']}",
        f"- 编排/执行失败数：{s['failedExec']} ｜ 错误码分布：{s['errorCodes']}",
        f"- 确认交互统计：确认 {s['confirmed']} 次 / 取消 {s['cancelled']} 次",
        f"- 耗时统计：ASR P50={s['asrMsP50']}ms P95={s['asrMsP95']}ms ｜ LLM P50={s['llmMsP50']}ms P95={s['llmMsP95']}ms",
        "",
        "## 2. 重点异常 / 取消样本明细",
    ]
    problems = [r for r in rows if is_problem_record(r)]
    if not problems:
        lines.append("（无异常或取消样本）")
        return "\n".join(lines)

    for idx, r in enumerate(problems, 1):
        nlu = r.get("nlu") or {}
        res = r.get("result") or {}
        asr = r.get("asr") or {}
        tag_parts = []
        if asr.get("error"):
            tag_parts.append(f"ASR:{asr['error']}")
        if nlu.get("via") in ("llm_fail", "llm_empty"):
            tag_parts.append(f"NLU:{nlu['via']}")
        if nlu.get("droppedIntents"):
            tag_parts.append(f"丢弃:{len(nlu['droppedIntents'])}")
        if res.get("errorCode"):
            tag_parts.append(f"ERR:{res['errorCode']}")
        elif res.get("succeed") is False:
            tag_parts.append("EXEC_FAIL")
        if r.get("userDecision") == "cancelled":
            tag_parts.append("用户取消")
        tags = " | ".join(tag_parts) or "PROBLEM"

        lines.append(f"### [{idx}] [{tags}] {r.get('isoTime', '')} (trace={r.get('traceId')})")
        lines.append(f"- 原文：{r.get('rawInput')!r} → 纠偏后：{r.get('correctedText')!r}")
        if r.get("userDecision") == "cancelled":
            lines.append(f"- 取消对象（trace={r.get('replyToTraceId')}）：原句={r.get('replyToText')!r} ｜ 原确认={r.get('replyToUtterance')!r}")
        fb = f" fallback={nlu.get('ruleFallbackReason')}(miss={nlu.get('ruleFallbackMiss')})" if nlu.get("ruleFallbackReason") else ""
        lines.append(f"- NLU：via={nlu.get('via')} model={nlu.get('model')} ms={nlu.get('ms')} error={nlu.get('error')}{fb}")
        if nlu.get("rawContent"):
            lines.append(f"- LLM 原始输出：{nlu.get('rawContent')}")
        if nlu.get("droppedIntents"):
            lines.append(f"- 被丢弃意图：{json.dumps(nlu.get('droppedIntents'), ensure_ascii=False)}")
        lines.append(f"- 最终意图：{json.dumps(nlu.get('finalIntents'), ensure_ascii=False)}")
        lines.append(f"- 播报/结果：succeed={res.get('succeed')} errorCode={res.get('errorCode')} utterance={res.get('utterance')!r}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成语音复杂指令审计诊断报告")
    parser.add_argument("--date", default="", help="指定日期 YYYY-MM-DD")
    parser.add_argument("--file", default="", help="直接指定 .jsonl 文件路径")
    args = parser.parse_args()

    if args.file:
        target = Path(args.file)
    else:
        audit = VoiceAuditLog()
        if args.date:
            target = audit.file_for_day(args.date)
        else:
            days = audit.list_days()
            if not days:
                print("暂无语音审计日志（目录 services/core/data/voice_audit/ 为空）")
                return 0
            target = audit.file_for_day(days[0]["date"])

    if not target.is_file():
        print(f"未找到审计日志文件：{target}")
        return 1

    rows = _load_jsonl(target)
    print(format_report(rows, target.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
