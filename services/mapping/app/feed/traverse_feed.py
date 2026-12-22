"""在线 3D：订阅雷达和 IMU，按批发给 Traverse。"""
import time

from ..errors import MappingError
from ..ingest.foxglove_client import FoxgloveClient
from ..ingest.livox import to_sensor_message
from ..ingest.observe import _channel_for
from ..ingest.ros1_codec import decode

_MAX_BATCH = 128
_MAX_BATCH_BYTES = 8 * 1024 * 1024
# 点云头时间是扫描起点，会比同时到达的 IMU 早约一个扫描周期。引擎要求全局时间不回退。
_HOLD_NS = 200_000_000
_FLUSH_INTERVAL_SEC = 0.1
_STATS_INTERVAL_SEC = 0.5
_MAX_QUEUE_MESSAGES = 1000
_MAX_QUEUE_BYTES = 32 * 1024 * 1024


def _stamp_ns(decoded: dict) -> int:
    stamp = decoded["header"]["stamp"]
    return int(stamp["sec"]) * 1_000_000_000 + int(stamp.get("nsec") or 0)


def take_ready(pending: list[dict], newest_ns: int, *, flush_all: bool = False) -> list[dict]:
    if flush_all:
        ready = pending[:]
        pending.clear()
    else:
        cutoff = newest_ns - _HOLD_NS
        ready = [item for item in pending if item["stamp_ns"] <= cutoff]
        kept = [item for item in pending if item["stamp_ns"] > cutoff]
        pending.clear()
        pending.extend(kept)
    ready.sort(key=lambda item: (item["stamp_ns"], 0 if item.get("imu") else 1))
    return ready


def _chunks(messages: list[dict]) -> list[list[dict]]:
    groups = []
    current: list[dict] = []
    size = 0
    for item in messages:
        cloud = item.get("point_cloud") or {}
        item_size = len(cloud.get("data") or item.get("data") or b"")
        if current and (len(current) >= _MAX_BATCH or size + item_size > _MAX_BATCH_BYTES):
            groups.append(current)
            current = []
            size = 0
        current.append(item)
        size += item_size
    if current:
        groups.append(current)
    return groups


async def run_online_traverse(url: str, inputs: dict, client, scale: float, on_stats, stopped) -> str:
    lidar_topic = inputs["lidar"]["topic"]
    imu_topic = inputs["imu"]["topic"]
    specs = ({"topic": lidar_topic, "kind": "lidar", "sensorId": inputs["lidar"].get("sensorId") or "lidar"},
             {"topic": imu_topic, "kind": "imu", "sensorId": inputs["imu"].get("sensorId") or "imu"})
    fox = FoxgloveClient(
        url,
        max_message_bytes=16 * 1024 * 1024,
        max_queue_messages=_MAX_QUEUE_MESSAGES,
        max_queue_bytes=_MAX_QUEUE_BYTES,
    )
    await fox.connect(timeout=10)
    try:
        deadline_spins = 0
        while deadline_spins < 50 and any(_channel_for(fox, spec) is None for spec in specs):
            if stopped():
                return "stopped"
            await fox.next_message(0.2)
            deadline_spins += 1
        missing = [spec["topic"] for spec in specs if _channel_for(fox, spec) is None]
        if missing:
            raise MappingError("MAPPING_INPUT_INVALID", "缺少话题：" + "、".join(missing))
        await fox.subscribe([int(_channel_for(fox, spec)["id"]) for spec in specs])
        pending: list[dict] = []
        sequence = 0
        received = submitted = rejected = 0
        newest = 0
        last_log_ns = 0
        last: dict[str, int] = {}
        last_flush_at = time.monotonic()
        last_stats_at = 0.0

        def report_stats(force: bool = False) -> None:
            nonlocal last_stats_at
            now = time.monotonic()
            if force or now - last_stats_at >= _STATS_INTERVAL_SEC:
                last_stats_at = now
                on_stats(received, submitted, rejected)

        async def submit(flush_all: bool) -> None:
            nonlocal sequence, submitted, last_flush_at, last_log_ns
            ready = take_ready(pending, newest, flush_all=flush_all)
            if not ready:
                if flush_all:
                    last_flush_at = time.monotonic()
                return
            for item in ready:
                # 引擎要求会话级 log_time_ns 单调不回退；publish_time_ns 仍保留原始传感器时间。
                if item["log_time_ns"] < last_log_ns:
                    item["log_time_ns"] = last_log_ns
                else:
                    last_log_ns = item["log_time_ns"]
            for chunk in _chunks(ready):
                sequence += 1
                await client.add_batch(sequence, chunk)
                submitted += len(chunk)
            last_flush_at = time.monotonic()

        while not stopped():
            event = await fox.next_message(0.3)
            if stopped():
                await submit(True)
                report_stats(True)
                return "stopped"
            if event is None:
                if pending and time.monotonic() - last_flush_at >= _FLUSH_INTERVAL_SEC:
                    await submit(False)
                    report_stats()
                continue
            if event.get("kind") == "closed":
                await submit(True)
                report_stats(True)
                reason = event.get("reason")
                return "input_queue_limit" if reason == "input_queue_limit" else "bridge_disconnected"
            if event.get("kind") != "data":
                continue
            channel = fox.channels.get(event["channelId"])
            if not channel:
                continue
            spec = next((item for item in specs if item["topic"] == channel.get("topic")), None)
            if spec is None:
                continue
            decoded = decode(channel.get("schemaName") or "", event["payload"])
            stamp = _stamp_ns(decoded)
            topic = spec["topic"]
            if stamp <= 0:
                rejected += 1
                report_stats()
                continue
            if topic in last and stamp < last[topic]:
                raise MappingError("MAPPING_INPUT_INVALID", f"{topic} 时间回退")
            last[topic] = stamp
            message = to_sensor_message(decoded, stamp, spec["sensorId"], scale, spec["topic"])
            if message is None:
                rejected += 1
                report_stats()
                continue
            received += 1
            newest = max(newest, stamp)
            pending.append(message)
            # 对齐 RoboSpace：按点云帧（10 Hz）、批大小上限或 100 ms 节拍批量提交，不逐条 IMU 发 RPC。
            if (
                spec["kind"] == "lidar"
                or len(pending) >= _MAX_BATCH
                or time.monotonic() - last_flush_at >= _FLUSH_INTERVAL_SEC
            ):
                await submit(False)
            report_stats()
        await submit(True)
        report_stats(True)
        return "stopped"
    finally:
        await fox.close()
