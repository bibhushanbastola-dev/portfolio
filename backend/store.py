"""Small JSON document store with atomic writes and a re-entrant lock.

A single JSON file is plenty for a personal portfolio: a handful of cards,
messages and settings. It keeps the backend dependency-free and easy to back
up (copy backend/data/db.json).
"""

from __future__ import annotations

import copy
import json
import os
import threading
import time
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
