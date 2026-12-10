"""Passwords, login sessions, CSRF protection and simple login throttling."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time

from fastapi import HTTPException, Request

from .db import SessionLocal, User

_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
        return hmac.compare_digest(digest, expected)
    except Exception:
        return False


MIN_PASSWORD_LENGTH = 10


def password_problem(password: str) -> str | None:
    """Return an i18n key describing what is wrong, or None if acceptable."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return "error.password_too_short"
    return None


# ---------------------------------------------------------------- throttling

class LoginThrottle:
    """Blocks a username/IP pair for a while after too many failed logins."""

    def __init__(self, max_failures: int = 8, window_s: int = 900, block_s: int = 300):
        self.max_failures = max_failures
        self.window_s = window_s
        self.block_s = block_s
        self._failures: dict[str, list[float]] = {}
        self._blocked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def _key(self, username: str, ip: str) -> str:
        return f"{username.lower()}|{ip}"

    def is_blocked(self, username: str, ip: str) -> bool:
        with self._lock:
            until = self._blocked_until.get(self._key(username, ip), 0)
            return until > time.time()

    def failure(self, username: str, ip: str) -> None:
        key = self._key(username, ip)
        now = time.time()
        with self._lock:
            items = [t for t in self._failures.get(key, []) if now - t < self.window_s]
            items.append(now)
            self._failures[key] = items
            if len(items) >= self.max_failures:
                self._blocked_until[key] = now + self.block_s
                self._failures[key] = []

    def success(self, username: str, ip: str) -> None:
        key = self._key(username, ip)
        with self._lock:
            self._failures.pop(key, None)
            self._blocked_until.pop(key, None)


throttle = LoginThrottle()


# ---------------------------------------------------------------- sessions

def get_csrf_token(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf"] = token
    return token


async def verify_csrf(request: Request) -> None:
    """Dependency for every state-changing request."""
    expected = request.session.get("csrf")
    sent = request.headers.get("x-csrf-token")
    if not sent:
        form = await request.form()
        sent = form.get("csrf_token")
    if not expected or not sent or not hmac.compare_digest(str(sent), str(expected)):
        raise HTTPException(status_code=403, detail="CSRF check failed")


class LoginRequired(Exception):
    """Raised when a page needs a logged-in user; handled by a redirect."""


def current_user(request: Request) -> User:
    user_id = request.session.get("user_id")
    if not user_id:
        raise LoginRequired()
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or not user.is_active:
            request.session.clear()
            raise LoginRequired()
        return user


def admin_user(request: Request) -> User:
    user = current_user(request)
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    return user
