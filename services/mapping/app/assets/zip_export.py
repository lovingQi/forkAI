"""导出便携地图工程 ZIP：
- export_zip：完整工程（project.json + representations 声明的全部普通文件）
- export_runtime_zip：运行地图（仅 schema 2，剥离 engine-state 与 mapping_state.mcap）
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from ..errors import MappingError
from .map_store import build_runtime_project, is_safe_portable_path, validate_project


def _checked_file(directory: Path, rel: str) -> Path:
    if not is_safe_portable_path(rel):
        raise MappingError("MAPPING_RESULT_INVALID", f"工程路径不安全：{rel}")
    root = directory.resolve()
    # 先沿原始路径逐段检查符号链接（在 resolve 之前，避免 symlink 被静默跟踪）
    cursor = root
    for part in rel.split("/"):
        cursor = cursor / part
        if cursor.is_symlink():
            raise MappingError("MAPPING_RESULT_INVALID", f"工程不允许符号链接：{rel}")
    file_path = cursor.resolve()
    if root not in file_path.parents or not file_path.is_file():
        raise MappingError("MAPPING_RESULT_INVALID", f"工程缺少普通文件：{rel}")
    return file_path


def export_zip(directory: Path) -> bytes:
    project_path = directory / "project.json"
    if project_path.is_symlink() or not project_path.is_file():
        raise MappingError("MAPPING_INPUT_INVALID", "地图不存在", status=404)
    project = json.loads(project_path.read_text(encoding="utf-8"))
    if project.get("schemaVersion") == 2 or any(
        item.get("role") == "localization-map-3d" for item in project.get("representations") or []
    ):
        validate_project(project)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(project_path, "project.json")
        for item in project.get("representations") or []:
            rel = item["path"]
            file_path = _checked_file(directory, rel)
            archive.write(file_path, rel)
    return buf.getvalue()


def export_runtime_zip(directory: Path) -> bytes:
    project_path = directory / "project.json"
    if project_path.is_symlink() or not project_path.is_file():
        raise MappingError("MAPPING_INPUT_INVALID", "地图不存在", status=404)
    project = json.loads(project_path.read_text(encoding="utf-8"))
    runtime = build_runtime_project(project)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("project.json", json.dumps(runtime, ensure_ascii=False, indent=2) + "\n")
        for item in runtime["representations"]:
            rel = item["path"]
            file_path = _checked_file(directory, rel)
            archive.write(file_path, rel)
    return buf.getvalue()
