"""统一任务记录 API：筛选分页、单条详情（含 Trace 快照）、日/周/月统计、导出与清理。"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from .deps import auth, read_body

router = APIRouter()


def _history(request: Request):
    return request.app.state.flow_history


def _clean_opt(val: str | None) -> str | None:
    s = str(val or "").strip()
    return s or None


@router.get("/api/history")
async def list_history(
    request: Request,
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    source: str | None = None,
    category: str | None = None,
    mapName: str | None = None,
    q: str | None = None,
    fromDate: str | None = None,
    toDate: str | None = None,
    hour: int | None = None,
    includeTrace: bool = False,
    _client_id: str = Depends(auth),
):
    h_val = hour if (hour is not None and 0 <= hour <= 23) else None
    return _history(request).query(
        limit=limit,
        offset=offset,
        status=_clean_opt(status),
        source=_clean_opt(source),
        category=_clean_opt(category),
        map_name=_clean_opt(mapName),
        q=_clean_opt(q),
        from_date=_clean_opt(fromDate),
        to_date=_clean_opt(toDate),
        hour=h_val,
        include_trace=bool(includeTrace),
    )


@router.get("/api/history/stats")
async def history_stats(
    request: Request,
    range: str = "day",
    anchor: str | None = None,
    source: str | None = None,
    category: str | None = None,
    mapName: str | None = None,
    _client_id: str = Depends(auth),
):
    return _history(request).stats(
        range_type=range,
        anchor=_clean_opt(anchor),
        source=_clean_opt(source),
        category=_clean_opt(category),
        map_name=_clean_opt(mapName),
    )


def _fmt_ts(ts_ms: int | None) -> str:
    if not ts_ms:
        return ""
    try:
        return dt.datetime.fromtimestamp(ts_ms / 1000.0).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(ts_ms)


@router.get("/api/history/export")
async def export_history(
    request: Request,
    format: str = "json",
    status: str | None = None,
    source: str | None = None,
    category: str | None = None,
    mapName: str | None = None,
    q: str | None = None,
    fromDate: str | None = None,
    toDate: str | None = None,
    hour: int | None = None,
    _client_id: str = Depends(auth),
):
    fmt = str(format or "json").strip().lower()
    if fmt not in ("json", "csv"):
        return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_format"})
    h_val = hour if (hour is not None and 0 <= hour <= 23) else None
    res = _history(request).query(
        limit=500,
        offset=0,
        status=_clean_opt(status),
        source=_clean_opt(source),
        category=_clean_opt(category),
        map_name=_clean_opt(mapName),
        q=_clean_opt(q),
        from_date=_clean_opt(fromDate),
        to_date=_clean_opt(toDate),
        hour=h_val,
        include_trace=(fmt == "json"),
    )
    items = res["items"]
    stamp = dt.datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    if fmt == "json":
        payload = json.dumps({"exportedAt": stamp, "total": len(items), "items": items}, ensure_ascii=False, indent=2)
        return Response(
            content=payload.encode("utf-8"),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="forkai-history-{stamp}.json"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "runId", "任务名称", "业务分类", "触发来源", "状态",
        "开始时间", "结束时间", "耗时(秒)", "步骤完成/总数",
        "循环轮次", "所在地图", "起始电量(%)", "结束电量(%)",
        "取消原因", "故障码", "故障说明", "traceId",
    ])
    for it in items:
        ss = it.get("stepSummary") or {}
        lp = it.get("loop") or {}
        fl = it.get("failure") or {}
        loop_txt = f"{lp.get('completedRounds', 0)}/{lp.get('maxIterations') or '∞'}" if lp.get("isLoop") else ""
        writer.writerow([
            it.get("runId") or "",
            it.get("flowName") or "",
            it.get("categoryLabel") or "",
            it.get("sourceLabel") or "",
            it.get("status") or "",
            _fmt_ts(it.get("startedTs")),
            _fmt_ts(it.get("endedTs")),
            round(float(it.get("durMs") or 0) / 1000.0, 1),
            f"{ss.get('succeeded', 0)}/{ss.get('total', 0)}" if ss.get("total") else "",
            loop_txt,
            it.get("mapName") or "",
            "" if it.get("batteryStart") is None else it.get("batteryStart"),
            "" if it.get("batteryEnd") is None else it.get("batteryEnd"),
            it.get("cancelReasonText") or "",
            fl.get("code") or "",
            fl.get("title") or "",
            it.get("traceId") or "",
        ])
    data = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="forkai-history-{stamp}.csv"'},
    )


@router.post("/api/history/cleanup")
async def cleanup_history(request: Request, _client_id: str = Depends(auth)):
    body = await read_body(request)
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_params"})
    mode = str(body.get("mode") or "").strip().lower()
    date_str = _clean_opt(body.get("date"))
    if mode == "all":
        if body.get("confirm") is not True:
            return JSONResponse(status_code=400, content={"succeed": False, "error": "confirm_required"})
    elif mode in ("day", "before_date"):
        if not date_str:
            return JSONResponse(status_code=400, content={"succeed": False, "error": "date_required"})
        try:
            dt.date.fromisoformat(date_str[:10])
        except ValueError:
            return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_date"})
    else:
        return JSONResponse(status_code=400, content={"succeed": False, "error": "invalid_mode"})
    result = _history(request).cleanup(mode=mode, date_str=date_str)
    return {"succeed": True, **result}


@router.get("/api/history/{run_id}/pallet-snapshot")
async def get_history_pallet_snapshot(run_id: str, request: Request, _client_id: str = Depends(auth)):
    found = _history(request).get_pallet_snapshot_bytes(run_id)
    if found is None:
        return JSONResponse(status_code=404, content={"succeed": False, "error": "not_found"})
    raw, _meta = found
    media_type = "image/png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
    return Response(
        content=raw,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.get("/api/history/{run_id}")
async def get_history_detail(run_id: str, request: Request, _client_id: str = Depends(auth)):
    item = _history(request).get_by_id(run_id)
    if item is None:
        return JSONResponse(status_code=404, content={"succeed": False, "error": "not_found"})
    return item


@router.delete("/api/history/{run_id}")
async def delete_history_item(run_id: str, request: Request, _client_id: str = Depends(auth)):
    ok = _history(request).delete_run(run_id)
    if not ok:
        return JSONResponse(status_code=404, content={"succeed": False, "error": "not_found"})
    return {"succeed": True, "runId": run_id}
