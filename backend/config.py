"""Runtime configuration, read from environment variables.

Every setting has a sensible local default so the backend runs with a single
command:  python3 backend/server.py
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _flag(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip())
    except (TypeError, ValueError):
        return default


SITE_ORIGIN = "https://bibhushanbastola-dev.github.io"
ON_VERCEL = bool(os.environ.get("VERCEL"))


class SmtpConfig:
    def __init__(self) -> None:
        self.host = os.environ.get("SMTP_HOST", "").strip()
        self.port = _int("SMTP_PORT", 587)
        self.user = os.environ.get("SMTP_USER", "").strip()
        self.password = os.environ.get("SMTP_PASS", "")
        self.starttls = _flag("SMTP_STARTTLS", True)
        self.ssl = _flag("SMTP_SSL", False)
        self.sender = os.environ.get("SMTP_FROM", "").strip() or self.user
        self.sender_name = os.environ.get("SMTP_FROM_NAME", "").strip()

    @property
    def configured(self) -> bool:
        return bool(self.host and self.sender)

    def describe(self) -> dict:
        return {
            "configured": self.configured,
            "host": self.host,
            "port": self.port,
            "secure": self.ssl,
            "starttls": self.starttls,
            "from": self.sender,
        }


class Config:
    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        data_dir: str | None = None,
        public_url: str | None = None,
    ) -> None:
        self.host = host or os.environ.get("PORTFOLIO_HOST", "127.0.0.1")
        self.port = port if port is not None else _int("PORT", 8787)

        env_data_dir = os.environ.get("PORTFOLIO_DATA_DIR", "")
        if data_dir:
            self.data_dir = Path(data_dir)
        elif env_data_dir:
            self.data_dir = Path(env_data_dir)
        elif ON_VERCEL:
            # Vercel's filesystem is read-only apart from /tmp, and /tmp is
            # per-instance scratch. Durable data lives in Redis instead.
            self.data_dir = Path("/tmp/portfolio-backend")
        else:
            self.data_dir = BASE_DIR / "data"

        fallback = f"http://{self.host}:{self.port}"
        chosen_url = (public_url or os.environ.get("PORTFOLIO_PUBLIC_URL", "")).strip()
        if not chosen_url:
            vercel_host = (
                os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")
                or os.environ.get("VERCEL_URL")
                or ""
            ).strip()
            if vercel_host:
                chosen_url = "https://" + vercel_host.strip("/")
        self.public_url = (chosen_url or fallback).rstrip("/")
        self.smtp = SmtpConfig()
        self.redis_url = (
            os.environ.get("UPSTASH_REDIS_REST_URL", "")
            or os.environ.get("KV_REST_API_URL", "")
        ).strip()
        self.redis_token = (
            os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")
            or os.environ.get("KV_REST_API_TOKEN", "")
        ).strip()

        extra = [
            item.strip().rstrip("/")
            for item in os.environ.get("PORTFOLIO_ALLOWED_ORIGINS", "").split(",")
            if item.strip()
        ]
        self.allowed_origins = {
            SITE_ORIGIN,
            "http://127.0.0.1:8080",
            "http://localhost:8080",
            "http://127.0.0.1:8000",
            "http://localhost:8000",
            "http://127.0.0.1:4173",
            "http://localhost:4173",
            *extra,
        }
        self.admin_password = os.environ.get("PORTFOLIO_ADMIN_PASSWORD", "")

        self.session_days = max(1, _int("PORTFOLIO_SESSION_DAYS", 7))
        self.max_body = 64 * 1024

    @property
    def secure_cookies(self) -> bool:
        return self.public_url.startswith("https://")

    @property
    def uses_redis(self) -> bool:
        return bool(self.redis_url and self.redis_token)

    def origin_allowed(self, origin: str) -> bool:
        return origin.rstrip("/") in self.allowed_origins
