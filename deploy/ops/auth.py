"""Minimal single-account authentication for the operations console.

The password is stored as a PBKDF2-SHA256 hash; the session is a signed,
HttpOnly cookie. There is no user database: this is one operator account for a
read-only tool.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time

COOKIE_NAME = "ops_session"
USERNAME = os.environ.get("OPS_USERNAME", "").strip()
PASSWORD_HASH = os.environ.get("OPS_PASSWORD_HASH", "").strip()
PASSWORD = os.environ.get("OPS_PASSWORD", "")
SESSION_SECRET = os.environ.get("OPS_SESSION_SECRET", "").strip()
SESSION_HOURS = max(1, min(168, int(os.environ.get("OPS_SESSION_HOURS", "12"))))
COOKIE_SECURE = os.environ.get("OPS_COOKIE_SECURE", "").strip().lower() in {"1", "true", "yes", "on"}


def configured() -> bool:
    return bool(USERNAME and SESSION_SECRET and (PASSWORD_HASH or PASSWORD))


def hash_password(password: str, iterations: int = 200_000) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = encoded.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations),
        )
        return hmac.compare_digest(actual, bytes.fromhex(digest_hex))
    except (ValueError, TypeError):
        return False


def make_token(secret: str, username: str, hours: int | None = None, now: float | None = None) -> str:
    expires = int((now if now is not None else time.time()) + (hours or SESSION_HOURS) * 3600)
    payload = base64.urlsafe_b64encode(f"{username}|{expires}".encode()).decode("ascii").rstrip("=")
    signature = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def verify_token(token: str, secret: str, now: float | None = None) -> str | None:
    try:
        payload, signature = token.split(".", 1)
        expected = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        padded = payload + "=" * (-len(payload) % 4)
        username, expires = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8").split("|", 1)
        if int(expires) < int(now if now is not None else time.time()):
            return None
        return username
    except (ValueError, TypeError, UnicodeDecodeError):
        return None


def check_credentials(username: str, password: str) -> bool:
    if not configured() or not hmac.compare_digest(username, USERNAME):
        return False
    if PASSWORD_HASH:
        return verify_password(password, PASSWORD_HASH)
    return hmac.compare_digest(password, PASSWORD)
