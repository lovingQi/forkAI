"""读取 Traverse 单文件建图状态里的定位身份。"""
import json
import math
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


def read_traverse_localization(path: Path) -> dict:
    from mcap.stream_reader import StreamReader

    # 实车 MCAP 的消息 schema id 为 0，按索引遍历会漏掉记录。按记录顺序读第一条。
    channels: dict[int, str] = {}
    header_ok = False
    record = None
    with path.open("rb") as handle:
        for item in StreamReader(handle).records:
            kind = type(item).__name__
            if kind == "Header":
                if item.profile != _PROFILE:
                    raise MappingError("MAPPING_RESULT_INVALID", "建图状态不是 Traverse 单文件格式")
                header_ok = True
            elif kind == "Channel":
                channels[item.id] = item.topic
            elif kind == "Message":
                if not header_ok or channels.get(item.channel_id) != _TOPIC:
                    raise MappingError("MAPPING_RESULT_INVALID", "建图状态缺少地图身份")
                try:
                    record = json.loads(bytes(item.data))
                except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                    raise MappingError("MAPPING_RESULT_INVALID", "建图状态身份不是 JSON") from exc
                break
    if record is None:
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态是空的")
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
    from mcap.writer import Writer

    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {"kind": "object", "section": "metadata.json", "value": localization},
        ensure_ascii=False,
    ).encode("utf-8")
    with path.open("wb") as handle:
        writer = Writer(handle)
        writer.start(profile=_PROFILE)
        schema_id = writer.register_schema(name="json", encoding="json", data=b"")
        channel_id = writer.register_channel(topic=_TOPIC, message_encoding="json", schema_id=schema_id)
        writer.add_message(channel_id, log_time=1, data=payload, publish_time=1)
        writer.finish()
