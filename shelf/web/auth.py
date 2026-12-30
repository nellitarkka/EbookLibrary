"""Single-admin login for the web console.

Set SHELF_ADMIN_PASSWORD to require a login. The session is a signed cookie
(HMAC-SHA256 over its expiry time), keyed by SHELF_SECRET_KEY, or, if that is
unset, by a key derived from the password, so changing the password logs everyone out.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time

COOKIE = "shelf_session"
MAX_AGE = 7 * 24 * 3600
OPEN_PATHS = ("/login", "/static/", "/healthz")


def password() -> str | None:
    return os.environ.get("SHELF_ADMIN_PASSWORD") or None


def enabled() -> bool:
    return password() is not None


def _key() -> bytes:
    secret = os.environ.get("SHELF_SECRET_KEY") or f"shelf-session:{password()}"
    return hashlib.sha256(secret.encode()).digest()


def check_password(given: str) -> bool:
    pw = password()
    return pw is not None and hmac.compare_digest(given.encode(), pw.encode())


def make_token(now: float | None = None) -> str:
    expires = str(int((now or time.time()) + MAX_AGE))
    sig = hmac.new(_key(), expires.encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{sig}"


def valid_token(token: str | None, now: float | None = None) -> bool:
    if not token or "." not in token:
        return False
    expires, sig = token.split(".", 1)
    good = hmac.new(_key(), expires.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, good):
        return False
    return expires.isdigit() and int(expires) > (now or time.time())


def is_open(path: str) -> bool:
    return any(path == p or (p.endswith("/") and path.startswith(p)) for p in OPEN_PATHS)
