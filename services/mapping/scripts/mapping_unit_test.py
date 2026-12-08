#!/usr/bin/env python3
"""建图服务单元测试。不需要引擎、Bridge 或 core。

用法（services/mapping 目录下）：.venv/bin/python scripts/mapping_unit_test.py
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.assets.umcl import is_umcl_json_map
from app.feed.convert import convert_laser_scan
from app.geom import from_universal_ticks, identity, to_universal_ticks
from app.ingest.online_stream import OnlineStream
from app.ingest.ros1_codec import decode_with_rosbags, encode_laser_scan, encode_odometry
from app.preview.compositor import compose_occupancy
from app.preview.png import decode_gray8, encode_gray8, occupancy_gray
from app.robot.urdf import load_urdf, transform

RESULTS = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append(cond)
    print(f"[MAP-UNIT] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


def test_time() -> None:
    stamp = 1_700_000_000_123_456_789
    ticks = to_universal_ticks(stamp)
    back = from_universal_ticks(ticks)
    check("时间换算往返误差小于 100 纳秒", abs(back - stamp) < 100, f"{back - stamp}")


def test_scan() -> None:
    decoded = {
        "header": {"stamp": {"sec": 10, "nsec": 0}, "frame_id": "front_laser_link"},
        "angle_min": 0.0,
        "angle_increment": 0.0,
        "time_increment": 0.0,
        "range_min": 0.1,
        "range_max": 10.0,
        "ranges": [float("nan"), float("inf"), 0.01, 2.0],
    }
    message, dropped = convert_laser_scan(decoded, "front-laser", identity(), 1, "forkai", 0)
    points = message["timed_point_cloud_data"]["point_data"]
    check("无效点被丢弃", dropped == 3 and len(points) == 1, f"dropped={dropped} points={len(points)}")
    check("有效点落在 x 轴", abs(points[0]["position"]["x"] - 2.0) < 1e-6)
    close = dict(decoded)
    close["ranges"] = [2.0, 2.01]
    message, dropped = convert_laser_scan(close, "front-laser", identity(), 1, "forkai", 0)
    points = message["timed_point_cloud_data"]["point_data"]
    check("相邻有效点都送给引擎", dropped == 0 and len(points) == 2, f"dropped={dropped} points={len(points)}")


def test_urdf() -> None:
    model = load_urdf(ROOT / "config" / "robot.urdf")
    front = transform(model, "base_link", "front_laser_link")
    check("前激光外参 x 约 1.2 米", abs(front["translation"]["x"] - 1.2) < 1e-6)
    model["joints"][0]["type"] = "revolute"
    try:
        transform(model, "base_link", "front_laser_link")
        check("非固定关节被拒绝", False)
    except Exception as exc:
        check("非固定关节被拒绝", "MAPPING_CALIBRATION_MISSING" in str(getattr(exc, "code", "")))


def test_umcl() -> None:
    good = {"Header": "umcl-map", "MapRes": 0.05, "MinPose": "0 0", "MaxPose": "1 1", "NumPoints": 1, "ObsPoints": [[0, 0]]}
    check("合法 UMCL", is_umcl_json_map(good))
    bad = dict(good)
    bad["NumPoints"] = 2
    check("点数不符的 UMCL 被拒绝", not is_umcl_json_map(bad))
    check("空对象不是 UMCL", not is_umcl_json_map({}))


def test_rosbags() -> None:
    scan = encode_laser_scan({
        "sec": 3, "nsec": 250, "frame_id": "front_laser_link",
        "angle_min": -1.0, "angle_max": 1.0, "angle_increment": 0.5, "time_increment": 0.0,
        "range_min": 0.05, "range_max": 30.0, "ranges": [1.5, 2.5],
    })
    decoded = decode_with_rosbags("sensor_msgs/LaserScan", scan)
    check("rosbags 能解激光", decoded["header"]["frame_id"] == "front_laser_link" and abs(decoded["ranges"][1] - 2.5) < 1e-5)
    odom = encode_odometry({
        "sec": 4, "nsec": 0, "frame_id": "odom", "child_frame_id": "base_link",
        "position": {"x": 1.25, "y": 0.0, "z": 0.0},
        "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
    })
    parsed = decode_with_rosbags("nav_msgs/Odometry", odom)
    check("rosbags 能解里程计", parsed["child_frame_id"] == "base_link" and abs(parsed["pose"]["pose"]["position"]["x"] - 1.25) < 1e-6)


def test_queue() -> None:
    stream = OnlineStream(["/front/scan"])
    stream.arm()
    for index in range(1000):
        stream.push("/front/scan", index + 1, "front_laser_link", {}, 1)
    before = stream.stats["rejected"]
    stream.push("/front/scan", 1001, "front_laser_link", {}, 1)
    check("超过 1000 条被拒绝", stream.stats["rejected"] == before + 1)
    stream.queue[0]["queued_at"] -= 3
    stream._drop_expired()
    check("超过 2 秒的数据被丢弃", stream.stats["rejected"] >= before + 2)
    try:
        stream.push("/front/scan", 1, "front_laser_link", {}, 1)
        check("时间回退会停止", False)
    except Exception:
        check("时间回退会停止", stream.stop_reason == "input_invalid")


def test_silence_follows_socket() -> None:
    stalled = OnlineStream(["/front/scan"])
    stalled.arm()
    stalled._started -= 3
    stalled._input_seen["/front/scan"] -= 3
    stalled.push("/front/scan", 1, "front_laser_link", {}, 1)
    stalled.poll_silence()
    check("送进队列不会掩盖静默", stalled.stop_reason == "input_stalled")
    fresh = OnlineStream(["/front/scan"])
    fresh.arm()
    fresh._started -= 3
    fresh._input_seen["/front/scan"] -= 3
    fresh.note_seen("/front/scan")
    fresh.poll_silence()
    check("收包回调会刷新静默", fresh.stop_reason is None)


def test_pose_queue() -> None:
    from app.engine.cartographer_client import _trajectory_options_payload

    payload = _trajectory_options_payload({"trajectory_builder_2d": {}})
    duration = payload["trajectory_builder_2d_options"]["pose_extrapolator_options"]["constant_velocity"]["pose_queue_duration"]
    check("外推队列与引擎 lua 的 0.001 秒一致", duration == 0.001, str(duration))


def test_png() -> None:
    raw = bytes([0, 10, 255, 40])
    blob = encode_gray8(2, 2, raw)
    width, height, pixels = decode_gray8(blob)
    check("PNG 往返", (width, height, pixels) == (2, 2, raw))
    gray = list(occupancy_gray([-1, 0, 50, 100]))
    check("空闲为白、占据为黑、未知为灰", gray == [205, 255, 127, 0], str(gray))


def test_compose() -> None:
    def cells(width: int, height: int, occupied: tuple[int, int]) -> bytes:
        raw = bytearray(width * height * 2)
        index = (occupied[1] * width + occupied[0]) * 2
        raw[index] = 0
        raw[index + 1] = 255
        return bytes(raw)

    pose = identity()
    other = identity()
    other["translation"] = {"x": 1.0, "y": 0.0, "z": 0.0}
    grid = compose_occupancy([
        {"pose": pose, "texture": {"width": 4, "height": 4, "resolution": 0.05, "slicePose": identity(), "cells": cells(4, 4, (1, 1))}},
        {"pose": other, "texture": {"width": 4, "height": 4, "resolution": 0.05, "slicePose": identity(), "cells": cells(4, 4, (2, 2))}},
    ])
    occupied = sum(1 for cell in grid["cells"] if cell >= 0)
    check("两张子图能拼出占据栅格", grid["width"] > 0 and grid["height"] > 0 and occupied > 0, f"occupied={occupied}")
    from app.geom import identity as rigid_identity
    raw = bytearray(2 * 2 * 2)
    raw[0] = 0
    raw[1] = 255
    aligned = compose_occupancy([{
        "pose": rigid_identity(),
        "texture": {
            "width": 2, "height": 2, "resolution": 1.0, "slicePose": rigid_identity(), "cells": bytes(raw),
        },
    }])
    hits = [index for index, cell in enumerate(aligned["cells"]) if cell >= 0]
    check("纹理有一个占据格", len(hits) == 1, str(hits))
    index = hits[0]
    column = index % aligned["width"]
    image_row = index // aligned["width"]
    resolution = aligned["resolution"]
    center_x = aligned["origin"]["x"] + (column + 0.5) * resolution
    center_y = aligned["origin"]["y"] + (aligned["height"] - image_row - 0.5) * resolution
    check("占据格和激光点的 Y 同向", abs(center_x + 0.5) < 1e-6 and abs(center_y + 0.5) < 1e-6, f"{center_x},{center_y}")


def test_plan2d() -> None:
    from app.incremental.plan2d import json_pose_to_state, plan_sha256, transform_incremental_map
    state = json_pose_to_state({"xMm": 1000, "yMm": 0, "yawRad": 0}, {"txMm": 0, "tyMm": 0, "yawRad": 0})
    check("毫米位姿换成米", abs(state["x"] - 1) < 1e-9 and state["y"] == 0)
    umcl = {"Header": "umcl-map", "MapRes": 0.05, "MinPose": "0 0", "MaxPose": "1 1", "NumPoints": 1, "ObsPoints": [[0, 0]]}
    moved = transform_incremental_map(umcl, {"txMm": 10, "tyMm": 0, "yawRad": 0})
    check("增量地图按毫米平移", moved["ObsPoints"][0][0] == 10)
    check("计划哈希稳定", len(plan_sha256([], state, None)) == 64)


def test_demo_codecs() -> None:
    from app.assets.map_store import umcl_preview_png
    from app.assets.zip_export import export_zip
    from app.ingest.livox import imu_vector, pack_custom
    from app.ingest.ros1_codec import decode, decode_livox_custom, encode_imu, encode_livox_custom
    import importlib.util
    import tempfile
    encoded = encode_livox_custom({
        "sec": 1, "nsec": 2, "frame_id": "lidar", "timebase": 3, "lidar_id": 1,
        "points": [{"offset_time": 4, "x": 1.5, "y": -2.0, "z": 0.3, "reflectivity": 9, "tag": 2, "line": 3}],
    })
    parsed = decode_livox_custom(encoded)
    check("CustomMsg 往返", parsed["header"]["frame_id"] == "lidar" and abs(parsed["points"][0]["x"] - 1.5) < 1e-5 and parsed["points"][0]["line"] == 3)
    packed = pack_custom(parsed)
    check("Livox 打包每点 24 字节", len(packed) == 24)
    imu = encode_imu({
        "sec": 1, "nsec": 0, "frame_id": "imu",
        "angular_velocity": {"x": 0.0, "y": 0.0, "z": 0.2},
        "linear_acceleration": {"x": 0.0, "y": 0.0, "z": 1.0},
    })
    vector = imu_vector(decode("sensor_msgs/Imu", imu), 9.80665)
    check("Imu 往返并换算加速度", abs(vector[2] - 9.80665) < 1e-6 and abs(vector[5] - 0.2) < 1e-6)
    spec = importlib.util.spec_from_file_location("fake_scene3d", ROOT / "devtools" / "fake_scene3d.py")
    scene = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scene)
    hit = scene.scan_2d({"x": 5.0, "y": 8.0, "yaw": 0.0}, {"x": 0.0, "y": 0.0, "yaw": 0.0}, [0.0])
    check("水平射线打到东墙", abs(hit[0] - 25.0) < 0.05, str(hit[0]))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "project.json").write_text(json.dumps({
            "representations": [{"role": "engine-state", "kind": "engine-state", "path": "map_project"}],
        }), encoding="utf-8")
        folder = root / "map_project"
        folder.mkdir()
        (folder / "current").write_text("v001\n", encoding="utf-8")
        names = __import__("zipfile").ZipFile(__import__("io").BytesIO(export_zip(root))).namelist()
        check("目录产物写入 ZIP", "map_project/current" in names, str(names))
    preview = umcl_preview_png({
        "Header": "umcl-map", "MapRes": 0.05, "MinPose": "0 0", "MaxPose": "1000 0",
        "NumPoints": 2, "ObsPoints": [[0, 0], [1000, 0]],
    })
    _w, _h, pixels = decode_gray8(preview)
    check("UMCL 预览有占据像素", any(pixel == 0 for pixel in pixels) and any(pixel == 255 for pixel in pixels))


def test_traverse_pointcloud_and_definition() -> None:
    import tempfile
    from app.engine.proto_loader import load_proto
    from app.engine.traverse_client import TraverseClient
    from app.engine.traverse_definition import build_session_definition, calibration_snapshot
    from app.ingest.livox import to_sensor_message
    root = ROOT / "devtools" / "vehicle-traverse-proto"
    with tempfile.TemporaryDirectory() as tmp:
        cache = Path(tmp) / "gen"
        pb2, _grpc = load_proto(root, cache, "traverse/engine/v1/traverse_engine.proto", "traverse.engine.v1.traverse_engine_pb2")
        client = TraverseClient.__new__(TraverseClient)
        client.pb2 = pb2
        client._sequence = 0
        raw = b'{"schemaId":"robospace.mapping.lidar-inertial-3d"}'
        _body, sha = profile_bytes_from(raw)
        urdf = Path(tmp) / "robot.urdf"
        urdf.write_text("""<robot name="r">
          <link name="base_link"/>
          <link name="front_up_lidar_link"/>
          <joint name="lidar" type="fixed">
            <parent link="base_link"/><child link="front_up_lidar_link"/>
            <origin xyz="1.4 0 2.0" rpy="0 0 0"/>
          </joint>
        </robot>""", encoding="utf-8")
        calibration = calibration_snapshot(urdf, "base_link", [("lidar", "front_up_lidar_link")])
        definition = build_session_definition(
            mode="online", map_id="task", profile=raw, profile_sha=sha,
            lidar={"sensor_id": "lidar", "topic": "/lidar3d/front/points", "frame_id": "front_up_lidar_link"},
            imu={"sensor_id": "imu", "topic": "/lidar3d/front/imu", "frame_id": "front_up_lidar_link"},
            calibration=calibration,
        )
        request = pb2.ValidateSessionRequest()
        client._fill_definition(request.definition, definition)
        check("会话修订号是参数文件摘要", request.definition.profile_revision == sha and request.definition.configurations[0].sha256 == sha)
        check("地图变换是单位版本", request.definition.map_transform.version == 1 and request.definition.map_transform.map2d_from_localization.yaw_rad == 0)
        provenance = request.definition.robot_calibration.provenance
        check("标定档案修订号已填写", provenance.robot_profile_id == "forklift" and provenance.robot_profile_revision == "1" and len(provenance.urdf_sha256) == 64)
        check("雷达外参来自 URDF", abs(request.definition.robot_calibration.mounts[0].base_from_sensor.translation.x - 1.4) < 1e-6)
        cloud = to_sensor_message({
            "header": {"frame_id": "front_up_lidar_link", "stamp": {"sec": 1, "nsec": 0}},
            "height": 1, "width": 1,
            "fields": [{"name": "x", "offset": 0, "datatype": 7, "count": 1}],
            "is_bigendian": False, "point_step": 4, "row_step": 4, "data": b"\x00\x00\x80?", "is_dense": True,
        }, 5, "lidar", 1.0, "/lidar3d/front/points")
        batch = pb2.AddSensorDataBatchRequest()
        client._fill_sensor(batch.sensor_data.add(), cloud)
        sent = batch.sensor_data[0]
        check("PointCloud2 原样进入点云载荷", sent.point_cloud.frame_id == "front_up_lidar_link" and sent.point_cloud.fields[0].name == "x" and sent.point_cloud.data == b"\x00\x00\x80?")
        imu = to_sensor_message({
            "header": {"frame_id": "front_lidar_imu_link", "stamp": {"sec": 1, "nsec": 0}},
            "orientation": {"x": 0, "y": 0, "z": 0, "w": 1},
            "orientation_covariance": [-1, 0, 0, 0, 0, 0, 0, 0, 0],
            "angular_velocity": {"x": 0, "y": 0, "z": 0.2},
            "linear_acceleration": {"x": 0, "y": 0, "z": 9.8},
        }, 6, "imu", 1.0, "/lidar3d/front/imu")
        client._fill_sensor(batch.sensor_data.add(), imu)
        check("IMU 倍率 1 且姿态无效", abs(batch.sensor_data[1].imu.linear_acceleration.z - 9.8) < 1e-6 and batch.sensor_data[1].imu.orientation_valid is False)


def profile_bytes_from(raw: bytes) -> tuple[bytes, str]:
    import hashlib
    return raw, hashlib.sha256(raw).hexdigest()


def test_stage_3d_keeps_navigation_json() -> None:
    import tempfile
    from app.session.traverse_session import TraverseSession
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        workspace = root / "engine"
        nav = workspace / "results" / "navigation_map_2d"
        nav.mkdir(parents=True)
        (nav / "map_2d.json").write_text('{"Header":"umcl-map3"}', encoding="utf-8")
        (nav / "occupancy.pgm").write_bytes(b"P5\n1 1\n255\n\x00")
        (nav / "occupancy.json").write_text("{}", encoding="utf-8")
        (workspace / "results").mkdir(exist_ok=True)
        (workspace / "results" / "global.pcd").write_bytes(b"pcd")
        from app.assets.traverse_state import write_traverse_state
        write_traverse_state(workspace / "results" / "mapping_state.mcap", {
            "format_version": 13, "map_id": "map-test", "version": 1, "coordinate_frame": "map",
        })
        old = workspace / "results" / "map_project"
        old.mkdir()
        (old / "current").write_text("v001\n", encoding="utf-8")
        staging = root / "staging"
        staging.mkdir()
        TraverseSession._stage_results(None, workspace, staging, [
            {"relative_path": "results/navigation_map_2d/map_2d.json", "role": 3},
            {"relative_path": "results/navigation_map_2d/occupancy.pgm", "role": 3},
            {"relative_path": "results/navigation_map_2d/occupancy.json", "role": 3},
            {"relative_path": "results/global.pcd", "role": 2},
            {"relative_path": "results/map_project", "role": 1},
            {"relative_path": "results/mapping_state.mcap", "role": 1},
        ])
        check("二维图没有被占据栅格覆盖", (staging / "map_2d.json").read_text(encoding="utf-8").startswith("{"))
        check("点云和单文件状态都在", (staging / "global.pcd").read_bytes() == b"pcd" and (staging / "mapping_state.mcap").is_file() and not (staging / "map_project").exists())


def test_commit_3d_reads_state_identity() -> None:
    import tempfile
    from app.assets.map_store import MapStore
    from app.assets.traverse_state import read_traverse_localization, write_traverse_state
    from app.engine.traverse_client import TraverseClient
    from app.errors import MappingError
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        staging = root / "staging"
        staging.mkdir()
        (staging / "map_2d.json").write_text(json.dumps({
            "Header": "umcl-map", "MapRes": 0.05, "MinPose": "0 0", "MaxPose": "0 0",
            "NumPoints": 1, "ObsPoints": [[0, 0]],
        }), encoding="utf-8")
        (staging / "global.pcd").write_bytes(b"pcd")
        write_traverse_state(staging / "mapping_state.mcap", {
            "format_version": 13, "map_id": "151-profile-validation", "version": 1, "coordinate_frame": "map",
            "extra": "drop-me",
        })
        identity = read_traverse_localization(staging / "mapping_state.mcap")
        check("定位身份只保留合同字段", identity == {
            "format_version": 13, "map_id": "151-profile-validation", "version": 1, "coordinate_frame": "map",
        })
        store = MapStore(root / "maps")
        project_id = store.commit_3d(
            {"id": "task", "name": "新地图", "snapshot": {}}, staging, "ws://127.0.0.1:8765", "fork-01",
        )
        project = json.loads((root / "maps" / project_id / "project.json").read_text(encoding="utf-8"))
        check("三维工程是 schema 2", project["schemaVersion"] == 2 and project["localization"]["map_id"] == "151-profile-validation")
        check("状态文件按原样保存", (root / "maps" / project_id / "mapping_state.mcap").read_bytes() == (staging / "mapping_state.mcap").read_bytes())
        document = store.editor_document(project_id)
        edited = json.loads(json.dumps(document["map"]))
        edited["ObsPoints"] = [[0, 0], [1000, 0]]
        edited["NumPoints"] = 2
        edited["MaxPose"] = "1000 0"
        saved = store.commit_edit(project_id, "改过的三维图", edited, document["map2dFromLocalization"], [])
        child = root / "maps" / saved["projectId"]
        parent_dir = root / "maps" / project_id
        same_state = (child / "mapping_state.mcap").read_bytes() == (parent_dir / "mapping_state.mcap").read_bytes()
        same_cloud = (child / "global.pcd").read_bytes() == (parent_dir / "global.pcd").read_bytes()
        child_project = json.loads((child / "project.json").read_text(encoding="utf-8"))
        child_map = json.loads((child / "map_2d.json").read_text(encoding="utf-8"))
        check("编辑三维图不改状态和点云", same_state and same_cloud and child_project["localization"] == project["localization"])
        check("编辑只更新导航图", child_map["NumPoints"] == 2 and child_project["schemaVersion"] == 2)
    client = TraverseClient.__new__(TraverseClient)
    client.uses_session_definition = True

    class Version:
        def __init__(self, minor):
            self.major = 1
            self.minor = minor

    class Info:
        def __init__(self, minor):
            self.protocol_version = Version(minor)
            self.modes = ["online"]
            self.incremental_objectives = []

    client.assert_compatible(Info(9), "online", None)
    try:
        client.assert_compatible(Info(7), "online", None)
        check("协议 1.7 被拒绝", False)
    except MappingError:
        check("协议 1.7 被拒绝", True)


def test_traverse_time_order() -> None:
    from app.feed.traverse_feed import take_ready
    pending = [
        {"stamp_ns": 180_000_000, "imu": {"x": 1}},
        {"stamp_ns": 100_000_000, "imu": {"x": 1}},
        {"stamp_ns": 90_000_000, "point_cloud": {"data": b"a"}},
        {"stamp_ns": 250_000_000, "imu": {"x": 1}},
    ]
    ready = take_ready(pending, 300_000_000)
    check("迟到点云排在同时段 IMU 前面", [item["stamp_ns"] for item in ready] == [90_000_000, 100_000_000])
    check("未过保留窗的数据继续等待", [item["stamp_ns"] for item in pending] == [180_000_000, 250_000_000])
    rest = take_ready(pending, 250_000_000, flush_all=True)
    check("结束时按时间送出剩余数据", [item["stamp_ns"] for item in rest] == [180_000_000, 250_000_000])


def test_edit_revision() -> None:
    import tempfile
    from app.assets.map_store import MapStore
    from app.assets.umcl_objects import normalize_umcl, validate_revision
    base = {
        "Header": "umcl-map", "MapRes": 0.05, "MinPose": "0 0", "MaxPose": "1000 0",
        "NumPoints": 2, "ObsPoints": [[0, 0], [1000, 0]],
        "Objs": {
            "PathPoint": [
                {"name": "p1", "pose": "0 0 0", "connections": [{"name": "p2", "type": 1, "x1": 10, "y1": 1, "x2": 20, "y2": 2}]},
                {"name": "p2", "pose": "1000 0 90"},
            ],
            "LaserIgnoreZone": [{"name": "ignore", "pose": "50 50 0", "points": "0 0 100 100"}],
        },
    }
    cleaned = normalize_umcl(base)
    conn = cleaned["Objs"]["PathPoint"][0]["connections"][0]
    check("路径连接保留控制点", conn["x1"] == 10 and conn["y2"] == 2, str(conn))
    try:
        validate_revision(cleaned, 0.0, 0.4)
        check("有功能区时拒绝任意角度", False)
    except Exception as exc:
        check("有功能区时拒绝任意角度", "90°" in str(exc), str(exc))
    validate_revision(cleaned, 0.0, 1.5707963267948966)
    check("有功能区时允许 90 度", True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        parent = root / "parent"
        parent.mkdir()
        (parent / "map.json").write_text(json.dumps(base), encoding="utf-8")
        (parent / "mapping_state.mcap").write_bytes(b"parent-state")
        (parent / "project.json").write_text(json.dumps({
            "schemaVersion": 1, "projectId": "parent", "name": "原始",
            "representations": [
                {"role": "navigation-map-2d", "kind": "localization-map-2d", "path": "map.json"},
                {"role": "engine-state", "kind": "engine-state", "path": "mapping_state.mcap"},
            ],
            "map2dFromLocalization": {"txMm": 0, "tyMm": 0, "yawRad": 0},
        }), encoding="utf-8")
        before_map = (parent / "map.json").read_bytes()
        before_state = (parent / "mapping_state.mcap").read_bytes()
        store = MapStore(root)
        saved = store.commit_edit("parent", "原始", base, {"txMm": 0, "tyMm": 0, "yawRad": 1.5707963267948966}, [{"kind": "edit"}])
        child = root / saved["projectId"]
        check("父地图文件未改", (parent / "map.json").read_bytes() == before_map and (parent / "mapping_state.mcap").read_bytes() == before_state)
        check("新版本状态与父文件相同", (child / "mapping_state.mcap").read_bytes() == before_state)
        edited = json.loads((child / "map.json").read_text(encoding="utf-8"))
        check("新版本含路径连接", edited["Objs"]["PathPoint"][0]["connections"][0]["x1"] == 10)
        project = json.loads((child / "project.json").read_text(encoding="utf-8"))
        check("新版本不覆盖工程编号", project["projectId"] == saved["projectId"] and "editedFrom" not in project)


def main() -> int:
    test_time()
    test_scan()
    test_urdf()
    test_umcl()
    test_rosbags()
    test_queue()
    test_silence_follows_socket()
    test_pose_queue()
    test_png()
    test_compose()
    test_plan2d()
    test_demo_codecs()
    test_traverse_pointcloud_and_definition()
    test_stage_3d_keeps_navigation_json()
    test_commit_3d_reads_state_identity()
    test_traverse_time_order()
    test_edit_revision()
    failed = RESULTS.count(False)
    print(f"[MAP-UNIT] {len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
