#!/usr/bin/env python3
"""core 建图代理与门控。本进程内起一个假建图服务，不依赖已启动的 core。

用法（services/core 目录下）：.venv/bin/python scripts/mapping_proxy_test.py
"""
import asyncio
import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, WebSocket

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

RESULTS = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append(cond)
    print(f"[MAP-PROXY] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


def fake_mapping_app() -> FastAPI:
    app = FastAPI()

    @app.get("/api/v1/mapping/status")
    async def status():
        return {"ok": True}

    @app.post("/api/v1/mapping/tasks")
    async def start():
        return {"id": "t1", "status": "starting"}

    @app.post("/api/v1/mapping/maps/import")
    async def import_map():
        return {"projectId": "p-imp", "name": "imported"}

    @app.get("/api/v1/mapping/maps/{project_id}/editor")
    async def editor_doc(project_id: str):
        return {
            "projectId": project_id,
            "name": "草稿2D",
            "map": {
                "Header": "umcl-map",
                "MapRes": 0.05,
                "MinPose": "0 0",
                "MaxPose": "1000 1000",
                "NumPoints": 2,
                "ObsPoints": [[0, 0], [1000, 1000]],
            },
            "map2dFromLocalization": {"txMm": 0, "tyMm": 0, "yawRad": 0},
        }

    @app.get("/api/v1/mapping/maps/{project_id}/runtime.zip")
    async def runtime_zip(project_id: str):
        from fastapi.responses import Response
        buf = io.BytesIO()
        proj = {
            "schemaVersion": 2,
            "projectId": project_id,
            "name": "草稿3D",
            "localization": {"format_version": 13, "map_id": "m-proxy-151", "version": 1, "coordinate_frame": "map"},
            "representations": [
                {"role": "navigation-map-2d", "kind": "localization-map-2d", "path": "map_2d.json"},
                {"role": "localization-map-3d", "kind": "point-cloud", "path": "global.pcd"},
            ],
            "map2dFromLocalization": {"txMm": 0.0, "tyMm": 0.0, "yawRad": 0.0},
        }
        umcl = {
            "Header": "umcl-map", "MapRes": 0.05, "MinPose": "0 0", "MaxPose": "1000 0",
            "NumPoints": 2, "ObsPoints": [[0, 0], [1000, 0]],
        }
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("project.json", json.dumps(proj))
            zf.writestr("map_2d.json", json.dumps(umcl))
            zf.writestr("global.pcd", "VERSION 0.7\nPOINTS 1\nDATA ascii\n0 0 0\n")
        return Response(content=buf.getvalue(), media_type="application/zip")

    @app.websocket("/api/v1/mapping/tasks/{task_id}/live")
    async def live(ws: WebSocket, task_id: str):
        await ws.accept()
        await ws.send_json({"type": "state", "taskId": task_id})
        await ws.receive()

    return app


async def main() -> int:
    server = uvicorn.Server(uvicorn.Config(fake_mapping_app(), host="127.0.0.1", port=19110, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    from app.main import app as core_app
    core_app.state.cfg.setdefault("mapping", {})["baseUrl"] = "http://127.0.0.1:19110"
    core_app.state.mapping_http = httpx.AsyncClient(timeout=5, trust_env=False)
    transport = httpx.ASGITransport(app=core_app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://core") as client:
            bare = await client.get("/api/mapping/status")
            check("未配对返回 401", bare.status_code == 401, str(bare.status_code))
            code = (await client.post("/api/pair/start")).json()["code"]
            token = (await client.post("/api/pair/confirm", json={"code": code})).json()["pairToken"]
            headers = {"Authorization": f"Bearer {token}"}
            got = await client.get("/api/mapping/status", headers=headers)
            check("已配对可以查看", got.status_code == 200 and got.json().get("ok") is True, got.text[:180])
            denied = await client.post("/api/mapping/tasks", headers=headers, json={})
            check("没有现场锁不能开始", denied.status_code == 403 and denied.json().get("error") == "no_site", denied.text[:180])
            revision = await client.post("/api/mapping/maps/parent/revisions", headers=headers, json={})
            check("没有现场锁不能另存地图", revision.status_code == 403 and revision.json().get("error") == "no_site", revision.text[:180])
            imp_denied = await client.post("/api/mapping/maps/import", headers=headers, content=b"PK\x05\x06" + b"\x00" * 18)
            check("没有现场锁不能导入地图工程", imp_denied.status_code == 403 and imp_denied.json().get("error") == "no_site", imp_denied.text[:180])
            site = (await client.get("/api/site", headers=headers)).json()
            await client.post("/api/site/unlock", headers=headers, json={"code": site["code"]})
            allowed = await client.post("/api/mapping/tasks", headers=headers, json={})
            check("持有现场锁可以开始", allowed.status_code == 200, allowed.text[:180])
            imp_ok = await client.post("/api/mapping/maps/import", headers=headers, content=b"PK\x05\x06" + b"\x00" * 18)
            check("持有现场锁可以导入地图工程", imp_ok.status_code == 200 and imp_ok.json().get("projectId") == "p-imp", imp_ok.text[:180])

            # 验证 2D 草稿发布走 /editor（修复历史 /editor-document 不匹配）以及 3D 运行地图发布走 /runtime.zip
            from app.hmi.maps import TraverseMapDeployService, VehicleMapService
            orig_vmaps = core_app.state.vehicle_maps
            orig_tmaps = core_app.state.traverse_maps
            with tempfile.TemporaryDirectory(prefix="forkai-proxy-publish-") as tmp_pub:
                tmp_root = Path(tmp_pub)
                vdir = tmp_root / "vmaps"
                vdir.mkdir()
                tdir = tmp_root / "projects"
                core_app.state.vehicle_maps = VehicleMapService({"maps": {"jarvisMapDir": str(vdir)}}, data_root=tmp_root / "data")
                core_app.state.traverse_maps = TraverseMapDeployService({"maps": {"traverseProjectsDir": str(tdir)}})
                try:
                    pub2d = await client.post(
                        "/api/hmi/maps/publish-draft",
                        headers=headers,
                        json={"draftId": "d2d", "targetName": "published-2d", "overwrite": True, "activate": False},
                    )
                    check(
                        "2D 草稿发布走 /editor 且生成车端 UMCL 文件",
                        pub2d.status_code == 200 and pub2d.json().get("name") == "published-2d.json" and (vdir / "published-2d.json").is_file(),
                        f"status={pub2d.status_code} body={pub2d.text[:180]}",
                    )
                    pub3d_mismatch = await client.post(
                        "/api/hmi/maps/publish-3d",
                        headers=headers,
                        json={"draftId": "d3d", "assetId": "yard-3d-01", "overwrite": True, "activate": False},
                    )
                    check(
                        "2D 定位模式下拦截 3D 运行地图发布(409 map_mode_mismatch)",
                        pub3d_mismatch.status_code == 409 and pub3d_mismatch.json().get("error") == "map_mode_mismatch",
                        f"status={pub3d_mismatch.status_code} body={pub3d_mismatch.text[:180]}",
                    )
                    mode3d = await client.put("/api/hmi/maps/mode", headers=headers, json={"mode": "3d"})
                    check(
                        "切换为 3D 定位模式成功",
                        mode3d.status_code == 200 and mode3d.json().get("mode") == "3d",
                        f"status={mode3d.status_code} body={mode3d.text[:180]}",
                    )
                    pub3d = await client.post(
                        "/api/hmi/maps/publish-3d",
                        headers=headers,
                        json={"draftId": "d3d", "assetId": "yard-3d-01", "overwrite": True, "activate": True},
                    )
                    idx_file = tdir / "map.json"
                    list3d = await client.get("/api/hmi/maps/3d", headers=headers)
                    check(
                        "3D 运行地图发布走 /runtime.zip 并原子更新 map.json",
                        pub3d.status_code == 200
                        and (tdir / "yard-3d-01" / "project.json").is_file()
                        and (tdir / "__3d_map_2d__yard-3d-01.json").is_file()
                        and not (tdir / "yard-3d-01" / "mapping_state.mcap").exists()
                        and json.loads(idx_file.read_text(encoding="utf-8"))
                        == {"name": "__3d_map_2d__yard-3d-01.json", "project": "yard-3d-01/project.json"}
                        and list3d.status_code == 200
                        and list3d.json().get("selectedName") == "yard-3d-01/project.json",
                        f"status={pub3d.status_code} body={pub3d.text[:180]}",
                    )
                    # 负向门控：覆写已选活跃 3D 图(409)、重名不覆写(409)、无现场锁(403)
                    pub3d_active_ow = await client.post(
                        "/api/hmi/maps/publish-3d",
                        headers=headers,
                        json={"draftId": "d3d", "assetId": "yard-3d-01", "overwrite": True, "activate": False},
                    )
                    code2 = (await client.post("/api/pair/start")).json()["code"]
                    tok2 = (await client.post("/api/pair/confirm", json={"code": code2})).json()["pairToken"]
                    pub3d_nosite = await client.post(
                        "/api/hmi/maps/publish-3d",
                        headers={"Authorization": f"Bearer {tok2}"},
                        json={"draftId": "d3d", "assetId": "yard-3d-02", "overwrite": False, "activate": False},
                    )
                    check(
                        "3D 发布门控拦截覆写活跃图(409)与远端无现场锁(403)",
                        pub3d_active_ow.status_code == 409
                        and pub3d_active_ow.json().get("error") == "active_map_immutable"
                        and pub3d_nosite.status_code == 403
                        and pub3d_nosite.json().get("error") == "no_site",
                        f"ow={pub3d_active_ow.status_code} nosite={pub3d_nosite.status_code}",
                    )
                    # 统一目录(same_dir=True) + 离线激活兜底：publish-3d 直接写入 vdir 并走 _activate_vehicle_map 落盘 map.json
                    orig_jarvis_url = core_app.state.jarvis._base
                    core_app.state.jarvis._base = "http://127.0.0.1:59998"
                    core_app.state.traverse_maps = TraverseMapDeployService({"maps": {"jarvisMapDir": str(vdir)}})
                    try:
                        await client.put("/api/hmi/maps/mode", headers=headers, json={"mode": "3d"})
                        pub3d_same = await client.post(
                            "/api/hmi/maps/publish-3d",
                            headers=headers,
                            json={"draftId": "d3d", "assetId": "yard-same-dir", "overwrite": True, "activate": True},
                        )
                        same_body = pub3d_same.json()
                        check(
                            "统一目录(same_dir=True)发布3D并离线激活写入vdir/map.json",
                            pub3d_same.status_code == 200
                            and same_body.get("activated") is True
                            and (vdir / "yard-same-dir" / "project.json").is_file()
                            and (vdir / "__3d_map_2d__yard-same-dir.json").is_file()
                            and json.loads((vdir / "map.json").read_text(encoding="utf-8"))
                            == {"name": "__3d_map_2d__yard-same-dir.json", "project": "yard-same-dir/project.json"}
                            and (same_body.get("activation") or {}).get("status") == "saved_offline",
                            f"status={pub3d_same.status_code} body={pub3d_same.text[:220]}",
                        )
                    finally:
                        core_app.state.jarvis._base = orig_jarvis_url
                finally:
                    await client.put("/api/hmi/maps/mode", headers=headers, json={"mode": "2d"})
                    core_app.state.vehicle_maps = orig_vmaps
                    core_app.state.traverse_maps = orig_tmaps
        core_app.state.cfg["mapping"]["baseUrl"] = "http://127.0.0.1:59999"
        async with httpx.AsyncClient(transport=transport, base_url="http://core") as client:
            code = (await client.post("/api/pair/start")).json()["code"]
            token = (await client.post("/api/pair/confirm", json={"code": code})).json()["pairToken"]
            down = await client.get("/api/mapping/status", headers={"Authorization": f"Bearer {token}"})
            check(
                "建图服务连不上返回 502",
                down.status_code == 502 and down.json().get("error") == "mapping_unavailable",
                f"status={down.status_code} body={down.text[:180]}",
            )
        from starlette.testclient import TestClient
        from starlette.websockets import WebSocketDisconnect
        core_app.state.cfg["mapping"]["baseUrl"] = "http://127.0.0.1:19110"
        closed = None
        try:
            with TestClient(core_app) as sync:
                with sync.websocket_connect("/ws/mapping/tasks/t1/live") as ws:
                    ws.send_json({"type": "auth", "pairToken": "nope"})
                    ws.receive_text()
        except WebSocketDisconnect as exc:
            closed = exc.code
        check("错误口令关闭实时通道", closed == 4401, str(closed))
    finally:
        await core_app.state.mapping_http.aclose()
        server.should_exit = True
        await task
    failed = RESULTS.count(False)
    print(f"[MAP-PROXY] {len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
