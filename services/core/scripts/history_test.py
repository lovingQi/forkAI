#!/usr/bin/env python3
"""任务记录按天归档、迁移、筛选、统计、Trace 快照、导出与清理单元测试。

无需启动服务（纯本地单元测试 + FastAPI TestClient）。
用法（services/core 目录下）：.venv/bin/python scripts/history_test.py
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.api.deps import auth  # noqa: E402
from app.api.routes_history import router as history_router  # noqa: E402
from app.hmi.history import FlowHistory  # noqa: E402
from app.tracer import Tracer  # noqa: E402

RESULTS: list[tuple[str, bool]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[HISTORY] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


def _ts_of(day: dt.date, hour: int = 10, minute: int = 0) -> int:
    d = dt.datetime(day.year, day.month, day.day, hour, minute, 0).astimezone()
    return int(d.timestamp() * 1000)


def main() -> int:
    today = dt.datetime.now().astimezone().date()
    yesterday = today - dt.timedelta(days=1)
    old_day = today - dt.timedelta(days=100)

    # 1. 旧 history.jsonl 自动迁移 + 按天归档 + 90 天清理
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        legacy = tmp_path / "history.jsonl"
        legacy_rows = [
            {
                "flowId": "legacy-old",
                "flowName": "百天前任务",
                "source": "backend",
                "startedTs": _ts_of(old_day, 9, 0),
                "endedTs": _ts_of(old_day, 9, 1),
                "status": "succeeded",
            },
            {
                "flowId": "legacy-yest",
                "flowName": "前往p1",
                "source": "hmi",
                "startedTs": _ts_of(yesterday, 14, 20),
                "endedTs": _ts_of(yesterday, 14, 21),
                "status": "succeeded",
            },
        ]
        legacy.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in legacy_rows) + "\n", encoding="utf-8")

        hist = FlowHistory(legacy, cfg={"history": {"retainDays": 90, "maxTotalMb": 200, "traceSnapshotCap": 5}})
        check("1.旧文件自动迁移重命名", not legacy.exists() and legacy.with_suffix(".jsonl.migrated").exists())
        check("2.超过90天旧日期自动清理", not (hist.archive_dir / f"{old_day.isoformat()}.jsonl").exists())
        check("3.有效旧日期迁入对应分片", (hist.archive_dir / f"{yesterday.isoformat()}.jsonl").exists())

        # 2. Tracer 快照采集 + 条数上限裁剪
        tr = Tracer(bus=None, capacity=200)
        tid = tr.begin("flow", "栈板搬运", bind=False)
        tr.emit("HEAR", "把A点托盘搬到B点", status="ok", trace_id="voice-p1")
        tr.emit("THINK", "识别搬运任务", status="ok", trace_id="voice-p1")
        for i in range(8):
            tr.emit("TASK", f"步骤日志 {i}", status="info", trace_id=tid)
        tr.emit("GUARD", "安全避障减速", status="warn", trace_id=None)

        s_ts = _ts_of(today, 9, 30)
        e_ts = s_ts + 12500
        snap = tr.snapshot_for(["voice-p1", tid], started_ts=s_ts - 5000000, ended_ts=e_ts + 5000000, limit=50)
        check("4.Tracer合并父子traceId与GUARD", len(snap) >= 10 and any(x["cat"] == "HEAR" for x in snap), f"len={len(snap)}")

        r1 = hist.append({
            "flowId": "f-pallet",
            "flowName": "A点取板搬运",
            "source": "voice",
            "startedTs": s_ts,
            "endedTs": e_ts,
            "status": "succeeded",
            "mapName": "warehouse_a",
            "batteryStart": 95,
            "batteryEnd": 92,
            "loop": {"isLoop": True, "completedRounds": 3, "maxIterations": 3},
            "steps": [
                {"id": "n1", "type": "auto_drive", "label": "前往 A点", "status": "succeeded", "startedTs": s_ts, "endedTs": s_ts + 5000},
                {"id": "n2", "type": "get_pallet", "label": "栈板取货", "status": "succeeded", "startedTs": s_ts + 5000, "endedTs": e_ts},
            ],
            "traceId": tid,
            "traceSnapshot": snap,
        })
        check("5.业务分类自动识别为搬运取放", r1["category"] == "pallet" and r1["source"] == "voice", str(r1["category"]))

        detail1 = hist.get_by_id(r1["runId"])
        check(
            "6.详情含Trace快照且按上限裁剪",
            detail1 is not None and len(detail1.get("traceSnapshot") or []) == 5,
            f"snap={len((detail1 or {}).get('traceSnapshot') or [])}",
        )

        # 写入失败与取消与外部调度记录
        s2 = _ts_of(today, 11, 15)
        r2 = hist.append({
            "flowId": "f-pallet",
            "flowName": "A点取板搬运",
            "source": "hmi",
            "startedTs": s2,
            "endedTs": s2 + 4000,
            "status": "failed",
            "mapName": "warehouse_a",
            "batteryStart": 92,
            "batteryEnd": 91,
            "steps": [
                {"id": "n1", "type": "get_pallet", "label": "栈板取货", "status": "failed", "startedTs": s2, "endedTs": s2 + 4000, "errorCode": "ERROR1016"},
            ],
            "failedNodeId": "n1",
            "failure": {
                "code": "ERROR1016",
                "title": "相机无法识别到栈板",
                "category": "栈板取放",
                "suggestion": "确认栈板在视野内",
                "source": "task",
            },
        })
        s3 = _ts_of(today, 15, 0)
        r3 = hist.append({
            "flowId": "external:R7273:88",
            "flowName": "R7273 #88",
            "source": "external",
            "routeName": "R7273",
            "routeId": "88",
            "startedTs": s3,
            "endedTs": s3 + 3000,
            "status": "cancelled",
            "cancelReason": "external_interrupt",
            "mapName": "warehouse_b",
            "steps": [
                {"id": "ext-1", "type": "ModeAutoDrive", "label": "自动导航", "status": "skipped", "startedTs": s3, "endedTs": s3 + 3000},
            ],
        })

        # 3. 查询筛选与分页
        q_all = hist.query(limit=10)
        check("7.默认查询包含昨日与今日共4条", q_all["total"] == 4 and len(q_all["items"]) == 4, f"total={q_all['total']}")
        check("8.列表接口默认不带traceSnapshot但带traceCount", "traceSnapshot" not in q_all["items"][0] and any(it["traceCount"] == 5 for it in q_all["items"]))
        q_fail = hist.query(status="failed", q="ERROR1016")
        check("9.按状态与故障码关键词筛选", q_fail["total"] == 1 and q_fail["items"][0]["runId"] == r2["runId"])
        q_ext = hist.query(category="external", map_name="warehouse_b")
        check("10.按业务分类与地图名筛选", q_ext["total"] == 1 and q_ext["items"][0]["runId"] == r3["runId"])
        q_hour = hist.query(from_date=today.isoformat(), to_date=today.isoformat(), hour=9)
        check("11.按日期与小时下钻筛选", q_hour["total"] == 1 and q_hour["items"][0]["runId"] == r1["runId"])

        # 4. 日/周/月统计聚合
        st_day = hist.stats(range_type="day", anchor=today.isoformat())
        check(
            "12.日统计KPI与24小时桶正确",
            st_day["kpi"]["total"] == 3
            and st_day["kpi"]["succeeded"] == 1
            and st_day["kpi"]["failed"] == 1
            and st_day["kpi"]["cancelled"] == 1
            and st_day["kpi"]["loopRounds"] == 3
            and st_day["kpi"]["batteryUsedPct"] == 4.0
            and len(st_day["buckets"]) == 24
            and st_day["buckets"][9]["succeeded"] == 1
            and st_day["topFailures"][0]["code"] == "ERROR1016",
            str(st_day["kpi"]),
        )
        st_week = hist.stats(range_type="week", anchor=today.isoformat())
        check("13.周统计含7天桶与分类分布", len(st_week["buckets"]) == 7 and len(st_week["byCategory"]) >= 2)
        st_month = hist.stats(range_type="month", anchor=today.isoformat())
        check("14.月统计桶数匹配当月天数", len(st_month["buckets"]) >= 28 and st_month["kpi"]["total"] >= 3)

        # 5. FastAPI 路由：列表、详情、统计、导出 JSON/CSV、单条删除、批量清理
        app = FastAPI()
        app.state.flow_history = hist
        app.dependency_overrides[auth] = lambda: "test-client"
        app.include_router(history_router)
        client = TestClient(app)

        resp_list = client.get("/api/history?limit=2")
        check("15.API列表与分页", resp_list.status_code == 200 and resp_list.json()["hasMore"] is True)
        resp_detail = client.get(f"/api/history/{r1['runId']}")
        check("16.API详情返回完整Trace快照", resp_detail.status_code == 200 and len(resp_detail.json()["traceSnapshot"]) == 5)
        resp_stats = client.get(f"/api/history/stats?range=day&anchor={today.isoformat()}")
        check("17.API统计接口正常", resp_stats.status_code == 200 and resp_stats.json()["kpi"]["total"] == 3)
        resp_csv = client.get("/api/history/export?format=csv")
        check("18.API导出CSV含中文表头", resp_csv.status_code == 200 and "任务名称" in resp_csv.text and "A点取板搬运" in resp_csv.text)
        resp_json = client.get("/api/history/export?format=json")
        check("19.API导出JSON含数据", resp_json.status_code == 200 and resp_json.json()["total"] == 4)

        resp_del = client.delete(f"/api/history/{r3['runId']}")
        check("20.API单条删除生效", resp_del.status_code == 200 and hist.get_by_id(r3["runId"]) is None)
        resp_bad_clean = client.post("/api/history/cleanup", json={"mode": "all", "confirm": False})
        check("21.清空全部缺少confirm拒绝", resp_bad_clean.status_code == 400)
        resp_clean_before = client.post("/api/history/cleanup", json={"mode": "before_date", "date": today.isoformat()})
        check(
            "22.按日期之前清理仅删历史天",
            resp_clean_before.status_code == 200
            and resp_clean_before.json()["deletedDays"] == 1
            and hist.query()["total"] == 2,
            resp_clean_before.text,
        )
        resp_clean_all = client.post("/api/history/cleanup", json={"mode": "all", "confirm": True})
        check(
            "23.清空全部记录生效",
            resp_clean_all.status_code == 200 and hist.query()["total"] == 0,
            resp_clean_all.text,
        )

    fails = [n for n, ok in RESULTS if not ok]
    print(
        f"[HISTORY] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
        + (f"，失败: {fails}" if fails else "，全部通过 ====="),
        flush=True,
    )
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
