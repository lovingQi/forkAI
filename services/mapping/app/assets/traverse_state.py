"""读取并校验 Traverse 单文件建图状态（MCAP, profile=traverse.mapping-state.v1）。

不依赖 mcap 第三方库：它在导入时会加载 lz4，在车端 Python 3.14 环境下会崩溃。
使用 mmap + memoryview 零拷贝解析，支持大文件且限制内存占用；严格校验头/尾魔数、
Chunk CRC32、禁止 Chunk 嵌套与 Chunk 内控制记录、DataEnd/Footer 完整、通道白名单、
首条身份记录、11 个必需 section 与 complete 计数。
"""
from __future__ import annotations

import json
import math
import mmap
import struct
import zlib
from pathlib import Path

from ..errors import MappingError

_MAGIC = b"\x89MCAP0\r\n"
_PROFILE = "traverse.mapping-state.v1"
_TOPIC_RECORDS = "/state/records"
_ALLOWED_TOPICS = frozenset({_TOPIC_RECORDS, "/state/keyframes", "/state/local-grids"})
_ALLOWED_RECORD_KINDS = frozenset({"item", "configuration", "local-grid-metadata"})
MAX_STATE_FILE_BYTES = 2 * 1024 * 1024 * 1024
_MAX_RECORD_JSON_BYTES = 32 * 1024 * 1024

REQUIRED_SECTIONS = frozenset({
    "metadata.json",
    "runtime_configuration.json",
    "update_regions.json",
    "trajectories/metadata.json",
    "calibration.json",
    "graph/metadata.json",
    "graph/nodes.json",
    "graph/constraints.json",
    "graph/absolute_position_constraints.json",
    "graph/absolute_yaw_constraints.json",
    "configuration/metadata.json",
})


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _exact_int(value) -> bool:
    return type(value) is int


def _positive_int(value) -> bool:
    return _exact_int(value) and value >= 1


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


def is_valid_localization(value) -> bool:
    """校验 project.json.localization 合同字段（允许且仅允许协议字段）。"""
    if not isinstance(value, dict):
        return False
    allowed = {"format_version", "map_id", "version", "coordinate_frame", "georeference"}
    if set(value.keys()) - allowed:
        return False
    if not _exact_int(value.get("format_version")) or value.get("format_version") != 13:
        return False
    map_id = value.get("map_id")
    if not isinstance(map_id, str) or not map_id.strip():
        return False
    if not _positive_int(value.get("version")):
        return False
    if value.get("coordinate_frame") != "map":
        return False
    if "georeference" in value and not _georeference_ok(value["georeference"]):
        return False
    return True


def _extract_localization(record: object) -> dict:
    value = record.get("value") if isinstance(record, dict) else None
    if (
        not isinstance(record, dict)
        or record.get("kind") != "object"
        or record.get("section") != "metadata.json"
        or not isinstance(value, dict)
    ):
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态缺少地图身份")
    localization: dict = {
        "format_version": value.get("format_version"),
        "map_id": value.get("map_id"),
        "version": value.get("version"),
        "coordinate_frame": value.get("coordinate_frame"),
    }
    georeference = value.get("georeference")
    if georeference is not None:
        if not _georeference_ok(georeference):
            raise MappingError("MAPPING_RESULT_INVALID", "建图状态地理配准无效")
        localization["georeference"] = georeference
    if not is_valid_localization(localization):
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态身份无效")
    return localization


def _text(data: memoryview, offset: int) -> tuple[str, int]:
    if offset + 4 > len(data):
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录被截断")
    size = struct.unpack_from("<I", data, offset)[0]
    offset += 4
    if offset + size > len(data):
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录被截断")
    try:
        return bytes(data[offset:offset + size]).decode("utf-8"), offset + size
    except UnicodeDecodeError as exc:
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录编码无效") from exc


def _parse_json(payload: memoryview) -> dict:
    if len(payload) > _MAX_RECORD_JSON_BYTES:
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态单条记录体积超限")
    try:
        parsed = json.loads(bytes(payload))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录不是合法 JSON") from exc
    if not isinstance(parsed, dict):
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录不是 JSON 对象")
    return parsed


class _StateWalker:
    def __init__(self, validate_complete: bool):
        self.validate_complete = validate_complete
        self.header_seen = False
        self.data_end_seen = False
        self.footer_seen = False
        self.channels: dict[int, str] = {}
        self.identity: dict | None = None
        self.sections: set[str] = set()
        self.count = 0
        self.complete = False

    def walk(self, data: memoryview, *, in_chunk: bool = False) -> bool:
        offset = 0
        total = len(data)
        first_record = not in_chunk
        while offset < total:
            if offset + 9 > total:
                raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录被截断")
            opcode = data[offset]
            size = struct.unpack_from("<Q", data, offset + 1)[0]
            end = offset + 9 + size
            if end > total:
                raise MappingError("MAPPING_RESULT_INVALID", "建图状态记录被截断")
            rec_start = offset + 9
            offset = end
            with data[rec_start:end] as body:
                if first_record:
                    if opcode != 0x01:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态首条记录必须是 Header")
                    first_record = False

                if opcode == 0x01:  # Header
                    if in_chunk or self.header_seen:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态包含非法或重复 Header")
                    profile, pos = _text(body, 0)
                    _library, pos = _text(body, pos)
                    if pos != len(body):
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态 Header 长度无效")
                    if profile != _PROFILE:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态不是 Traverse 单文件格式")
                    self.header_seen = True
                elif opcode == 0x02:  # Footer
                    if in_chunk or not self.data_end_seen:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态包含位置非法的 Footer")
                    if len(body) != 20:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态 Footer 损坏")
                    if offset != total:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态 Footer 后存在多余字节")
                    self.footer_seen = True
                    return True
                elif opcode == 0x04:  # Channel
                    if len(body) < 4:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态通道记录被截断")
                    channel_id = struct.unpack_from("<H", body, 0)[0]
                    topic, _pos = _text(body, 4)
                    self.channels[channel_id] = topic
                elif opcode == 0x05:  # Message
                    if self.data_end_seen:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态在 DataEnd 后仍有消息")
                    if len(body) < 22:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态消息记录被截断")
                    channel_id = struct.unpack_from("<H", body, 0)[0]
                    topic = self.channels.get(channel_id)
                    with body[22:] as payload:
                        if self._on_message(topic, payload):
                            return True
                elif opcode == 0x06:  # Chunk
                    if in_chunk:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态不允许嵌套 Chunk")
                    if self.data_end_seen:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态在 DataEnd 后仍有 Chunk")
                    if len(body) < 28:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态 Chunk 头被截断")
                    uncompressed_size = struct.unpack_from("<Q", body, 16)[0]
                    uncompressed_crc = struct.unpack_from("<I", body, 24)[0]
                    compression, pos = _text(body, 28)
                    if pos + 8 > len(body):
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态 Chunk 长度被截断")
                    compressed_size = struct.unpack_from("<Q", body, pos)[0]
                    payload_start = pos + 8
                    payload_end = payload_start + compressed_size
                    if payload_end != len(body):
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态 Chunk 载荷长度不一致")
                    with body[payload_start:payload_end] as payload:
                        if compression not in ("", "none"):
                            raise MappingError("MAPPING_RESULT_INVALID", "建图状态使用了不支持的压缩")
                        if len(payload) != uncompressed_size:
                            raise MappingError("MAPPING_RESULT_INVALID", "建图状态 Chunk 解压尺寸不一致")
                        if uncompressed_crc != 0 and (zlib.crc32(payload) & 0xFFFFFFFF) != uncompressed_crc:
                            raise MappingError("MAPPING_RESULT_INVALID", "建图状态 Chunk CRC 校验失败")
                        if self.walk(payload, in_chunk=True):
                            return True
                elif opcode == 0x0F:  # DataEnd
                    if in_chunk or self.data_end_seen:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态包含非法或重复 DataEnd")
                    if len(body) != 4:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态 DataEnd 损坏")
                    self.data_end_seen = True
                    if not self.validate_complete:
                        return True
                # 其他索引/摘要记录（Schema/Summary/ChunkIndex 等）在 validate_complete 下继续走到 Footer。
        return False

    def _on_message(self, topic: str | None, payload: memoryview) -> bool:
        if self.validate_complete:
            if self.complete:
                raise MappingError("MAPPING_RESULT_INVALID", "建图状态在完成标记后仍有消息")
            if topic not in _ALLOWED_TOPICS:
                raise MappingError("MAPPING_RESULT_INVALID", "建图状态包含未知通道")
            if topic == _TOPIC_RECORDS:
                record = _parse_json(payload)
                kind = record.get("kind")
                if kind == "complete":
                    rec_count = record.get("records")
                    if not _exact_int(rec_count) or rec_count != self.count:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态完成计数不一致")
                    self.complete = True
                elif kind == "object":
                    section = record.get("section")
                    if not isinstance(section, str) or not section or section in self.sections:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态 section 缺失或重复")
                    self.sections.add(section)
                    if self.identity is None:
                        if not self.header_seen:
                            raise MappingError("MAPPING_RESULT_INVALID", "建图状态缺少文件头")
                        self.identity = _extract_localization(record)
                elif kind not in _ALLOWED_RECORD_KINDS:
                    raise MappingError("MAPPING_RESULT_INVALID", "建图状态包含未知记录类型")
                else:
                    if self.identity is None:
                        raise MappingError("MAPPING_RESULT_INVALID", "建图状态首条记录不是地图身份")
            else:
                if self.identity is None:
                    raise MappingError("MAPPING_RESULT_INVALID", "建图状态首条记录不是地图身份")
            self.count += 1
            return False

        # 快速模式：只读第一条状态消息提取定位身份
        if not self.header_seen or topic != _TOPIC_RECORDS:
            raise MappingError("MAPPING_RESULT_INVALID", "建图状态缺少地图身份")
        record = _parse_json(payload)
        self.identity = _extract_localization(record)
        return True


def read_traverse_localization(path: Path, *, validate_complete: bool = False) -> dict:
    try:
        st = path.stat()
    except OSError as exc:
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态文件无法读取") from exc
    if st.st_size < 16 or st.st_size > MAX_STATE_FILE_BYTES:
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态文件大小无效")
    with open(path, "rb") as handle:
        mm = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            with memoryview(mm) as view:
                if bytes(view[:8]) != _MAGIC:
                    raise MappingError("MAPPING_RESULT_INVALID", "建图状态不是 MCAP")
                has_tail = bytes(view[-8:]) == _MAGIC
                if validate_complete and not has_tail:
                    raise MappingError("MAPPING_RESULT_INVALID", "建图状态文件被截断")
                with (view[8:-8] if has_tail else view[8:]) as body:
                    walker = _StateWalker(validate_complete=validate_complete)
                    walker.walk(body)
        finally:
            mm.close()
    if not walker.header_seen or walker.identity is None:
        raise MappingError("MAPPING_RESULT_INVALID", "建图状态是空的")
    if validate_complete:
        if not walker.complete or not walker.data_end_seen or not walker.footer_seen:
            raise MappingError("MAPPING_RESULT_INVALID", "建图状态未完整写入")
        missing = sorted(REQUIRED_SECTIONS - walker.sections)
        if missing:
            raise MappingError("MAPPING_RESULT_INVALID", f"建图状态缺少必需节：{missing[0]}")
    return walker.identity


def _mcap_str(text: str) -> bytes:
    encoded = text.encode("utf-8")
    return struct.pack("<I", len(encoded)) + encoded


def _mcap_record(opcode: int, body: bytes) -> bytes:
    return struct.pack("<BQ", opcode, len(body)) + body


def write_traverse_state(path: Path, localization: dict) -> None:
    """写出可供完整校验通过的 Traverse MCAP 状态文件（仅用于测试与本地假引擎）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    parts: list[bytes] = [_MAGIC]
    # Header (0x01): profile + library
    parts.append(_mcap_record(0x01, _mcap_str(_PROFILE) + _mcap_str("forkai-test")))
    # Schema (0x03): id=1, name="json", encoding="json", data=b""
    parts.append(_mcap_record(0x03, struct.pack("<H", 1) + _mcap_str("json") + _mcap_str("json") + struct.pack("<I", 0)))
    # Channel (0x04): id=1, schema_id=1, topic="/state/records", message_encoding="json", metadata={}
    parts.append(_mcap_record(
        0x04,
        struct.pack("<HH", 1, 1) + _mcap_str(_TOPIC_RECORDS) + _mcap_str("json") + struct.pack("<I", 0),
    ))
    ordered_sections = [
        "metadata.json",
        "runtime_configuration.json",
        "update_regions.json",
        "trajectories/metadata.json",
        "calibration.json",
        "graph/metadata.json",
        "graph/nodes.json",
        "graph/constraints.json",
        "graph/absolute_position_constraints.json",
        "graph/absolute_yaw_constraints.json",
        "configuration/metadata.json",
    ]
    records: list[dict] = [
        {"kind": "object", "section": "metadata.json", "value": localization},
        *({"kind": "object", "section": sec, "value": {}} for sec in ordered_sections[1:]),
    ]
    records.append({"kind": "complete", "records": len(records)})
    for seq, rec in enumerate(records, start=1):
        payload = json.dumps(rec, ensure_ascii=False).encode("utf-8")
        # Message (0x05): channel_id(u16) + sequence(u32) + log_time(u64) + publish_time(u64) + data
        parts.append(_mcap_record(0x05, struct.pack("<HIQQ", 1, seq, seq, seq) + payload))
    # DataEnd (0x0F): data_section_crc(u32)=0
    parts.append(_mcap_record(0x0F, struct.pack("<I", 0)))
    # Footer (0x02): summary_start(u64)=0, summary_offset_start(u64)=0, summary_crc(u32)=0
    parts.append(_mcap_record(0x02, struct.pack("<QQI", 0, 0, 0)))
    parts.append(_MAGIC)
    path.write_bytes(b"".join(parts))
