#!/usr/bin/env python3
"""车端正式地图管理（/api/hmi/maps）单元 + 联调验证脚本。

模式：
- 始终先运行纯本地单元测试（临时目录隔离，验证文件校验、缩略图 PNG、备份滚动、安全区保留、map.json 同步）
- 当 mock-jarvis (:8080) 与 forkai-core (:19000) 在线时，自动追加端到端 HTTP/WS 联调测试
  （加 --unit-only 仅跑单元测试）

用法（services/core 目录下）：
  .venv/bin/python scripts/hmi_maps_test.py
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

import httpx

CORE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.api.routes_hmi import _vehicle_busy_reason  # noqa: E402
from app.hmi.maps import (  # noqa: E402
    TraverseMapDeployService,
    VehicleMapError,
    VehicleMapService,
    normalize_draft_umcl,
    normalize_map_name,
)
from _site_helper import clear_site_via_kiosk  # noqa: E402

BASE = "http://127.0.0.1:19000"
MOCK = "http://127.0.0.1:8080"
RESULTS: list[tuple[str, bool]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[HMI-MAPS] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


def _sample_umcl(name_prefix: str = "p") -> dict:
    return {
        "Header": "umcl-map3",
        "MapRes": 20,
        "MinPose": "-5000 -4000",
        "MaxPose": "5000 4000",
        "NumLines": 0,
        "NumPoints": 4,
        "ObsPoints": [[-4000, -3000, 3000], [4000, -3000, 3000]],
        "ObsLines": [],
        "Objs": {
            "AvoidArea": [{"name": "a1", "points": "-1000 -1000 1000 1000", "pose": "0 0 0"}],
            "IOSheildArea": [{"name": "io1", "points": "-2000 500 -1200 1500", "pose": "-1600 1000 0"}],
            "PathPoint": [
                {
                    "name": f"{name_prefix}1",
                    "pose": "-2000 0 0",
                    "connections": [{"name": f"{name_prefix}2", "cost": 4000, "posture": f"{name_prefix}2:F", "type": 0}],
                },
                {
                    "name": f"{name_prefix}2",
                    "pose": "2000 0 0",
                    "connections": [],
                },
            ],
            "Dock": [{"name": "d1", "pose": "3000 -2000 180"}],
        },
    }


def run_unit_tests() -> None:
    # 1. 文件名防穿越与保留名校验
    bad_names = ["", "map.json", "MAP.JSON", "../a.json", "a/b.json", ".hidden.json", "foo.txt", "a\\b.json"]
    bad_ok = True
    for bn in bad_names:
        try:
            normalize_map_name(bn)
            bad_ok = False
        except VehicleMapError:
            pass
    check("U1.非法文件名与保留名拦截", bad_ok)
    check(
        "U2.合法中英文名与自动补后缀",
        normalize_map_name("weiron.json") == "weiron.json"
        and normalize_map_name("A区仓库", auto_suffix=True) == "A区仓库.json",
    )

    with tempfile.TemporaryDirectory(prefix="forkai-hmi-maps-unit-") as tmp:
        root = Path(tmp)
        missing_svc = VehicleMapService({"maps": {"jarvisMapDir": str(root / "missing")}}, data_root=root / "data")
        missing_list = missing_svc.list_maps()
        check("U3.缺失目录安全降级", missing_list["available"] is False and missing_list["reason"] == "map_dir_not_found")

        map_dir = root / "map"
        map_dir.mkdir()
        (map_dir / "map.json").write_text(json.dumps({"name": "alpha.json", "suffix": "json"}), encoding="utf-8")
        (map_dir / "alpha.json").write_text(json.dumps(_sample_umcl("a")), encoding="utf-8")
        (map_dir / "beta.json").write_text(json.dumps(_sample_umcl("b")), encoding="utf-8")
        (map_dir / ".hidden.json").write_text("{}", encoding="utf-8")

        svc = VehicleMapService({"maps": {"jarvisMapDir": str(map_dir), "backupKeep": 3}}, data_root=root / "data")
        listed = svc.list_maps(loaded_name="alpha.json", vehicle_online=True)
        names = [i["name"] for i in listed["items"]]
        check(
            "U4.列表排除map.json与隐藏文件且置顶当前图",
            listed["available"] is True
            and listed["syncState"] == "synced"
            and names == ["alpha.json", "beta.json"]
            and listed["items"][0]["isConfigured"] is True
            and listed["items"][0]["isLoaded"] is True
            and listed["items"][0]["areaCount"] == 2
            and listed["items"][0]["pointCount"] == 3,
            f"names={names} item0={listed['items'][0]}",
        )

        # 缩略图 PNG 渲染与主题区分
        png_dark = svc.render_thumbnail("alpha.json", theme="dark")
        png_light = svc.render_thumbnail("alpha.json", theme="light")
        check(
            "U5.高对比度RGB8 PNG缩略图生成与双主题缓存",
            png_dark.startswith(b"\x89PNG\r\n\x1a\n")
            and png_light.startswith(b"\x89PNG\r\n\x1a\n")
            and png_dark != png_light,
            f"dark={len(png_dark)}B light={len(png_light)}B",
        )

        # map.json 写回保留扩展字段
        svc.write_configured_map("beta.json")
        raw_cfg = json.loads((map_dir / "map.json").read_text(encoding="utf-8"))
        check("U6.更新map.json保留扩展字段", raw_cfg.get("name") == "beta.json" and raw_cfg.get("suffix") == "json", str(raw_cfg))

        # 原地保存 + 独立目录滚动备份（不污染车端地图目录）
        doc = svc.read_map_document("beta.json", loaded_name="beta.json")
        doc["data"]["Objs"]["GoalWithHeading"] = [{"name": "G1", "pose": "100 200 90"}]
        saved = svc.save_map("beta.json", doc["data"], create=False, loaded_name="beta.json")
        backups = list((root / "data" / "hmi_map_backups" / "beta").glob("*.json"))
        dir_files = sorted(p.name for p in map_dir.iterdir())
        check(
            "U7.原地保存自动备份且不污染车端地图目录",
            saved["succeed"] is True
            and saved["backupCreated"] is True
            and saved["isActive"] is True
            and len(backups) == 1
            and "beta.json" in dir_files
            and len([f for f in dir_files if f.endswith(".json")]) == 4,
            f"backups={len(backups)} dir={dir_files}",
        )

        # 另存为重名拦截
        dup_blocked = False
        try:
            svc.save_map("alpha.json", doc["data"], create=True, overwrite=False)
        except VehicleMapError as exc:
            dup_blocked = exc.code == "map_exists" and exc.status == 409
        check("U8.另存为重名默认拒绝覆盖", dup_blocked)

        created = svc.save_map("新仓库", doc["data"], create=True, overwrite=False)
        check("U9.另存为自动补.json并写入成功", created["name"] == "新仓库.json" and (map_dir / "新仓库.json").is_file())

        # 同毫秒连续保存备份防碰撞与 backupKeep=3 滚动清理
        for idx in range(5):
            doc["data"]["Objs"]["GoalWithHeading"] = [{"name": f"G{idx}", "pose": f"{idx * 100} 0 0"}]
            svc.save_map("beta.json", doc["data"], create=False, loaded_name="beta.json")
        kept_backups = list((root / "data" / "hmi_map_backups" / "beta").glob("*.json"))
        check("U10.连续保存备份不碰撞且滚动保持backupKeep上限", len(kept_backups) == 3, f"kept={len(kept_backups)}")

        # 建图草稿 MapRes=0.05 规范为 50mm 且物理尺寸始终按 mm/1000 计算
        draft_doc = _sample_umcl("d")
        draft_doc["MapRes"] = 0.05
        normalized = normalize_draft_umcl(draft_doc)
        (map_dir / "draft_res.json").write_text(json.dumps(draft_doc), encoding="utf-8")
        draft_meta = next(i for i in svc.list_maps()["items"] if i["name"] == "draft_res.json")
        check(
            "U11.建图草稿MapRes=0.05转50mm且尺寸按mm/1000计算",
            normalized["MapRes"] == 50 and draft_meta["widthM"] == 10.0 and draft_meta["heightM"] == 8.0,
            f"normRes={normalized['MapRes']} dims={draft_meta['widthM']}x{draft_meta['heightM']}",
        )

    # 车端静止/忙碌门控口径单测（严格对齐真车 JCognitionBrain::StateJson 与 vel="v,w,vy" mm/s,deg/s,mm/s）
    check(
        "U12.安全门控口径：放行真车Stop与静止零漂，拦截运动/角速度/货叉/认知running与held/路线",
        _vehicle_busy_reason({"mode": "Stop", "status": "Stop,Stopped", "vel": "0.50,0.20,0.50"}) is None
        and _vehicle_busy_reason({"mode": "Idle", "vel": "0,0,0", "cognition": {"mission": {"status": "idle"}}}) is None
        and _vehicle_busy_reason({"mode": "Stop", "vel": "0,0,0", "cognition": {"mission": {"status": "succeeded"}}}) is None
        and _vehicle_busy_reason({"mode": "Stop", "vel": "0,0,0", "current_routes": {"routes": "ActiveMode"}}) is None
        and _vehicle_busy_reason({"mode": "Idle", "vel": "0,0,0", "current_routes": {"routes": "ActiveMode"}}) is None
        and _vehicle_busy_reason({"mode": "", "vel": "0,0,0", "current_routes": {"routes": "ActiveMode"}}) is not None
        and _vehicle_busy_reason({"mode": "ModeRouteNav", "vel": "0,0,0", "current_routes": {"routes": "ActiveMode"}}) is not None
        and _vehicle_busy_reason({"mode": "ModeFocklift", "vel": "0,0,0"}) is not None
        and _vehicle_busy_reason({"mode": "Stop", "vel": "12.0,0,0"}) is not None
        and _vehicle_busy_reason({"mode": "Stop", "vel": "0,1.5,0"}) is not None
        and _vehicle_busy_reason({"mode": "Stop", "vel": "0,0,15.0"}) is not None
        and _vehicle_busy_reason({"mode": "Idle", "vel": [0, 0, 0.35]}) is not None
        and _vehicle_busy_reason({"mode": "Stop", "vel": "0,0,0", "cognition": {"mission": {"status": "running"}}}) is not None
        and _vehicle_busy_reason({"mode": "Stop", "vel": "0,0,0", "cognition": {"mission": {"status": "held"}}}) is not None
        and _vehicle_busy_reason({"mode": "Stop", "vel": "0,0,0", "cognition": {"pending_consult": {"id": "c1"}}}) is not None
        and _vehicle_busy_reason({"mode": "Stop", "vel": "0,0,0", "current_routes": {"routes": "r1"}}) is not None,
    )

    # 3D 运行地图原子部署与选择索引（文档第 7 节）
    import io
    import zipfile
    with tempfile.TemporaryDirectory(prefix="forkai-traverse-deploy-unit-") as tmp3:
        troot = Path(tmp3) / "projects"
        tsvc = TraverseMapDeployService({"maps": {"traverseProjectsDir": str(troot)}})

        def _make_runtime_zip(*, include_state: bool = False, schema_ver: int = 2, extra_file: str | None = None) -> bytes:
            reps = [
                {"role": "navigation-map-2d", "kind": "localization-map-2d", "path": "map_2d.json"},
                {"role": "localization-map-3d", "kind": "point-cloud", "path": "global.pcd"},
            ]
            if include_state:
                reps.append({"role": "engine-state", "kind": "engine-state", "path": "mapping_state.mcap"})
            proj = {
                "schemaVersion": schema_ver,
                "projectId": "probe-151",
                "name": "3D试跑",
                "localization": {"format_version": 13, "map_id": "map-151", "version": 1, "coordinate_frame": "map"},
                "representations": reps,
                "map2dFromLocalization": {"txMm": 0.0, "tyMm": 0.0, "yawRad": 0.0},
            }
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("project.json", json.dumps(proj))
                zf.writestr("map_2d.json", json.dumps(_sample_umcl("t")))
                zf.writestr("global.pcd", "VERSION 0.7\nPOINTS 1\nDATA ascii\n0 0 0\n")
                if include_state:
                    zf.writestr("mapping_state.mcap", b"\x89MCAP0\r\n")
                if extra_file:
                    zf.writestr(extra_file, b"{}")
            return buf.getvalue()

        dep1 = tsvc.deploy_runtime_zip("yard-3d-v1", _make_runtime_zip(), overwrite=False, activate=False)
        check(
            "U13.3D运行地图原子发布但不写索引时map.json不存在",
            dep1["succeed"] is True
            and (troot / "yard-3d-v1" / "project.json").is_file()
            and not (troot / "yard-3d-v1" / "mapping_state.mcap").exists()
            and not (troot / "map.json").exists(),
        )
        dep2 = tsvc.deploy_runtime_zip("yard-3d-v2", _make_runtime_zip(), overwrite=False, activate=True)
        idx_content = json.loads((troot / "map.json").read_text(encoding="utf-8"))
        compat_v2 = troot / "__3d_map_2d__yard-3d-v2.json"
        compat_v2_doc = json.loads(compat_v2.read_text(encoding="utf-8")) if compat_v2.is_file() else {}
        listed3 = tsvc.list_deployed()
        check(
            "U14.3D运行地图发布并原子更新projects/map.json双字段索引与扁平2D兼容镜像",
            dep2["activated"] is True
            and idx_content == {"name": "__3d_map_2d__yard-3d-v2.json", "project": "yard-3d-v2/project.json"}
            and compat_v2.is_file()
            and not compat_v2.is_symlink()
            and isinstance(compat_v2_doc.get("Objs"), dict)
            and listed3["selectedName"] == "yard-3d-v2/project.json"
            and listed3["items"][0]["assetId"] == "yard-3d-v2"
            and listed3["items"][0]["isSelected"] is True,
            f"idx={idx_content} compat_keys={list(compat_v2_doc.keys())}",
        )
        # 允许覆写非活跃 3D 目录（yard-3d-v1），但禁止原地覆写当前已选中的活跃 3D 目录（yard-3d-v2）
        dep_ow = tsvc.deploy_runtime_zip("yard-3d-v1", _make_runtime_zip(), overwrite=True, activate=False)
        active_ow_blocked = False
        try:
            tsvc.deploy_runtime_zip("yard-3d-v2", _make_runtime_zip(), overwrite=True, activate=False)
        except VehicleMapError as exc:
            active_ow_blocked = exc.code == "active_map_immutable" and exc.status == 409
        check("U16.允许覆写非活跃3D目录且禁止原地覆写当前已选中3D目录(409)", dep_ow["succeed"] is True and active_ow_blocked)

        # 禁止重复覆盖（overwrite=False）、禁止含 MCAP、禁止 schema 1、禁止多余文件
        rejects_ok = True
        for bad_call in [
            lambda: tsvc.deploy_runtime_zip("yard-3d-v1", _make_runtime_zip(), overwrite=False),
            lambda: tsvc.deploy_runtime_zip("bad-mcap", _make_runtime_zip(include_state=True)),
            lambda: tsvc.deploy_runtime_zip("bad-s1", _make_runtime_zip(schema_ver=1)),
            lambda: tsvc.deploy_runtime_zip("bad-extra", _make_runtime_zip(extra_file="meta.json")),
            lambda: tsvc.deploy_runtime_zip("../evil", _make_runtime_zip()),
        ]:
            try:
                bad_call()
                rejects_ok = False
            except VehicleMapError:
                pass
        check("U15.3D部署拦截覆盖冲突、含MCAP、schema1、多余文件与非法ID", rejects_ok)

        # 统一目录验证：同一个 jarvisMapDir 下共存 2D *.json + 3D <asset-id>/project.json + map_mode.json
        u_root = Path(tmp) / "unified_maps"
        u_root.mkdir(parents=True, exist_ok=True)
        (u_root / "alpha.json").write_text(json.dumps(_sample_umcl("a")), encoding="utf-8")
        (u_root / "map.json").write_text(json.dumps({"name": "alpha.json"}), encoding="utf-8")
        u_cfg = {"maps": {"jarvisMapDir": str(u_root), "backupKeep": 3}}
        u_vsvc = VehicleMapService(u_cfg, data_root=Path(tmp) / "core_data_u")
        u_tsvc = TraverseMapDeployService(u_cfg)
        check(
            "U17.未显式配置traverseProjectsDir时默认与jarvisMapDir共享同一目录",
            u_tsvc.projects_dir.resolve() == u_vsvc.map_dir.resolve(),
        )
        check("U18.map_mode.json缺失时默认2d且写入后不出现在地图列表", u_vsvc.read_localization_mode() == "2d")
        u_vsvc.write_localization_mode("3d")
        u_tsvc.deploy_runtime_zip("yard-unified-3d", _make_runtime_zip(), overwrite=False, activate=False)
        u_listed = u_vsvc.list_maps(loaded_name="alpha.json", vehicle_online=True)
        u_by_id = {it["name"]: it for it in u_listed["items"]}
        check(
            "U19.统一列表同时返回2D与3D地图并正确标记维度、兼容性与排除map_mode.json",
            u_listed["localizationMode"] == "3d"
            and "map_mode.json" not in u_by_id
            and "alpha.json" in u_by_id
            and "yard-unified-3d" in u_by_id
            and u_by_id["alpha.json"]["dimension"] == "2d"
            and u_by_id["alpha.json"]["compatible"] is False
            and u_by_id["yard-unified-3d"]["dimension"] == "3d"
            and u_by_id["yard-unified-3d"]["compatible"] is True
            and u_by_id["yard-unified-3d"]["mapEntry"] == "yard-unified-3d/project.json"
            and u_listed["configuredCompatible"] is False,
            f"listed={[(i['name'], i['dimension'], i['compatible']) for i in u_listed['items']]}",
        )
        # 3D 缩略图 + 原地编辑 map_2d.json（不动 global.pcd 与 project.json）
        png3d = u_vsvc.render_thumbnail("yard-unified-3d", theme="dark")
        doc3d = u_vsvc.read_map_document("yard-unified-3d")
        orig_pcd = (u_root / "yard-unified-3d" / "global.pcd").read_bytes()
        orig_proj = (u_root / "yard-unified-3d" / "project.json").read_text(encoding="utf-8")
        edited3d = json.loads(json.dumps(doc3d["data"]))
        edited3d.setdefault("Objs", {}).setdefault("PathPoint", []).append({"name": "p3d", "pose": "500 500 0"})
        saved3d = u_vsvc.save_map("yard-unified-3d", edited3d, create=False, overwrite=True)
        doc3d_after = u_vsvc.read_map_document("yard-unified-3d")
        pp3d = [p["name"] for p in doc3d_after["data"]["Objs"]["PathPoint"]]
        check(
            "U20.3D地图缩略图与原地编辑map_2d.json不破坏global.pcd和project.json",
            png3d.startswith(b"\x89PNG")
            and saved3d["dimension"] == "3d"
            and saved3d["mapEntry"] == "yard-unified-3d/project.json"
            and "p3d" in pp3d
            and (u_root / "yard-unified-3d" / "global.pcd").read_bytes() == orig_pcd
            and (u_root / "yard-unified-3d" / "project.json").read_text(encoding="utf-8") == orig_proj,
        )

        # U21: 共享写锁 + 同级 symlink 禁止绕过 active_map_immutable
        check("U21a.同目录VehicleMapService与TraverseMapDeployService共享同一把写锁", u_vsvc._write_lock is u_tsvc._write_lock)
        u_tsvc.deploy_runtime_zip("yard-active-3d", _make_runtime_zip(), overwrite=False, activate=True)
        sym = u_root / "alias-3d"
        sym.symlink_to(u_root / "yard-active-3d")
        sym_blocked = False
        try:
            u_tsvc.deploy_runtime_zip("alias-3d", _make_runtime_zip(), overwrite=True, activate=False)
        except VehicleMapError as exc:
            sym_blocked = exc.code == "invalid_asset_id" and exc.status == 400
        check(
            "U21b.同级symlink被拒绝且真实活跃3D目录完好",
            sym_blocked and (u_root / "yard-active-3d" / "project.json").is_file(),
        )
        sym.unlink()

        # U22: 保留词与 .json 后缀 assetId 拦截
        reserved_blocked = True
        for bad_id in ("mode", "3d", "publish-draft", "publish-3d", "localization-state", "save-index", "map_mode.json", "yard.json"):
            try:
                u_tsvc.preflight_deploy(bad_id, overwrite=True)
                reserved_blocked = False
            except VehicleMapError as exc:
                if exc.code != "invalid_asset_id":
                    reserved_blocked = False
        check("U22.3D部署拦截保留路由名与.json后缀assetId", reserved_blocked)

        # U23: 多张 3D 地图原地编辑备份互相隔离，不共享 map_2d 目录
        u_vsvc.save_map("yard-unified-3d", edited3d, create=False, overwrite=True)
        u_vsvc.save_map("yard-active-3d", edited3d, create=False, overwrite=True)
        bdir_a = (Path(tmp) / "core_data_u" / "hmi_map_backups" / "yard-unified-3d")
        bdir_b = (Path(tmp) / "core_data_u" / "hmi_map_backups" / "yard-active-3d")
        bdir_shared = (Path(tmp) / "core_data_u" / "hmi_map_backups" / "map_2d")
        check(
            "U23.多张3D地图原地编辑备份按assetId独立分目录不串扰",
            bdir_a.is_dir()
            and len(list(bdir_a.glob("*.json"))) >= 1
            and bdir_b.is_dir()
            and len(list(bdir_b.glob("*.json"))) >= 1
            and not bdir_shared.exists(),
        )

        # U24: 7273 兼容扁平 2D 镜像 __3d_map_2d__<asset-id>.json 不污染地图列表、禁止直接编辑、原地保存时同步刷新
        compat_mirror = u_root / "__3d_map_2d__yard-unified-3d.json"
        compat_mirror.write_text('{"Header":"stale","MapRes":50}', encoding="utf-8")
        listed_compat = u_vsvc.list_maps(localization_mode="3d")
        compat_in_list = any(
            str(it.get("name", "")).startswith("__3d_map_2d__")
            or str(it.get("id", "")).startswith("__3d_map_2d__")
            for it in listed_compat["items"]
        )
        compat_edit_blocked = False
        try:
            u_vsvc.save_map("__3d_map_2d__yard-unified-3d.json", edited3d, create=True, overwrite=True)
        except VehicleMapError as exc:
            compat_edit_blocked = exc.code == "invalid_map_name"
        edited3d_v2 = dict(edited3d)
        edited3d_v2["Objs"] = {"Goal": [{"Name": "CompatSyncPt", "Pose": "200 300 0"}]}
        u_vsvc.save_map("yard-unified-3d", edited3d_v2, create=False, overwrite=True)
        mirror_parsed = json.loads(compat_mirror.read_text(encoding="utf-8"))
        mirror_goals = [g.get("Name") for g in mirror_parsed.get("Objs", {}).get("Goal", [])]
        check(
            "U24.7273兼容2D镜像不入列表且禁直编并在3D原地保存时同步刷新",
            (not compat_in_list)
            and compat_edit_blocked
            and compat_mirror.is_file()
            and (not compat_mirror.is_symlink())
            and ("CompatSyncPt" in mirror_goals),
            f"in_list={compat_in_list} blocked={compat_edit_blocked} goals={mirror_goals}",
        )

        # U25: write_configured_map 切 3D 写双字段 + 建镜像，切回 2D 清理 project 字段与旧兼容镜像
        u_vsvc.write_configured_map("yard-unified-3d/project.json")
        cfg_3d_raw = json.loads((u_root / "map.json").read_text(encoding="utf-8"))
        cfg_3d_parsed, cfg_3d_ok = u_vsvc.read_configured_map()
        u_vsvc.write_configured_map("alpha.json")
        cfg_2d_raw = json.loads((u_root / "map.json").read_text(encoding="utf-8"))
        cfg_2d_parsed, cfg_2d_ok = u_vsvc.read_configured_map()
        check(
            "U25.map.json切3D写双字段与镜像，切回2D清除project字段与旧镜像",
            cfg_3d_raw == {"name": "__3d_map_2d__yard-unified-3d.json", "project": "yard-unified-3d/project.json"}
            and cfg_3d_ok
            and cfg_3d_parsed == "yard-unified-3d/project.json"
            and cfg_2d_raw == {"name": "alpha.json"}
            and "project" not in cfg_2d_raw
            and cfg_2d_ok
            and cfg_2d_parsed == "alpha.json"
            and not compat_mirror.exists(),
            f"3d={cfg_3d_raw} 2d={cfg_2d_raw} mirror_exists={compat_mirror.exists()}",
        )

        # U26: 车端 3D 地图包读取返回 map2dFromLocalization，原地保存同步更新 project.json，非法变换拒绝且不破坏原图
        doc3d_before = u_vsvc.read_map_document("yard-unified-3d")
        new_tf = {"txMm": 12345.5, "tyMm": 6789.25, "yawRad": -0.25}
        saved3d_tf = u_vsvc.save_map(
            "yard-unified-3d",
            edited3d_v2,
            create=False,
            overwrite=True,
            map2d_from_localization=new_tf,
        )
        proj_after = json.loads((u_root / "yard-unified-3d" / "project.json").read_text(encoding="utf-8"))
        doc3d_after = u_vsvc.read_map_document("yard-unified-3d")
        bad_tf_rejected = False
        try:
            u_vsvc.save_map(
                "yard-unified-3d",
                edited3d_v2,
                create=False,
                overwrite=True,
                map2d_from_localization={"txMm": "bad", "tyMm": 0, "yawRad": 0},
            )
        except VehicleMapError as exc:
            bad_tf_rejected = exc.code == "invalid_map_transform"
        check(
            "U26.车端3D地图编辑同步读写project.json.map2dFromLocalization并拦截非法变换",
            doc3d_before.get("map2dFromLocalization") == {"txMm": 0.0, "tyMm": 0.0, "yawRad": 0.0}
            and saved3d_tf.get("map2dFromLocalization") == new_tf
            and proj_after["map2dFromLocalization"] == new_tf
            and doc3d_after.get("map2dFromLocalization") == new_tf
            and bad_tf_rejected,
            f"before={doc3d_before.get('map2dFromLocalization')} after={proj_after.get('map2dFromLocalization')} bad={bad_tf_rejected}",
        )

        # U27: 3D 地图列表与详情 displayName 统一使用目录名（assetId），同时在 projectName 保留工程内名
        list_u27 = u_vsvc.list_maps(loaded_name="yard-unified-3d/project.json", vehicle_online=True, localization_mode="3d")
        item_3d = next((m for m in list_u27["items"] if m.get("name") == "yard-unified-3d"), {})
        check(
            "U27.3D地图displayName使用目录名且保留projectName",
            item_3d.get("displayName") == "yard-unified-3d"
            and item_3d.get("projectName") == "3D试跑"
            and doc3d_after.get("displayName") == "yard-unified-3d"
            and doc3d_after.get("projectName") == "3D试跑",
            f"item=({item_3d.get('displayName')}, {item_3d.get('projectName')}) doc=({doc3d_after.get('displayName')}, {doc3d_after.get('projectName')})",
        )

        # U28: 3D 活跃地图坐标变换触发 transformChanged + needsLoc3dReload 持久化与按 map_epoch 收敛
        u_vsvc.write_configured_map("yard-unified-3d")
        tf_u28 = {"txMm": 12500.0, "tyMm": 6800.0, "yawRad": 0.125}
        saved_u28 = u_vsvc.save_map(
            "yard-unified-3d",
            edited3d_v2,
            create=False,
            overwrite=True,
            loaded_name="yard-unified-3d/project.json",
            map2d_from_localization=tf_u28,
            loc_state={"available": True, "map_epoch": 3, "active_map_path": str((u_root / "yard-unified-3d" / "project.json").resolve())},
        )
        # 再次仅保存相同变换：transformChanged=False，但未重载前 needsLoc3dReload 仍为 True，且跨实例持久化
        saved_u28_same = u_vsvc.save_map(
            "yard-unified-3d",
            edited3d_v2,
            create=False,
            overwrite=True,
            loaded_name="yard-unified-3d/project.json",
            map2d_from_localization=tf_u28,
            loc_state={"available": True, "map_epoch": 3, "active_map_path": str((u_root / "yard-unified-3d" / "project.json").resolve())},
        )
        u_vsvc_reloaded = VehicleMapService({"maps": {"jarvisMapDir": str(u_root)}}, data_root=Path(tmp) / "core_data_u")
        # 相同 map_epoch 不误清
        u_vsvc_reloaded.reconcile_pending_loc3d_reload(
            {"available": True, "map_loading": False, "map_ready": True, "phase_name": "TRACKING", "map_epoch": 3, "last_map_error": ""},
            loaded_name="yard-unified-3d/project.json",
        )
        still_pending_same_epoch = u_vsvc_reloaded.needs_loc3d_reload("yard-unified-3d/project.json")
        # map_epoch 递增后自动收敛清除
        u_vsvc_reloaded.reconcile_pending_loc3d_reload(
            {"available": True, "map_loading": False, "map_ready": True, "phase_name": "WAITING_INITIAL_POSE", "map_epoch": 4, "last_map_error": ""},
            loaded_name="yard-unified-3d/project.json",
        )
        cleared_after_epoch = not u_vsvc_reloaded.needs_loc3d_reload("yard-unified-3d/project.json")
        check(
            "U28.3D活跃图坐标变换记录needsLoc3dReload持久化且按map_epoch安全收敛",
            saved_u28.get("transformChanged") is True
            and saved_u28.get("needsLoc3dReload") is True
            and saved_u28_same.get("transformChanged") is False
            and saved_u28_same.get("needsLoc3dReload") is True
            and still_pending_same_epoch is True
            and cleared_after_epoch is True,
            f"s1=({saved_u28.get('transformChanged')},{saved_u28.get('needsLoc3dReload')}) s2=({saved_u28_same.get('transformChanged')},{saved_u28_same.get('needsLoc3dReload')}) still={still_pending_same_epoch} cleared={cleared_after_epoch}",
        )

        # U29: 无基线(离线/available=False)保存变换持久化 inflightSwitchId/old_epoch；旧 switch_id 不误清；2D 模式下不透出 needsLoc3dReload
        tf_u29 = {"txMm": 13000.0, "tyMm": 7000.0, "yawRad": 0.25}
        u_vsvc_reloaded.save_map(
            "yard-unified-3d",
            edited3d_v2,
            create=False,
            overwrite=True,
            loaded_name="yard-unified-3d/project.json",
            map2d_from_localization=tf_u29,
            loc_state=None,
        )
        # 2D 模式下列表不得显示 needsLoc3dReload=True
        list_u29_2d = u_vsvc_reloaded.list_maps(loaded_name="yard-unified-3d/project.json", vehicle_online=True, localization_mode="2d")
        item_u29_2d = next((m for m in list_u29_2d["items"] if m.get("name") == "yard-unified-3d"), {})
        # 旧 switch_id 不可误清无基线记录
        u_vsvc_reloaded.complete_loc3d_switch("sw_old_stale")
        still_after_stale_sw = u_vsvc_reloaded.needs_loc3d_reload("yard-unified-3d/project.json")
        # 受理新 3D 加载后持久化 inflightSwitchId 与 old_epoch，跨实例(模拟 core 重启)仍可精准收敛
        u_vsvc_reloaded.record_loc3d_inflight("yard-unified-3d/project.json", "sw_new_29", old_epoch=7)
        u_vsvc_restarted = VehicleMapService({"maps": {"jarvisMapDir": str(u_root)}}, data_root=Path(tmp) / "core_data_u")
        u_vsvc_restarted.complete_loc3d_switch("sw_wrong")
        still_after_wrong = u_vsvc_restarted.needs_loc3d_reload("yard-unified-3d/project.json")
        u_vsvc_restarted.complete_loc3d_switch("sw_new_29")
        cleared_after_match = not u_vsvc_restarted.needs_loc3d_reload("yard-unified-3d/project.json")
        check(
            "U29.无基线保存不被旧switch_id误清、inflightSwitchId跨重启精准收敛且2D模式不透出待重载",
            item_u29_2d.get("needsLoc3dReload") is False
            and still_after_stale_sw is True
            and still_after_wrong is True
            and cleared_after_match is True,
            f"in2d={item_u29_2d.get('needsLoc3dReload')} stale={still_after_stale_sw} wrong={still_after_wrong} match={cleared_after_match}",
        )


async def run_live_tests() -> None:
    async with httpx.AsyncClient(timeout=20) as c:
        try:
            r = await c.get(f"{BASE}/api/health")
            if r.status_code != 200:
                print("[HMI-MAPS] SKIP 联调：forkai-core 未响应", flush=True)
                return
        except Exception:
            print("[HMI-MAPS] SKIP 联调：forkai-core 未运行", flush=True)
            return

        # 远端客户端（无现场锁）与车载屏本机客户端（local=True）分别验证权限边界
        code = (await c.post(f"{BASE}/api/pair/start")).json()["code"]
        remote_token = (await c.post(f"{BASE}/api/pair/confirm", json={"code": code})).json()["pairToken"]
        remote_h = {"Authorization": f"Bearer {remote_token}"}

        kiosk_tok = (CORE_DIR / "data" / "console" / "kiosk.token").read_text(encoding="utf-8").strip()
        local_token = (await c.post(f"{BASE}/api/pair/local", json={"kioskToken": kiosk_tok})).json()["pairToken"]
        h = {"Authorization": f"Bearer {local_token}"}

        await clear_site_via_kiosk(c)
        await c.post(f"{BASE}/api/flow-engine/cancel", headers=h)
        await c.post(f"{MOCK}/api/control/stop", json={})
        await c.post(f"{MOCK}/api/control/idle", json={})

        listed = (await c.get(f"{BASE}/api/hmi/maps", headers=h)).json()
        if not listed.get("available"):
            print(f"[HMI-MAPS] SKIP 联调：地图目录不可用 ({listed.get('dir')})", flush=True)
            return

        orig_active = listed.get("configuredName") or "umcl-map3.json"
        item_names = [i["name"] for i in listed.get("items") or []]
        check(
            "L1.读取车端地图目录与当前配置",
            listed["available"] is True and "umcl-map3.json" in item_names and "zone-b.json" in item_names,
            f"dir={listed.get('dir')} items={item_names} sync={listed.get('syncState')}",
        )

        # 缩略图接口
        th = await c.get(f"{BASE}/api/hmi/maps/umcl-map3.json/thumbnail?theme=dark", headers=h)
        check(
            "L2.缩略图接口返回PNG",
            th.status_code == 200 and th.headers.get("content-type", "").startswith("image/png") and th.content.startswith(b"\x89PNG"),
            f"status={th.status_code} bytes={len(th.content)}",
        )

        # 正式地图禁止删除 + 禁止 /api/control/map 旁路 + 远端无现场锁拦截 + draftId 防穿越
        del_res = await c.delete(f"{BASE}/api/hmi/maps/zone-b.json", headers=h)
        check("L3.正式地图不开放删除端点", del_res.status_code in (404, 405), f"status={del_res.status_code}")

        bypass_res = await c.post(f"{BASE}/api/control/map", headers=h, json={"name": "zone-b.json"})
        bypass_mode_res = await c.post(f"{BASE}/api/control/map_mode", headers=h, json={"mode": "3d"})
        bypass_idx_res = await c.post(f"{BASE}/api/control/map_index", headers=h, json={"name": "zone-b.json"})
        check(
            "L3b.封堵/api/control/map、map_mode与map_index直通旁路",
            bypass_res.status_code == 403
            and bypass_res.json().get("error") == "use_hmi_maps"
            and bypass_mode_res.status_code == 403
            and bypass_mode_res.json().get("error") == "use_hmi_maps"
            and bypass_idx_res.status_code == 403
            and bypass_idx_res.json().get("error") == "use_hmi_maps",
            f"map={bypass_res.status_code} mode={bypass_mode_res.status_code} idx={bypass_idx_res.status_code}",
        )

        nosite_res = await c.post(f"{BASE}/api/hmi/maps/zone-b.json/activate", headers=remote_h)
        nosite_mode = await c.put(f"{BASE}/api/hmi/maps/mode", headers=remote_h, json={"mode": "3d"})
        check(
            "L3c.远端无现场锁禁止切图与切换定位模式",
            nosite_res.status_code == 403
            and nosite_res.json().get("error") == "no_site"
            and nosite_mode.status_code == 403
            and nosite_mode.json().get("error") == "no_site",
            f"map={nosite_res.status_code}/{nosite_res.text} mode={nosite_mode.status_code}/{nosite_mode.text}",
        )

        trav_res = await c.post(
            f"{BASE}/api/hmi/maps/publish-draft",
            headers=h,
            json={"draftId": "../../etc/passwd", "targetName": "evil.json"},
        )
        check(
            "L3d.发布草稿draftId路径穿越拦截",
            trav_res.status_code == 400 and trav_res.json().get("error") == "invalid_draft_id",
            f"status={trav_res.status_code} body={trav_res.text}",
        )

        try:
            # 车辆运动中禁止切图，且禁止原地覆写当前活跃地图
            await c.post(f"{MOCK}/api/control/drive", json={"trans": 300, "rot": 0, "speed": 50})
            busy_res = await c.post(f"{BASE}/api/hmi/maps/zone-b.json/activate", headers=h)
            cur_doc_raw = (await c.get(f"{BASE}/api/hmi/maps/{orig_active}", headers=h)).json()["data"]
            busy_put = await c.put(
                f"{BASE}/api/hmi/maps/{orig_active}",
                headers=h,
                json={"data": cur_doc_raw, "reload": False},
            )
            await c.post(f"{MOCK}/api/control/stop", json={})
            await c.post(f"{MOCK}/api/control/idle", json={})
            check(
                "L4.车辆运动中拒绝切图与覆写活跃地图",
                busy_res.status_code == 409
                and busy_res.json().get("error") == "robot_moving"
                and busy_put.status_code == 409
                and busy_put.json().get("error") == "robot_moving",
                f"act={busy_res.status_code}/{busy_res.text} put={busy_put.status_code}/{busy_put.text}",
            )

            # 原地角速度旋转也必须拦截
            await c.post(f"{MOCK}/api/debug/state", json={"mode": "Stop", "substatus": "Stopped", "vel": [0, 0, 0.35]})
            rot_res = await c.post(f"{BASE}/api/hmi/maps/zone-b.json/activate", headers=h)
            check(
                "L4b.原地旋转(角速度非零)拒绝切图",
                rot_res.status_code == 409 and rot_res.json().get("error") == "robot_moving",
                f"status={rot_res.status_code} body={rot_res.text}",
            )

            # 模拟真车默认静止模式 mode="Stop", status="Stop,Stopped", vel=0 -> 必须允许切图！
            await c.post(f"{MOCK}/api/debug/state", json={"mode": "Stop", "substatus": "Stopped", "vel": [0, 0, 0]})
            act = await c.post(f"{BASE}/api/hmi/maps/zone-b.json/activate", headers=h)
            act_body = act.json()
            st = (await c.get(f"{BASE}/api/state", headers=h)).json()
            mp = (await c.get(f"{BASE}/api/map", headers=h)).json()
            pp_names = [p.get("name") for p in ((mp.get("data") or {}).get("Objs") or {}).get("PathPoint") or []]
            check(
                "L5.真车默认Stop静止态切图联动车端重载与/api/state、/api/map同步",
                act.status_code == 200
                and act_body.get("reloaded") is True
                and st.get("map_name") == "zone-b.json"
                and mp.get("name") == "zone-b.json"
                and "b1" in pp_names,
                f"act={act_body} state.map={st.get('map_name')} pp={pp_names}",
            )

            # 编辑并原地保存当前地图（保留 AvoidArea/VelLimitArea）+ 触发同图重载
            doc = (await c.get(f"{BASE}/api/hmi/maps/zone-b.json", headers=h)).json()
            orig_doc = json.loads(json.dumps(doc["data"]))
            edited_data = json.loads(json.dumps(doc["data"]))
            edited_data.setdefault("Objs", {}).setdefault("GoalWithHeading", []).append(
                {"name": "自动测试目标", "pose": "1000 1000 0"}
            )
            save_res = await c.put(
                f"{BASE}/api/hmi/maps/zone-b.json",
                headers=h,
                json={"data": edited_data, "reload": True},
            )
            save_body = save_res.json()
            mp2 = (await c.get(f"{BASE}/api/map", headers=h)).json()
            goals2 = [g.get("name") for g in ((mp2.get("data") or {}).get("Objs") or {}).get("GoalWithHeading") or []]
            areas2 = list(((mp2.get("data") or {}).get("Objs") or {}).get("AvoidArea") or [])
            check(
                "L6.原地保存当前图触发同图重载并无损保留安全区",
                save_res.status_code == 200
                and save_body.get("backupCreated") is True
                and save_body.get("reloaded") is True
                and "自动测试目标" in goals2
                and len(areas2) >= 1,
                f"save={save_body} goals={goals2}",
            )

            # 另存为勾选 activate=True 但运动中：落盘成功但如实回报 activation.succeed=False 与具体原因
            await c.post(f"{MOCK}/api/debug/state", json={"mode": "ModeGoto", "vel": [200, 0, 0]})
            save_as_busy = await c.post(
                f"{BASE}/api/hmi/maps",
                headers=h,
                json={"name": "save-as-busy-test.json", "data": orig_doc, "overwrite": True, "activate": True},
            )
            sab_body = save_as_busy.json()
            check(
                "L7.另存为+激活失败时如实回报错误与reloaded=False",
                save_as_busy.status_code == 200
                and sab_body.get("succeed") is True
                and sab_body.get("reloaded") is False
                and sab_body.get("reloadError") == "robot_moving"
                and (sab_body.get("activation") or {}).get("succeed") is False
                and bool((sab_body.get("activation") or {}).get("message")),
                f"body={sab_body}",
            )

            # 还原 zone-b.json 与静止态
            await c.post(f"{MOCK}/api/debug/state", json={"mode": "Idle", "substatus": "Idle", "vel": [0, 0, 0]})
            await c.put(f"{BASE}/api/hmi/maps/zone-b.json", headers=h, json={"data": orig_doc, "reload": True})

            # L8: 定位模式切换接口 GET/PUT /api/hmi/maps/mode + 运动中拦截 + 跨模式切图拦截(409 map_mode_mismatch)
            await c.post(f"{MOCK}/api/debug/state", json={"mode": "ModeGoto", "vel": [200, 0, 0]})
            mode_moving = await c.put(f"{BASE}/api/hmi/maps/mode", headers=h, json={"mode": "3d"})
            await c.post(f"{MOCK}/api/debug/state", json={"mode": "Idle", "substatus": "Idle", "vel": [0, 0, 0]})
            m0 = (await c.get(f"{BASE}/api/hmi/maps/mode", headers=h)).json()
            m3_res = await c.put(f"{BASE}/api/hmi/maps/mode", headers=h, json={"mode": "3d"})
            m3_body = m3_res.json()
            mismatch_act = await c.post(f"{BASE}/api/hmi/maps/zone-b.json/activate", headers=h)
            m2_res = await c.put(f"{BASE}/api/hmi/maps/mode", headers=h, json={"mode": "2d"})
            check(
                "L8.定位模式2D/3D切换生效、拦截运动中切模式与跨模式切图(409)",
                mode_moving.status_code == 409
                and mode_moving.json().get("error") == "robot_moving"
                and m0.get("mode") == "2d"
                and m3_res.status_code == 200
                and m3_body.get("mode") == "3d"
                and mismatch_act.status_code == 409
                and mismatch_act.json().get("error") == "map_mode_mismatch"
                and m2_res.status_code == 200
                and m2_res.json().get("mode") == "2d",
                f"moving={mode_moving.status_code} m0={m0} m3={m3_body} mismatch={mismatch_act.status_code}/{mismatch_act.text}",
            )

            # L9-L11: 3D Traverse 异步切图闭环（仅在临时测试目录 /tmp/ 下创建测试 3D 包，避免污染真车目录）
            map_dir_str = str(listed.get("dir") or "")
            created_3d_dirs: list[Path] = []
            if map_dir_str.startswith("/tmp/"):
                map_root = Path(map_dir_str)
                for aid, proj_name, pfx in (
                    ("loc3d-a", "区A三维工程", "la"),
                    ("loc3d-b", "区B三维工程", "lb"),
                ):
                    pdir = map_root / aid
                    pdir.mkdir(parents=True, exist_ok=True)
                    (pdir / "map_2d.json").write_text(json.dumps(_sample_umcl(pfx)), encoding="utf-8")
                    (pdir / "global.pcd").write_bytes(b"VERSION .7\nPOINTS 1\nDATA ascii\n0 0 0\n")
                    (pdir / "project.json").write_text(
                        json.dumps(
                            {
                                "schemaVersion": 2,
                                "projectId": f"pid-{aid}",
                                "name": proj_name,
                                "representations": [
                                    {"role": "navigation-map-2d", "kind": "localization-map-2d", "path": "map_2d.json"},
                                    {"role": "localization-map-3d", "kind": "point-cloud", "path": "global.pcd"},
                                ],
                                "map2dFromLocalization": {"txMm": 0.0, "tyMm": 0.0, "yawRad": 0.0},
                                "localization": {
                                    "format_version": 13,
                                    "map_id": f"mid-{aid}",
                                    "version": 1,
                                    "coordinate_frame": "map",
                                },
                            },
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                    created_3d_dirs.append(pdir)

                await c.put(f"{BASE}/api/hmi/maps/mode", headers=h, json={"mode": "3d"})
                await c.post(f"{MOCK}/api/debug/loc3d", json={"reset": True, "delay_ms": 220})

                # L9: 异步受理 -> 加载中不提前改 map.json -> 轮询生效(WAITING_INITIAL_POSE) -> 重定位进入 TRACKING -> 同图 2D 重载不中断 3D
                cfg_before = json.loads((map_root / "map.json").read_text(encoding="utf-8"))
                act_a = await c.post(f"{BASE}/api/hmi/maps/loc3d-a/activate", headers=h)
                act_a_body = act_a.json()
                cfg_during = json.loads((map_root / "map.json").read_text(encoding="utf-8"))
                # 并发第二次切图必须 409 拦截
                dup_act = await c.post(f"{BASE}/api/hmi/maps/loc3d-b/activate", headers=h)
                polled = {}
                for _ in range(30):
                    await asyncio.sleep(0.08)
                    polled = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                    if (polled.get("state") or {}).get("switchState") != "loading":
                        break
                st_a = polled.get("state") or {}
                cfg_after_a = json.loads((map_root / "map.json").read_text(encoding="utf-8"))
                # 重定位进入 TRACKING
                await c.post(
                    f"{BASE}/api/control/localize",
                    headers=h,
                    json={"target": "pose", "poseX": 0, "poseY": 0, "poseTh": 0},
                )
                polled_track = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                st_track = polled_track.get("state") or {}
                epoch_after_a = int(st_track.get("mapEpoch") or 0)
                # 同图 2D 重载：同步返回 reloaded=True 且不增加 mapEpoch
                same_reload = await c.post(f"{BASE}/api/hmi/maps/loc3d-a/activate", headers=h)
                same_body = same_reload.json()
                polled_same = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                check(
                    "L9.3D异步切图受理->不提前写map.json->防并发->轮询生效(WAITING_INITIAL_POSE)->重定位TRACKING->同图重载无扰动",
                    act_a.status_code == 200
                    and act_a_body.get("status") == "loading"
                    and act_a_body.get("accepted") is True
                    and act_a_body.get("reloaded") is False
                    and cfg_during == cfg_before
                    and dup_act.status_code == 409
                    and dup_act.json().get("error") == "loc3d_switch_in_progress"
                    and st_a.get("switchState") == "succeeded"
                    and st_a.get("activeMapName") == "区A三维工程"
                    and st_a.get("phaseName") == "WAITING_INITIAL_POSE"
                    and st_a.get("mapEpoch", 0) > int(act_a_body.get("oldEpoch") or 0)
                    and set(cfg_after_a.keys()) == {"name", "project"}
                    and cfg_after_a.get("project") == "loc3d-a/project.json"
                    and st_track.get("phaseName") == "TRACKING"
                    and same_reload.status_code == 200
                    and same_body.get("status") == "reloaded"
                    and same_body.get("reloaded") is True
                    and (polled_same.get("state") or {}).get("mapEpoch") == epoch_after_a,
                    f"act={act_a_body} dup={dup_act.status_code} st_a={st_a} cfg={cfg_after_a} same={same_body}",
                )

                # L10: 拒绝 / 异步加载失败 / ERROR 阻断，全程保留原 map.json
                await c.post(f"{MOCK}/api/debug/loc3d", json={"reject_message": "queue busy", "delay_ms": 80})
                rej_res = await c.post(f"{BASE}/api/hmi/maps/loc3d-b/activate", headers=h)
                await c.post(f"{MOCK}/api/debug/loc3d", json={"reject_message": "", "fail_error": "pcd read error", "delay_ms": 80})
                fail_act = await c.post(f"{BASE}/api/hmi/maps/loc3d-b/activate", headers=h)
                fail_poll = {}
                for _ in range(25):
                    await asyncio.sleep(0.06)
                    fail_poll = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                    if (fail_poll.get("state") or {}).get("switchState") != "loading":
                        break
                cfg_after_fail = json.loads((map_root / "map.json").read_text(encoding="utf-8"))
                await c.post(f"{MOCK}/api/debug/loc3d", json={"fail_error": "", "timeout_error": "load timed out", "delay_ms": 60})
                to_act = await c.post(f"{BASE}/api/hmi/maps/loc3d-b/activate", headers=h)
                to_poll = {}
                for _ in range(25):
                    await asyncio.sleep(0.05)
                    to_poll = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                    if (to_poll.get("state") or {}).get("switchState") != "loading":
                        break
                await c.post(f"{MOCK}/api/debug/loc3d", json={"timeout_error": "", "enter_error": "ndt fatal", "delay_ms": 80})
                err_act = await c.post(f"{BASE}/api/hmi/maps/loc3d-b/activate", headers=h)
                err_poll = {}
                for _ in range(25):
                    await asyncio.sleep(0.06)
                    err_poll = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                    if (err_poll.get("state") or {}).get("switchState") != "loading":
                        break
                blocked_in_err = await c.post(f"{BASE}/api/hmi/maps/loc3d-b/activate", headers=h)
                check(
                    "L10.3D切图拒绝/加载失败/超时/ERROR阻断均保留原索引且ERROR后拦截新请求",
                    rej_res.status_code == 400
                    and rej_res.json().get("error") == "loc3d_rejected"
                    and fail_act.status_code == 200
                    and (fail_poll.get("state") or {}).get("switchState") == "failed"
                    and (fail_poll.get("state") or {}).get("indexSaved") is True
                    and (fail_poll.get("state") or {}).get("lastMapError") == "pcd read error"
                    and cfg_after_fail.get("project") == "loc3d-a/project.json"
                    and to_act.status_code == 200
                    and (to_poll.get("state") or {}).get("switchState") == "timeout"
                    and (to_poll.get("state") or {}).get("indexSaved") is True
                    and err_act.status_code == 200
                    and (err_poll.get("state") or {}).get("switchState") == "error"
                    and (err_poll.get("state") or {}).get("indexSaved") is True
                    and (err_poll.get("state") or {}).get("phaseName") == "ERROR"
                    and blocked_in_err.status_code == 503
                    and blocked_in_err.json().get("error") == "loc3d_node_error",
                    f"rej={rej_res.status_code} fail={fail_poll.get('state')} to={to_poll.get('state')} err={err_poll.get('state')} blk={blocked_in_err.status_code}",
                )

                # L11: 索引写入失败单独回报 + 车端无效空响应禁写盘(502) + save-index 核对活动地图后原子补写成功
                await c.post(f"{MOCK}/api/debug/loc3d", json={"reset": True, "delay_ms": 80, "index_save_failed": True})
                idx_act = await c.post(f"{BASE}/api/hmi/maps/loc3d-b/activate", headers=h)
                idx_poll = {}
                for _ in range(25):
                    await asyncio.sleep(0.06)
                    idx_poll = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                    if (idx_poll.get("state") or {}).get("switchState") != "loading":
                        break
                st_unsaved = idx_poll.get("state") or {}
                # 车端返回无效空对象 {} 时必须 502 拦截且不改写 map.json
                await c.post(f"{MOCK}/api/debug/loc3d", json={"index_save_failed": False, "map_index_invalid_response": True})
                bad_rpc_save = await c.post(f"{BASE}/api/hmi/maps/save-index", headers=h, json={"name": "loc3d-b"})
                cfg_after_bad_rpc = json.loads((map_root / "map.json").read_text(encoding="utf-8"))
                # 错误目标重试保存必须因活动地图不一致被 409 拒绝
                await c.post(f"{MOCK}/api/debug/loc3d", json={"map_index_invalid_response": False})
                wrong_save = await c.post(f"{BASE}/api/hmi/maps/save-index", headers=h, json={"name": "loc3d-a"})
                ok_save = await c.post(f"{BASE}/api/hmi/maps/save-index", headers=h, json={"name": "loc3d-b"})
                cfg_after_save = json.loads((map_root / "map.json").read_text(encoding="utf-8"))
                check(
                    "L11.索引写入失败单独报告、拦截车端空响应(502)且save-index核对活动地图后原子补写成功",
                    idx_act.status_code == 200
                    and st_unsaved.get("switchState") == "index_save_failed"
                    and st_unsaved.get("indexSaved") is False
                    and "启动选择未保存" in str(st_unsaved.get("switchMessage") or "")
                    and bad_rpc_save.status_code == 502
                    and bad_rpc_save.json().get("error") == "jarvis_invalid_response"
                    and cfg_after_bad_rpc.get("project") == "loc3d-a/project.json"
                    and wrong_save.status_code == 409
                    and wrong_save.json().get("error") == "active_map_mismatch"
                    and ok_save.status_code == 200
                    and ok_save.json().get("indexSaved") is True
                    and set(cfg_after_save.keys()) == {"name", "project"}
                    and cfg_after_save.get("project") == "loc3d-b/project.json",
                    f"unsaved={st_unsaved} bad_rpc={bad_rpc_save.status_code} wrong={wrong_save.status_code} ok={ok_save.text} cfg={cfg_after_save}",
                )

                # L12: 编辑当前 3D 地图：不改变换仅同步重载 2D（不中断 3D 定位）；改变平移/旋转后自动触发 3D 异步重载（含稍后再说与直接 reload=True）
                await c.post(f"{MOCK}/api/debug/loc3d", json={"reset": True, "delay_ms": 140})
                await c.post(
                    f"{BASE}/api/control/localize",
                    headers=h,
                    json={"target": "pose", "poseX": 0, "poseY": 0, "poseTh": 0},
                )
                st_before_edit = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json().get("state") or {}
                epoch_before_edit = int(st_before_edit.get("mapEpoch") or 0)
                doc_b = (await c.get(f"{BASE}/api/hmi/maps/loc3d-b", headers=h)).json()
                tf_orig = dict(doc_b.get("map2dFromLocalization") or {"txMm": 0.0, "tyMm": 0.0, "yawRad": 0.0})
                # 12a: 仅改 2D 点位不改变换 + reload=True -> 同步重载 2D，不递增 mapEpoch
                edited_2d_only = json.loads(json.dumps(doc_b["data"]))
                edited_2d_only.setdefault("Objs", {}).setdefault("GoalWithHeading", []).append({"name": "G_2D_ONLY", "pose": "500 500 0"})
                save_2d_res = await c.put(
                    f"{BASE}/api/hmi/maps/loc3d-b",
                    headers=h,
                    json={"data": edited_2d_only, "map2dFromLocalization": tf_orig, "reload": True},
                )
                save_2d_body = save_2d_res.json()
                st_after_2d = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json().get("state") or {}
                # 12b: 改变平移/旋转保存（reload=False 模拟“稍后再说”）-> 列表透出 needsLoc3dReload=True 且轮询旧 state 不误清
                tf_shifted = {"txMm": 250.0, "tyMm": -120.0, "yawRad": 0.05}
                save_tf_later = await c.put(
                    f"{BASE}/api/hmi/maps/loc3d-b",
                    headers=h,
                    json={"data": edited_2d_only, "map2dFromLocalization": tf_shifted, "reload": False},
                )
                save_tf_later_body = save_tf_later.json()
                # 额外查一次旧 localization-state，确认不会误清刚保存的 pending
                await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)
                list_pending = (await c.get(f"{BASE}/api/hmi/maps", headers=h)).json()
                item_b_pending = next((m for m in list_pending.get("items") or [] if m.get("name") == "loc3d-b"), {})
                # 12c: 调用 activate（即使不显式传 reload3d）自动升级 reload_3d=True 走异步 LoadMap；加载中禁止覆写当前活跃图
                auto_3d_act = await c.post(f"{BASE}/api/hmi/maps/loc3d-b/activate", headers=h)
                auto_3d_body = auto_3d_act.json()
                write_while_loading = await c.put(
                    f"{BASE}/api/hmi/maps/loc3d-b",
                    headers=h,
                    json={"data": edited_2d_only, "map2dFromLocalization": tf_shifted, "reload": False},
                )
                poll_tf = {}
                for _ in range(30):
                    await asyncio.sleep(0.06)
                    poll_tf = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                    if (poll_tf.get("state") or {}).get("switchState") != "loading":
                        break
                st_after_tf = poll_tf.get("state") or {}
                list_after_tf = (await c.get(f"{BASE}/api/hmi/maps", headers=h)).json()
                item_b_cleared = next((m for m in list_after_tf.get("items") or [] if m.get("name") == "loc3d-b"), {})
                # 12d: PUT 带新变换 + reload=True 直接触发异步 3D 重载
                tf_shifted2 = {"txMm": 300.0, "tyMm": -120.0, "yawRad": 0.1}
                save_tf_now = await c.put(
                    f"{BASE}/api/hmi/maps/loc3d-b",
                    headers=h,
                    json={"data": edited_2d_only, "map2dFromLocalization": tf_shifted2, "reload": True},
                )
                save_tf_now_body = save_tf_now.json()
                poll_tf2 = {}
                for _ in range(30):
                    await asyncio.sleep(0.06)
                    poll_tf2 = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                    if (poll_tf2.get("state") or {}).get("switchState") != "loading":
                        break
                st_after_tf2 = poll_tf2.get("state") or {}
                check(
                    "L12.3D编辑不改变换仅重载2D，改平移/旋转后自动触发感知3D异步重载并正确清除待重载标记",
                    save_2d_res.status_code == 200
                    and save_2d_body.get("transformChanged") is False
                    and save_2d_body.get("needsLoc3dReload") is False
                    and save_2d_body.get("reloaded") is True
                    and int(st_after_2d.get("mapEpoch") or 0) == epoch_before_edit
                    and save_tf_later.status_code == 200
                    and save_tf_later_body.get("transformChanged") is True
                    and save_tf_later_body.get("needsLoc3dReload") is True
                    and item_b_pending.get("needsLoc3dReload") is True
                    and auto_3d_act.status_code == 200
                    and auto_3d_body.get("status") == "loading"
                    and auto_3d_body.get("accepted") is True
                    and auto_3d_body.get("sameMap") is True
                    and write_while_loading.status_code == 409
                    and write_while_loading.json().get("error") == "loc3d_switch_in_progress"
                    and st_after_tf.get("switchState") == "succeeded"
                    and int(st_after_tf.get("mapEpoch") or 0) > epoch_before_edit
                    and item_b_cleared.get("needsLoc3dReload") is False
                    and save_tf_now.status_code == 200
                    and (save_tf_now_body.get("activation") or {}).get("status") == "loading"
                    and int(st_after_tf2.get("mapEpoch") or 0) > int(st_after_tf.get("mapEpoch") or 0),
                    f"2d={save_2d_body} tf_later={save_tf_later_body} auto3d={auto_3d_body} wr={write_while_loading.status_code} st1={st_after_tf} cleared={item_b_cleared.get('needsLoc3dReload')} now={save_tf_now_body.get('activation')} st2={st_after_tf2}",
                )

                # L13: 异常态与边界收敛：3D 重载失败保留待重载、available=False 保存后旧 switch_id 不误清、跨图切换与切 2D 清理待重载
                tf_l13_a = {"txMm": 350.0, "tyMm": -100.0, "yawRad": 0.15}
                await c.put(
                    f"{BASE}/api/hmi/maps/loc3d-b",
                    headers=h,
                    json={"data": edited_2d_only, "map2dFromLocalization": tf_l13_a, "reload": False},
                )
                # 注入加载失败 -> 触发重载失败后 needsLoc3dReload 必须保留
                await c.post(f"{MOCK}/api/debug/loc3d", json={"fail_error": "reload pcd failed", "delay_ms": 60})
                await c.post(f"{BASE}/api/hmi/maps/loc3d-b/activate", headers=h)
                for _ in range(25):
                    await asyncio.sleep(0.05)
                    p_fail = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                    if (p_fail.get("state") or {}).get("switchState") != "loading":
                        break
                list_after_fail = (await c.get(f"{BASE}/api/hmi/maps", headers=h)).json()
                b_after_fail = next((m for m in list_after_fail.get("items") or [] if m.get("name") == "loc3d-b"), {})
                # 恢复正常并模拟 available=False 时保存新变换 -> 恢复 available 后轮询旧 switch_id 不得误清
                await c.post(f"{MOCK}/api/debug/loc3d", json={"reset": True, "available": False, "delay_ms": 60})
                tf_l13_b = {"txMm": 400.0, "tyMm": -80.0, "yawRad": 0.2}
                await c.put(
                    f"{BASE}/api/hmi/maps/loc3d-b",
                    headers=h,
                    json={"data": edited_2d_only, "map2dFromLocalization": tf_l13_b, "reload": False},
                )
                await c.post(f"{MOCK}/api/debug/loc3d", json={"available": True})
                await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)
                list_after_reavail = (await c.get(f"{BASE}/api/hmi/maps", headers=h)).json()
                b_after_reavail = next((m for m in list_after_reavail.get("items") or [] if m.get("name") == "loc3d-b"), {})
                # 跨图切换到 loc3d-a 成功后，旧图 loc3d-b 的待重载标记自动清除
                await c.post(f"{BASE}/api/hmi/maps/loc3d-a/activate", headers=h)
                for _ in range(30):
                    await asyncio.sleep(0.06)
                    p_sw = (await c.get(f"{BASE}/api/hmi/maps/localization-state?refresh=1", headers=h)).json()
                    if (p_sw.get("state") or {}).get("switchState") != "loading":
                        break
                list_after_sw = (await c.get(f"{BASE}/api/hmi/maps", headers=h)).json()
                b_after_sw = next((m for m in list_after_sw.get("items") or [] if m.get("name") == "loc3d-b"), {})
                # 再改一次 loc3d-a 变换后切 2D 模式 -> 待重载标记清除
                doc_a = (await c.get(f"{BASE}/api/hmi/maps/loc3d-a", headers=h)).json()
                await c.put(
                    f"{BASE}/api/hmi/maps/loc3d-a",
                    headers=h,
                    json={"data": doc_a["data"], "map2dFromLocalization": {"txMm": 50.0, "tyMm": 50.0, "yawRad": 0.05}, "reload": False},
                )
                await c.put(f"{BASE}/api/hmi/maps/mode", headers=h, json={"mode": "2d"})
                await c.put(f"{BASE}/api/hmi/maps/mode", headers=h, json={"mode": "3d"})
                list_after_mode = (await c.get(f"{BASE}/api/hmi/maps", headers=h)).json()
                a_after_mode = next((m for m in list_after_mode.get("items") or [] if m.get("name") == "loc3d-a"), {})
                check(
                    "L13.3D重载失败保留待重载、离线恢复旧switch_id不误清、跨图切换与切2D正确清理待重载",
                    b_after_fail.get("needsLoc3dReload") is True
                    and b_after_reavail.get("needsLoc3dReload") is True
                    and b_after_sw.get("needsLoc3dReload") is False
                    and a_after_mode.get("needsLoc3dReload") is False,
                    f"fail={b_after_fail.get('needsLoc3dReload')} reavail={b_after_reavail.get('needsLoc3dReload')} sw={b_after_sw.get('needsLoc3dReload')} mode={a_after_mode.get('needsLoc3dReload')}",
                )
        finally:
            await c.post(f"{MOCK}/api/debug/loc3d", json={"reset": True})
            await c.post(f"{MOCK}/api/control/stop", json={})
            await c.post(f"{MOCK}/api/control/idle", json={})
            await c.post(f"{MOCK}/api/debug/state", json={"mode": "Idle", "substatus": "Idle", "vel": [0, 0, 0]})
            await c.put(f"{BASE}/api/hmi/maps/mode", headers=h, json={"mode": "2d"})
            await c.post(f"{BASE}/api/hmi/maps/{orig_active}/activate", headers=h)
            # 清理临时测试目录中生成的文件，避免污染后续 E2E 卡片数
            map_dir_str = str(listed.get("dir") or "")
            if map_dir_str.startswith("/tmp/"):
                import shutil

                stale = Path(map_dir_str) / "save-as-busy-test.json"
                if stale.is_file():
                    stale.unlink()
                for aid in ("loc3d-a", "loc3d-b"):
                    pdir = Path(map_dir_str) / aid
                    if pdir.is_dir():
                        shutil.rmtree(pdir, ignore_errors=True)


async def main() -> int:
    run_unit_tests()
    if "--unit-only" not in sys.argv:
        await run_live_tests()
    fails = [n for n, ok in RESULTS if not ok]
    print(
        f"[HMI-MAPS] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
        + (f"，失败: {fails}" if fails else "，全部通过 ====="),
        flush=True,
    )
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
