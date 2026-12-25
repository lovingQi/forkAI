"""SessionManager：配对码 / Token / 现场锁 / 唤醒武装（1:1 对齐 session.ts）。

注意：站点会话 dict 直接使用 camelCase 键（siteSessionId/holderClientId/expiresAt），
与 TS 版 JSON 线格式保持一致。
"""
import secrets
import uuid

from ..config import now_ms


def _gen_code() -> str:
    # JS randomInt(100000, 999999)：6 位数字
    return str(100000 + secrets.randbelow(899999))


class SessionManager:
    def __init__(self, cfg: dict):
        self._cfg = cfg
        self._pair_pending = None  # {"code": str, "expiresAt": int} | None
        self._tokens: dict[str, dict] = {}  # pairToken -> {"clientId","expiresAt","local"}
        self._site = None  # {"siteSessionId","holderClientId","expiresAt"} | None
        self._site_nonce = str(uuid.uuid4())
        self._site_code = _gen_code()
        self._join_ticket = None  # {"ticket","expiresAt"} | None
        self._handoff_tickets: dict[str, dict] = {}  # ticket -> {"clientId","expiresAt","tokenExpiresAt"}
        console = cfg.get("console") or {}
        self._join_ttl = int(console.get("joinTicketTtlMs", 120000))
        self._handoff_ttl = int(console.get("handoffTicketTtlMs", 60000))
        self._wake_armed_until = 0
        self._wake_client_id = None

    # ---- 配对 ----
    def start_pair(self) -> dict:
        self._pair_pending = {
            "code": _gen_code(),
            "expiresAt": now_ms() + self._cfg["pairCodeTtlMs"],
        }
        return self._pair_pending

    def get_pair_pending(self):
        if self._pair_pending and self._pair_pending["expiresAt"] < now_ms():
            self._pair_pending = None
        return self._pair_pending

    def confirm_pair(self, code: str):
        pending = self.get_pair_pending()
        if not pending or pending["code"] != code:
            return None
        client_id = str(uuid.uuid4())
        pair_token = str(uuid.uuid4())
        expires_at = now_ms() + self._cfg["pairTokenTtlMs"]
        self._tokens[pair_token] = {"clientId": client_id, "expiresAt": expires_at, "local": False}
        self._pair_pending = None
        return {"pairToken": pair_token, "expiresAt": expires_at, "clientId": client_id}

    def _mint_token(self, local: bool) -> dict:
        client_id = str(uuid.uuid4())
        pair_token = str(uuid.uuid4())
        expires_at = now_ms() + self._cfg["pairTokenTtlMs"]
        self._tokens[pair_token] = {
            "clientId": client_id,
            "expiresAt": expires_at,
            "local": bool(local),
        }
        return {"pairToken": pair_token, "expiresAt": expires_at, "clientId": client_id, "local": bool(local)}

    def pair_local(self) -> dict:
        """车载屏免码配对。"""
        return self._mint_token(True)

    def is_local(self, client_id: str) -> bool:
        now = now_ms()
        for rec in self._tokens.values():
            if rec.get("clientId") == client_id and rec.get("expiresAt", 0) >= now and rec.get("local"):
                return True
        return False

    def has_local_client(self) -> bool:
        now = now_ms()
        return any(rec.get("local") and rec.get("expiresAt", 0) >= now for rec in self._tokens.values())

    def remote_force_allowed(self, target_client_id: str | None = None) -> bool:
        """车载屏在线时也允许 PC/手机后台调试屏之间互相抢占；但默认始终禁止远程终端抢占车载屏本屏持有的控制权。"""
        console = self._cfg.get("console") or {}
        if console.get("allowRemoteForce"):
            return True
        holder = target_client_id if target_client_id is not None else self.get_site_holder()
        if not holder:
            return True
        return not self.is_local(holder)

    def issue_join_ticket(self) -> dict:
        """同一时刻只有一张有效扫码凭证，新签发顶替旧的。"""
        self._join_ticket = {
            "ticket": secrets.token_urlsafe(24),
            "expiresAt": now_ms() + self._join_ttl,
        }
        return dict(self._join_ticket)

    def consume_join_ticket(self, ticket: str):
        """核销一次性凭证。成功返回手机端（非车载屏）配对结果。"""
        pending = self._join_ticket
        if not pending or not ticket or pending["ticket"] != str(ticket) or pending["expiresAt"] < now_ms():
            return None
        self._join_ticket = None
        return self._mint_token(False)

    def _prune_handoff_tickets(self, now: int) -> None:
        expired = [k for k, v in self._handoff_tickets.items() if v.get("expiresAt", 0) < now]
        for k in expired:
            self._handoff_tickets.pop(k, None)

    def issue_handoff_ticket(self, pair_token: str) -> dict | None:
        """为已配对会话签发一次性跨源跳转凭证（用于 HTTP → HTTPS 切换免重配）。"""
        rec = self.resolve_token(pair_token)
        if not rec:
            return None
        now = now_ms()
        self._prune_handoff_tickets(now)
        # 防止异常堆积，超出上限时清理最早的一条
        if len(self._handoff_tickets) >= 32:
            oldest = min(self._handoff_tickets.items(), key=lambda kv: kv[1].get("expiresAt", 0))[0]
            self._handoff_tickets.pop(oldest, None)
        ticket = secrets.token_urlsafe(24)
        expires_at = min(rec["expiresAt"], now + self._handoff_ttl)
        self._handoff_tickets[ticket] = {
            "clientId": rec["clientId"],
            "expiresAt": expires_at,
            "tokenExpiresAt": rec["expiresAt"],
        }
        return {"ticket": ticket, "expiresAt": expires_at}

    def consume_handoff_ticket(self, ticket: str):
        """核销 HTTP → HTTPS 跳转凭证：保留原 clientId（含现场控制权），始终为非车载屏会话。"""
        key = str(ticket or "")
        if not key:
            return None
        now = now_ms()
        self._prune_handoff_tickets(now)
        rec = self._handoff_tickets.pop(key, None)
        if not rec or rec.get("expiresAt", 0) < now or rec.get("tokenExpiresAt", 0) < now:
            return None
        pair_token = str(uuid.uuid4())
        expires_at = int(rec["tokenExpiresAt"])
        client_id = str(rec["clientId"])
        self._tokens[pair_token] = {
            "clientId": client_id,
            "expiresAt": expires_at,
            "local": False,
        }
        return {
            "pairToken": pair_token,
            "expiresAt": expires_at,
            "clientId": client_id,
            "local": False,
        }

    def resolve_token(self, pair_token):
        if not pair_token:
            return None
        rec = self._tokens.get(pair_token)
        if not rec:
            return None
        if rec["expiresAt"] < now_ms():
            del self._tokens[pair_token]
            return None
        return rec

    # ---- 现场锁 ----
    def rotate_site_codes(self) -> None:
        self._site_nonce = str(uuid.uuid4())
        self._site_code = _gen_code()

    def get_site_public(self) -> dict:
        self._ensure_site_valid()
        now = now_ms()
        sess = None
        if self._site:
            sess = {
                **self._site,
                "remainingMs": max(0, int(self._site["expiresAt"]) - now),
            }
        return {
            "vehicleId": self._cfg["vehicleId"],
            "nonce": self._site_nonce,
            "code": self._site_code,
            "serverNow": now,
            "session": sess,
        }

    def _ensure_site_valid(self) -> None:
        if self._site and self._site["expiresAt"] < now_ms():
            self._site = None

    def unlock_site(self, client_id: str, nonce=None, code=None, force=False, bypass_code=False) -> dict:
        self._ensure_site_valid()
        ok_nonce = bool(nonce) and nonce == self._site_nonce
        ok_code = bool(code) and code == self._site_code
        if not bypass_code and not ok_nonce and not ok_code:
            return {"ok": False, "error": "invalid"}

        if self._site and self._site["holderClientId"] != client_id:
            if not force:
                return {
                    "ok": False,
                    "error": "held",
                    "holderClientId": self._site["holderClientId"],
                }

        stolen = bool(self._site and self._site["holderClientId"] != client_id)
        self._site = {
            "siteSessionId": str(uuid.uuid4()),
            "holderClientId": client_id,
            "expiresAt": now_ms() + self._cfg["siteSessionTtlMs"],
        }
        self.rotate_site_codes()
        return {"ok": True, "session": self._site, "stolen": stolen}

    def end_site(self, client_id: str, force: bool = False) -> bool:
        self._ensure_site_valid()
        if not self._site:
            return True
        if not force and self._site["holderClientId"] != client_id:
            return False
        self._site = None
        return True

    def has_site(self, client_id: str) -> bool:
        self._ensure_site_valid()
        return bool(self._site and self._site["holderClientId"] == client_id)

    def has_any_site(self) -> bool:
        self._ensure_site_valid()
        return bool(self._site)

    def get_site_holder(self):
        self._ensure_site_valid()
        return self._site["holderClientId"] if self._site else None

    # ---- 唤醒武装 ----
    def arm_wake(self, client_id: str) -> None:
        self._wake_armed_until = now_ms() + self._cfg["wakeArmMs"]
        self._wake_client_id = client_id

    def is_wake_armed(self, client_id: str) -> bool:
        if now_ms() > self._wake_armed_until:
            self._wake_armed_until = 0
            self._wake_client_id = None
            return False
        return self._wake_client_id == client_id

    def clear_wake_arm(self) -> None:
        self._wake_armed_until = 0
        self._wake_client_id = None
