"""车端参数增强（中文词典、文件级参数目录树/Patch/JSON编辑、备份恢复与重启门控）离线单元测试。

无外部服务前置依赖，使用临时目录模拟 /usr/local/urobot/params。
"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.console.params_service import ParamsService  # noqa: E402
from app.console.store import ConsoleStore  # noqa: E402


class FakeJarvis:
    def __init__(self):
        self.moving = False
        self.params = {
            "avoid": {
                "clearance_front_min": {"default": 400, "desc": "", "desc_zh": "", "name": "", "name_zh": "", "ranges": [], "type": "int"},
                "clearance_front_max": {"default": 500, "desc": "", "desc_zh": "", "name": "", "name_zh": "", "ranges": [], "type": "int"},
                "clearance_side_max": {"default": 300, "desc": "", "desc_zh": "", "name": "", "name_zh": "", "ranges": [], "type": "int"},
            },
            "robot": {
                "size_width": {"default": 1096, "desc": "", "desc_zh": "", "name": "", "name_zh": "", "ranges": [], "type": "int"},
                "size_length": {"default": 2346, "desc": "", "desc_zh": "", "name": "", "name_zh": "", "ranges": [], "type": "int"},
                "speed_trans_max": {"default": 1500, "desc": "", "desc_zh": "", "name": "", "name_zh": "", "ranges": [], "type": "int"},
            },
            "laser1": {
                "pos_x": {"default": 1654, "desc": "", "desc_zh": "", "name": "", "name_zh": "", "ranges": [], "type": "int"},
            },
            "nav": {
                "limit_run_linear_max_vel": {"default": 1500, "desc": "", "desc_zh": "", "name": "", "name_zh": "", "ranges": [], "type": "int"},
            },
        }
        self.posted = []

    async def get_params(self):
        return {"params": self.params}

    async def post_config(self, payload):
        self.posted.append(payload)
        for sec, items in payload.items():
            for k, v in items.items():
                if sec in self.params and k in self.params[sec]:
                    self.params[sec][k]["default"] = v
        return {"succeed": True}

    async def get_state(self):
        return {"mode": "Running" if self.moving else "Idle", "vel": "200,0" if self.moving else "0,0"}


class FakeSessions:
    def __init__(self, site=True):
        self.site = site

    def has_site(self, client_id):
        return self.site and client_id == "c1"


class FakeFlowEngine:
    def __init__(self, state="idle"):
        self._state = state

    def status(self):
        return {"state": self._state}


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


async def run():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        params_dir = tmp_path / "urobot_params"
        data_dir = tmp_path / "console_data"

        # 构造贴合真车的目录结构
        write_json(params_dir / "params.json", {"robot": {"robot_sub_type": "R1500"}, "flttask": {"params_path": "service/flttask.json"}})
        write_json(params_dir / "service/flttask.json", {
            "common": {"PalletHeight": 120, "loadheight": 200},
            "follow": {"maxVel": 1000, "maxVelLoad": 900, "useMpc": True},
            "get_pallet": {"extra_dis": 270, "pallet_width": 1200, "single_baffle_mode": True},
            "fork_area": {"shortdis": 950},
        })
        write_json(params_dir / "service/fltobs.json", {"enable_avoid": False, "safe_dis": 0.5, "detour_max_speed": 500})
        write_json(params_dir / "device/robot_adapter.json", {"R1500": {"fork_lift": {"forklift_minpos": 78, "forklift_maxpos": 1500}}})
        write_json(params_dir / "jarvis/robot.json", {
            "sensors": {"lasers_file": str(params_dir / "jarvis/sensors/lasers.json"), "lidars_file": str(params_dir / "jarvis/sensors/lidars.json")},
            "locator": {"locator3d_enable": True, "locator2d_enable": False, "odom_fusion_enable": True, "locator3d_start_delay_sec": 20, "locator3d_file": str(params_dir / "jarvis/locator/locator3d.json")},
        })
        write_json(params_dir / "jarvis/sensors/lasers.json", {
            "left": {"enable": True, "connection_hostname": "10.8.8.11", "x_m": 1.65, "y_m": 0.4, "yaw_deg": 45.0, "delta_yaw_deg": 0.0, "scan_start_angle": -135, "scan_end_angle": 120, "scan_min_range": 0.01, "scan_max_range": 40, "scan_inverted": False},
        })
        write_json(params_dir / "jarvis/sensors/lidars.json", {
            "front": {"enable": True, "ip": "10.8.8.10", "delta_yaw_deg": 1.6, "obstacle_enable": True},
            "obstacle": {"scan_max_height": 2.0, "scan_min_height": 0.05},
        })
        write_json(params_dir / "jarvis/locator/locator3d.json", {
            "lidar_model": "livox-mid360s",
            "ndt": {"fine_resolution_m": 1.0, "thread_count": 4},
            "localization": {"maximum_translation_correction_m": 1.5},
        })
        # 非白名单文件与屏蔽目录/备份文件
        write_json(params_dir / "routes/custom_scene.json", {"foo": 1})
        write_json(params_dir / "jarvis/localization/legacy.json", {"old": True})
        write_json(params_dir / "map/map.json", {"name": "demo"})
        (params_dir / "612").mkdir(parents=True, exist_ok=True)
        (params_dir / "612/libfake.so").write_bytes(b"\x7fELF")
        (params_dir / "params.json.bak").write_text("{}", encoding="utf-8")

        cfg = {
            "console": {
                "dataDir": str(data_dir),
                "params": {
                    "jarvisParamsRoot": str(params_dir),
                    "restartService": "nonexistent-test-urobot.service",
                    "editableSections": ["avoid", "robot", "laser", "laser1", "laser2", "laser_back", "midback_left", "midback_right"],
                    "backupKeep": 20,
                },
            }
        }
        jarvis = FakeJarvis()
        store = ConsoleStore(cfg)
        sessions = FakeSessions(site=True)
        flow_engine = FakeFlowEngine("idle")
        svc = ParamsService(cfg, jarvis, store, sessions, flow_engine=flow_engine)

        # 1. 真车缺失 name_zh 时词典自动补齐 & 白名单段可编辑 & 6 大快捷卡片绑定
        view = await svc.get_view()
        assert view["paramsRootAvailable"] is True
        assert view["robotSubType"] == "R1500"
        avoid_front = view["sections"]["avoid"]["items"]["clearance_front_max"]
        assert avoid_front["name_zh"] == "前方避障最大距离（外圈）"
        assert avoid_front["editable"] is True
        assert view["sections"]["laser1"]["items"]["pos_x"]["editable"] is True
        assert view["sections"]["nav"]["items"]["limit_run_linear_max_vel"]["editable"] is False
        cards = {c["id"]: c for c in view["quickCards"]}
        assert set(cards.keys()) == {"avoid", "vehicle", "laser", "pallet", "locator3d", "speed"}
        pallet_fields = {f["key"]: f for g in cards["pallet"]["groups"] for f in g["fields"]}
        assert pallet_fields["get_pallet.extra_dis"]["default"] == 270
        assert view["rosLasers"]["left"]["enable"] is True

        # 2. 目录树过滤屏蔽目录/备份文件 & 活跃引用标记
        tree = svc.list_file_tree()
        assert tree["available"] is True
        all_paths = []
        def walk(nodes):
            for n in nodes:
                if n["type"] == "file":
                    all_paths.append(n)
                else:
                    walk(n.get("children") or [])
        walk(tree["rosTree"])
        walk(tree["businessTree"])
        path_map = {n["path"]: n for n in all_paths}
        assert "jarvis/locator/locator3d.json" in path_map
        assert path_map["jarvis/locator/locator3d.json"]["activeRef"] is True
        assert path_map["jarvis/locator/locator3d.json"]["whitelist"] is True
        assert path_map["jarvis/localization/legacy.json"]["legacy"] is True
        assert "map/map.json" not in path_map
        assert "612/libfake.so" not in path_map
        assert "params.json.bak" not in path_map

        # 3. 路径穿越与屏蔽目录读取拒绝
        assert svc.read_file("../etc/passwd")["ok"] is False
        assert svc.read_file("map/map.json")["error"] == "blocked_path"
        assert svc.read_file("612/libfake.so")["error"] == "blocked_path"

        # 3B. 跨磁盘配置文件参数名/点路径/值检索与屏蔽目录隔离
        sr_key = svc.search_files("fine_resolution_m")
        assert sr_key["available"] is True and sr_key["total"] >= 1
        assert sr_key["items"][0]["path"] == "jarvis/locator/locator3d.json"
        assert sr_key["items"][0]["keyPath"] == "ndt.fine_resolution_m"
        assert sr_key["items"][0]["matchIn"] == "key"
        assert sr_key["items"][0]["line"] >= 1

        sr_dotted = svc.search_files("get_pallet.extra_dis")
        assert any(
            h["path"] == "service/flttask.json" and h["keyPath"] == "get_pallet.extra_dis"
            for h in sr_dotted["items"]
        )

        sr_val = svc.search_files("livox-mid360s")
        assert any(
            h["path"] == "jarvis/locator/locator3d.json" and h["matchIn"] == "value"
            for h in sr_val["items"]
        )

        # 屏蔽目录 map/ 与备份文件不应出现在检索结果中
        sr_blocked = svc.search_files("demo")
        assert all(not h["path"].startswith("map/") for h in sr_blocked["items"])
        assert svc.search_files("")["items"] == []

        # 4. patch_file 正常修改 + 校验 + SHA256 冲突 + 备份恢复
        detail = svc.read_file("service/flttask.json")
        assert detail["ok"] is True
        sha = detail["file"]["sha256"]

        bad_range = await svc.patch_file("c1", "service/flttask.json", {"get_pallet.extra_dis": 9999}, True, expected_sha256=sha)
        assert bad_range["ok"] is False and bad_range["status"] == 400

        ok_patch = await svc.patch_file("c1", "service/flttask.json", {"get_pallet.extra_dis": 310}, True, expected_sha256=sha)
        assert ok_patch["ok"] is True and ok_patch["restartRequired"] is True
        assert "service/flttask.json" in ok_patch["pendingRestart"]["targets"]

        conflict = await svc.patch_file("c1", "service/flttask.json", {"get_pallet.extra_dis": 320}, True, expected_sha256=sha)
        assert conflict["ok"] is False and conflict["status"] == 409 and conflict["error"] == "file_conflict"

        # 校验落盘内容
        updated = json.loads((params_dir / "service/flttask.json").read_text(encoding="utf-8"))
        assert updated["get_pallet"]["extra_dis"] == 310

        # 恢复备份
        restored = await svc.restore("c1", ok_patch["backupId"], True)
        assert restored["ok"] is True and restored["kind"] == "file"
        reverted = json.loads((params_dir / "service/flttask.json").read_text(encoding="utf-8"))
        assert reverted["get_pallet"]["extra_dis"] == 270

        # 5. 非白名单文件高级编辑门控 & JSON 校验
        ro_save = await svc.save_file("c1", "routes/custom_scene.json", '{"foo": 2}', True, unlock_advanced=False)
        assert ro_save["ok"] is False and ro_save["status"] == 403 and ro_save["error"] == "advanced_unlock_required"

        bad_json = await svc.save_file("c1", "routes/custom_scene.json", "{bad json", True, unlock_advanced=True)
        assert bad_json["ok"] is False and bad_json["error"] == "invalid_json"

        ok_save = await svc.save_file("c1", "routes/custom_scene.json", '{"foo": 2}', True, unlock_advanced=True)
        assert ok_save["ok"] is True
        assert json.loads((params_dir / "routes/custom_scene.json").read_text(encoding="utf-8"))["foo"] == 2

        # 6. 重启安全门控（无现场锁 / 无确认 / 运行任务流 / 车辆移动 / 开发机未安装服务）
        assert (await svc.restart_urobot("other", True))["status"] == 403
        assert (await svc.restart_urobot("c1", False))["status"] == 400
        flow_engine._state = "running"
        assert (await svc.restart_urobot("c1", True))["error"] == "flow_running"
        flow_engine._state = "idle"
        jarvis.moving = True
        assert (await svc.restart_urobot("c1", True))["error"] == "robot_moving"
        jarvis.moving = False
        unavail = await svc.restart_urobot("c1", True)
        assert unavail["ok"] is False and unavail["status"] == 501 and unavail["error"] == "restart_unavailable"

        print("ALL PASS: params_files_test.py")


if __name__ == "__main__":
    asyncio.run(run())
