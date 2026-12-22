"""地图工程目录（统一 project.json schema 2 + 单文件 mapping_state.mcap）。

磁盘上另存的 meta.json、preview.png、mapping-profile.json、online-input.json、
robot.urdf、edit-log.json 属于应用内部资产记录，不写入便携工程 ZIP。
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import shutil
import stat
import uuid
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path

from ..errors import MappingError
from ..preview.png import encode_gray8, occupancy_gray
from .traverse_state import is_valid_localization, read_traverse_localization
from .umcl import is_umcl_json_map
from .umcl_objects import align_umcl_to_first_quadrant, normalize_umcl, validate_revision

_ALLOWED_PROJECT_KEYS = frozenset({
    "schemaVersion",
    "projectId",
    "name",
    "representations",
    "map2dFromLocalization",
    "onlineSource",
    "incremental",
    "localization",
})
_ALLOWED_REP_KEYS = frozenset({"role", "kind", "path"})
_ONLINE_ENDPOINT_RE = re.compile(r"ws://(?:\d{1,3}\.){3}\d{1,3}:8765/?")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")

MAX_IMPORT_ZIP_BYTES = 512 * 1024 * 1024
MAX_IMPORT_EXTRACTED_BYTES = 2 * 1024 * 1024 * 1024
MAX_IMPORT_ENTRIES = 64
MAX_PROJECT_JSON_BYTES = 1024 * 1024
MAX_MAP_2D_JSON_BYTES = 128 * 1024 * 1024


def is_safe_portable_path(rel: object) -> bool:
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or _CTRL_RE.search(rel):
        return False
    parts = rel.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def umcl_preview_png(umcl: dict) -> bytes:
    xs = []
    ys = []
    for column in umcl.get("ObsPoints") or []:
        if not isinstance(column, list) or len(column) < 2:
            continue
        for y in column[1:]:
            xs.append(float(column[0]))
            ys.append(float(y))
    side = 128
    pixels = bytearray([255]) * (side * side)
    if xs:
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span = max(max_x - min_x, max_y - min_y, 1.0)
        scale = (side - 1) / span
        for x, y in zip(xs, ys):
            column = min(side - 1, max(0, int((x - min_x) * scale)))
            row = min(side - 1, max(0, int((max_y - y) * scale)))
            pixels[row * side + column] = 0
    return encode_gray8(side, side, bytes(pixels))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fsync_tree(path: Path) -> None:
    for root, _dirs, files in os.walk(path):
        for name in files:
            fd = os.open(os.path.join(root, name), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        dirfd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)


def project_manifest(
    project_id: str,
    name: str,
    robot_resource_id: str,
    endpoint: str,
    stop_reason: str | None,
    objective: dict | None = None,
    parent: dict | None = None,
) -> dict:
    project: dict = {
        "schemaVersion": 2,
        "projectId": project_id,
        "name": name,
        "representations": [
            {"role": "navigation-map-2d", "kind": "localization-map-2d", "path": "map_2d.json"},
            {"role": "engine-state", "kind": "engine-state", "path": "mapping_state.mcap"},
        ],
        "map2dFromLocalization": (parent or {}).get("map2dFromLocalization") or {"txMm": 0.0, "tyMm": 0.0, "yawRad": 0.0},
    }
    if endpoint:
        online = {"robotResourceId": robot_resource_id, "endpoint": endpoint}
        if stop_reason:
            online["sourceStopReason"] = stop_reason
        project["onlineSource"] = online
    if objective and objective.get("kind") not in (None, "create"):
        project["incremental"] = {
            "schemaVersion": 1,
            "parentProjectId": objective["baseProjectId"],
            "parentStateSha256": (parent or {}).get("stateSha256") or "",
            "objective": objective,
        }
    return project


def _navigation_name(project: dict) -> str | None:
    for item in project.get("representations") or []:
        if item.get("role") == "navigation-map-2d" and item.get("kind") == "localization-map-2d":
            name = str(item.get("path") or "")
            if is_safe_portable_path(name) and name.endswith(".json"):
                return name
    return None


def _has_legacy_dir_state(project: dict) -> bool:
    for item in project.get("representations") or []:
        if item.get("role") == "engine-state":
            rel = str(item.get("path") or "")
            if rel == "map_project" or not rel.endswith(".mcap"):
                return True
    return False


def validate_project(project: dict, *, require_engine_state: bool = False) -> None:
    if not isinstance(project, dict):
        raise MappingError("MAPPING_RESULT_INVALID", "工程清单必须是 JSON 对象")
    if set(project.keys()) - _ALLOWED_PROJECT_KEYS:
        raise MappingError("MAPPING_RESULT_INVALID", "工程清单包含未声明字段")
    if type(project.get("schemaVersion")) is not int or project.get("schemaVersion") != 2:
        raise MappingError("MAPPING_RESULT_INVALID", "工程必须使用 project.json schemaVersion 2")
    if not isinstance(project.get("projectId"), str) or not project["projectId"].strip():
        raise MappingError("MAPPING_RESULT_INVALID", "工程缺少 projectId")
    if not isinstance(project.get("name"), str) or not project["name"].strip():
        raise MappingError("MAPPING_RESULT_INVALID", "工程缺少名称")

    transform = project.get("map2dFromLocalization")
    if (
        not isinstance(transform, dict)
        or set(transform.keys()) != {"txMm", "tyMm", "yawRad"}
        or not all(_finite(transform.get(k)) for k in ("txMm", "tyMm", "yawRad"))
    ):
        raise MappingError("MAPPING_RESULT_INVALID", "工程 map2dFromLocalization 无效")

    online = project.get("onlineSource")
    if online is not None:
        if not isinstance(online, dict) or not isinstance(online.get("robotResourceId"), str) or not online["robotResourceId"].strip():
            raise MappingError("MAPPING_RESULT_INVALID", "在线来源信息无效")
        endpoint = str(online.get("endpoint") or "")
        if not _ONLINE_ENDPOINT_RE.fullmatch(endpoint):
            raise MappingError("MAPPING_RESULT_INVALID", "在线来源地址不符合工程格式")

    reps = project.get("representations")
    if not isinstance(reps, list) or not reps:
        raise MappingError("MAPPING_RESULT_INVALID", "工程 representations 为空")

    seen_roles: set[str] = set()
    seen_paths: set[str] = set()
    for item in reps:
        if not isinstance(item, dict) or set(item.keys()) != _ALLOWED_REP_KEYS:
            raise MappingError("MAPPING_RESULT_INVALID", "工程 representation 字段不符合协议")
        role = item.get("role")
        kind = item.get("kind")
        rel = item.get("path")
        if not isinstance(role, str) or not isinstance(kind, str) or not is_safe_portable_path(rel):
            raise MappingError("MAPPING_RESULT_INVALID", "工程 representation 路径或类型无效")
        if role in seen_roles or rel in seen_paths:
            raise MappingError("MAPPING_RESULT_INVALID", "工程 representation 存在重复角色或路径")
        seen_roles.add(role)
        seen_paths.add(rel)

    non_diag = [item for item in reps if item["role"] != "diagnostics"]
    diag = [item for item in reps if item["role"] == "diagnostics"]
    if any(item["kind"] != "diagnostics" for item in diag):
        raise MappingError("MAPPING_RESULT_INVALID", "诊断产物类型无效")

    roles = {(item["role"], item["kind"]) for item in non_diag}
    if ("navigation-map-2d", "localization-map-2d") not in roles:
        raise MappingError("MAPPING_RESULT_INVALID", "工程缺少二维导航图")

    state = next((item for item in non_diag if item["role"] == "engine-state"), None)
    if require_engine_state and state is None:
        raise MappingError("MAPPING_RESULT_INVALID", "工程缺少引擎状态")
    if state is not None:
        if state["kind"] != "engine-state" or not state["path"].endswith(".mcap"):
            raise MappingError("MAPPING_RESULT_INVALID", "工程引擎状态必须是 .mcap 单文件")

    is_3d = any(item["role"] == "localization-map-3d" for item in non_diag)
    if is_3d:
        if not is_valid_localization(project.get("localization")):
            raise MappingError("MAPPING_RESULT_INVALID", "三维工程缺少有效的 localization 身份")
        cloud = next(item for item in non_diag if item["role"] == "localization-map-3d")
        if cloud["kind"] != "point-cloud":
            raise MappingError("MAPPING_RESULT_INVALID", "当前最小交付仅支持全局点云（point-cloud）")
        allowed_pairs = {
            ("navigation-map-2d", "localization-map-2d"),
            ("localization-map-3d", "point-cloud"),
            ("engine-state", "engine-state"),
        }
        if roles - allowed_pairs or len(non_diag) not in (2, 3):
            raise MappingError("MAPPING_RESULT_INVALID", "三维工程表示集合不符合导入规则")
    else:
        if "localization" in project:
            raise MappingError("MAPPING_RESULT_INVALID", "二维工程不应包含三维 localization 字段")
        allowed_pairs = {
            ("navigation-map-2d", "localization-map-2d"),
            ("engine-state", "engine-state"),
        }
        if roles - allowed_pairs or len(non_diag) not in (1, 2):
            raise MappingError("MAPPING_RESULT_INVALID", "二维工程表示集合不符合导入规则")


def build_runtime_project(project: dict) -> dict:
    """从工程清单生成不含 engine-state 的运行地图清单（严格 schema 2）。"""
    if not isinstance(project, dict) or project.get("schemaVersion") != 2:
        raise MappingError("MAPPING_RESULT_INVALID", "只有 schema 2 工程支持导出运行地图")
    validate_project(project)
    runtime_reps = [
        {"role": item["role"], "kind": item["kind"], "path": item["path"]}
        for item in project["representations"]
        if item["role"] in ("navigation-map-2d", "localization-map-3d")
    ]
    is_3d = any(item["role"] == "localization-map-3d" for item in runtime_reps)
    runtime: dict = {
        "schemaVersion": 2,
        "projectId": project["projectId"],
        "name": project["name"],
        "representations": runtime_reps,
        "map2dFromLocalization": {
            "txMm": float(project["map2dFromLocalization"]["txMm"]),
            "tyMm": float(project["map2dFromLocalization"]["tyMm"]),
            "yawRad": float(project["map2dFromLocalization"]["yawRad"]),
        },
    }
    if is_3d:
        runtime["localization"] = project["localization"]
    validate_project(runtime)
    return runtime


class MapStore:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def commit(self, task: dict, staging: Path, endpoint: str, robot_resource_id: str, preview: dict | None) -> str:
        map_json = staging / "map_2d.json"
        if not map_json.is_file():
            map_json = staging / "map.json"
        state = staging / "mapping_state.mcap"
        if not map_json.is_file() or not state.is_file():
            raise MappingError("MAPPING_RESULT_INVALID", "引擎没有写出地图文件")
        try:
            parsed = json.loads(map_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise MappingError("MAPPING_RESULT_INVALID", "map_2d.json 不是合法 JSON") from exc
        if not is_umcl_json_map(parsed):
            raise MappingError("MAPPING_RESULT_INVALID", "map_2d.json 不是合法 UMCL 地图")
        project_id = str(uuid.uuid4())
        objective = task.get("objective") or {"kind": "create"}
        is_create = objective.get("kind") in (None, "create")
        parent = None
        if not is_create:
            parent_dir = self._dir(objective["baseProjectId"])
            parent = json.loads((parent_dir / "project.json").read_text(encoding="utf-8"))
            parent["stateSha256"] = _sha256(parent_dir / "mapping_state.mcap")
        align_transform = None
        if is_create:
            parsed, align_transform = align_umcl_to_first_quadrant(parsed)
        project = project_manifest(
            project_id, task["name"], robot_resource_id, endpoint, task.get("stopReason"), objective, parent,
        )
        if align_transform is not None:
            project["map2dFromLocalization"] = align_transform
        validate_project(project, require_engine_state=True)
        incoming = self.root / f".incoming-{project_id}"
        final = self.root / project_id
        if incoming.exists():
            shutil.rmtree(incoming)
        incoming.mkdir(parents=True)
        if is_create:
            (incoming / "map_2d.json").write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            shutil.copy2(map_json, incoming / "map_2d.json")
        for name in ("mapping_state.mcap", "mapping-profile.json", "online-input.json", "robot.urdf"):
            src = staging / name
            if src.is_file():
                shutil.copy2(src, incoming / name)
        (incoming / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
        if preview and preview.get("cells"):
            pixels = occupancy_gray(preview["cells"])
            (incoming / "preview.png").write_bytes(encode_gray8(preview["width"], preview["height"], pixels))
        else:
            (incoming / "preview.png").write_bytes(umcl_preview_png(parsed))
        meta = {
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "taskId": task["id"],
            "engineVersion": (task.get("snapshot") or {}).get("engineVersion"),
            "buildId": (task.get("snapshot") or {}).get("buildId"),
            "dimension": "2d",
            "schemaVersion": 2,
            "hasEngineState": True,
            "files": {
                name: _sha256(incoming / name)
                for name in os.listdir(incoming)
                if (incoming / name).is_file()
            },
        }
        (incoming / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        _fsync_tree(incoming)
        os.rename(incoming, final)
        return project_id

    def list_maps(self) -> list[dict]:
        rows = []
        for child in self.root.iterdir() if self.root.is_dir() else []:
            project_path = child / "project.json"
            if child.name.startswith(".") or not project_path.is_file():
                continue
            try:
                project = json.loads(project_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            meta_path = child / "meta.json"
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
            except (json.JSONDecodeError, OSError):
                meta = {}
            reps = project.get("representations") or []
            dimension = meta.get("dimension")
            if dimension not in {"2d", "3d"}:
                roles = {item.get("role") for item in reps}
                dimension = "3d" if "localization-map-3d" in roles else "2d"
            state_rep = next((item for item in reps if item.get("role") == "engine-state"), None)
            has_state = bool(
                state_rep
                and isinstance(state_rep.get("path"), str)
                and state_rep["path"].endswith(".mcap")
                and (child / state_rep["path"]).is_file()
            )
            row = {
                "projectId": project["projectId"],
                "name": project["name"],
                "createdAt": meta.get("createdAt"),
                "engineVersion": meta.get("engineVersion"),
                "dimension": dimension,
                "schemaVersion": project.get("schemaVersion"),
                "hasEngineState": has_state,
            }
            if isinstance(project.get("localization"), dict):
                row["localization"] = {
                    "map_id": project["localization"].get("map_id"),
                    "version": project["localization"].get("version"),
                }
            rows.append(row)
        rows.sort(key=lambda item: item.get("createdAt") or "", reverse=True)
        return rows

    def get(self, project_id: str) -> dict:
        path = self._dir(project_id)
        project = json.loads((path / "project.json").read_text(encoding="utf-8"))
        meta_path = path / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        return {"project": project, "meta": meta}

    def delete(self, project_id: str) -> None:
        shutil.rmtree(self._dir(project_id))

    def editor_document(self, project_id: str) -> dict:
        path = self._dir(project_id)
        project = json.loads((path / "project.json").read_text(encoding="utf-8"))
        nav_name = _navigation_name(project)
        map_path = path / nav_name if nav_name else None
        if map_path is None or not map_path.is_file():
            raise MappingError("MAPPING_INPUT_INVALID", "这张地图不能编辑", status=404)
        try:
            umcl = json.loads(map_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise MappingError("MAPPING_RESULT_INVALID", "导航地图不是合法 JSON") from exc
        if not is_umcl_json_map(umcl):
            raise MappingError("MAPPING_RESULT_INVALID", "导航地图不是合法 UMCL 地图")
        return {
            "projectId": project["projectId"],
            "name": project["name"],
            "map": umcl,
            "map2dFromLocalization": project.get("map2dFromLocalization") or {"txMm": 0, "tyMm": 0, "yawRad": 0},
        }

    def commit_edit(self, parent_id: str, name: str, umcl: dict, transform: dict, edit_log: list) -> dict:
        if not isinstance(name, str) or not 1 <= len(name) <= 64:
            raise MappingError("MAPPING_INPUT_INVALID", "地图名称需要 1 到 64 个字符")
        if not isinstance(transform, dict):
            raise MappingError("MAPPING_INPUT_INVALID", "地图变换无效")
        try:
            next_yaw = float(transform.get("yawRad"))
            tx = float(transform.get("txMm"))
            ty = float(transform.get("tyMm"))
        except (TypeError, ValueError) as exc:
            raise MappingError("MAPPING_INPUT_INVALID", "地图变换无效") from exc
        if not all(math.isfinite(value) for value in (next_yaw, tx, ty)):
            raise MappingError("MAPPING_INPUT_INVALID", "地图变换无效")
        parent = self._dir(parent_id)
        project = json.loads((parent / "project.json").read_text(encoding="utf-8"))
        nav_name = _navigation_name(project)
        if nav_name is None or not (parent / nav_name).is_file():
            raise MappingError("MAPPING_INPUT_INVALID", "这张地图不能编辑", status=404)
        if _has_legacy_dir_state(project):
            raise MappingError("MAPPING_RESULT_INVALID", "旧目录格式建图状态已停用，不能继续生成新版本")

        reps = project.get("representations") or []
        is_3d = any(item.get("role") == "localization-map-3d" for item in reps)
        if is_3d and (project.get("schemaVersion") != 2 or not is_valid_localization(project.get("localization"))):
            raise MappingError("MAPPING_RESULT_INVALID", "三维工程必须是带有效定位身份的 schema 2")

        state_rep = next((item for item in reps if item.get("role") == "engine-state"), None)
        if state_rep is not None and not is_safe_portable_path(state_rep.get("path")):
            raise MappingError("MAPPING_RESULT_INVALID", "工程引擎状态路径非法")
        state = (parent / state_rep["path"]) if state_rep else None
        if state is not None and (state.is_symlink() or not state.is_file()):
            raise MappingError("MAPPING_RESULT_INVALID", "工程缺少引擎状态文件")
        cloud_rep = next((item for item in reps if item.get("role") == "localization-map-3d"), None)
        if cloud_rep is not None and not is_safe_portable_path(cloud_rep.get("path")):
            raise MappingError("MAPPING_RESULT_INVALID", "三维工程点云路径非法")
        cloud = (parent / cloud_rep["path"]) if cloud_rep else None
        if cloud is not None and (cloud.is_symlink() or not cloud.is_file()):
            raise MappingError("MAPPING_RESULT_INVALID", "三维工程缺少点云文件")

        parent_transform = project.get("map2dFromLocalization") or {}
        try:
            parent_yaw = float(parent_transform.get("yawRad") or 0)
        except (TypeError, ValueError) as exc:
            raise MappingError("MAPPING_RESULT_INVALID", "父地图变换无效") from exc
        if not isinstance(edit_log, list):
            raise MappingError("MAPPING_INPUT_INVALID", "编辑记录无效")
        cleaned = normalize_umcl(umcl)
        validate_revision(cleaned, parent_yaw, next_yaw)

        project_id = str(uuid.uuid4())
        incoming = self.root / f".incoming-{project_id}"
        final = self.root / project_id
        if incoming.exists():
            shutil.rmtree(incoming)
        incoming.mkdir()
        try:
            for filename in ("mapping-profile.json", "online-input.json", "robot.urdf"):
                source = parent / filename
                if source.is_file():
                    shutil.copy2(source, incoming / filename)
            if state is not None and state_rep is not None:
                dst_state = incoming / state_rep["path"]
                dst_state.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(state, dst_state)
                if _sha256(dst_state) != _sha256(state):
                    raise MappingError("MAPPING_RESULT_INVALID", "引擎状态复制后不一致")
            if cloud is not None and cloud_rep is not None:
                dst_cloud = incoming / cloud_rep["path"]
                dst_cloud.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cloud, dst_cloud)
                if _sha256(dst_cloud) != _sha256(cloud):
                    raise MappingError("MAPPING_RESULT_INVALID", "定位点云复制后不一致")

            target_nav = "map_2d.json"
            (incoming / target_nav).write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
            (incoming / "preview.png").write_bytes(umcl_preview_png(cleaned))

            child_reps: list[dict] = [
                {"role": "navigation-map-2d", "kind": "localization-map-2d", "path": target_nav},
            ]
            if cloud_rep is not None:
                child_reps.append({"role": "localization-map-3d", "kind": cloud_rep["kind"], "path": cloud_rep["path"]})
            if state_rep is not None:
                child_reps.append({"role": "engine-state", "kind": "engine-state", "path": state_rep["path"]})

            child: dict = {
                "schemaVersion": 2,
                "projectId": project_id,
                "name": name,
                "representations": child_reps,
                "map2dFromLocalization": {"txMm": tx, "tyMm": ty, "yawRad": next_yaw},
            }
            if is_3d:
                child["localization"] = project["localization"]
            if project.get("onlineSource") is not None:
                child["onlineSource"] = project["onlineSource"]
            dimension = "3d" if is_3d else "2d"
            validate_project(child)

            (incoming / "project.json").write_text(json.dumps(child, ensure_ascii=False, indent=2), encoding="utf-8")
            (incoming / "edit-log.json").write_text(json.dumps(edit_log, ensure_ascii=False, indent=2), encoding="utf-8")
            meta = {
                "createdAt": datetime.now(timezone.utc).isoformat(),
                "parentProjectId": parent_id,
                "parentMapSha256": _sha256(parent / nav_name),
                "parentStateSha256": _sha256(state) if state is not None else "",
                "editLog": edit_log,
                "dimension": dimension,
                "schemaVersion": 2,
                "hasEngineState": state is not None,
            }
            (incoming / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            _fsync_tree(incoming)
            os.rename(incoming, final)
            return {"projectId": project_id, "name": name}
        except Exception:
            if incoming.exists():
                shutil.rmtree(incoming, ignore_errors=True)
            raise

    def preview_png(self, project_id: str) -> bytes:
        path = self._dir(project_id) / "preview.png"
        if not path.is_file():
            raise MappingError("MAPPING_INPUT_INVALID", "这张地图没有预览图", status=404)
        return path.read_bytes()

    def commit_3d(self, task: dict, staging: Path, endpoint: str, robot_resource_id: str) -> str:
        state = staging / "mapping_state.mcap"
        cloud = staging / "global.pcd"
        nav = staging / "map_2d.json"
        if not state.is_file():
            raise MappingError("MAPPING_RESULT_INVALID", "3D 结果缺少 mapping_state.mcap")
        if not cloud.is_file() or cloud.stat().st_size <= 0:
            raise MappingError("MAPPING_RESULT_INVALID", "3D 结果缺少有效的 global.pcd")
        if not nav.is_file():
            raise MappingError("MAPPING_RESULT_INVALID", "3D 结果缺少 map_2d.json")
        localization = read_traverse_localization(state, validate_complete=True)
        try:
            umcl = json.loads(nav.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise MappingError("MAPPING_RESULT_INVALID", "map_2d.json 不是合法 JSON") from exc
        if not is_umcl_json_map(umcl):
            raise MappingError("MAPPING_RESULT_INVALID", "map_2d.json 不是合法 UMCL 地图")
        objective = task.get("objective") or {"kind": "create"}
        is_create = objective.get("kind") in (None, "create")
        map_transform = {"txMm": 0.0, "tyMm": 0.0, "yawRad": 0.0}
        if is_create:
            umcl, map_transform = align_umcl_to_first_quadrant(umcl)
        project_id = str(uuid.uuid4())
        project: dict = {
            "schemaVersion": 2,
            "projectId": project_id,
            "name": task["name"],
            "localization": localization,
            "representations": [
                {"role": "navigation-map-2d", "kind": "localization-map-2d", "path": "map_2d.json"},
                {"role": "localization-map-3d", "kind": "point-cloud", "path": "global.pcd"},
                {"role": "engine-state", "kind": "engine-state", "path": "mapping_state.mcap"},
            ],
            "map2dFromLocalization": map_transform,
        }
        if endpoint:
            project["onlineSource"] = {"robotResourceId": robot_resource_id, "endpoint": endpoint}
        validate_project(project, require_engine_state=True)
        final = self.root / project_id
        incoming = self.root / f".incoming-{project_id}"
        if incoming.exists():
            shutil.rmtree(incoming)
        incoming.mkdir()
        try:
            if is_create:
                (incoming / "map_2d.json").write_text(json.dumps(umcl, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                shutil.copy2(nav, incoming / "map_2d.json")
            for name in ("global.pcd", "mapping_state.mcap"):
                shutil.copy2(staging / name, incoming / name)
            (incoming / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
            (incoming / "preview.png").write_bytes(umcl_preview_png(umcl))
            meta = {
                "createdAt": datetime.now(timezone.utc).isoformat(),
                "taskId": task["id"],
                "engineVersion": (task.get("snapshot") or {}).get("engineVersion"),
                "buildId": (task.get("snapshot") or {}).get("buildId"),
                "dimension": "3d",
                "schemaVersion": 2,
                "hasEngineState": True,
                "files": {
                    name: _sha256(incoming / name)
                    for name in ("project.json", "map_2d.json", "global.pcd", "mapping_state.mcap")
                },
            }
            (incoming / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            _fsync_tree(incoming)
            os.rename(incoming, final)
            return project_id
        except Exception:
            if incoming.exists():
                shutil.rmtree(incoming, ignore_errors=True)
            raise

    def import_zip(self, raw: bytes) -> dict:
        """导入便携 schema 2 工程 ZIP（完整工程或运行地图），校验后原子提交。"""
        if not raw or len(raw) > MAX_IMPORT_ZIP_BYTES:
            raise MappingError("MAPPING_INPUT_INVALID", "地图工程 ZIP 为空或超出体积上限")
        try:
            archive = zipfile.ZipFile(io.BytesIO(raw), "r")
        except zipfile.BadZipFile as exc:
            raise MappingError("MAPPING_INPUT_INVALID", "上传文件不是合法 ZIP") from exc

        project_id = str(uuid.uuid4())
        incoming = self.root / f".import-{project_id}"
        final = self.root / project_id
        if incoming.exists():
            shutil.rmtree(incoming)
        incoming.mkdir(parents=True)
        try:
            try:
                with archive:
                    infos = archive.infolist()
                    if not infos or len(infos) > MAX_IMPORT_ENTRIES:
                        raise MappingError("MAPPING_INPUT_INVALID", "地图工程 ZIP 条目数无效", status=422)
                    seen_names: set[str] = set()
                    extracted_total = 0
                    root_resolved = incoming.resolve()
                    for info in infos:
                        name = info.filename
                        if info.is_dir() or name.endswith("/"):
                            raise MappingError("MAPPING_INPUT_INVALID", "地图工程 ZIP 不能包含目录项", status=422)
                        mode = info.external_attr >> 16
                        if stat.S_ISLNK(mode):
                            raise MappingError("MAPPING_INPUT_INVALID", "地图工程 ZIP 不能包含符号链接", status=422)
                        if not is_safe_portable_path(name) or name in seen_names:
                            raise MappingError("MAPPING_INPUT_INVALID", f"地图工程 ZIP 包含非法或重复路径：{name}", status=422)
                        seen_names.add(name)
                        target = (incoming / name).resolve()
                        if root_resolved not in target.parents:
                            raise MappingError("MAPPING_INPUT_INVALID", "地图工程 ZIP 路径越界", status=422)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(info, "r") as src, open(target, "wb") as dst:
                            while True:
                                chunk = src.read(1 << 20)
                                if not chunk:
                                    break
                                extracted_total += len(chunk)
                                if extracted_total > MAX_IMPORT_EXTRACTED_BYTES:
                                    raise MappingError("MAPPING_INPUT_INVALID", "地图工程解压后超出体积上限", status=413)
                                dst.write(chunk)
            except (zipfile.BadZipFile, zlib.error, FileExistsError, IsADirectoryError) as exc:
                raise MappingError("MAPPING_INPUT_INVALID", "地图工程 ZIP 解压失败或已损坏", status=422) from exc

            project_path = incoming / "project.json"
            if not project_path.is_file() or project_path.stat().st_size > MAX_PROJECT_JSON_BYTES:
                raise MappingError("MAPPING_INPUT_INVALID", "地图工程 ZIP 根目录缺少有效的 project.json", status=422)
            try:
                project = json.loads(project_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise MappingError("MAPPING_INPUT_INVALID", "project.json 不是合法 JSON", status=422) from exc

            try:
                validate_project(project)
            except MappingError as exc:
                raise MappingError("MAPPING_INPUT_INVALID", exc.message, status=422) from exc

            expected_files = {"project.json"} | {item["path"] for item in project["representations"]}
            if seen_names != expected_files:
                extra = sorted(seen_names - expected_files)
                missing = sorted(expected_files - seen_names)
                if extra:
                    raise MappingError("MAPPING_INPUT_INVALID", f"地图工程 ZIP 包含未声明文件：{extra[0]}", status=422)
                raise MappingError("MAPPING_INPUT_INVALID", f"地图工程 ZIP 缺少声明文件：{missing[0]}", status=422)

            nav_rep = next(item for item in project["representations"] if item["role"] == "navigation-map-2d")
            nav_file = incoming / nav_rep["path"]
            if nav_file.stat().st_size > MAX_MAP_2D_JSON_BYTES:
                raise MappingError("MAPPING_INPUT_INVALID", "二维导航图超出体积上限", status=413)
            try:
                umcl = json.loads(nav_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise MappingError("MAPPING_INPUT_INVALID", "二维导航图不是合法 JSON", status=422) from exc
            if not is_umcl_json_map(umcl):
                raise MappingError("MAPPING_INPUT_INVALID", "二维导航图不是合法 UMCL 地图", status=422)

            cloud_rep = next((item for item in project["representations"] if item["role"] == "localization-map-3d"), None)
            if cloud_rep is not None and (incoming / cloud_rep["path"]).stat().st_size <= 0:
                raise MappingError("MAPPING_INPUT_INVALID", "三维点云文件为空", status=422)

            state_rep = next((item for item in project["representations"] if item["role"] == "engine-state"), None)
            is_3d = cloud_rep is not None
            if is_3d and state_rep is not None:
                try:
                    identity = read_traverse_localization(incoming / state_rep["path"], validate_complete=True)
                except MappingError as exc:
                    raise MappingError("MAPPING_INPUT_INVALID", exc.message, status=422) from exc
                if identity != project["localization"]:
                    raise MappingError("MAPPING_INPUT_INVALID", "建图状态身份与 project.json.localization 不一致", status=422)

            # 保持地图身份（localization.map_id/version）和名称不变，仅分配本机资产 projectId
            stored_project = dict(project)
            stored_project["projectId"] = project_id
            validate_project(stored_project)
            project_path.write_text(json.dumps(stored_project, ensure_ascii=False, indent=2), encoding="utf-8")
            (incoming / "preview.png").write_bytes(umcl_preview_png(umcl))

            created_at = datetime.now(timezone.utc).isoformat()
            dimension = "3d" if is_3d else "2d"
            has_state = state_rep is not None
            meta = {
                "createdAt": created_at,
                "dimension": dimension,
                "schemaVersion": 2,
                "hasEngineState": has_state,
                "importedFrom": "zip",
                "importedProjectId": project["projectId"],
                "files": {
                    rel: _sha256(incoming / rel)
                    for rel in sorted(expected_files)
                },
            }
            (incoming / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            _fsync_tree(incoming)
            os.rename(incoming, final)
            out = {
                "projectId": project_id,
                "name": stored_project["name"],
                "createdAt": created_at,
                "dimension": dimension,
                "schemaVersion": 2,
                "hasEngineState": has_state,
            }
            if is_3d:
                out["localization"] = {
                    "map_id": stored_project["localization"]["map_id"],
                    "version": stored_project["localization"]["version"],
                }
            return out
        except Exception:
            if incoming.exists():
                shutil.rmtree(incoming, ignore_errors=True)
            raise

    def directory(self, project_id: str) -> Path:
        return self._dir(project_id)

    def _dir(self, project_id: str) -> Path:
        if not project_id or "/" in project_id or project_id.startswith("."):
            raise MappingError("MAPPING_INPUT_INVALID", "地图不存在", status=404)
        path = (self.root / project_id).resolve()
        if path.parent != self.root.resolve() or not path.is_dir():
            raise MappingError("MAPPING_INPUT_INVALID", "地图不存在", status=404)
        return path
