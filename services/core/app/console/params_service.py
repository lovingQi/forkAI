"""车端参数查看、校验、整段下发、文件级读写、统一备份恢复与 urobot 重启。"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from ..config import now_ms
from ..jarvis.client import JarvisError
from .params_catalog import (
    ALLOWED_TEXT_EXTS,
    BLOCKED_TOP_DIRS,
    LEGACY_JARVIS_SUBDIRS,
    MAX_FILE_BYTES,
    RUNTIME_SECTION_META,
    WHITELIST_FILES,
    build_quick_card_specs,
    enrich_runtime_item,
)

_TYPES = ("int", "double", "bool", "string")
_BACKUP_NAME_RE = re.compile(
    r"(\.bak($|\.)|\.swp$|\.tmp$|\.old$|_old$|\.before-|\.json\d+$|\.jsonbak$|~$)",
    re.IGNORECASE,
)


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _type_ok(typ: str, value) -> bool:
    if typ == "bool":
        return isinstance(value, bool)
    if typ == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if typ == "double":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if typ == "string":
        return isinstance(value, str)
    return False


def _vel_moving(state: dict) -> bool:
    vel = state.get("vel")
    vx = vy = 0.0
    try:
        if isinstance(vel, str):
            parts = vel.split(",")
            vx = float(parts[0] or 0)
            vy = float(parts[1] or 0) if len(parts) > 1 else 0.0
        elif isinstance(vel, (list, tuple)) and vel:
            vx = float(vel[0] or 0)
            vy = float(vel[1] or 0) if len(vel) > 1 else 0.0
    except (TypeError, ValueError):
        return False
    return abs(vx) > 10 or abs(vy) > 10


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _get_json_path(obj: Any, dotted_path: str) -> tuple[bool, Any]:
    cur = obj
    for seg in dotted_path.split("."):
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        else:
            return False, None
    return True, cur


def _set_json_path(obj: Any, dotted_path: str, value: Any) -> tuple[bool, Any]:
    parts = dotted_path.split(".")
    cur = obj
    for seg in parts[:-1]:
        if isinstance(cur, dict) and seg in cur and isinstance(cur[seg], dict):
            cur = cur[seg]
        else:
            return False, None
    leaf = parts[-1]
    if not isinstance(cur, dict) or leaf not in cur:
        return False, None
    old = cur[leaf]
    cur[leaf] = value
    return True, old


def _is_backup_filename(name: str) -> bool:
    if not name or name.startswith("."):
        return True
    if _BACKUP_NAME_RE.search(name):
        return True
    # 过滤类似 laser3.json兴颂 或无后缀数字备份（如 "1"）
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_TEXT_EXTS:
        return True
    return False


class ParamsService:
    def __init__(self, cfg: dict, jarvis, store, sessions, flow_engine=None):
        self._cfg = cfg
        self._jarvis = jarvis
        self._store = store
        self._sessions = sessions
        self._flow_engine = flow_engine
        self._calibration = None
        params = (cfg.get("console") or {}).get("params") or {}
        self._editable_sections = set(params.get("editableSections") or [])
        env_root = os.environ.get("FORKAI_JARVIS_PARAMS_DIR", "").strip()
        cfg_root = str(params.get("jarvisParamsRoot") or "/usr/local/urobot/params").strip()
        self._params_root = Path(env_root or cfg_root)
        self._restart_service = str(params.get("restartService") or "urobot.service").strip() or "urobot.service"

    def set_calibration(self, calibration) -> None:
        self._calibration = calibration

    def _calibration_running(self) -> bool:
        return self._calibration is not None and bool(getattr(self._calibration, "is_busy", False))

    @property
    def params_root(self) -> Path:
        return self._params_root

    def _root_available(self) -> bool:
        return self._params_root.is_dir()

    def _safe_resolve(self, rel_path: str) -> tuple[str | None, Path | None, str | None]:
        """校验相对路径，防止越权访问、屏蔽目录或非法文件。"""
        if not self._root_available():
            return None, None, "params_root_unavailable"
        raw = str(rel_path or "").strip().replace("\\", "/").lstrip("/")
        if not raw or "\x00" in raw:
            return None, None, "invalid_path"
        parts = [p for p in raw.split("/") if p]
        if not parts or any(p in (".", "..") for p in parts):
            return None, None, "invalid_path"
        if parts[0] in BLOCKED_TOP_DIRS:
            return None, None, "blocked_path"
        if any(p.startswith(".") for p in parts):
            return None, None, "blocked_path"
        if _is_backup_filename(parts[-1]):
            return None, None, "blocked_file_type"
        norm_rel = "/".join(parts)
        try:
            root_real = self._params_root.resolve(strict=True)
            target = (root_real / norm_rel).resolve(strict=False)
            target.relative_to(root_real)
        except (OSError, ValueError):
            return None, None, "invalid_path"
        return norm_rel, target, None

    def _read_json_silent(self, rel_path: str) -> dict | None:
        norm, target, err = self._safe_resolve(rel_path)
        if err or not target or not target.is_file():
            return None
        try:
            if target.stat().st_size > MAX_FILE_BYTES:
                return None
            data = json.loads(target.read_text(encoding="utf-8", errors="strict"))
            return data if isinstance(data, dict) else None
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None

    def _detect_robot_sub_type(self) -> str:
        params_json = self._read_json_silent("params.json")
        if isinstance(params_json, dict):
            robot = params_json.get("robot")
            if isinstance(robot, dict):
                sub = str(robot.get("robot_sub_type") or "").strip()
                if sub:
                    return sub
        adapter = self._read_json_silent("device/robot_adapter.json")
        if isinstance(adapter, dict) and adapter:
            if "R1500" in adapter:
                return "R1500"
            return str(next(iter(adapter.keys())))
        return "R1500"

    def _collect_active_refs(self) -> dict[str, list[str]]:
        """解析 jarvis/robot.json、jarvis/site-nodes.json、params.json 识别活跃引用的文件。"""
        refs: dict[str, list[str]] = {}
        if not self._root_available():
            return refs
        try:
            root_real = self._params_root.resolve(strict=True)
        except OSError:
            return refs

        def add_ref(candidate: str, source: str) -> None:
            s = str(candidate or "").strip()
            if not s:
                return
            p = Path(s)
            if p.is_absolute():
                try:
                    rel = p.resolve(strict=False).relative_to(root_real).as_posix()
                except ValueError:
                    return
            else:
                rel = s.lstrip("/")
            if rel and not rel.endswith("/"):
                refs.setdefault(rel, [])
                if source not in refs[rel]:
                    refs[rel].append(source)

        def walk_strings(obj: Any, source: str) -> None:
            if isinstance(obj, str):
                if obj.endswith((".json", ".yaml", ".yml", ".conf")):
                    add_ref(obj, source)
            elif isinstance(obj, dict):
                for v in obj.values():
                    walk_strings(v, source)
            elif isinstance(obj, list):
                for v in obj:
                    walk_strings(v, source)

        for entry in ("jarvis/robot.json", "jarvis/site-nodes.json"):
            data = self._read_json_silent(entry)
            if data is not None:
                add_ref(entry, "jarvis_bringup")
                walk_strings(data, entry)

        params_json = self._read_json_silent("params.json")
        if isinstance(params_json, dict):
            add_ref("params.json", "jarvis-g")
            for sec, meta in params_json.items():
                if isinstance(meta, dict):
                    p = str(meta.get("params_path") or "").strip()
                    if p and not p.endswith("/"):
                        add_ref(p, f"params.json:{sec}")
        return refs

    # ------------------------------------------------------------------
    # jarvis-g 运行时参数通道（向后兼容）
    # ------------------------------------------------------------------

    async def _raw(self) -> dict:
        data = await self._jarvis.get_params()
        params = data.get("params") if isinstance(data, dict) else None
        return params if isinstance(params, dict) else {}

    def _item_editable(self, section: str, meta: dict) -> bool:
        if section not in self._editable_sections:
            return False
        if meta.get("readonly") is True:
            return False
        return True

    def _build_quick_cards(self, sections: dict, robot_sub_type: str) -> list[dict[str, Any]]:
        specs = build_quick_card_specs(robot_sub_type)
        file_cache: dict[str, dict | None] = {}

        def get_file(rel: str) -> dict | None:
            if rel not in file_cache:
                file_cache[rel] = self._read_json_silent(rel)
            return file_cache[rel]

        cards_out = []
        for card in specs:
            summaries = []
            for sk in card.get("summaryKeys") or []:
                val = None
                if sk["source"] == "runtime":
                    item = ((sections.get(sk["section"]) or {}).get("items") or {}).get(sk["key"])
                    if isinstance(item, dict):
                        val = item.get("default")
                else:
                    doc = get_file(sk["file"])
                    if doc is not None:
                        found, v = _get_json_path(doc, sk["path"])
                        if found:
                            val = v
                summaries.append(
                    {
                        "label": sk["label"],
                        "value": val,
                        "unit": sk.get("unit") or "",
                    }
                )

            groups_out = []
            for grp in card.get("groups") or []:
                src = grp["source"]
                fields_out = []
                if src == "runtime":
                    sec = grp["section"]
                    sec_data = sections.get(sec) or {}
                    sec_items = sec_data.get("items") or {}
                    for f in grp.get("fields") or []:
                        key = f["key"]
                        meta = sec_items.get(key)
                        if not isinstance(meta, dict):
                            continue
                        fields_out.append(
                            {
                                "id": f"runtime:{sec}:{key}",
                                "source": "runtime",
                                "section": sec,
                                "key": key,
                                "name_zh": meta.get("name_zh") or key,
                                "desc_zh": meta.get("desc_zh") or meta.get("desc") or "",
                                "unit": meta.get("unit") or "",
                                "type": meta.get("type") or "string",
                                "ranges": meta.get("ranges") or [],
                                "default": meta.get("default"),
                                "editable": bool(meta.get("editable")),
                                "effect": grp.get("effect") or meta.get("effect") or "restart_urobot",
                            }
                        )
                    groups_out.append(
                        {
                            "id": grp["id"],
                            "title": grp["title"],
                            "source": "runtime",
                            "section": sec,
                            "effect": grp.get("effect") or "restart_urobot",
                            "available": bool(sec_items),
                            "fields": fields_out,
                        }
                    )
                else:
                    rel = grp["file"]
                    doc = get_file(rel)
                    sha = ""
                    if doc is not None:
                        _, fp, err = self._safe_resolve(rel)
                        if not err and fp and fp.is_file():
                            try:
                                sha = _sha256_text(fp.read_text(encoding="utf-8"))
                            except OSError:
                                sha = ""
                    for f in grp.get("fields") or []:
                        fpath = f["path"]
                        found, val = _get_json_path(doc, fpath) if doc is not None else (False, None)
                        if not found:
                            continue
                        inferred_type = f.get("type")
                        if not inferred_type:
                            if isinstance(val, bool):
                                inferred_type = "bool"
                            elif isinstance(val, int):
                                inferred_type = "int"
                            elif isinstance(val, float):
                                inferred_type = "double"
                            else:
                                inferred_type = "string"
                        fields_out.append(
                            {
                                "id": f"file:{rel}:{fpath}",
                                "source": "file",
                                "file": rel,
                                "path": fpath,
                                "key": fpath,
                                "name_zh": f.get("name_zh") or fpath,
                                "desc_zh": f.get("desc_zh") or "",
                                "unit": f.get("unit") or "",
                                "type": inferred_type,
                                "ranges": f.get("ranges") or [],
                                "default": val,
                                "editable": rel in WHITELIST_FILES,
                                "effect": grp.get("effect") or "restart_urobot",
                            }
                        )
                    groups_out.append(
                        {
                            "id": grp["id"],
                            "title": grp["title"],
                            "source": "file",
                            "file": rel,
                            "sha256": sha,
                            "effect": grp.get("effect") or "restart_urobot",
                            "available": doc is not None,
                            "fields": fields_out,
                        }
                    )

            cards_out.append(
                {
                    "id": card["id"],
                    "title": card["title"],
                    "subtitle": card["subtitle"],
                    "icon": card.get("icon") or "",
                    "previewFocus": card.get("previewFocus"),
                    "summaries": summaries,
                    "groups": groups_out,
                }
            )
        return cards_out

    def _read_ros_lasers_preview(self) -> dict[str, Any]:
        """提取 jarvis/sensors/lasers.json 与 lidars.json 的精简几何信息用于右侧 3D 预览。"""
        out: dict[str, Any] = {}
        lasers = self._read_json_silent("jarvis/sensors/lasers.json")
        if isinstance(lasers, dict):
            for name in ("front", "back", "left", "right", "back_left", "back_right"):
                cfg = lasers.get(name)
                if isinstance(cfg, dict):
                    out[name] = {
                        "enable": bool(cfg.get("enable")),
                        "x_m": _num(cfg.get("x_m")) or 0.0,
                        "y_m": _num(cfg.get("y_m")) or 0.0,
                        "yaw_deg": (_num(cfg.get("yaw_deg")) or 0.0) + (_num(cfg.get("delta_yaw_deg")) or 0.0),
                        "angle_min": _num(cfg.get("scan_start_angle")) if _num(cfg.get("scan_start_angle")) is not None else -135.0,
                        "angle_max": _num(cfg.get("scan_end_angle")) if _num(cfg.get("scan_end_angle")) is not None else 135.0,
                        "range_min": _num(cfg.get("scan_min_range")) if _num(cfg.get("scan_min_range")) is not None else 0.05,
                        "range_max": _num(cfg.get("scan_max_range")) if _num(cfg.get("scan_max_range")) is not None else 20.0,
                        "flipped": bool(cfg.get("scan_inverted")),
                    }
        return out

    async def get_view(self) -> dict:
        raw = await self._raw()
        sections = {}
        section_meta = {}
        for section, items in raw.items():
            if not isinstance(items, dict):
                continue
            view_items = {}
            for key, meta in items.items():
                if not isinstance(meta, dict):
                    continue
                enriched = enrich_runtime_item(section, key, meta)
                enriched["editable"] = self._item_editable(section, enriched)
                view_items[key] = enriched
            sections[section] = {
                "editable": section in self._editable_sections,
                "items": view_items,
            }
            smeta = RUNTIME_SECTION_META.get(section)
            if smeta:
                section_meta[section] = dict(smeta)
            elif section.startswith("task-"):
                section_meta[section] = {
                    "title": f"任务默认参数 ({section})",
                    "group": "task",
                    "effect": "restart_urobot",
                    "desc": "routes/task.json 对应任务类型的默认配置",
                }
            elif section.startswith("info-"):
                section_meta[section] = {
                    "title": f"基础信息 ({section})",
                    "group": "system",
                    "effect": "restart_urobot",
                    "desc": "service/info.json 拆分子项",
                }
            else:
                section_meta[section] = {
                    "title": section,
                    "group": "other",
                    "effect": "restart_urobot",
                    "desc": "",
                }

        robot_sub_type = self._detect_robot_sub_type()
        quick_cards = self._build_quick_cards(sections, robot_sub_type)
        return {
            "sections": sections,
            "sectionMeta": section_meta,
            "quickCards": quick_cards,
            "rosLasers": self._read_ros_lasers_preview(),
            "robotSubType": robot_sub_type,
            "paramsRoot": str(self._params_root),
            "paramsRootAvailable": self._root_available(),
            "pendingRestart": self._store.get_pending_restart(),
            "restartService": self._restart_service,
        }

    async def robot_moving(self) -> bool:
        state = await self._jarvis.get_state()
        if not isinstance(state, dict):
            return False
        if _vel_moving(state):
            return True
        mode = str(state.get("mode") or "")
        return mode not in ("Idle", "Stop", "Stopped", "")

    def _flow_running(self) -> bool:
        fe = self._flow_engine
        if fe is None:
            return False
        try:
            st = fe.status()
            if isinstance(st, dict):
                return str(st.get("state") or "").lower() in ("running", "paused")
        except Exception:
            return False
        return False

    def _validate(self, raw: dict, changes: dict) -> list:
        details = []
        if not isinstance(changes, dict) or not changes:
            details.append({"section": "", "key": "", "reason": "empty"})
            return details
        for section, items in changes.items():
            if section not in raw or not isinstance(raw.get(section), dict):
                details.append({"section": section, "key": "", "reason": "unknown_section"})
                continue
            if not isinstance(items, dict):
                details.append({"section": section, "key": "", "reason": "invalid_section"})
                continue
            for key, value in items.items():
                meta = raw[section].get(key)
                if not isinstance(meta, dict):
                    details.append({"section": section, "key": key, "reason": "unknown_key"})
                    continue
                enriched = enrich_runtime_item(section, key, meta)
                if not self._item_editable(section, enriched):
                    details.append({"section": section, "key": key, "reason": "readonly"})
                    continue
                typ = str(enriched.get("type") or "")
                if typ not in _TYPES or not _type_ok(typ, value):
                    details.append({"section": section, "key": key, "reason": "type"})
                    continue
                ranges = enriched.get("ranges") or []
                if typ in ("int", "double") and isinstance(ranges, list) and len(ranges) >= 2:
                    lo, hi = _num(ranges[0]), _num(ranges[1])
                    cur = _num(value)
                    if lo is None or hi is None or cur is None or cur < lo or cur > hi:
                        details.append({"section": section, "key": key, "reason": "range"})
        return details

    def _snapshot(self, raw: dict) -> dict:
        snap = {}
        for section, items in raw.items():
            if not isinstance(items, dict):
                continue
            snap[section] = {}
            for key, meta in items.items():
                if isinstance(meta, dict) and "default" in meta:
                    snap[section][key] = meta["default"]
        return snap

    def _merge(self, raw: dict, changes: dict) -> dict:
        merged = {}
        for section, items in changes.items():
            current = {}
            for key, meta in (raw.get(section) or {}).items():
                if isinstance(meta, dict) and "default" in meta:
                    current[key] = meta["default"]
            current.update(items)
            merged[section] = current
        return merged

    async def _write(self, payload: dict) -> None:
        try:
            res = await self._jarvis.post_config(payload)
        except JarvisError as e:
            raise JarvisError(str(e)) from e
        if isinstance(res, dict) and res.get("succeed") is False:
            raise JarvisError(str(res.get("error") or "config rejected"))

    async def apply(self, client_id: str, changes: dict, confirm: bool) -> dict:
        if not self._sessions.has_site(client_id):
            return {"ok": False, "status": 403, "error": "no_site"}
        if not confirm:
            return {"ok": False, "status": 400, "error": "confirm_required"}
        if self._calibration_running():
            return {"ok": False, "status": 409, "error": "calibration_running"}
        if self._flow_running():
            return {"ok": False, "status": 409, "error": "flow_running"}
        try:
            if await self.robot_moving():
                return {"ok": False, "status": 409, "error": "robot_moving"}
            raw = await self._raw()
        except JarvisError as e:
            return {"ok": False, "status": 502, "error": str(e)}
        details = self._validate(raw, changes)
        if details:
            return {"ok": False, "status": 400, "error": "invalid_params", "details": details}
        before = self._snapshot(raw)
        merged = self._merge(raw, changes)
        targets_str = ",".join(sorted(merged.keys()))
        backup_id = self._store.add_backup(
            client_id,
            {k: before.get(k, {}) for k in merged},
            kind="runtime",
            target=targets_str,
            summary=f"运行时参数段 {targets_str}",
        )
        try:
            await self._write(merged)
        except JarvisError as e:
            return {"ok": False, "status": 502, "error": str(e), "backupId": backup_id}

        needs_restart = []
        for sec in merged.keys():
            eff = (RUNTIME_SECTION_META.get(sec) or {}).get("effect") or "restart_urobot"
            if eff != "immediate":
                needs_restart.append(sec)
                self._store.mark_pending_restart(f"jarvis-g:{sec}")

        self._store.append_log(
            {
                "ts": now_ms(),
                "clientId": client_id,
                "action": "apply",
                "kind": "runtime",
                "target": targets_str,
                "changes": changes,
                "backupId": backup_id,
                "restartRequired": bool(needs_restart),
            }
        )
        return {
            "ok": True,
            "backupId": backup_id,
            "restartRequired": bool(needs_restart),
            "pendingRestart": self._store.get_pending_restart(),
        }

    # ------------------------------------------------------------------
    # 文件级配置目录树 / 读取 / Patch / 高级 JSON 保存
    # ------------------------------------------------------------------

    def list_file_tree(self) -> dict:
        if not self._root_available():
            return {
                "available": False,
                "root": str(self._params_root),
                "rosTree": [],
                "businessTree": [],
                "counts": {"ros": 0, "business": 0, "whitelist": 0},
            }

        active_refs = self._collect_active_refs()
        ros_nodes: dict[str, dict] = {}
        biz_nodes: dict[str, dict] = {}
        counts = {"ros": 0, "business": 0, "whitelist": 0}

        def insert_node(tree_map: dict[str, dict], rel_parts: list[str], file_info: dict) -> None:
            cur_map = tree_map
            for idx, part in enumerate(rel_parts):
                is_leaf = idx == len(rel_parts) - 1
                if is_leaf:
                    cur_map[part] = file_info
                else:
                    folder = cur_map.get(part)
                    if not folder or folder.get("type") != "dir":
                        folder_path = "/".join(rel_parts[: idx + 1])
                        folder = {
                            "type": "dir",
                            "name": part,
                            "path": folder_path,
                            "legacy": part in LEGACY_JARVIS_SUBDIRS and rel_parts[0] == "jarvis",
                            "_children": {},
                        }
                        cur_map[part] = folder
                    cur_map = folder["_children"]

        def finalize(tree_map: dict[str, dict]) -> list[dict]:
            dirs = []
            files = []
            for key in sorted(tree_map.keys()):
                node = tree_map[key]
                if node.get("type") == "dir":
                    children = finalize(node.pop("_children"))
                    if children:
                        node["children"] = children
                        dirs.append(node)
                else:
                    files.append(node)
            return dirs + files

        root_real = self._params_root.resolve(strict=True)
        for dirpath, dirnames, filenames in os.walk(root_real):
            rel_dir = Path(dirpath).relative_to(root_real).as_posix()
            # 剪枝屏蔽目录和隐藏目录
            dirnames[:] = sorted(
                d
                for d in dirnames
                if not d.startswith(".") and not (rel_dir == "." and d in BLOCKED_TOP_DIRS)
            )
            for fname in sorted(filenames):
                if _is_backup_filename(fname):
                    continue
                fpath = Path(dirpath) / fname
                try:
                    st = fpath.stat()
                except OSError:
                    continue
                if st.st_size > MAX_FILE_BYTES:
                    continue
                rel = fname if rel_dir == "." else f"{rel_dir}/{fname}"
                norm, _, err = self._safe_resolve(rel)
                if err or not norm:
                    continue
                wmeta = WHITELIST_FILES.get(norm)
                is_ros = norm.startswith("jarvis/")
                is_legacy = is_ros and len(norm.split("/")) >= 2 and norm.split("/")[1] in LEGACY_JARVIS_SUBDIRS
                info = {
                    "type": "file",
                    "name": fname,
                    "path": norm,
                    "label": (wmeta or {}).get("label") or fname,
                    "desc": (wmeta or {}).get("desc") or "",
                    "whitelist": wmeta is not None,
                    "highRisk": bool((wmeta or {}).get("highRisk")),
                    "restartScope": (wmeta or {}).get("restartScope") or "restart_urobot",
                    "activeRef": norm in active_refs,
                    "referencedBy": active_refs.get(norm) or [],
                    "legacy": is_legacy and norm not in active_refs,
                    "isJson": fpath.suffix.lower() == ".json",
                    "size": st.st_size,
                    "mtime": int(st.st_mtime * 1000),
                }
                if wmeta is not None:
                    counts["whitelist"] += 1
                if is_ros:
                    counts["ros"] += 1
                    insert_node(ros_nodes, norm.split("/"), info)
                else:
                    counts["business"] += 1
                    insert_node(biz_nodes, norm.split("/"), info)

        return {
            "available": True,
            "root": str(self._params_root),
            "rosTree": finalize(ros_nodes),
            "businessTree": finalize(biz_nodes),
            "counts": counts,
        }

    @staticmethod
    def _format_value_preview(val: Any) -> str:
        if isinstance(val, str):
            text = val
        else:
            try:
                text = json.dumps(val, ensure_ascii=False)
            except (TypeError, ValueError):
                text = str(val)
        return text if len(text) <= 120 else text[:117] + "..."

    @staticmethod
    def _find_key_line(lines: list[str], key_path: str, leaf_key: str, q_lower: str) -> int:
        segs = [re.sub(r"\[\d+\]$", "", s) for s in key_path.split(".") if s]
        start_idx = 0
        for parent in segs[:-1]:
            needle = f'"{parent}"'
            for i in range(start_idx, len(lines)):
                if needle in lines[i]:
                    start_idx = i
                    break
        if leaf_key:
            leaf_needle = f'"{leaf_key}"'
            for i in range(start_idx, len(lines)):
                if leaf_needle in lines[i]:
                    return i + 1
            for i, line in enumerate(lines):
                if leaf_needle in line:
                    return i + 1
        if q_lower:
            for i, line in enumerate(lines):
                if q_lower in line.lower():
                    return i + 1
        return 1

    def search_files(self, query: str, limit: int = 80) -> dict:
        """跨磁盘配置文件按参数 key/路径/文本只读检索（复用目录树安全边界）。"""
        q = str(query or "").strip()
        try:
            max_items = max(1, min(int(limit or 80), 200))
        except (TypeError, ValueError):
            max_items = 80
        if not self._root_available():
            return {
                "available": False,
                "query": q,
                "items": [],
                "total": 0,
                "truncated": False,
            }
        if not q:
            return {
                "available": True,
                "query": "",
                "items": [],
                "total": 0,
                "truncated": False,
            }

        q_lower = q.lower()
        tokens = [t for t in re.split(r"[.\[\]\s/]+", q_lower) if t]
        active_refs = self._collect_active_refs()
        root_real = self._params_root.resolve(strict=True)
        scored_hits: list[tuple[tuple, dict[str, Any]]] = []

        for dirpath, dirnames, filenames in os.walk(root_real):
            rel_dir = Path(dirpath).relative_to(root_real).as_posix()
            dirnames[:] = sorted(
                d
                for d in dirnames
                if not d.startswith(".") and not (rel_dir == "." and d in BLOCKED_TOP_DIRS)
            )
            for fname in sorted(filenames):
                if _is_backup_filename(fname):
                    continue
                fpath = Path(dirpath) / fname
                try:
                    st = fpath.stat()
                except OSError:
                    continue
                if st.st_size > MAX_FILE_BYTES:
                    continue
                rel = fname if rel_dir == "." else f"{rel_dir}/{fname}"
                norm, _, err = self._safe_resolve(rel)
                if err or not norm:
                    continue
                try:
                    raw_text = fpath.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue

                raw_lower = raw_text.lower()
                if q_lower not in raw_lower and not (tokens and all(tok in raw_lower for tok in tokens)):
                    continue

                wmeta = WHITELIST_FILES.get(norm)
                is_ros = norm.startswith("jarvis/")
                is_active = norm in active_refs
                is_legacy = (
                    is_ros
                    and len(norm.split("/")) >= 2
                    and norm.split("/")[1] in LEGACY_JARVIS_SUBDIRS
                    and not is_active
                )
                file_label = (wmeta or {}).get("label") or fname
                whitelist = wmeta is not None
                high_risk = bool((wmeta or {}).get("highRisk")) or (wmeta is None)
                lines = raw_text.splitlines()
                file_hits = 0

                is_json = fpath.suffix.lower() == ".json"
                parsed = None
                if is_json:
                    try:
                        parsed = json.loads(raw_text)
                    except json.JSONDecodeError:
                        parsed = None

                if parsed is not None:
                    leaves: list[tuple[str, str, Any]] = []

                    def walk_json(obj: Any, prefix: str, leaf: str) -> None:
                        if len(leaves) >= 4000:
                            return
                        if isinstance(obj, dict):
                            if not obj:
                                if prefix:
                                    leaves.append((prefix, leaf, {}))
                                return
                            for k, v in obj.items():
                                k_str = str(k)
                                nxt = f"{prefix}.{k_str}" if prefix else k_str
                                walk_json(v, nxt, k_str)
                        elif isinstance(obj, list):
                            if any(isinstance(el, (dict, list)) for el in obj):
                                for idx, el in enumerate(obj):
                                    nxt = f"{prefix}[{idx}]" if prefix else f"[{idx}]"
                                    walk_json(el, nxt, leaf)
                            else:
                                leaves.append((prefix or "(root)", leaf, obj))
                        else:
                            leaves.append((prefix or "(root)", leaf, obj))

                    walk_json(parsed, "", "")

                    for key_path, leaf_key, val in leaves:
                        kp_lower = key_path.lower()
                        lf_lower = leaf_key.lower()
                        val_preview = self._format_value_preview(val)
                        rank = None
                        match_in = "key"

                        if lf_lower == q_lower:
                            rank = 0
                        elif kp_lower == q_lower:
                            rank = 1
                        elif lf_lower.startswith(q_lower):
                            rank = 2
                        elif q_lower in kp_lower:
                            rank = 3
                        elif len(tokens) > 1 and all(tok in kp_lower for tok in tokens):
                            rank = 4
                        elif q_lower in val_preview.lower():
                            rank = 5
                            match_in = "value"

                        if rank is None:
                            continue

                        line_no = self._find_key_line(lines, key_path, leaf_key, q_lower)
                        sort_key = (
                            rank,
                            0 if is_active else 1,
                            0 if whitelist else 1,
                            1 if is_legacy else 0,
                            norm,
                            key_path,
                        )
                        scored_hits.append(
                            (
                                sort_key,
                                {
                                    "path": norm,
                                    "fileName": fname,
                                    "fileLabel": file_label,
                                    "scope": "ros" if is_ros else "business",
                                    "keyPath": key_path,
                                    "leafKey": leaf_key,
                                    "valuePreview": val_preview,
                                    "line": line_no,
                                    "matchIn": match_in,
                                    "whitelist": whitelist,
                                    "highRisk": high_risk,
                                    "activeRef": is_active,
                                    "legacy": is_legacy,
                                },
                            )
                        )
                        file_hits += 1
                        if file_hits >= 25:
                            break
                else:
                    for idx, line in enumerate(lines, start=1):
                        ll = line.lower()
                        if q_lower in ll or (len(tokens) > 1 and all(tok in ll for tok in tokens)):
                            snippet = line.strip()
                            if len(snippet) > 120:
                                snippet = snippet[:117] + "..."
                            sort_key = (
                                6,
                                0 if is_active else 1,
                                0 if whitelist else 1,
                                1 if is_legacy else 0,
                                norm,
                                str(idx),
                            )
                            scored_hits.append(
                                (
                                    sort_key,
                                    {
                                        "path": norm,
                                        "fileName": fname,
                                        "fileLabel": file_label,
                                        "scope": "ros" if is_ros else "business",
                                        "keyPath": "",
                                        "leafKey": "",
                                        "valuePreview": snippet,
                                        "line": idx,
                                        "matchIn": "text",
                                        "whitelist": whitelist,
                                        "highRisk": high_risk,
                                        "activeRef": is_active,
                                        "legacy": is_legacy,
                                    },
                                )
                            )
                            file_hits += 1
                            if file_hits >= 10:
                                break

        scored_hits.sort(key=lambda pair: pair[0])
        total = len(scored_hits)
        items = [item for _, item in scored_hits[:max_items]]
        return {
            "available": True,
            "query": q,
            "items": items,
            "total": total,
            "truncated": total > max_items,
        }

    def read_file(self, rel_path: str) -> dict:
        norm, target, err = self._safe_resolve(rel_path)
        if err or not norm or not target:
            return {"ok": False, "status": 400 if err != "params_root_unavailable" else 503, "error": err or "invalid_path"}
        if not target.is_file():
            return {"ok": False, "status": 404, "error": "file_not_found"}
        try:
            st = target.stat()
            if st.st_size > MAX_FILE_BYTES:
                return {"ok": False, "status": 413, "error": "file_too_large"}
            raw_text = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            return {"ok": False, "status": 500, "error": str(e)}

        is_json = target.suffix.lower() == ".json"
        parsed = None
        json_error = ""
        if is_json:
            try:
                parsed = json.loads(raw_text)
            except json.JSONDecodeError as e:
                json_error = str(e)

        wmeta = WHITELIST_FILES.get(norm)
        refs = self._collect_active_refs().get(norm) or []
        return {
            "ok": True,
            "file": {
                "path": norm,
                "name": target.name,
                "label": (wmeta or {}).get("label") or target.name,
                "desc": (wmeta or {}).get("desc") or "",
                "content": raw_text,
                "parsed": parsed,
                "isJson": is_json,
                "jsonError": json_error,
                "sha256": _sha256_text(raw_text),
                "size": st.st_size,
                "mtime": int(st.st_mtime * 1000),
                "whitelist": wmeta is not None,
                "writable": wmeta is not None and is_json,
                "advancedWritable": is_json,
                "highRisk": bool((wmeta or {}).get("highRisk")) or (wmeta is None),
                "restartScope": (wmeta or {}).get("restartScope") or "restart_urobot",
                "activeRef": bool(refs),
                "referencedBy": refs,
            },
        }

    def _atomic_write_text(self, target: Path, text: str) -> None:
        old_mode = None
        if target.exists():
            try:
                old_mode = target.stat().st_mode & 0o777
            except OSError:
                old_mode = None
        tmp = target.with_name(f".{target.name}.forkai.{os.getpid()}.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if old_mode is not None:
            try:
                os.chmod(tmp, old_mode)
            except OSError:
                pass
        os.replace(tmp, target)

    async def _check_write_guards(self, client_id: str, confirm: bool) -> dict | None:
        if not self._sessions.has_site(client_id):
            return {"ok": False, "status": 403, "error": "no_site"}
        if not confirm:
            return {"ok": False, "status": 400, "error": "confirm_required"}
        if self._calibration_running():
            return {"ok": False, "status": 409, "error": "calibration_running"}
        if self._flow_running():
            return {"ok": False, "status": 409, "error": "flow_running"}
        try:
            if await self.robot_moving():
                return {"ok": False, "status": 409, "error": "robot_moving"}
        except JarvisError:
            # 允许在 jarvis 离线/故障时依然能修配置文件以恢复车端
            pass
        return None

    async def patch_file(
        self,
        client_id: str,
        rel_path: str,
        patches: dict[str, Any],
        confirm: bool,
        expected_sha256: str | None = None,
        unlock_advanced: bool = False,
    ) -> dict:
        guard = await self._check_write_guards(client_id, confirm)
        if guard:
            return guard
        if not isinstance(patches, dict) or not patches:
            return {"ok": False, "status": 400, "error": "invalid_params", "details": [{"path": "", "reason": "empty"}]}

        norm, target, err = self._safe_resolve(rel_path)
        if err or not norm or not target:
            return {"ok": False, "status": 400 if err != "params_root_unavailable" else 503, "error": err or "invalid_path"}
        if not target.is_file():
            return {"ok": False, "status": 404, "error": "file_not_found"}
        if target.suffix.lower() != ".json":
            return {"ok": False, "status": 400, "error": "not_json_file"}
        if norm not in WHITELIST_FILES and not unlock_advanced:
            return {"ok": False, "status": 403, "error": "advanced_unlock_required"}

        try:
            old_text = target.read_text(encoding="utf-8")
            old_obj = json.loads(old_text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            return {"ok": False, "status": 400, "error": f"parse_error: {e}"}
        if not isinstance(old_obj, dict):
            return {"ok": False, "status": 400, "error": "json_root_not_object"}

        cur_sha = _sha256_text(old_text)
        if expected_sha256 and expected_sha256 != cur_sha:
            return {"ok": False, "status": 409, "error": "file_conflict"}

        # 构建快捷字段的已知范围约束
        range_map: dict[str, tuple[str, list]] = {}
        for card in build_quick_card_specs(self._detect_robot_sub_type()):
            for grp in card.get("groups") or []:
                if grp.get("source") == "file" and grp.get("file") == norm:
                    for f in grp.get("fields") or []:
                        range_map[f["path"]] = (str(f.get("type") or ""), list(f.get("ranges") or []))

        new_obj = copy.deepcopy(old_obj)
        details = []
        applied_diff: dict[str, dict[str, Any]] = {}
        for dotted, new_val in patches.items():
            ok_found, cur_val = _get_json_path(new_obj, dotted)
            if not ok_found:
                details.append({"path": dotted, "reason": "unknown_key"})
                continue
            spec_type, spec_ranges = range_map.get(dotted, ("", []))
            # 若词典未声明类型，则按原值类型校验
            expected_type = spec_type
            if not expected_type:
                if isinstance(cur_val, bool):
                    expected_type = "bool"
                elif isinstance(cur_val, int):
                    expected_type = "int"
                elif isinstance(cur_val, float):
                    expected_type = "double"
                elif isinstance(cur_val, str):
                    expected_type = "string"
            if expected_type in _TYPES and not _type_ok(expected_type, new_val):
                details.append({"path": dotted, "reason": "type"})
                continue
            if expected_type in ("int", "double") and len(spec_ranges) >= 2:
                lo, hi = _num(spec_ranges[0]), _num(spec_ranges[1])
                cur_n = _num(new_val)
                if lo is None or hi is None or cur_n is None or cur_n < lo or cur_n > hi:
                    details.append({"path": dotted, "reason": "range"})
                    continue
            _set_json_path(new_obj, dotted, new_val)
            applied_diff[dotted] = {"from": cur_val, "to": new_val}

        if details:
            return {"ok": False, "status": 400, "error": "invalid_params", "details": details}

        new_text = json.dumps(new_obj, ensure_ascii=False, indent=2) + "\n"
        backup_id = self._store.add_backup(
            client_id,
            None,
            kind="file",
            target=norm,
            summary=f"修改 {norm} ({len(applied_diff)} 项)",
            content=old_text,
        )
        try:
            self._atomic_write_text(target, new_text)
        except OSError as e:
            return {"ok": False, "status": 500, "error": str(e), "backupId": backup_id}

        pending = self._store.mark_pending_restart(norm)
        self._store.append_log(
            {
                "ts": now_ms(),
                "clientId": client_id,
                "action": "file_patch",
                "kind": "file",
                "target": norm,
                "changes": applied_diff,
                "backupId": backup_id,
                "restartRequired": True,
            }
        )
        return {
            "ok": True,
            "path": norm,
            "sha256": _sha256_text(new_text),
            "backupId": backup_id,
            "restartRequired": True,
            "pendingRestart": pending,
        }

    async def save_file(
        self,
        client_id: str,
        rel_path: str,
        content: str,
        confirm: bool,
        expected_sha256: str | None = None,
        unlock_advanced: bool = False,
    ) -> dict:
        guard = await self._check_write_guards(client_id, confirm)
        if guard:
            return guard
        if not isinstance(content, str):
            return {"ok": False, "status": 400, "error": "invalid_params"}

        norm, target, err = self._safe_resolve(rel_path)
        if err or not norm or not target:
            return {"ok": False, "status": 400 if err != "params_root_unavailable" else 503, "error": err or "invalid_path"}
        if not target.is_file():
            return {"ok": False, "status": 404, "error": "file_not_found"}
        if target.suffix.lower() != ".json":
            return {"ok": False, "status": 400, "error": "not_json_file"}
        if norm not in WHITELIST_FILES and not unlock_advanced:
            return {"ok": False, "status": 403, "error": "advanced_unlock_required"}
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            return {"ok": False, "status": 413, "error": "file_too_large"}

        try:
            old_text = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            return {"ok": False, "status": 500, "error": str(e)}

        cur_sha = _sha256_text(old_text)
        if expected_sha256 and expected_sha256 != cur_sha:
            return {"ok": False, "status": 409, "error": "file_conflict"}

        try:
            new_parsed = json.loads(content)
        except json.JSONDecodeError as e:
            return {"ok": False, "status": 400, "error": "invalid_json", "details": [{"reason": str(e)}]}

        try:
            old_parsed = json.loads(old_text)
            if type(old_parsed) is not type(new_parsed):
                return {"ok": False, "status": 400, "error": "json_root_type_mismatch"}
        except json.JSONDecodeError:
            pass

        formatted = json.dumps(new_parsed, ensure_ascii=False, indent=2) + "\n"
        backup_id = self._store.add_backup(
            client_id,
            None,
            kind="file",
            target=norm,
            summary=f"高级 JSON 编辑 {norm}",
            content=old_text,
        )
        try:
            self._atomic_write_text(target, formatted)
        except OSError as e:
            return {"ok": False, "status": 500, "error": str(e), "backupId": backup_id}

        pending = self._store.mark_pending_restart(norm)
        self._store.append_log(
            {
                "ts": now_ms(),
                "clientId": client_id,
                "action": "file_save",
                "kind": "file",
                "target": norm,
                "backupId": backup_id,
                "unlockAdvanced": bool(unlock_advanced),
                "restartRequired": True,
            }
        )
        return {
            "ok": True,
            "path": norm,
            "sha256": _sha256_text(formatted),
            "content": formatted,
            "backupId": backup_id,
            "restartRequired": True,
            "pendingRestart": pending,
        }

    # ------------------------------------------------------------------
    # 统一备份恢复与 urobot.service 重启
    # ------------------------------------------------------------------

    async def restore(self, client_id: str, backup_id: str, confirm: bool) -> dict:
        if not self._sessions.has_site(client_id):
            return {"ok": False, "status": 403, "error": "no_site"}
        if not confirm:
            return {"ok": False, "status": 400, "error": "confirm_required"}
        if self._calibration_running():
            return {"ok": False, "status": 409, "error": "calibration_running"}
        if self._flow_running():
            return {"ok": False, "status": 409, "error": "flow_running"}
        saved = self._store.read_backup(backup_id)
        if not saved:
            return {"ok": False, "status": 400, "error": "invalid_params", "details": [{"section": "", "key": "", "reason": "backup"}]}

        kind = str(saved.get("kind") or ("file" if "content" in saved and "values" not in saved else "runtime"))
        if kind == "file":
            rel_path = str(saved.get("target") or "")
            old_content = saved.get("content")
            if not rel_path or not isinstance(old_content, str):
                return {"ok": False, "status": 400, "error": "invalid_params", "details": [{"reason": "backup"}]}
            norm, target, err = self._safe_resolve(rel_path)
            if err or not norm or not target:
                return {"ok": False, "status": 400, "error": err or "invalid_path"}
            try:
                if await self.robot_moving():
                    return {"ok": False, "status": 409, "error": "robot_moving"}
            except JarvisError:
                pass
            cur_text = target.read_text(encoding="utf-8") if target.is_file() else ""
            current_backup = self._store.add_backup(
                client_id,
                None,
                kind="file",
                target=norm,
                summary=f"恢复前自动快照 {norm}",
                content=cur_text,
            )
            try:
                self._atomic_write_text(target, old_content)
            except OSError as e:
                return {"ok": False, "status": 500, "error": str(e)}
            pending = self._store.mark_pending_restart(norm)
            self._store.append_log(
                {
                    "ts": now_ms(),
                    "clientId": client_id,
                    "action": "restore_file",
                    "kind": "file",
                    "target": norm,
                    "backupId": backup_id,
                    "currentBackupId": current_backup,
                    "restartRequired": True,
                }
            )
            return {
                "ok": True,
                "kind": "file",
                "target": norm,
                "backupId": backup_id,
                "currentBackupId": current_backup,
                "restartRequired": True,
                "pendingRestart": pending,
            }

        if not isinstance(saved.get("values"), dict):
            return {"ok": False, "status": 400, "error": "invalid_params", "details": [{"section": "", "key": "", "reason": "backup"}]}
        try:
            if await self.robot_moving():
                return {"ok": False, "status": 409, "error": "robot_moving"}
            raw = await self._raw()
            current_backup = self._store.add_backup(
                client_id,
                self._snapshot(raw),
                kind="runtime",
                target=",".join(sorted(saved["values"].keys())),
                summary="恢复前自动快照",
            )
            await self._write(saved["values"])
        except JarvisError as e:
            return {"ok": False, "status": 502, "error": str(e)}
        self._store.append_log(
            {
                "ts": now_ms(),
                "clientId": client_id,
                "action": "restore",
                "kind": "runtime",
                "target": ",".join(sorted(saved["values"].keys())),
                "backupId": backup_id,
                "currentBackupId": current_backup,
            }
        )
        return {"ok": True, "kind": "runtime", "backupId": backup_id, "currentBackupId": current_backup}

    async def restart_urobot(self, client_id: str, confirm: bool) -> dict:
        if not (self._sessions.is_local(client_id) or self._sessions.has_site(client_id)):
            return {"ok": False, "status": 403, "error": "no_site"}
        if not confirm:
            return {"ok": False, "status": 400, "error": "confirm_required"}
        if self._calibration_running():
            return {"ok": False, "status": 409, "error": "calibration_running"}
        if self._flow_running():
            return {"ok": False, "status": 409, "error": "flow_running"}
        try:
            if await self.robot_moving():
                return {"ok": False, "status": 409, "error": "robot_moving"}
        except JarvisError:
            # 车端服务已离线时允许触发重启恢复
            pass

        systemctl = shutil.which("systemctl")
        if not systemctl:
            return {"ok": False, "status": 501, "error": "restart_unavailable", "message": "当前环境不支持 systemctl 重启"}

        # 先确认目标 unit 存在，避免在开发机误报神秘错误
        try:
            probe = await asyncio.create_subprocess_exec(
                systemctl,
                "list-unit-files",
                self._restart_service,
                "--no-legend",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out_b, _ = await asyncio.wait_for(probe.communicate(), timeout=5.0)
            if self._restart_service not in out_b.decode(errors="replace"):
                return {
                    "ok": False,
                    "status": 501,
                    "error": "restart_unavailable",
                    "message": f"本机未安装 {self._restart_service}，无法执行车端重启",
                }
        except Exception as e:
            return {"ok": False, "status": 501, "error": "restart_unavailable", "message": str(e)}

        cmd = [systemctl, "restart", self._restart_service]
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            sudo = shutil.which("sudo")
            if not sudo:
                return {"ok": False, "status": 501, "error": "restart_unavailable", "message": "需要 root 或免密 sudo 权限执行重启"}
            cmd = [sudo, "-n", *cmd]

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, err_b = await asyncio.wait_for(proc.communicate(), timeout=30.0)
        except asyncio.TimeoutError:
            return {"ok": False, "status": 504, "error": "restart_timeout", "message": f"重启 {self._restart_service} 超时"}
        except OSError as e:
            return {"ok": False, "status": 500, "error": "restart_failed", "message": str(e)}

        if proc.returncode != 0:
            err_msg = err_b.decode(errors="replace").strip() or f"exit {proc.returncode}"
            return {"ok": False, "status": 500, "error": "restart_failed", "message": err_msg}

        pending = self._store.clear_pending_restart()
        self._store.append_log(
            {
                "ts": now_ms(),
                "clientId": client_id,
                "action": "restart_service",
                "kind": "service",
                "target": self._restart_service,
            }
        )
        return {
            "ok": True,
            "service": self._restart_service,
            "restartedAt": now_ms(),
            "estimatedRecoverySec": 45,
            "pendingRestart": pending,
            "message": f"已触发重启 {self._restart_service}，车端导航与 jarvis-g 约需 35~45 秒恢复在线",
        }

    def list_backups(self) -> list:
        return self._store.list_backups()

    def read_log(self) -> list:
        return self._store.read_log()
