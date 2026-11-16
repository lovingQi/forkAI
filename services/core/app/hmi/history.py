"""任务流结束记录：data/flows/history.jsonl，超过 600 行裁到最近 500 行。"""
import json
from pathlib import Path

from ..config import CORE_ROOT

_TRIM_AT = 600
_KEEP = 500


class FlowHistory:
    def __init__(self, path: Path | None = None):
        self._path = path or (CORE_ROOT / "data" / "flows" / "history.jsonl")
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, record: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._trim()

    def _trim(self) -> None:
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        if len(lines) <= _TRIM_AT:
            return
        kept = [ln for ln in lines[-_KEEP:] if ln.strip()]
        tmp = self._path.with_suffix(".jsonl.tmp")
        tmp.write_text("\n".join(kept) + "\n", encoding="utf-8")
        tmp.replace(self._path)

    def recent(self, limit: int) -> list:
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for ln in reversed(lines):
            if not ln.strip():
                continue
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
            if len(out) >= limit:
                break
        return out
