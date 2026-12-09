"""Password hashing, session tokens, rate limiting and input validation."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import defaultdict, deque

PBKDF2_ITERATIONS = 600_000
EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def hash_password(password: str, salt_hex: str | None = None, iterations: int = PBKDF2_ITERATIONS) -> dict:
    if salt_hex is None:
        salt_hex = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iterations
    ).hex()
    return {"salt": salt_hex, "hash": digest, "iterations": iterations, "updated_at": time.time()}


def verify_password(password: str, auth: dict) -> bool:
    salt_hex = auth.get("salt") or ""
    expected = auth.get("hash") or ""
    iterations = int(auth.get("iterations") or 0)
    if not salt_hex or not expected or iterations <= 0:
        return False
    try:
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iterations
        ).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_email(value: str) -> bool:
    value = (value or "").strip()
    return 0 < len(value) <= 200 and bool(EMAIL_RE.match(value))


def clean_text(value, *, limit: int, allow_newlines: bool = False, fallback: str = "") -> str:
    if value is None:
        return fallback
    text = str(value)
    if allow_newlines:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or ord(ch) >= 32)
    else:
        text = "".join(ch for ch in text if ord(ch) >= 32)
    text = text.strip()
    return text[:limit]


class RateLimiter:
    """In-memory sliding-window limiter, keyed by IP and action."""

    def __init__(self) -> None:
        self._events: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def blocked_for(self, key: str, limit: int, window: float) -> int:
        now = time.time()
        with self._lock:
            events = self._events[key]
            while events and now - events[0] > window:
                events.popleft()
            if len(events) >= limit:
                return max(1, int(window - (now - events[0])) + 1)
            return 0

    def hit(self, key: str, window: float) -> None:
        now = time.time()
        with self._lock:
            events = self._events[key]
            events.append(now)
            while events and now - events[0] > window:
                events.popleft()

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def prune(self) -> None:
        now = time.time()
        with self._lock:
            for key in list(self._events):
                events = self._events[key]
                while events and now - events[0] > 3600:
                    events.popleft()
                if not events:
                    self._events.pop(key, None)
