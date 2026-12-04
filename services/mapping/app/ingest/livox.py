"""Livox CustomMsg 与 IMU 转成测试 proto 的传感器包。核对点 F 未关闭。"""
import struct


def pack_custom(decoded: dict) -> bytes:
    points = decoded.get("points") or []
    raw = bytearray(len(points) * 24)
    for index, point in enumerate(points):
        struct.pack_into(
            "<fffB3xIBB2x", raw, index * 24,
            float(point["x"]), float(point["y"]), float(point["z"]),
            int(point.get("reflectivity") or 0) & 0xFF,
            int(point.get("offset_time") or 0),
            int(point.get("line") or 0) & 0xFF,
            int(point.get("tag") or 0) & 0xFF,
        )
    return bytes(raw)


def imu_vector(decoded: dict, scale: float) -> list[float]:
    acc = decoded["linear_acceleration"]
    gyro = decoded["angular_velocity"]
    return [
        float(acc["x"]) * scale, float(acc["y"]) * scale, float(acc["z"]) * scale,
        float(gyro["x"]), float(gyro["y"]), float(gyro["z"]),
    ]


def _cloud_bytes(value) -> bytes:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    return bytes(value)


def to_sensor_message(decoded: dict, stamp_ns: int, sensor_id: str, scale: float, topic: str = "") -> dict | None:
    header = decoded.get("header") or {}
    frame = str(header.get("frame_id") or "").lstrip("/")
    common = {
        "sensor_id": sensor_id,
        "topic": topic,
        "stamp_ns": stamp_ns,
        "publish_time_ns": stamp_ns,
        "log_time_ns": stamp_ns,
    }
    if "fields" in decoded and "data" in decoded and "point_step" in decoded:
        data = _cloud_bytes(decoded["data"])
        width = int(decoded["width"])
        height = int(decoded["height"])
        point_step = int(decoded["point_step"])
        return {
            **common,
            "kind": "point_cloud",
            "point_step": point_step,
            "point_count": width * height,
            "data": data,
            "point_cloud": {
                "frame_id": frame,
                "height": height,
                "width": width,
                "fields": list(decoded["fields"]),
                "is_bigendian": bool(decoded.get("is_bigendian")),
                "point_step": point_step,
                "row_step": int(decoded["row_step"]),
                "data": data,
                "is_dense": bool(decoded.get("is_dense")),
            },
        }
    if "points" in decoded:
        data = pack_custom(decoded)
        return {
            **common,
            "kind": "point_cloud",
            "point_step": 24,
            "point_count": len(decoded["points"]),
            "data": data,
        }
    if "linear_acceleration" in decoded:
        acc = decoded["linear_acceleration"]
        gyro = decoded["angular_velocity"]
        orientation = decoded.get("orientation") or {}
        covariance = decoded.get("orientation_covariance") or []
        valid = not covariance or covariance[0] != -1
        return {
            **common,
            "kind": "imu",
            "point_step": 0,
            "point_count": 0,
            "data": struct.pack("<6d", *imu_vector(decoded, scale)),
            "imu": {
                "frame_id": frame,
                "angular_velocity": {"x": float(gyro["x"]), "y": float(gyro["y"]), "z": float(gyro["z"])},
                "linear_acceleration": {
                    "x": float(acc["x"]) * scale,
                    "y": float(acc["y"]) * scale,
                    "z": float(acc["z"]) * scale,
                },
                "orientation": {
                    "x": float(orientation.get("x") or 0),
                    "y": float(orientation.get("y") or 0),
                    "z": float(orientation.get("z") or 0),
                    "w": float(orientation.get("w") or 1),
                },
                "orientation_valid": valid,
            },
        }
    return None
