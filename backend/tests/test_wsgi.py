#!/usr/bin/env python3
"""Checks the serverless (Vercel) path without deploying.

Runs the real WSGI entry point (app.py) against a fake Upstash Redis REST
server, so the request shim and the Redis-backed store are both exercised.

    python3 backend/tests/test_wsgi.py
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

passed = 0
failed = 0


def check(name: str, condition: bool, extra="") -> None:
    global passed, failed
    if condition:
        passed += 1
        print("PASS " + name)
    else:
        failed += 1
        print("FAIL " + name + ((" | " + str(extra)) if extra else ""))


# ---------------------------------------------------------------------------
# fake Upstash REST server
# ---------------------------------------------------------------------------

class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.expiry: dict[str, float] = {}
        self.lock = threading.Lock()
        self.commands = 0

    def _alive(self, key: str) -> bool:
        expires = self.expiry.get(key)
        if expires and expires < time.time():
            self.data.pop(key, None)
            self.expiry.pop(key, None)
            return False
        return True

    def run(self, *args):
        self.commands += 1
        command = str(args[0]).upper()
        with self.lock:
            if command == "GET":
                key = args[1]
                return self.data.get(key) if self._alive(key) else None
            if command == "SET":
                key, value = args[1], args[2]
                options = [str(item).upper() for item in args[3:]]
                if "NX" in options and self._alive(key) and key in self.data:
                    return None
                self.data[key] = value
                if "PX" in options:
                    index = options.index("PX")
                    self.expiry[key] = time.time() + int(args[3 + index + 1]) / 1000
                else:
                    self.expiry.pop(key, None)
                return "OK"
            if command == "DEL":
                key = args[1]
                removed = 1 if self.data.pop(key, None) is not None else 0
                self.expiry.pop(key, None)
                return removed
            if command == "PING":
                return "PONG"
        return None


fake = FakeRedis()


class FakeRedisHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        payload = json.loads(raw.decode("utf-8"))
        result = fake.run(*payload)
        body = json.dumps({"result": result}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


# ---------------------------------------------------------------------------
# WSGI helper
# ---------------------------------------------------------------------------

def call(entry, method: str, path: str, body=None, headers=None, cookie=None):
    parsed = urllib.parse.urlsplit(path)
    raw = b""
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": parsed.path,
        "QUERY_STRING": parsed.query,
        "SERVER_NAME": "cards.example.com",
        "SERVER_PORT": "443",
        "SERVER_PROTOCOL": "HTTP/1.1",
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": "https",
        "wsgi.input": io.BytesIO(b""),
        "wsgi.errors": sys.stderr,
        "wsgi.multithread": False,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
        "REMOTE_ADDR": "127.0.0.1",
        "HTTP_HOST": "cards.example.com",
    }
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        environ["CONTENT_TYPE"] = "application/json"
        environ["CONTENT_LENGTH"] = str(len(raw))
        environ["wsgi.input"] = io.BytesIO(raw)
    for name, value in (headers or {}).items():
        key = "HTTP_" + name.upper().replace("-", "_")
        environ[key] = value
    if cookie:
        environ["HTTP_COOKIE"] = cookie

    captured = {}

    def start_response(status, response_headers, exc_info=None):
        captured["status"] = status
        captured["headers"] = response_headers

    chunks = entry.app(environ, start_response)
    out = b"".join(chunks)
    return captured.get("status", ""), captured.get("headers", []), out


def header(headers, name: str) -> str:
    for key, value in headers:
        if key.lower() == name.lower():
            return value
    return ""


def body_json(raw: bytes) -> dict:
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeRedisHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    workdir = tempfile.mkdtemp(prefix="portfolio-wsgi-")

    os.environ["UPSTASH_REDIS_REST_URL"] = f"http://127.0.0.1:{port}"
    os.environ["UPSTASH_REDIS_REST_TOKEN"] = "test-token"
    os.environ["PORTFOLIO_ADMIN_PASSWORD"] = "vercel-password-123"
    os.environ["PORTFOLIO_PUBLIC_URL"] = "https://cards.example.com"
    os.environ["PORTFOLIO_DATA_DIR"] = workdir

    try:
        import app as entry  # noqa: E402  (env must be set first)

        entry.backend.Handler.log_message = lambda *args, **kwargs: None

        status, headers, raw = call(entry, "GET", "/api/health")
        health = body_json(raw)
        check("health responds through WSGI", status.startswith("200"), (status, raw[:120]))
        check("health reports password bootstrap", health.get("password_set") is True, health)
        check("health reports redis storage", health.get("storage") == "redis", health)
        from store import RedisStore  # backend/ is on sys.path through app.py
        check("redis-backed store is active",
              isinstance(entry.backend.get_app().store, RedisStore),
              type(entry.backend.get_app().store).__name__)

        status, headers, raw = call(entry, "GET", "/admin")
        check("admin page is served", status.startswith("200") and b"Admin sign in" in raw, status)
        check("admin page has a CSP", "default-src" in header(headers, "Content-Security-Policy"))

        status, _, _ = call(entry, "GET", "/")
        check("root redirects to admin", status.startswith("302"), status)

        status, _, raw = call(entry, "GET", "/api/me")
        check("admin api requires a session", status.startswith("401"), status)

        status, _, raw = call(entry, "POST", "/api/login", {"password": "wrong"})
        check("wrong password is rejected", status.startswith("401"), status)

        status, headers, raw = call(entry, "POST", "/api/login", {"password": "vercel-password-123"})
        data = body_json(raw)
        cookie_header = header(headers, "Set-Cookie")
        token = ""
        if "portfolio_session=" in cookie_header:
            token = cookie_header.split("portfolio_session=", 1)[1].split(";", 1)[0]
        check("login works", status.startswith("200") and bool(data.get("csrf")), (status, data))
        check("session cookie is HttpOnly", "HttpOnly" in cookie_header, cookie_header)
        check("session cookie is Secure on https", "Secure" in cookie_header, cookie_header)
        cookie = f"portfolio_session={token}"
        csrf = data.get("csrf", "")

        status, _, raw = call(entry, "GET", "/api/me", cookie=cookie)
        check("cookie restores the session", status.startswith("200") and body_json(raw).get("csrf") == csrf,
              status)

        settings = {
            "profile": {
                "name": "Bibhushan Shree Bastola",
                "role": "Frontend Developer",
                "tagline": "Turning ideas into digital reality.",
                "email": "bibhushanbastola@gmail.com",
                "phone": "+977 9800000000",
                "location": "Kathmandu, Nepal",
                "website": "https://bibhushanbastola-dev.github.io/portfolio/",
                "availability": "Open to internships & junior roles",
                "skills": ["HTML", "CSS", "JavaScript"],
                "links": [],
            },
            "card": {"accent": "#a78bfa", "expires_days": 30, "note": "Hello"},
        }

        status, _, raw = call(entry, "PUT", "/api/settings", settings, cookie=cookie)
        check("settings need csrf", status.startswith("403"), status)

        status, _, raw = call(entry, "PUT", "/api/settings", settings,
                              headers={"X-CSRF-Token": csrf}, cookie=cookie)
        check("settings save with csrf", status.startswith("200"), (status, raw[:160]))

        status, _, raw = call(entry, "POST", "/api/cards", {"label": "Recruiter"},
                              headers={"X-CSRF-Token": csrf}, cookie=cookie)
        card = body_json(raw).get("card", {})
        token_value = card.get("token", "")
        check("card created", status.startswith("200") and card.get("state") == "active", (status, raw[:160]))

        status, headers, raw = call(entry, "GET", f"/c/{token_value}")
        check("card page renders", status.startswith("200") and b"Bibhushan Shree Bastola" in raw, status)
        check("card page is noindex", b"noindex" in raw)

        status, headers, raw = call(entry, "GET", f"/c/{token_value}.vcf")
        check("vcard downloads", status.startswith("200") and b"BEGIN:VCARD" in raw, status)
        check("vcard is an attachment", "attachment" in header(headers, "Content-Disposition"))

        # simulate a cold start: a new App instance must read the same Redis data
        entry.backend.APP = None
        status, _, raw = call(entry, "GET", f"/c/{token_value}")
        check("card survives a cold start", status.startswith("200") and b"Bibhushan" in raw, status)

        status, _, raw = call(entry, "GET", "/api/me", cookie=cookie)
        check("session survives a cold start", status.startswith("200"), status)

        status, headers, raw = call(
            entry, "POST", "/api/contact",
            {"name": "Recruiter", "email": "recruiter@example.com",
             "message": "I would like to talk about a junior role."},
            headers={"Origin": "https://bibhushanbastola-dev.github.io"},
        )
        check("contact form works", status.startswith("200") and body_json(raw).get("ok") is True, (status, raw[:160]))
        check("contact form sends CORS headers",
              header(headers, "Access-Control-Allow-Origin") == "https://bibhushanbastola-dev.github.io",
              header(headers, "Access-Control-Allow-Origin"))

        status, _, raw = call(entry, "POST", "/api/send",
                              {"email": "visitor@example.com", "name": "Alex"},
                              headers={"X-CSRF-Token": csrf}, cookie=cookie)
        sent = body_json(raw)
        check("sending works in dry-run", status.startswith("200") and sent.get("status") == "dry-run",
              (status, raw[:160]))
        check("send returns a card link", str(sent.get("url", "")).startswith("https://cards.example.com/c/"),
              sent.get("url"))

        status, _, raw = call(entry, "GET", "/static/../server.py")
        check("path traversal is blocked", status.startswith("404"), status)

        status, _, raw = call(entry, "POST", "/api/logout", {},
                              headers={"X-CSRF-Token": csrf}, cookie=cookie)
        check("logout works", status.startswith("200"), status)
        status, _, raw = call(entry, "GET", "/api/me", cookie=cookie)
        check("session is gone after logout", status.startswith("401"), status)

        check("redis received commands", fake.commands > 20, fake.commands)
    finally:
        server.shutdown()
        server.server_close()

    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
