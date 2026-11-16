"""话术渲染与播报目标路由（对齐 speak.ts 的 render / resolveTarget）。

render：读 config/utterances.zh-CN.json，{n}/{goal} 等占位符逐参数 str.replace
（缺失参数不炸：模板中未提供的占位符原样保留，key 不存在时返回 key 本身）。
resolveTarget：wake→vehicle；query→speak.query；cabin→speak.cabinMove；ptt→speak.pttMove。
"""
import json
import os

from .config import CORE_ROOT

_TEMPLATES_PATH = CORE_ROOT / "config" / "utterances.zh-CN.json"
_OVERRIDES_PATH = CORE_ROOT / "data" / "console" / "utterance_overrides.json"

with open(_TEMPLATES_PATH, "r", encoding="utf-8") as _f:
    TEMPLATES: dict = json.load(_f)

OVERRIDES: dict = {}


def load_overrides(path=None) -> None:
    """启动时读入车载屏覆盖的话术。文件不存在则保持为空。"""
    global _OVERRIDES_PATH
    if path is not None:
        _OVERRIDES_PATH = path
    OVERRIDES.clear()
    try:
        data = json.loads(_OVERRIDES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return
    if isinstance(data, dict):
        OVERRIDES.update({k: v for k, v in data.items() if isinstance(v, str) and k in TEMPLATES})


def set_override(key: str, text: str | None) -> None:
    """text 为 None 时恢复该键的默认话术。"""
    if key not in TEMPLATES:
        raise KeyError(key)
    if text is None:
        OVERRIDES.pop(key, None)
    else:
        OVERRIDES[key] = text
    _OVERRIDES_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _OVERRIDES_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(OVERRIDES, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, _OVERRIDES_PATH)


def render(key: str, params: dict | None = None) -> str:
    text = OVERRIDES.get(key) or TEMPLATES.get(key, key)
    for k, v in (params or {}).items():
        text = text.replace("{" + str(k) + "}", str(v))
    return text


def resolve_target(channel: str, speak_kind: str, cfg: dict) -> str:
    if speak_kind == "wake":
        return "vehicle"
    if speak_kind == "query":
        return cfg["speak"]["query"]
    if channel == "cabin":
        return cfg["speak"]["cabinMove"]
    return cfg["speak"]["pttMove"]
