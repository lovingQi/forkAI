"""Traverse gRPC 客户端。测试 proto 与车上 Traverse 2.8.2 proto 分开装配。"""
import json
from pathlib import Path

import grpc

from ..errors import MappingError
from .proto_loader import load_proto

_OPTIONS = [
    ("grpc.max_send_message_length", 64 * 1024 * 1024),
    ("grpc.max_receive_message_length", 64 * 1024 * 1024),
]


def _vec(message, value: dict) -> None:
    message.x = float(value["x"])
    message.y = float(value["y"])
    message.z = float(value["z"])


def _quat(message, value: dict) -> None:
    message.x = float(value["x"])
    message.y = float(value["y"])
    message.z = float(value["z"])
    message.w = float(value["w"])


def _rigid(message, value: dict) -> None:
    _vec(message.translation, value["translation"])
    _quat(message.rotation, value["rotation"])


def _read_rigid(message) -> dict:
    return {
        "translation": {
            "x": float(message.translation.x),
            "y": float(message.translation.y),
            "z": float(message.translation.z),
        },
        "rotation": {
            "x": float(message.rotation.x),
            "y": float(message.rotation.y),
            "z": float(message.rotation.z),
            "w": float(message.rotation.w),
        },
    }


class TraverseClient:
    def __init__(self, endpoint: str, proto_root: Path, cache_root: Path):
        self.pb2, self.grpc_mod = load_proto(proto_root, cache_root, "traverse/engine/v1/traverse_engine.proto", "traverse.engine.v1.traverse_engine_pb2")
        self.channel = grpc.aio.insecure_channel(endpoint, options=_OPTIONS)
        self.stub = self.grpc_mod.TraverseMappingServiceStub(self.channel)
        self.session_id = 0
        self._sequence = 0
        self.uses_session_definition = hasattr(self.pb2, "SessionDefinition")

    async def close(self) -> None:
        await self.channel.close()

    async def server_info(self):
        if self.uses_session_definition:
            return await self.stub.GetServerInfo(self.pb2.GetServerInfoRequest(), timeout=30)
        return await self.stub.GetServerInfo(self.pb2.Empty(), timeout=30)

    def assert_compatible(self, info, mode: str, objective: str | None) -> None:
        if self.uses_session_definition:
            version = info.protocol_version
            major, minor = int(version.major), int(version.minor)
            modes = set(info.modes)
            if major != 1 or minor != 9:
                raise MappingError("MAPPING_ENGINE_INCOMPATIBLE", "Traverse 协议版本不兼容")
            if mode == "online" and "online" not in modes:
                raise MappingError("MAPPING_ENGINE_INCOMPATIBLE", "引擎不支持在线 3D")
            if objective and objective not in set(info.incremental_objectives):
                raise MappingError("MAPPING_ENGINE_INCOMPATIBLE", "引擎不支持 3D 增量")
            return
        if int(info.protocol_major) != 1 or int(info.protocol_minor) < 5:
            raise MappingError("MAPPING_ENGINE_INCOMPATIBLE", "Traverse 协议版本不兼容")
        if mode == "online" and not info.online:
            raise MappingError("MAPPING_ENGINE_INCOMPATIBLE", "引擎不支持在线 3D")
        if objective and int(info.protocol_minor) < 6:
            raise MappingError("MAPPING_ENGINE_INCOMPATIBLE", "引擎不支持 3D 增量")

    def _fill_definition(self, message, definition: dict) -> None:
        message.client_id = definition["client_id"]
        message.pipeline = definition["pipeline"]
        message.mode = definition["mode"]
        message.profile_revision = definition["profile_revision"]
        message.map_id = definition["map_id"]
        for sensor in definition["expected_sensors"]:
            item = message.expected_sensors.add()
            item.sensor_id = sensor["sensor_id"]
            item.topic = sensor["topic"]
            item.type = getattr(self.pb2, sensor["type"])
            item.frame_id = sensor["frame_id"]
        for artifact in definition.get("configurations") or []:
            item = message.configurations.add()
            item.name = artifact["name"]
            item.media_type = artifact["media_type"]
            item.contents = artifact["contents"]
            item.sha256 = artifact["sha256"]
        transform = definition.get("map_transform")
        if transform:
            message.map_transform.version = int(transform["version"])
            pose = transform["map2d_from_localization"]
            message.map_transform.map2d_from_localization.tx_mm = float(pose["tx_mm"])
            message.map_transform.map2d_from_localization.ty_mm = float(pose["ty_mm"])
            message.map_transform.map2d_from_localization.yaw_rad = float(pose["yaw_rad"])
        calibration = definition.get("robot_calibration")
        if not calibration:
            return
        snap = message.robot_calibration
        snap.schema_version = int(calibration["schema_version"])
        snap.base_frame = calibration["base_frame"]
        snap.tracking_sensor_id = calibration["tracking_sensor_id"]
        for mount in calibration["mounts"]:
            item = snap.mounts.add()
            item.sensor_id = mount["sensor_id"]
            item.frame_id = mount["frame_id"]
            _rigid(item.base_from_sensor, mount["base_from_sensor"])
        provenance = calibration.get("provenance") or {}
        snap.provenance.source = provenance.get("source") or ""
        snap.provenance.robot_profile_id = provenance.get("robot_profile_id") or ""
        snap.provenance.robot_profile_revision = provenance.get("robot_profile_revision") or ""
        snap.provenance.urdf_sha256 = provenance.get("urdf_sha256") or ""
        snap.provenance.resolver_version = provenance.get("resolver_version") or ""

    async def create(self, definition: dict) -> int:
        if self.uses_session_definition:
            request = self.pb2.ValidateSessionRequest()
            self._fill_definition(request.definition, definition)
            valid = await self.stub.ValidateSession(request, timeout=30)
            if not valid.valid:
                text = "；".join(f"{issue.field} {issue.message}".strip() for issue in valid.issues) or "3D 会话校验失败"
                raise MappingError("MAPPING_INPUT_INVALID", text)
            created = self.pb2.CreateSessionRequest()
            created.definition.CopyFrom(request.definition)
            resp = await self.stub.CreateSession(created, timeout=30)
        else:
            req = self.pb2.SessionRequest(definition_json=json.dumps(definition, default=lambda item: item.decode("utf-8") if isinstance(item, bytes) else str(item)))
            valid = await self.stub.ValidateSession(req, timeout=30)
            if not valid.valid:
                raise MappingError("MAPPING_INPUT_INVALID", "3D 会话校验失败")
            resp = await self.stub.CreateSession(req, timeout=30)
        self.session_id = int(resp.session_id)
        if self.session_id <= 0:
            raise MappingError("MAPPING_TASK_START_FAILED", "没有拿到 3D 会话编号")
        return self.session_id

    def _fill_sensor(self, message, item: dict) -> None:
        message.sensor_id = item["sensor_id"]
        message.topic = item.get("topic") or ""
        self._sequence += 1
        message.sequence = int(item.get("sequence") or self._sequence)
        stamp = int(item["stamp_ns"])
        message.log_time_ns = int(item.get("log_time_ns") or stamp)
        message.publish_time_ns = int(item.get("publish_time_ns") or stamp)
        cloud = item.get("point_cloud")
        if cloud:
            target = message.point_cloud
            target.frame_id = cloud["frame_id"]
            target.height = int(cloud["height"])
            target.width = int(cloud["width"])
            target.is_bigendian = bool(cloud["is_bigendian"])
            target.point_step = int(cloud["point_step"])
            target.row_step = int(cloud["row_step"])
            target.data = cloud["data"]
            target.is_dense = bool(cloud["is_dense"])
            for field in cloud["fields"]:
                column = target.fields.add()
                column.name = field["name"]
                column.offset = int(field["offset"])
                column.datatype = int(field["datatype"])
                column.count = int(field["count"])
            return
        imu = item.get("imu")
        if imu:
            target = message.imu
            target.frame_id = imu["frame_id"]
            _vec(target.angular_velocity, imu["angular_velocity"])
            _vec(target.linear_acceleration, imu["linear_acceleration"])
            _quat(target.orientation, imu["orientation"])
            target.orientation_valid = bool(imu["orientation_valid"])

    async def add_batch(self, sequence: int, messages: list[dict]) -> None:
        if self.uses_session_definition:
            req = self.pb2.AddSensorDataBatchRequest(session_id=self.session_id, batch_sequence=sequence)
            for item in messages:
                self._fill_sensor(req.sensor_data.add(), item)
            try:
                resp = await self.stub.AddSensorDataBatch(req, timeout=30)
            except grpc.RpcError as exc:
                detail = exc.details() if hasattr(exc, "details") else str(exc)
                raise MappingError("MAPPING_TASK_INTERRUPTED", f"3D 传感器中断：{detail}") from exc
        else:
            req = self.pb2.BatchRequest(session_id=self.session_id, batch_sequence=sequence, count=len(messages))
            for item in messages:
                msg = req.messages.add()
                msg.sensor_id = item["sensor_id"]
                msg.kind = item["kind"]
                msg.stamp_ns = int(item["stamp_ns"])
                msg.point_step = int(item.get("point_step") or 0)
                msg.point_count = int(item.get("point_count") or 0)
                msg.data = item.get("data") or b""
            resp = await self.stub.AddSensorDataBatch(req, timeout=30)
        if int(resp.accepted_batch_sequence) != sequence or int(resp.accepted_sensor_messages) != len(messages):
            raise MappingError("MAPPING_TASK_INTERRUPTED", "3D 批次没有被完整接收")

    async def finish(self) -> None:
        if self.uses_session_definition:
            resp = await self.stub.FinishSession(self.pb2.FinishSessionRequest(session_id=self.session_id), timeout=None)
            if not resp.accepted:
                raise MappingError("MAPPING_RESULT_INVALID", "结束 3D 会话失败")
            opt = await self.stub.RunFinalOptimization(self.pb2.RunFinalOptimizationRequest(session_id=self.session_id), timeout=None)
        else:
            resp = await self.stub.FinishSession(self.pb2.SessionId(session_id=self.session_id), timeout=None)
            if not resp.accepted:
                raise MappingError("MAPPING_RESULT_INVALID", "结束 3D 会话失败")
            opt = await self.stub.RunFinalOptimization(self.pb2.SessionId(session_id=self.session_id), timeout=None)
        if not opt.success:
            raise MappingError("MAPPING_RESULT_INVALID", "3D 最终优化失败")

    async def export(self) -> list[dict] | None:
        if not self.uses_session_definition:
            await self.stub.ExportResult(self.pb2.SessionId(session_id=self.session_id), timeout=None)
            return None
        resp = await self.stub.ExportResult(self.pb2.ExportResultRequest(session_id=self.session_id), timeout=None)
        return [{
            "relative_path": item.relative_path,
            "role": int(item.role),
            "entry_type": int(item.entry_type),
            "size_bytes": int(item.size_bytes),
            "representation": str(item.representation or ""),
            "media_type": str(item.media_type or ""),
            "sha256": str(item.sha256 or ""),
        } for item in resp.artifacts]

    async def align(self, confirm: bool) -> str:
        if self.uses_session_definition:
            resp = await self.stub.CheckIncrementalAlignment(self.pb2.IncrementalAlignmentRequest(session_id=self.session_id, confirm=confirm), timeout=30)
        else:
            resp = await self.stub.CheckIncrementalAlignment(self.pb2.AlignRequest(session_id=self.session_id, confirm=confirm), timeout=30)
        return resp.state

    async def snapshot(self, max_points: int = 100000, after_revision: int = 0) -> dict:
        if self.uses_session_definition:
            resp = await self.stub.GetMapSnapshot(self.pb2.GetMapSnapshotRequest(
                session_id=self.session_id, max_points=max_points, after_revision=after_revision,
            ), timeout=30)
            acc = resp.accumulated_map
            loc = resp.local_accumulated_map
            nodes = [{
                "trajectory_id": int(node.trajectory_id),
                "node_index": int(node.node_index),
                "timestamp_ns": int(node.timestamp_ns),
                "map_from_base": _read_rigid(node.map_from_base),
            } for node in resp.nodes]
            return {
                "revision": int(resp.revision),
                "accumulated": (bytes(acc.data), int(acc.point_count), int(acc.point_step or 16)),
                "local": (bytes(loc.data), int(loc.point_count), int(loc.point_step or 16)),
                "nodes": nodes,
            }
        resp = await self.stub.GetMapSnapshot(self.pb2.SnapshotRequest(
            session_id=self.session_id, max_points=max_points, after_revision=after_revision,
        ), timeout=30)
        return {
            "revision": int(resp.revision),
            "accumulated": (bytes(resp.points), int(resp.point_count), 16),
            "local": (b"", 0, 16),
            "nodes": [],
        }

    async def local_results(self, max_points: int = 15000, max_rate_hz: float = 5.0):
        if not self.uses_session_definition:
            return
        req = self.pb2.LocalMappingSubscriptionRequest(
            session_id=self.session_id,
            max_points=max_points,
            max_rate_hz=max_rate_hz,
        )
        stream = self.stub.ReceiveLocalMappingResults(req)
        try:
            async for item in stream:
                cloud = item.registered_points
                yield {
                    "revision": int(item.revision),
                    "timestamp_ns": int(item.timestamp_ns),
                    "map_from_tracking": _read_rigid(item.map_from_tracking),
                    "registered": (bytes(cloud.data), int(cloud.point_count), int(cloud.point_step or 16)),
                    "tracking_state": str(item.tracking_state or ""),
                    "diagnostic_id": str(item.diagnostic_id or ""),
                }
        finally:
            stream.cancel()

    async def delete(self) -> None:
        try:
            if self.uses_session_definition:
                await self.stub.DeleteSession(self.pb2.DeleteSessionRequest(session_id=self.session_id), timeout=30)
            else:
                await self.stub.DeleteSession(self.pb2.SessionId(session_id=self.session_id), timeout=30)
        except grpc.aio.AioRpcError:
            return
