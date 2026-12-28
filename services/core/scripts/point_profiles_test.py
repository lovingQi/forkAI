#!/usr/bin/env python3
"""地图点位取/放货工艺配置旁路存储、校验、伸叉量程与 HMI API 单元测试（全离线）。

用法（在 services/core 目录下）：
    .venv/bin/python scripts/point_profiles_test.py
"""
import json
import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.api import routes_hmi  # noqa: E402
from app.config import load_config  # noqa: E402
from app.hmi.maps import VehicleMapService  # noqa: E402
from app.hmi.point_profiles import (  # noqa: E402
    PointProfileError,
    PointProfileStore,
    canonical_map_key,
    resolve_active_map_entry,
    validate_point_profiles,
)
from app.hmi.store import HmiStore  # noqa: E402
from app.jarvis.fork_limits import resolve_fork_extend_limits  # noqa: E402
from app.session.manager import SessionManager  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(f"[point-profiles] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


def expect_err(fn, expected_code: str) -> tuple[bool, str]:
    try:
        fn()
        return False, "expected error but succeeded"
    except PointProfileError as exc:
        return exc.code == expected_code, f"code={exc.code} msg={exc.message}"


class _DummyFlowEngine:
    def __init__(self, busy: bool = False):
        self._busy = busy

    def is_busy(self) -> bool:
        return self._busy


class _DummyJarvis:
    async def get_state(self):
        return {"map_name": "warehouse.json", "mode": "Idle", "alarm": "normal"}

    def invalidate_map_cache(self):
        pass


def main() -> int:
    # 1. canonical_map_key 2D/3D 统一规范
    check(
        "1.2D/3D地图键规范化",
        canonical_map_key("warehouse.json") == "warehouse.json"
        and canonical_map_key("site_a/project.json") == "site_a/project.json"
        and canonical_map_key("__3d_map_2d__site_a.json") == "site_a/project.json",
    )

    # 2. 合法盲叉/栈板识别/放货校验（含前置点必填、大小写对齐与未启用点位裁剪）
    valid_pts = ["p1", "p1_pre", "p4", "p4_pre", "p5", "p5_pre"]
    cleaned = validate_point_profiles(
        {
            "P4": {
                "pick": {
                    "enabled": True,
                    "mode": "blind",
                    "approach_point": "P4_PRE",
                    "entry_height": 95,
                    "post_lift_height": 180,
                },
                "place": {"enabled": False},
            },
            "p5": {
                "pick": {
                    "enabled": True,
                    "mode": "vision",
                    "approach_point": "p5_pre",
                    "observe_height": 110,
                    "entry_height": 95,
                    "post_lift_height": 175,
                }
            },
            "p1": {
                "place": {
                    "enabled": True,
                    "approach_point": "p1_pre",
                    "pre_drop_height": 180,
                    "drop_height": 95,
                }
            },
            "ignored_disabled": {
                "pick": {"enabled": False},
                "place": {"enabled": False},
            },
        },
        valid_point_names=valid_pts,
    )
    check(
        "2.合法点位工艺校验与大小写对齐",
        set(cleaned.keys()) == {"p4", "p5", "p1"}
        and cleaned["p4"]["pick"]["approach_point"] == "p4_pre"
        and cleaned["p4"]["pick"]["extend_pos"] is None
        and cleaned["p5"]["pick"]["approach_point"] == "p5_pre"
        and cleaned["p5"]["pick"]["observe_height"] == 110
        and cleaned["p1"]["place"]["approach_point"] == "p1_pre"
        and cleaned["p1"]["place"]["pre_drop_height"] == 180
        and cleaned["p1"]["place"]["drop_height"] == 95,
        f"cleaned={cleaned}",
    )

    # 3. 异常拦截矩阵
    err_cases = [
        (
            "盲叉缺前置点",
            lambda: validate_point_profiles(
                {"p4": {"pick": {"enabled": True, "mode": "blind", "entry_height": 95, "post_lift_height": 180}}},
                valid_point_names=valid_pts,
            ),
            "missing_approach_point",
        ),
        (
            "盲叉前置点等于自身",
            lambda: validate_point_profiles(
                {"p4": {"pick": {"enabled": True, "mode": "blind", "approach_point": "p4", "entry_height": 95, "post_lift_height": 180}}},
                valid_point_names=valid_pts,
            ),
            "invalid_approach_point",
        ),
        (
            "栈板识别缺前置点",
            lambda: validate_point_profiles(
                {"p5": {"pick": {"enabled": True, "mode": "vision", "observe_height": 110, "entry_height": 95, "post_lift_height": 180}}},
                valid_point_names=valid_pts,
            ),
            "missing_approach_point",
        ),
        (
            "栈板识别缺观察高度",
            lambda: validate_point_profiles(
                {"p5": {"pick": {"enabled": True, "mode": "vision", "approach_point": "p5_pre", "entry_height": 95, "post_lift_height": 180}}},
                valid_point_names=valid_pts,
            ),
            "missing_observe_height",
        ),
        (
            "抬升高度低于入叉高度",
            lambda: validate_point_profiles(
                {"p4": {"pick": {"enabled": True, "mode": "blind", "approach_point": "p4_pre", "entry_height": 150, "post_lift_height": 120}}},
                valid_point_names=valid_pts,
            ),
            "invalid_height_order",
        ),
        (
            "放货缺前置点",
            lambda: validate_point_profiles(
                {"p1": {"place": {"enabled": True, "pre_drop_height": 180, "drop_height": 95}}},
                valid_point_names=valid_pts,
            ),
            "missing_approach_point",
        ),
        (
            "放货前置点等于自身",
            lambda: validate_point_profiles(
                {"p1": {"place": {"enabled": True, "approach_point": "p1", "pre_drop_height": 180, "drop_height": 95}}},
                valid_point_names=valid_pts,
            ),
            "invalid_approach_point",
        ),
        (
            "放货缺放货前对位高度",
            lambda: validate_point_profiles(
                {"p1": {"place": {"enabled": True, "approach_point": "p1_pre", "drop_height": 95}}},
                valid_point_names=valid_pts,
            ),
            "missing_pre_drop_height",
        ),
        (
            "放货前对位高度低于放货高度",
            lambda: validate_point_profiles(
                {"p1": {"place": {"enabled": True, "approach_point": "p1_pre", "pre_drop_height": 80, "drop_height": 95}}},
                valid_point_names=valid_pts,
            ),
            "invalid_height_order",
        ),
        (
            "引用不存在点位",
            lambda: validate_point_profiles(
                {"ghost": {"place": {"enabled": True, "approach_point": "p1_pre", "pre_drop_height": 180, "drop_height": 95}}},
                valid_point_names=valid_pts,
            ),
            "point_not_found",
        ),
        (
            "别名与其他正式点位名冲突",
            lambda: validate_point_profiles(
                {"p1": {"aliases": ["p4"]}},
                valid_point_names=valid_pts,
            ),
            "alias_conflict",
        ),
        (
            "不同点位别名冲突（含去尾部点字）",
            lambda: validate_point_profiles(
                {
                    "p1": {"aliases": ["叉车区一号库位点"]},
                    "p4": {"aliases": ["叉车区一号库位"]},
                },
                valid_point_names=valid_pts,
            ),
            "alias_conflict",
        ),
    ]
    for title, fn, code in err_cases:
        ok, detail = expect_err(fn, code)
        check(f"3.{title}", ok, detail)

    # 4. resolve_fork_extend_limits 优先采用车端实时标定 fork_max_dis
    cfg = load_config()
    lo1, hi1 = resolve_fork_extend_limits(cfg, {"fork_max_dis": 780})
    lo2, hi2 = resolve_fork_extend_limits(cfg, {"fork_max_dis": 520})
    lo3, hi3 = resolve_fork_extend_limits(cfg, {})
    check(
        "4.伸叉量程优先采用车端标定fork_max_dis",
        (lo1, hi1) == (0, 780) and (lo2, hi2) == (0, 520) and (lo3, hi3) == (0, 640),
        f"got={(hi1, hi2, hi3)}",
    )

    # 5. PointProfileStore 持久化、复制与 HTTP API（含另存为跟随复制）
    with tempfile.TemporaryDirectory(prefix="forkai-pprof-test-") as td:
        root = Path(td)
        map_dir = root / "maps"
        map_dir.mkdir()
        sample_map = {
            "Header": "UMCL",
            "MapRes": 50,
            "ObsPoints": [[0, 0]],
            "Objs": {
                "PathPoint": [
                    {"name": "p1_pre", "pose": "-1000 0 0"},
                    {"name": "p1", "pose": "0 0 0"},
                    {"name": "p4_pre", "pose": "1000 0 0"},
                    {"name": "p4", "pose": "2000 0 0"},
                ]
            },
        }
        (map_dir / "warehouse.json").write_text(json.dumps(sample_map), encoding="utf-8")
        (map_dir / "map.json").write_text(json.dumps({"name": "warehouse.json"}), encoding="utf-8")

        cfg["maps"] = {"jarvisMapDir": str(map_dir), "backupKeep": 5, "pointProfilesDir": str(root / "profiles")}
        cfg.setdefault("console", {})["dataDir"] = str(root / "hmi")
        vmaps = VehicleMapService(cfg)
        pstore = PointProfileStore(cfg=cfg)
        sessions = SessionManager(cfg)
        hmi_store = HmiStore(cfg)

        app = FastAPI()
        app.include_router(routes_hmi.router)
        app.state.cfg = cfg
        app.state.sessions = sessions
        app.state.hmi_store = hmi_store
        app.state.vehicle_maps = vmaps
        app.state.point_profiles = pstore
        app.state.flow_engine = _DummyFlowEngine(False)
        app.state.jarvis = _DummyJarvis()

        tok = sessions.pair_local()["pairToken"]
        headers = {"Authorization": f"Bearer {tok}"}
        client = TestClient(app)

        r_empty = client.get("/api/hmi/maps/warehouse.json/point-profiles", headers=headers)
        check("5a.初始读取空点位工艺配置", r_empty.status_code == 200 and r_empty.json().get("points") == {})

        r_put = client.put(
            "/api/hmi/maps/warehouse.json/point-profiles",
            headers=headers,
            json={
                "points": {
                    "p4": {
                        "pick": {
                            "enabled": True,
                            "mode": "blind",
                            "approach_point": "p4_pre",
                            "entry_height": 95,
                            "post_lift_height": 180,
                        }
                    },
                    "p1": {
                        "aliases": ["叉车区一号库位点", "一号库位"],
                        "place": {
                            "enabled": True,
                            "approach_point": "p1_pre",
                            "pre_drop_height": 180,
                            "drop_height": 95,
                        }
                    },
                    "p1_pre": {
                        "aliases": ["一号前置"]
                    },
                }
            },
        )
        check("5b.保存点位工艺配置成功", r_put.status_code == 200 and "p4" in r_put.json().get("points", {}), r_put.text)

        r_active = client.get("/api/hmi/active-point-profiles", headers=headers)
        check(
            "5b-2.读取当前激活地图点位工艺配置成功",
            r_active.status_code == 200
            and r_active.json().get("mapName") == "warehouse.json"
            and "p4" in r_active.json().get("points", {})
            and "p1" in r_active.json().get("points", {}),
            r_active.text,
        )

        # 验证车端原始地图文件完全未被写入任何 forkAI 私有字段
        raw_map_after = json.loads((map_dir / "warehouse.json").read_text(encoding="utf-8"))
        check("5c.车端原地图JSON零侵入", raw_map_after == sample_map)

        # 另存为新地图自动继承源地图点位工艺配置
        r_save_as = client.post(
            "/api/hmi/maps",
            headers=headers,
            json={"name": "warehouse-copy.json", "data": sample_map, "sourceMap": "warehouse.json"},
        )
        r_copy_prof = client.get("/api/hmi/maps/warehouse-copy.json/point-profiles", headers=headers)
        check(
            "5d.另存为地图自动继承点位工艺配置",
            r_save_as.status_code == 200
            and r_copy_prof.status_code == 200
            and "p4" in r_copy_prof.json().get("points", {})
            and "p1" in r_copy_prof.json().get("points", {}),
            r_copy_prof.text,
        )

        # 任务流执行中禁止修改当前激活地图的点位工艺配置
        app.state.flow_engine = _DummyFlowEngine(True)
        r_busy = client.put(
            "/api/hmi/maps/warehouse.json/point-profiles",
            headers=headers,
            json={"points": {}},
        )
        check("5e.任务流运行中拦截激活地图点位工艺修改", r_busy.status_code == 409)

        # resolve_active_map_entry 解析
        check(
            "5f.resolve_active_map_entry解析当前激活地图",
            resolve_active_map_entry(vmaps, "") == "warehouse.json"
            and resolve_active_map_entry(vmaps, "warehouse") == "warehouse.json",
        )
        aliases_loaded = pstore.get_aliases("warehouse.json")
        check(
            "5g.纯别名点位与工艺点位别名持久化读取",
            aliases_loaded.get("p1") == ["叉车区一号库位点", "一号库位"]
            and aliases_loaded.get("p1_pre") == ["一号前置"],
            f"aliases={aliases_loaded}",
        )

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n[point-profiles] 总结：{passed}/{len(RESULTS)} 通过", flush=True)
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
