"""3D 会话。在线、离线和增量都走这里。核对点 F 未关闭。"""
import asyncio
import json
import math
import shutil
from pathlib import Path

from ..assets.map_store import is_safe_portable_path
from ..engine.process import EngineProcess
from ..engine.traverse_client import TraverseClient
from ..engine.traverse_definition import build_session_definition, calibration_snapshot, profile_bytes
from ..errors import MappingError
from ..feed.traverse_feed import run_online_traverse
from ..geom import compose, identity, invert, yaw_of
from ..ingest.livox import to_sensor_message
from ..ingest.observe import observe_topics
from ..recording.reader import open_recording


def _pose_payload(map_from_base: dict, tracking_state: str = "") -> dict:
    t = map_from_base["translation"]
    q = map_from_base["rotation"]
    return {
        "type": "pose",
        "x": float(t["x"]),
        "y": float(t["y"]),
        "z": float(t["z"]),
        "qx": float(q["x"]),
        "qy": float(q["y"]),
        "qz": float(q["z"]),
        "qw": float(q["w"]),
        "yaw": yaw_of(q),
        "trackingState": tracking_state,
    }


class TraverseSession:
    def __init__(self, ctx, task):
        self.ctx = ctx
        self.task = task
        self.action = None
        self.wake = asyncio.Event()
        self.client = None
        self.engine = None
        self.closing = False
        self._feed_task = None
        self._preview_tasks = []
        self.received = 0
        self.submitted = 0
        self.tracking_from_base = identity()
        self._pose_seen = False
        self._graph_points: list[list[float]] = []
        self._live_tail: list[list[float]] = []

    def request(self, action: str) -> None:
        self.action = action
        self.wake.set()

    async def run(self) -> None:
        try:
            await self._bringup()
            await self._loop()
        except MappingError as exc:
            await self._fail(exc)
        except Exception as exc:
            await self._fail(MappingError("MAPPING_TASK_START_FAILED", "3D 建图失败", diagnostic=repr(exc)))
        finally:
            await self._teardown()
            await self.ctx.scheduler.release(self.task.id)

    async def _bringup(self) -> None:
        cfg = self.ctx.cfg["engines"]["traverse"]
        root = Path(cfg["root"])
        manifest = json.loads((root / "runtime.json").read_text(encoding="utf-8"))
        self._set("starting")
        workspace = Path(self.ctx.cfg["dataDir"]) / "tasks" / self.task.id / "engine"
        workspace.mkdir(parents=True, exist_ok=True)
        endpoint = cfg.get("endpoint", "127.0.0.1:50052")
        self.engine = EngineProcess(
            executable=str((root / manifest["executable"]).resolve()),
            arguments=[f"--listen_address={endpoint}", f"--workspace={workspace}"],
            cwd=str(root),
            env={
                "FORKAI_FAKE_TRAVERSE_WORKSPACE": str(workspace),
                "FORKAI_FAKE_TRAVERSE_VERSION": manifest.get("engineVersion", "test"),
                "FORKAI_FAKE_TRAVERSE_BUILD": manifest.get("buildId", "test"),
            },
            log_path=workspace.parent / "engine.log",
            ready_timeout=cfg.get("readyTimeoutMs", 30000) / 1000,
            stop_timeout=5,
            kill_timeout=5,
            endpoint=endpoint,
        )
        await self.engine.start()
        self.client = TraverseClient(endpoint, (root / manifest.get("protoRoot", "proto")).resolve(), Path(self.ctx.cfg["dataDir"]) / "proto_gen")
        info = await self.client.server_info()
        objective = (self.task.objective or {}).get("kind")
        self.client.assert_compatible(info, self.task.mode, None if objective in (None, "create") else objective)
        if self.client.uses_session_definition:
            self.task.snapshot = {"engineVersion": str(info.engine_version or ""), "buildId": str(info.build_id or "")}
        else:
            self.task.snapshot = {"engineVersion": manifest.get("engineVersion") or "", "buildId": manifest.get("buildId") or ""}
        if self.client.uses_session_definition:
            definition = await self._real_definition(cfg)
        else:
            definition = {
                "clientId": "forkai",
                "pipeline": "lidar-inertial-3d",
                "mode": self.task.mode,
                "profileRevision": manifest.get("profileRevision", "1"),
                "mapId": self.task.id,
                "inputs": self.task.inputs,
                "objective": self.task.objective,
            }
        await self.client.create(definition)
        self._set("running")
        if self.task.mode == "online" and (self.task.source or {}).get("kind") != "recording":
            self._feed_task = asyncio.create_task(self._feed_online())
            self._preview_tasks = [
                asyncio.create_task(self._snapshots()),
                asyncio.create_task(self._local_results()),
            ]
        else:
            self._feed_task = asyncio.create_task(self._feed_recording())

    async def _real_definition(self, cfg: dict) -> dict:
        profile_path = Path(str(cfg.get("profilePath") or ""))
        raw, sha = profile_bytes(profile_path)
        lidar = self.task.inputs["lidar"]
        imu = self.task.inputs["imu"]
        observed = await observe_topics(
            self.ctx.cfg["foxglove"]["url"],
            [{"topic": lidar["topic"], "kind": "lidar"}, {"topic": imu["topic"], "kind": "imu"}],
            self.ctx.cfg["foxglove"]["startTimeoutMs"] / 1000,
            None,
            "base_link",
        )
        frames = cfg.get("frames") or {}
        base = frames.get("base") or "base_link"
        lidar_frame = frames.get("lidar") or observed[lidar["topic"]]["frame"]
        imu_frame = frames.get("imu") or observed[imu["topic"]]["frame"]
        urdf = Path(str(cfg.get("urdf") or self.ctx.urdf_path))
        mounts = [
            (lidar.get("sensorId") or "lidar", lidar_frame),
            (imu.get("sensorId") or "imu", imu_frame),
        ]
        calibration = calibration_snapshot(urdf, base, mounts)
        tracking_id = calibration["tracking_sensor_id"]
        tracking_mount = next((m for m in calibration["mounts"] if m["sensor_id"] == tracking_id), None)
        if tracking_mount is not None:
            self.tracking_from_base = invert(tracking_mount["base_from_sensor"])
        return build_session_definition(
            mode=self.task.mode,
            map_id=self.task.id,
            profile=raw,
            profile_sha=sha,
            lidar={"sensor_id": mounts[0][0], "topic": lidar["topic"], "frame_id": lidar_frame},
            imu={"sensor_id": mounts[1][0], "topic": imu["topic"], "frame_id": imu_frame},
            calibration=calibration,
        )

    def _scale(self) -> float:
        return float(((self.ctx.cfg.get("engines") or {}).get("traverse") or {}).get("imuAccelScale") or 9.80665)

    def _touch(self, received: int, submitted: int, rejected: int) -> None:
        self.received = received
        self.submitted = submitted
        self.task.stats = {
            **self.task.stats,
            "received": received,
            "submitted": submitted,
            "accepted": submitted,
            "rejected": rejected,
        }
        self.ctx.tasks.save(self.task)

    async def _feed_online(self) -> None:
        try:
            reason = await run_online_traverse(
                self.ctx.cfg["foxglove"]["url"], self.task.inputs, self.client, self._scale(), self._touch,
                lambda: self.closing,
            )
        except MappingError as exc:
            if not self.closing:
                await self._fail(exc)
            return
        except Exception as exc:
            if not self.closing:
                await self._fail(MappingError("MAPPING_TASK_INTERRUPTED", "3D 传感器中断", diagnostic=repr(exc)))
            return
        if reason in ("bridge_disconnected", "input_queue_limit") and not self.closing and self.task.status == "running":
            self.task.stopReason = reason
            self._set("ready-to-save")
            self.wake.set()

    async def _local_results(self) -> None:
        while not self.closing and self.task.status == "running":
            if self.client is None or not self.client.uses_session_definition:
                return
            try:
                async for item in self.client.local_results(max_points=15000, max_rate_hz=5.0):
                    if self.closing or self.task.status != "running":
                        return
                    try:
                        map_from_base = compose(item["map_from_tracking"], self.tracking_from_base)
                        pose = _pose_payload(map_from_base, item["tracking_state"])
                    except ValueError:
                        pose = None
                    if pose is not None:
                        self._pose_seen = True
                        await self.ctx.live.publish_text(self.task.id, "pose", pose)
                        pt = [pose["x"], pose["y"], pose["z"]]
                        last_pt = (
                            self._live_tail[-1]
                            if self._live_tail
                            else (self._graph_points[-1] if self._graph_points else None)
                        )
                        if last_pt is None or math.dist(last_pt, pt) >= 0.15:
                            self._live_tail.append(pt)
                            if len(self._live_tail) > 1000:
                                self._live_tail = self._live_tail[-1000:]
                            combined = (self._graph_points + self._live_tail)[-2000:]
                            await self.ctx.live.publish_text(self.task.id, "trajectory", {"type": "trajectory", "points": combined})
                    blob, count, step = item["registered"]
                    if count and blob:
                        await self.ctx.live.publish_map(self.task.id, {
                            "kind": "registered_cloud", "revision": item["revision"], "count": count, "pointStep": step,
                        }, blob, channel="registered_cloud")
            except asyncio.CancelledError:
                return
            except Exception:
                if self.closing or self.task.status != "running":
                    return
                await asyncio.sleep(1)

    async def _snapshots(self) -> None:
        revision = 0
        graph_node_count = 0
        while not self.closing and self.task.status == "running":
            await asyncio.sleep(1)
            if self.closing or self.client is None:
                return
            try:
                snap = await self.client.snapshot(100000, revision)
            except asyncio.CancelledError:
                return
            except Exception:
                continue
            rev = snap["revision"]
            if rev != revision:
                revision = rev
                acc_blob, acc_count, acc_step = snap["accumulated"]
                if acc_count and acc_blob:
                    await self.ctx.live.publish_map(self.task.id, {
                        "kind": "cloud", "revision": rev, "count": acc_count, "pointStep": acc_step,
                    }, acc_blob, channel="map")
                loc_blob, loc_count, loc_step = snap["local"]
                if loc_count and loc_blob:
                    await self.ctx.live.publish_map(self.task.id, {
                        "kind": "local_cloud", "revision": rev, "count": loc_count, "pointStep": loc_step,
                    }, loc_blob, channel="local_cloud")
                nodes = snap["nodes"]
                if nodes:
                    self._graph_points = [
                        [
                            float(node["map_from_base"]["translation"]["x"]),
                            float(node["map_from_base"]["translation"]["y"]),
                            float(node["map_from_base"]["translation"]["z"]),
                        ]
                        for node in nodes
                    ]
                    if len(nodes) > graph_node_count:
                        graph_node_count = len(nodes)
                        self._live_tail = []
                    combined = (self._graph_points + self._live_tail)[-2000:]
                    await self.ctx.live.publish_text(self.task.id, "trajectory", {"type": "trajectory", "points": combined})
                    if not self._pose_seen:
                        try:
                            await self.ctx.live.publish_text(self.task.id, "pose", _pose_payload(nodes[-1]["map_from_base"]))
                        except ValueError:
                            pass
            await self.ctx.live.publish_text(self.task.id, "state", {"type": "state", "task": self.task.to_dict()})

    async def _feed_recording(self) -> None:
        meta = self.ctx.recordings.get(self.task.source["recordingId"])
        _summary, messages = open_recording(meta["path"], [])
        sequence = 0
        batch = []
        submitted = 0
        objective = (self.task.objective or {}).get("kind")
        scale = self._scale()
        received = 0
        for item in messages():
            if self.closing:
                return
            received += 1
            sensor_id = "lidar" if "points" in item["decoded"] else "imu"
            message = to_sensor_message(item["decoded"], item["stamp_ns"], sensor_id, scale)
            if message is None:
                continue
            batch.append(message)
            if len(batch) < 16:
                continue
            sequence += 1
            await self.client.add_batch(sequence, batch)
            submitted += len(batch)
            self._touch(received, submitted, 0)
            batch = []
            if objective not in (None, "create") and self.task.alignmentPhase != "confirmed":
                state = await self.client.align(False)
                if state == "failed":
                    raise MappingError("MAPPING_INPUT_INVALID", "3D 对齐失败，请调整初始位姿")
                if state == "ready":
                    self.task.alignmentPhase = "awaiting-confirmation"
                    self._set("paused")
                    while self.task.alignmentPhase == "awaiting-confirmation" and not self.closing:
                        await asyncio.sleep(0.1)
        if batch:
            sequence += 1
            await self.client.add_batch(sequence, batch)
            submitted += len(batch)
            self._touch(received, submitted, 0)
        self.task.stopReason = "end_of_input"
        self._set("ready-to-save")
        self.wake.set()

    async def _loop(self) -> None:
        while self.task.status in {"running", "paused", "ready-to-save"}:
            try:
                await asyncio.wait_for(self.wake.wait(), 0.3)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()
            if self.action == "confirm" and self.task.alignmentPhase == "awaiting-confirmation":
                await self.client.align(True)
                self.task.alignmentPhase = "confirmed"
                self._set("running")
                self.action = None
            if self.action == "cancel":
                self.closing = True
                await self.client.delete()
                self._set("cancelled")
                return
            if self.action == "finish" and self.task.status in {"running", "ready-to-save"}:
                await self._finish()
                return

    async def _finish(self) -> None:
        self.closing = True
        for task in self._preview_tasks:
            task.cancel()
        if self._feed_task is not None and not self._feed_task.done():
            try:
                await asyncio.wait_for(asyncio.shield(self._feed_task), timeout=5.0)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                self._feed_task.cancel()
        self._set("finishing")
        await self.client.finish()
        self._set("exporting")
        manifest = await self.client.export()
        workspace = Path(self.ctx.cfg["dataDir"]) / "tasks" / self.task.id / "engine"
        staging = workspace.parent / "staging"
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir()
        if manifest is None:
            for name in ("map_2d.json", "global.pcd", "mapping_state.mcap"):
                shutil.copy2(workspace / name, staging / name)
        else:
            self._stage_results(workspace, staging, manifest)
        project_id = self.ctx.maps.commit_3d(self.task.to_dict(), staging, self.ctx.cfg["foxglove"]["url"], self.ctx.cfg["robot"]["resourceId"])
        self.task.projectId = project_id
        await self.client.delete()
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(workspace, ignore_errors=True)
        self._set("completed")

    def _stage_results(self, workspace: Path, staging: Path, manifest: list[dict]) -> None:
        root = workspace.resolve()
        picked: dict[str, Path] = {}
        seen_paths: set[str] = set()
        for item in manifest:
            rel = str(item.get("relative_path") or "")
            if not is_safe_portable_path(rel) or rel in seen_paths:
                raise MappingError("MAPPING_RESULT_INVALID", "3D 导出清单包含非法或重复路径")
            seen_paths.add(rel)
            entry_type = item.get("entry_type")
            if entry_type is None or int(entry_type) != 1:
                raise MappingError("MAPPING_RESULT_INVALID", "3D 导出产物必须是普通文件")
            cursor = root
            for part in rel.split("/"):
                cursor = cursor / part
                if cursor.is_symlink():
                    raise MappingError("MAPPING_RESULT_INVALID", f"3D 导出产物不允许符号链接：{rel}")
            src = cursor.resolve()
            if (root != src and root not in src.parents) or not src.is_file():
                raise MappingError("MAPPING_RESULT_INVALID", f"3D 导出文件不存在或类型无效：{rel}")
            size_bytes = item.get("size_bytes")
            if size_bytes is None or src.stat().st_size != int(size_bytes):
                raise MappingError("MAPPING_RESULT_INVALID", f"3D 导出文件大小与清单不一致：{rel}")
            role = int(item["role"])
            # 按 RPC role 与文件名共同选择核心产物，忽略栅格/投影等辅助产物。
            if role == 1:
                if src.name != "mapping_state.mcap":
                    raise MappingError("MAPPING_RESULT_INVALID", f"3D 状态产物不是单文件 MCAP：{rel}")
                if "mapping_state.mcap" in picked:
                    raise MappingError("MAPPING_RESULT_INVALID", "3D 导出清单包含多个状态文件")
                picked["mapping_state.mcap"] = src
            elif role == 2:
                if src.name != "global.pcd":
                    raise MappingError("MAPPING_RESULT_INVALID", f"当前最小交付不支持非 global.pcd 的三维产物：{rel}")
                if "global.pcd" in picked:
                    raise MappingError("MAPPING_RESULT_INVALID", "3D 导出清单包含多个全局点云")
                picked["global.pcd"] = src
            elif role == 3:
                if src.name == "map_2d.json":
                    if "map_2d.json" in picked:
                        raise MappingError("MAPPING_RESULT_INVALID", "3D 导出清单包含多个二维导航图")
                    picked["map_2d.json"] = src
                elif src.name not in ("occupancy.pgm", "occupancy.json"):
                    raise MappingError("MAPPING_RESULT_INVALID", f"未知二维导航产物：{rel}")
            elif role in (4, 5):
                # 辅助投影（NAVIGATION_MAP_2D_SUPPORT）或诊断产物，最小工程不收录
                continue
            else:
                raise MappingError("MAPPING_RESULT_INVALID", f"未知 3D 产物角色：{role}")
        missing = [name for name in ("map_2d.json", "global.pcd", "mapping_state.mcap") if name not in picked]
        if missing:
            raise MappingError("MAPPING_RESULT_INVALID", "3D 结果缺少 " + "、".join(missing))
        for name in ("map_2d.json", "global.pcd", "mapping_state.mcap"):
            shutil.copy2(picked[name], staging / name)

    async def _fail(self, exc: MappingError) -> None:
        if self.task.status not in {"completed", "cancelled", "failed", "interrupted"}:
            error = exc.body()["error"]
            if exc.diagnostic and exc.diagnostic != exc.message:
                error["diagnostic"] = exc.diagnostic
            self.task.error = error
            self._set("failed")

    async def _teardown(self) -> None:
        self.closing = True
        for task in self._preview_tasks:
            task.cancel()
        if self._feed_task is not None and not self._feed_task.done():
            self._feed_task.cancel()
        if self.client:
            await self.client.close()
        if self.engine:
            await self.engine.stop()
        task_dir = Path(self.ctx.cfg["dataDir"]) / "tasks" / self.task.id
        shutil.rmtree(task_dir / "staging", ignore_errors=True)
        shutil.rmtree(task_dir / "engine", ignore_errors=True)

    def _set(self, status: str) -> None:
        self.task.status = status
        self.ctx.tasks.save(self.task)
        self.ctx.activity(self.task.id).append("status", {"status": status})
