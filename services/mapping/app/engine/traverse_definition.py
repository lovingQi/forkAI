"""把建图参数和 URDF 收成 Traverse SessionDefinition 用的字典。"""
import hashlib
from pathlib import Path

from ..errors import MappingError
from ..robot.urdf import load_urdf, transform


def profile_bytes(path: Path) -> tuple[bytes, str]:
    if not path.is_file():
        raise MappingError("MAPPING_INPUT_INVALID", "缺少 mapping_profile.json")
    raw = path.read_bytes()
    if not raw:
        raise MappingError("MAPPING_INPUT_INVALID", "mapping_profile.json 是空的")
    return raw, hashlib.sha256(raw).hexdigest()


def calibration_snapshot(urdf_path: Path, base_frame: str, mounts: list[tuple[str, str]]) -> dict:
    if not urdf_path.is_file():
        raise MappingError("MAPPING_CALIBRATION_MISSING", "缺少建图用 URDF")
    model = load_urdf(urdf_path)
    filled = []
    for sensor_id, frame in mounts:
        filled.append({
            "sensor_id": sensor_id,
            "frame_id": frame,
            "base_from_sensor": transform(model, base_frame, frame),
        })
    tracking = next((sensor_id for sensor_id, _frame in mounts if sensor_id == "imu"), mounts[0][0])
    return {
        "schema_version": 1,
        "base_frame": base_frame,
        "tracking_sensor_id": tracking,
        "mounts": filled,
        "provenance": {
            "source": "robospace-urdf",
            # 引擎在 schema 1 下要求这两项非空，缺了会误报成外参未覆盖传感器。
            "robot_profile_id": "forklift",
            "robot_profile_revision": "1",
            "urdf_sha256": model["sha256"],
            "resolver_version": "robospace-urdf-fixed-v1",
        },
    }


def build_session_definition(
    *,
    mode: str,
    map_id: str,
    profile: bytes,
    profile_sha: str,
    lidar: dict,
    imu: dict,
    calibration: dict,
) -> dict:
    return {
        "client_id": "forkai",
        "pipeline": "lidar-inertial-3d",
        "mode": mode,
        "profile_revision": profile_sha,
        "map_id": map_id,
        "expected_sensors": [
            {
                "sensor_id": lidar["sensor_id"],
                "topic": lidar["topic"],
                "type": "SENSOR_TYPE_POINT_CLOUD",
                "frame_id": lidar["frame_id"],
            },
            {
                "sensor_id": imu["sensor_id"],
                "topic": imu["topic"],
                "type": "SENSOR_TYPE_IMU",
                "frame_id": imu["frame_id"],
            },
        ],
        "configurations": [{
            "name": "mapping_profile.json",
            "media_type": "application/json",
            "contents": profile,
            "sha256": profile_sha,
        }],
        "map_transform": {
            "version": 1,
            "map2d_from_localization": {"tx_mm": 0.0, "ty_mm": 0.0, "yaw_rad": 0.0},
        },
        "robot_calibration": calibration,
    }
