"""Small JSON document store with atomic writes and a re-entrant lock.

A single JSON file is plenty for a personal portfolio: a handful of cards,
messages and settings. It keeps the backend dependency-free and easy to back
up (copy backend/data/db.json).
"""

from __future__ import annotations

import copy
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path


def default_settings() -> dict:
    return {
        "profile": {
            "name": "Bibhushan Shree Bastola",
            "role": "Frontend Developer",
            "tagline": "Turning ideas into digital reality.",
            "email": "bibhushanbastola@gmail.com",
            "phone": "",
            "location": "Kathmandu, Nepal",
            "website": "https://bibhushanbastola-dev.github.io/portfolio/",
            "availability": "Open to internships & junior roles",
            "skills": ["HTML", "CSS", "JavaScript", "Responsive design"],
            "links": [
                {
                    "label": "Portfolio",
                    "url": "https://bibhushanbastola-dev.github.io/portfolio/",
                }
            ],
        },
        "card": {
            "accent": "#a78bfa",
            "expires_days": 90,
            "note": "",
        },
    }


def default_db() -> dict:
    return {
        "version": 1,
        "auth": {"salt": "", "hash": "", "iterations": 0, "updated_at": 0},
        "sessions": {},
        "settings": default_settings(),
        "cards": [],
        "sends": [],
        "messages": [],
        "meta": {"created_at": time.time()},
    }


def new_id(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[:10]


class Store:
    def __init__(self, data_dir: Path) -> None:
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "db.json"
        self._lock = threading.RLock()
        self._data = self._load()
        self.save()

    # -- persistence ------------------------------------------------------
    def _load(self) -> dict:
        if not self.path.exists():
            return default_db()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("root is not an object")
        except (OSError, ValueError) as exc:
            backup = self.path.with_suffix(f".corrupt-{int(time.time())}.json")
            try:
                os.replace(self.path, backup)
                print(f"[store] could not read db.json ({exc}); moved to {backup.name}")
            except OSError:
                print(f"[store] could not read db.json ({exc}); starting fresh")
            return default_db()

        base = default_db()
        for key, value in base.items():
            data.setdefault(key, copy.deepcopy(value))
        for key in ("profile", "card"):
            merged = copy.deepcopy(base["settings"][key])
            merged.update(data["settings"].get(key) or {})
            data["settings"][key] = merged
        for key in ("cards", "sends", "messages"):
            if not isinstance(data[key], list):
                data[key] = []
        if not isinstance(data.get("sessions"), dict):
            data["sessions"] = {}
        return data

    def save(self) -> None:
        with self._lock:
            payload = json.dumps(self._data, indent=2, ensure_ascii=False)
            tmp = self.path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass

    # -- access -----------------------------------------------------------
    def read(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._data)

    def update(self, fn):
        """Mutate the database under the lock, then persist."""
        with self._lock:
            result = fn(self._data)
            self.save()
            return result


class StoreError(RuntimeError):
    """Raised when the remote store cannot be reached."""


def normalise(data) -> dict:
    """Fill in missing keys so older documents keep working."""
    base = default_db()
    if not isinstance(data, dict):
        return base
    for key, value in base.items():
        data.setdefault(key, copy.deepcopy(value))
    for key in ("profile", "card"):
        merged = copy.deepcopy(base["settings"][key])
        merged.update(data["settings"].get(key) or {})
        data["settings"][key] = merged
    for key in ("cards", "sends", "messages"):
        if not isinstance(data[key], list):
            data[key] = []
    if not isinstance(data.get("sessions"), dict):
        data["sessions"] = {}
    return data


class RedisStore:
    """Same API as Store, backed by Upstash Redis over HTTPS.

    Serverless hosts have no durable filesystem, so the whole document lives in
    one Redis key. Writes take a short distributed lock so two function
    instances cannot overwrite each other. Uses only the REST API, which means
    no Redis client dependency.
    """

    def __init__(self, url: str, token: str) -> None:
        self.url = url.rstrip("/")
        self.token = token
        self.key = "portfolio:db"
        self.lock_key = "portfolio:lock"
        self._lock = threading.RLock()

    # -- transport --------------------------------------------------------
    def _command(self, *args):
        request = urllib.request.Request(
            self.url,
            data=json.dumps(list(args)).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            raise StoreError(f"Redis returned HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise StoreError(f"Cannot reach the Redis database: {exc}") from exc
        if not isinstance(payload, dict):
            raise StoreError("Unexpected response from the Redis database.")
        if payload.get("error"):
            raise StoreError(str(payload["error"]))
        return payload.get("result")

    # -- persistence ------------------------------------------------------
    def read(self) -> dict:
        raw = self._command("GET", self.key)
        if not raw:
            return default_db()
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            print("[store] Redis document was not valid JSON; starting fresh")
            return default_db()
        return normalise(data)

    def _acquire(self) -> str:
        owner = secrets.token_hex(8)
        for _ in range(60):
            if self._command("SET", self.lock_key, owner, "NX", "PX", "5000") == "OK":
                return owner
            time.sleep(0.05)
        raise StoreError("The database is busy. Please try again in a moment.")

    def update(self, fn):
        with self._lock:
            self._acquire()
            try:
                data = self.read()
                result = fn(data)
                self._command("SET", self.key, json.dumps(data, ensure_ascii=False))
                return result
            finally:
                try:
                    self._command("DEL", self.lock_key)
                except StoreError:
                    pass


def open_store(cfg):
    """Use Redis when configured (serverless), otherwise the local JSON file."""
    if getattr(cfg, "redis_url", "") and getattr(cfg, "redis_token", ""):
        return RedisStore(cfg.redis_url, cfg.redis_token)
    return Store(cfg.data_dir)
