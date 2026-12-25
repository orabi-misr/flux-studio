# -*- coding: utf-8 -*-
"""Password login, signed session cookie, logout, and login throttling.

The password lives in an environment variable and is compared in constant
time. The session is a signed cookie (HMAC-SHA256) holding only a random id and
an expiry: no user data, nothing to leak. Logout revokes the id on the server,
so a copied cookie stops working, and changing APP_PASSWORD invalidates every
session because the password's hash is part of what gets signed.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

COOKIE_NAME = "fs_session"
TOKEN_VERSION = "v1"
MAX_FAILURES_BEFORE_LOCK = 5
BASE_LOCK_SECONDS = 30
MAX_LOCK_SECONDS = 900


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def unb64(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def compare(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


class Sessions:
    def __init__(self, secret: str, ttl_hours: int, revoked_path: Path, password_epoch: str):
        self.secret = secret.encode("utf-8")
        self.ttl_seconds = int(ttl_hours) * 3600
        self.revoked_path = Path(revoked_path)
        self.password_epoch = password_epoch
        self._lock = threading.Lock()
        self._revoked = {}
        self._load_revoked()

    # -- revocation list -------------------------------------------------

    def _load_revoked(self) -> None:
        try:
            data = json.loads(self.revoked_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._revoked = {str(k): int(v) for k, v in data.items()}
        except (OSError, ValueError):
            self._revoked = {}

    def _save_revoked(self) -> None:
        now = time.time()
        self._revoked = {k: v for k, v in self._revoked.items() if v > now}
        try:
            self.revoked_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.revoked_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._revoked), encoding="utf-8")
            os.replace(tmp, self.revoked_path)
            try:
                os.chmod(self.revoked_path, 0o600)
            except OSError:
                pass
        except OSError:
            pass

    # -- tokens ----------------------------------------------------------

    def _sign(self, body: str) -> str:
        digest = hmac.new(self.secret, ("%s.%s" % (TOKEN_VERSION, body)).encode("ascii"),
                          hashlib.sha256).digest()
        return b64(digest)

    def issue(self) -> dict:
        sid = secrets.token_hex(16)
        expires = int(time.time()) + self.ttl_seconds
        payload = {"sid": sid, "exp": expires, "pe": self.password_epoch}
        body = b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        return {
            "token": "%s.%s.%s" % (TOKEN_VERSION, body, self._sign(body)),
            "sid": sid,
            "expires_at": expires,
        }

    def verify(self, token) -> dict:
        """Return the session payload, or None when the cookie is not good."""
        if not isinstance(token, str) or token.count(".") != 2:
            return None
        version, body, signature = token.split(".")
        if version != TOKEN_VERSION:
            return None
        if not compare(signature, self._sign(body)):
            return None
        try:
            payload = json.loads(unb64(body).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        if int(payload.get("exp") or 0) <= int(time.time()):
            return None
        if payload.get("pe") != self.password_epoch:
            return None
        with self._lock:
            if payload.get("sid") in self._revoked:
                return None
        return payload

    def revoke(self, token) -> None:
        payload = self.verify(token)
        if not payload:
            return
        with self._lock:
            self._revoked[payload["sid"]] = int(payload["exp"])
            self._save_revoked()


class LoginThrottle:
    """Slow down repeated wrong passwords from the same address."""

    def __init__(self, max_failures: int = MAX_FAILURES_BEFORE_LOCK,
                 base_seconds: int = BASE_LOCK_SECONDS, max_seconds: int = MAX_LOCK_SECONDS):
        self.max_failures = max_failures
        self.base_seconds = base_seconds
        self.max_seconds = max_seconds
        self._lock = threading.Lock()
        self._state = {}

    def retry_after(self, address: str) -> int:
        with self._lock:
            entry = self._state.get(address)
            if not entry:
                return 0
            remaining = int(entry.get("until", 0) - time.time())
            return remaining if remaining > 0 else 0

    def record_failure(self, address: str) -> int:
        with self._lock:
            if len(self._state) > 2000:
                self._state.clear()
            entry = self._state.setdefault(address, {"fails": 0, "until": 0})
            entry["fails"] += 1
            delay = 0
            if entry["fails"] >= self.max_failures:
                over = entry["fails"] - self.max_failures
                delay = min(self.base_seconds * (2 ** over), self.max_seconds)
                entry["until"] = time.time() + delay
            return delay

    def record_success(self, address: str) -> None:
        with self._lock:
            self._state.pop(address, None)
