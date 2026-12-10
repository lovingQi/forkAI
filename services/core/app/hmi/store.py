"""车载屏设置落盘（data/console/hmi.json）与界面解锁凭证。"""
import hashlib
import json
import os
import secrets
from pathlib import Path

from ..asr.kws import (
    DEFAULT_WAKE_CONTINUOUS_S,
    DEFAULT_WAKE_SENSITIVITY,
    DEFAULT_WAKE_WORD,
    SENSITIVITY_PRESETS,
    sanitize_wake_word,
)
from ..config import CORE_ROOT, now_ms

_THEMES = {"light", "dark"}
_UNLOCK_TTL_MS = 10 * 60 * 1000
_LOCK_MS = 60 * 1000
_MAX_FAILS = 5
_PBKDF2_ITER = 100_000


class HmiStore:
    def __init__(self, cfg: dict):
        console = cfg.get("console") or {}
        root = Path(str(console.get("dataDir") or "data/console"))
        if not root.is_absolute():
            root = CORE_ROOT / root
        root.mkdir(parents=True, exist_ok=True)
        self._path = root / "hmi.json"
        self._data = self._load()
        self._fails = 0
        self._locked_until = 0
        self._unlocks: dict[str, dict] = {}

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        return data if isinstance(data, dict) else {}

    def _save(self) -> None:
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def get_public(self) -> dict:
        return {
            "theme": self._data.get("theme") if self._data.get("theme") in _THEMES else "light",
            "volume": self._volume(),
            "idleSeconds": self._idle(),
            "standbyPoint": self._data.get("standbyPoint") or None,
            "hasPassword": bool(self._data.get("password")),
            "wakeEnabled": self._wake_enabled(),
            "wakeWord": self._wake_word(),
            "wakeSensitivity": self._wake_sensitivity(),
            "wakeContinuousSeconds": self._wake_continuous(),
        }

    def _wake_enabled(self) -> bool:
        val = self._data.get("wakeEnabled")
        return True if val is None else bool(val)

    def _wake_word(self) -> str:
        raw = sanitize_wake_word(str(self._data.get("wakeWord") or ""))
        return raw or DEFAULT_WAKE_WORD

    def _wake_sensitivity(self) -> str:
        val = str(self._data.get("wakeSensitivity") or DEFAULT_WAKE_SENSITIVITY)
        return val if val in SENSITIVITY_PRESETS else DEFAULT_WAKE_SENSITIVITY

    def _wake_continuous(self) -> int:
        try:
            v = int(self._data.get("wakeContinuousSeconds", DEFAULT_WAKE_CONTINUOUS_S))
        except (TypeError, ValueError):
            v = DEFAULT_WAKE_CONTINUOUS_S
        if v == 0 or 5 <= v <= 60:
            return v
        return DEFAULT_WAKE_CONTINUOUS_S

    def _volume(self) -> int:
        try:
            v = int(self._data.get("volume", 80))
        except (TypeError, ValueError):
            v = 80
        return min(100, max(0, v))

    def _idle(self) -> int:
        try:
            v = int(self._data.get("idleSeconds", 60))
        except (TypeError, ValueError):
            v = 60
        if v == 0 or 5 <= v <= 600:
            return v
        return 60

    def update(self, patch: dict) -> str | None:
        """校验并写入。返回错误码，成功返回 None。"""
        if not isinstance(patch, dict):
            return "invalid_params"
        nxt = dict(self._data)
        if "theme" in patch:
            if patch["theme"] not in _THEMES:
                return "invalid_params"
            nxt["theme"] = patch["theme"]
        if "volume" in patch:
            try:
                v = int(patch["volume"])
            except (TypeError, ValueError):
                return "invalid_params"
            if not 0 <= v <= 100:
                return "invalid_params"
            nxt["volume"] = v
        if "idleSeconds" in patch:
            try:
                v = int(patch["idleSeconds"])
            except (TypeError, ValueError):
                return "invalid_params"
            if not (v == 0 or 5 <= v <= 600):
                return "invalid_params"
            nxt["idleSeconds"] = v
        if "standbyPoint" in patch:
            sp = patch["standbyPoint"]
            if sp is not None and not isinstance(sp, str):
                return "invalid_params"
            nxt["standbyPoint"] = (sp or "").strip() or None
        if "wakeEnabled" in patch:
            if not isinstance(patch["wakeEnabled"], bool):
                return "invalid_params"
            nxt["wakeEnabled"] = patch["wakeEnabled"]
        if "wakeWord" in patch:
            if not isinstance(patch["wakeWord"], str):
                return "invalid_params"
            cleaned = sanitize_wake_word(patch["wakeWord"])
            if not cleaned:
                return "invalid_wake_word"
            nxt["wakeWord"] = cleaned
        if "wakeSensitivity" in patch:
            if patch["wakeSensitivity"] not in SENSITIVITY_PRESETS:
                return "invalid_params"
            nxt["wakeSensitivity"] = patch["wakeSensitivity"]
        if "wakeContinuousSeconds" in patch:
            try:
                v = int(patch["wakeContinuousSeconds"])
            except (TypeError, ValueError):
                return "invalid_params"
            if not (v == 0 or 5 <= v <= 60):
                return "invalid_params"
            nxt["wakeContinuousSeconds"] = v
        self._data = nxt
        self._save()
        return None

    def has_password(self) -> bool:
        return bool(self._data.get("password"))

    def set_password(self, old: str, new: str) -> str | None:
        """新密码为空字符串表示清除。已设密码时必须提供正确的旧密码。"""
        new = "" if new is None else str(new)
        if self.has_password() and not self._match(str(old or "")):
            return "bad_password"
        if new == "":
            self._data.pop("password", None)
            self._save()
            self._fails = 0
            return None
        if not new.isdigit() or not 4 <= len(new) <= 12:
            return "invalid_password"
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", new.encode(), salt, _PBKDF2_ITER)
        self._data["password"] = {
            "hash": digest.hex(),
            "salt": salt.hex(),
            "iter": _PBKDF2_ITER,
        }
        self._save()
        self._fails = 0
        return None

    def _match(self, pw: str) -> bool:
        rec = self._data.get("password") or {}
        try:
            salt = bytes.fromhex(rec.get("salt") or "")
            digest = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, int(rec.get("iter") or _PBKDF2_ITER))
            return secrets.compare_digest(digest.hex(), rec.get("hash") or "")
        except Exception:
            return False

    def verify(self, pw: str) -> tuple[str | None, dict | None]:
        """返回 (错误码, 解锁信息)。未设密码时直接发凭证。"""
        now = now_ms()
        if now < self._locked_until:
            return "locked", {"retryAfterMs": self._locked_until - now}
        if self.has_password() and not self._match(str(pw or "")):
            self._fails += 1
            if self._fails >= _MAX_FAILS:
                self._fails = 0
                self._locked_until = now + _LOCK_MS
                return "locked", {"retryAfterMs": _LOCK_MS}
            return "bad_password", {"remain": _MAX_FAILS - self._fails}
        self._fails = 0
        return None, self.issue_unlock()

    def issue_unlock(self) -> dict:
        token = secrets.token_urlsafe(24)
        exp = now_ms() + _UNLOCK_TTL_MS
        self._unlocks[token] = {"expiresAt": exp}
        self._purge()
        return {"token": token, "expiresAt": exp}

    def _purge(self) -> None:
        now = now_ms()
        for tok in [k for k, v in self._unlocks.items() if v["expiresAt"] < now]:
            self._unlocks.pop(tok, None)

    def check_unlock(self, token: str) -> bool:
        self._purge()
        rec = self._unlocks.get(token or "")
        return bool(rec and rec["expiresAt"] >= now_ms())
