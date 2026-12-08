"""读取 Traverse 单文件建图状态里的定位身份。"""
import json
import math
import struct
from pathlib import Path

from ..errors import MappingError

_PROFILE = "traverse.mapping-state.v1"
_TOPIC = "/state/records"


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _positive_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _georeference_ok(value) -> bool:
    if not isinstance(value, dict):
        return False
    if value.get("status") not in {"unavailable", "diagnostic", "valid"}:
        return False
    origin = value.get("local_enu_origin")
    matrix = value.get("T_earth_map")
    if not isinstance(origin, list) or len(origin) != 3 or not all(_finite(item) for item in origin):
        return False
    if not isinstance(matrix, list) or len(matrix) != 16 or not all(_finite(item) for item in matrix):
        return False
    return True


def _text(data: bytes, offset: int) -> tuple[str, int]:
    if offset + 4 > len(data):
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录被截断")
    size = struct.unpack_from("<I", data, offset)[0]
    offset += 4
    if offset + size > len(data):
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录被截断")
    return data[offset:offset + size].decode("utf-8"), offset + size


def _walk(data: bytes, channels: dict[int, str]) -> bytes | None:
    offset = 0
    while offset + 9 <= len(data):
        opcode = data[offset]
        size = struct.unpack_from("<Q", data, offset + 1)[0]
        body = data[offset + 9:offset + 9 + size]
        offset += 9 + size
        if len(body) != size:
            raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录被截断")
        if opcode == 0x01:
            profile, _pos = _text(body, 0)
            if profile != _PROFILE:
                raise MappingError("MAPPING_RESULT_INVALID", "建图状态不是 Traverse 单文件格式")
        elif opcode == 0x04:
            if len(body) < 4:
                raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录被截断")
            channel_id = struct.unpack_from("<H", body, 0)[0]
            topic, _pos = _text(body, 4)
            channels[channel_id] = topic
        elif opcode == 0x05:
            if len(body) < 2 + 4 + 8 + 8:
                raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录被截断")
            channel_id = struct.unpack_from("<H", body, 0)[0]
            if channels.get(channel_id) != _TOPIC:
                raise MappingError("MAPPING_RESULT_INVALID", "建图状态缺少地图身份")
            return body[22:]
        elif opcode == 0x06:
            pos = 8 + 8 + 8 + 4
            compression, pos = _text(body, pos)
            compressed_size = struct.unpack_from("<Q", body, pos)[0]
            payload = body[pos + 8:pos + 8 + compressed_size]
            if compression not in ("", "none"):
                raise MappingError("MAPPING_RESULT_INVALID", "建图状态使用了不支持的压缩")
            found = _walk(payload, channels)
            if found is not None:
                return found
        elif opcode == 0x0F:
            break
    return None


def read_traverse_localization(path: Path) -> dict:
    # 不走 mcap 包：它在导入时加载 lz4，车上的 Python 3.14 会因此崩溃。
    # 当前引擎写出的状态块没有压缩。
    raw = path.read_bytes()
    if not raw.startswith(b"\x89MCAP0\r\n"):
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态不是 MCAP")
    payload = _walk(raw[8:-8] if raw.endswith(b"\x89MCAP0\r\n") else raw[8:], {})
    if payload is None:
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态是空的")
    try:
        record = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态身份不是 JSON") from exc
    value = record.get("value") if isinstance(record, dict) else None
    if not isinstance(record, dict) or record.get("kind") != "object" or record.get("section") != "metadata.json" or not isinstance(value, dict):
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态缺少地图身份")
    localization = {
        "format_version": value.get("format_version"),
        "map_id": value.get("map_id"),
        "version": value.get("version"),
        "coordinate_frame": value.get("coordinate_frame"),
    }
    if localization["format_version"] != 13 or not isinstance(localization["map_id"], str) or not localization["map_id"]:
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态身份无效")
    if not _positive_int(localization["version"]) or localization["coordinate_frame"] != "map":
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态身份无效")
    georeference = value.get("georeference")
    if georeference is not None:
        if not _georeference_ok(georeference):
            raise MappingError("MAPPING_RESULT_INVALID", "建图状态地理配准无效")
        localization["georeference"] = georeference
    return localization


def write_traverse_state(path: Path, localization: dict) -> None:
    from mcap.writer import CompressionType, Writer

    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {"kind": "object", "section": "metadata.json", "value": localization},
        ensure_ascii=False,
    ).encode("utf-8")
    with path.open("wb") as handle:
        writer = Writer(handle, compression=CompressionType.NONE)
        writer.start(profile=_PROFILE)
        schema_id = writer.register_schema(name="json", encoding="json", data=b"")
        channel_id = writer.register_channel(topic=_TOPIC, message_encoding="json", schema_id=schema_id)
        writer.add_message(channel_id, log_time=1, data=payload, publish_time=1)
        writer.finish()
