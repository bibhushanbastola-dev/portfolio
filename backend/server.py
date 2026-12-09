#!/usr/bin/env python3
"""Portfolio backend — admin panel, digital visiting cards, contact inbox.

Run locally:
    python3 backend/server.py

Create the admin password (once):
    python3 backend/server.py --set-password

Endpoints
    /admin            admin panel (password protected)
    /c/<token>        public digital visiting card
    /c/<token>.vcf    download contact file
    /api/*            JSON API used by the admin panel and the contact form
"""

from __future__ import annotations

import argparse
import getpass
import hmac
import html
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
import traceback
import urllib.parse
from datetime import datetime, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import mailer
import security
import store as store_module
from config import BASE_DIR, Config

APP: "App | None" = None
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{10,64}$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

API_NO_STORE = {"Cache-Control": "no-store"}
HTML_SECURITY = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class HttpError(Exception):
    def __init__(self, status: int, message: str, extra: dict | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra or {}


def now_epoch() -> float:
    return time.time()


def iso(ts: float | None) -> str | None:
    if not ts:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def monogram(name: str) -> str:
    words = [w for w in re.split(r"\s+", (name or "").strip()) if w]
    if not words:
        return "BB"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[-1][0]).upper()


def card_state(card: dict) -> str:
    if card.get("revoked_at"):
        return "revoked"
    expires = card.get("expires_at")
    if expires and expires < now_epoch():
        return "expired"
    return "active"


def vcard_escape(value: str) -> str:
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def vcard_fold(line: str) -> str:
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    chunks: list[str] = []
    start = 0
    while start < len(encoded):
        size = 75 if start == 0 else 74
        end = min(start + size, len(encoded))
        while end > start and (encoded[end - 1] & 0xC0) == 0x80:
            end -= 1
        if end == start:
            end = min(start + size, len(encoded))
        chunks.append(encoded[start:end].decode("utf-8", "ignore"))
        start = end
    return "\r\n ".join(chunks)


class App:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.store = store_module.open_store(cfg)
        self.limiter = security.RateLimiter()
        self._requests = 0
        self._bootstrap_password()
        self._templates = BASE_DIR / "templates"
        self._static = BASE_DIR / "static"

    # -- setup ------------------------------------------------------------
    def _bootstrap_password(self) -> None:
        db = self.store.read()
        if db["auth"].get("hash"):
            return
        supplied = self.cfg.admin_password
        if not supplied:
            return
        if len(supplied) < 10:
            print("[setup] PORTFOLIO_ADMIN_PASSWORD is shorter than 10 characters; ignored.")
            return
        auth = security.hash_password(supplied)
        self.store.update(lambda data: data.__setitem__("auth", auth))
        print("[setup] Admin password initialised from PORTFOLIO_ADMIN_PASSWORD.")

    @property
    def password_set(self) -> bool:
        return bool(self.store.read()["auth"].get("hash"))

    def set_password(self, password: str) -> None:
        auth = security.hash_password(password)
        self.store.update(lambda data: data.__setitem__("auth", auth))

    # -- sessions ---------------------------------------------------------
    def find_session(self, token: str) -> dict | None:
        if not token:
            return None
        key = security.token_key(token)
        db = self.store.read()
        session = db["sessions"].get(key)
        if not session:
            return None
        if float(session.get("expires") or 0) < now_epoch():
            self.store.update(lambda data: data["sessions"].pop(key, None))
            return None
        return {"key": key, "csrf": session.get("csrf", ""), "expires": session["expires"]}

    def create_session(self) -> tuple[str, dict]:
        token = security.new_token()
        key = security.token_key(token)
        session = {
            "csrf": security.new_token(),
            "created": now_epoch(),
            "expires": now_epoch() + self.cfg.session_days * 86400,
        }

        def mutate(data: dict) -> None:
            data["sessions"][key] = session
            # keep the file tidy
            for other in list(data["sessions"]):
                if float(data["sessions"][other].get("expires") or 0) < now_epoch():
                    data["sessions"].pop(other, None)

        self.store.update(mutate)
        return token, session

    def drop_session(self, key: str) -> None:
        self.store.update(lambda data: data["sessions"].pop(key, None))

    def drop_all_sessions(self) -> None:
        self.store.update(lambda data: data.__setitem__("sessions", {}))

    def tick(self) -> None:
        self._requests += 1
        if self._requests % 200 == 0:
            self.limiter.prune()


def get_app() -> App:
    """Build the application once per process (or per serverless instance)."""
    global APP
    if APP is None:
        APP = App(Config())
    return APP


class Handler(BaseHTTPRequestHandler):
    server_version = "PortfolioBackend/1.0"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # -- plumbing ---------------------------------------------------------
    @property
    def app(self) -> App:
        return get_app()

    @property
    def client_ip(self) -> str:
        forwarded = self.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
        return (self.client_address[0] if self.client_address else "unknown")[:64]

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def do_GET(self) -> None:
        self._handle("GET")

    def do_HEAD(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_DELETE(self) -> None:
        self._handle("DELETE")

    def do_OPTIONS(self) -> None:
        self._handle("OPTIONS")

    def _handle(self, method: str) -> None:
        self.command = method
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        self._query = urllib.parse.parse_qs(parsed.query)
        try:
            if method == "OPTIONS":
                self._options(path)
            elif path.startswith("/api/"):
                self._api(method, path)
            elif method in {"GET", "HEAD"}:
                self._page(path)
            else:
                raise HttpError(405, "Method not allowed.")
        except HttpError as exc:
            self._json(exc.status, {"ok": False, "error": exc.message, **exc.extra})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self._json(500, {"ok": False, "error": "Something went wrong on the server."})
            except OSError:
                pass
        finally:
            self.app.tick()

    # -- responses --------------------------------------------------------
    def _headers(self, ctype: str, length: int, extra: dict | None, cookie: str | None) -> None:
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        for key, value in HTML_SECURITY.items():
            self.send_header(key, value)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        if cookie:
            self.send_header("Set-Cookie", cookie)

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None, cookie: str | None = None) -> None:
        self.send_response(status)
        self._headers(ctype, len(body), extra, cookie)
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _json(self, status: int, payload: dict, headers: dict | None = None, cookie: str | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        extra = {**API_NO_STORE, **(headers or {})}
        self._send(status, body, "application/json; charset=utf-8", extra, cookie)

    def _html(self, status: int, markup: str, csp: str, extra: dict | None = None) -> None:
        body = markup.encode("utf-8")
        headers = {
            "Content-Security-Policy": csp,
            "Cache-Control": "no-store",
            **(extra or {}),
        }
        self._send(status, body, "text/html; charset=utf-8", headers)

    def _redirect(self, location: str, status: int = 302) -> None:
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        for key, value in HTML_SECURITY.items():
            self.send_header(key, value)
        self.end_headers()

    # -- helpers ----------------------------------------------------------
    def _body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise HttpError(400, "Invalid Content-Length.")
        if length <= 0:
            return {}
        if length > self.app.cfg.max_body:
            raise HttpError(413, "Request body is too large.")
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HttpError(400, "Expected a JSON body.")
        if not isinstance(parsed, dict):
            raise HttpError(400, "Expected a JSON object.")
        return parsed

    def _cookie(self, name: str) -> str:
        raw = self.headers.get("Cookie") or ""
        try:
            jar = SimpleCookie()
            jar.load(raw)
        except Exception:
            return ""
        morsel = jar.get(name)
        return morsel.value if morsel else ""

    def _session(self) -> dict | None:
        return self.app.find_session(self._cookie("portfolio_session"))

    def _require_session(self) -> dict:
        session = self._session()
        if not session:
            raise HttpError(401, "Please sign in.")
        return session

    def _require_csrf(self, session: dict) -> None:
        supplied = self.headers.get("X-CSRF-Token") or ""
        if not hmac.compare_digest(supplied, session.get("csrf") or ""):
            raise HttpError(403, "Session check failed. Please refresh the page and try again.")

    def _same_origin(self) -> None:
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if not origin:
            return
        parts = urllib.parse.urlsplit(origin)
        host = (self.headers.get("Host") or "").lower()
        if parts.netloc.lower() == host:
            return
        if self.app.cfg.origin_allowed(origin):
            return
        raise HttpError(403, "Origin not allowed.")

    def _set_session_cookie(self, token: str) -> str:
        max_age = self.app.cfg.session_days * 86400
        parts = [
            f"portfolio_session={token}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={max_age}",
        ]
        if self.app.cfg.secure_cookies:
            parts.append("Secure")
        return "; ".join(parts)

    def _clear_session_cookie(self) -> str:
        parts = ["portfolio_session=", "Path=/", "HttpOnly", "SameSite=Lax", "Max-Age=0"]
        if self.app.cfg.secure_cookies:
            parts.append("Secure")
        return "; ".join(parts)

    def _cors_headers(self) -> dict:
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and self.app.cfg.origin_allowed(origin):
            return {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Methods": "POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type, Accept",
                "Access-Control-Max-Age": "600",
                "Vary": "Origin",
            }
        return {"Vary": "Origin"}

    def _options(self, path: str) -> None:
        if path in {"/api/contact", "/api/public/card"}:
            headers = self._cors_headers()
            self._send(204, b"", "text/plain; charset=utf-8", headers)
            return
        self._send(204, b"", "text/plain; charset=utf-8")

    # -- pages ------------------------------------------------------------
    def _page(self, path: str) -> None:
        if path == "/":
            self._redirect("/admin")
            return
        if path in {"/admin", "/admin/"}:
            self._serve_template("admin.html", csp=(
                "default-src 'self'; img-src 'self' data:; style-src 'self'; "
                "script-src 'self'; connect-src 'self'; base-uri 'none'; "
                "form-action 'self'; frame-ancestors 'none'"
            ))
            return
        if path.startswith("/static/"):
            self._serve_static(path.removeprefix("/static/"))
            return
        if path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
            return
        if path.startswith("/c/"):
            remainder = path[3:].strip("/")
            if remainder.endswith(".vcf"):
                self._serve_vcard(remainder[: -len(".vcf")])
                return
            self._serve_card(remainder)
            return
        raise HttpError(404, "Not found.")

    def _serve_template(self, name: str, csp: str) -> None:
        path = self.app._templates / name
        if not path.is_file():
            raise HttpError(500, "Template missing.")
        self._html(200, path.read_text(encoding="utf-8"), csp)

    def _serve_static(self, relative: str) -> None:
        target = (self.app._static / relative).resolve()
        root = self.app._static.resolve()
        if not str(target).startswith(str(root) + os.sep) and target != root:
            raise HttpError(404, "Not found.")
        if not target.is_file():
            raise HttpError(404, "Not found.")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix == ".js":
            ctype = "text/javascript; charset=utf-8"
        if target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        self._send(200, target.read_bytes(), ctype, {"Cache-Control": "no-cache"})

    def _serve_card(self, token: str) -> None:
        if not TOKEN_RE.match(token):
            self._not_found_card()
            return
        db = self.app.store.read()
        card = next((c for c in db["cards"] if c["token"] == token), None)
        state = card_state(card) if card else "missing"
        if state != "active":
            self._not_found_card()
            return
        self._html(
            200,
            self._render_card(db, card),
            csp=(
                "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            ),
        )

    def _not_found_card(self) -> None:
        markup = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Card unavailable</title>
<style>
:root{color-scheme:dark}
body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;
background:radial-gradient(circle at 30% 20%,#221a3a,#0a0810 60%);
font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;color:#e9e4f5}
.box{max-width:420px;text-align:center;padding:36px 30px;border-radius:22px;
background:rgba(20,17,30,.75);border:1px solid rgba(255,255,255,.1)}
h1{font-size:1.5rem;margin:0 0 10px}
p{margin:0;color:#a99fc0;line-height:1.6;font-size:.95rem}
</style></head><body><div class="box">
<h1>This card isn't available</h1>
<p>The link may have expired or been revoked. Ask Bibhushan for a fresh one.</p>
</div></body></html>"""
        self._html(404, markup, csp="default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")

    def _render_card(self, db: dict, card: dict) -> str:
        profile = db["settings"]["profile"]
        settings = db["settings"]["card"]
        accent = settings.get("accent") if HEX_COLOR_RE.match(settings.get("accent") or "") else "#a78bfa"
        name = html.escape(profile.get("name") or "Bibhushan Shree Bastola")
        role = html.escape(profile.get("role") or "Frontend Developer")
        tagline = html.escape(profile.get("tagline") or "")
        location = html.escape(profile.get("location") or "")
        availability = html.escape(profile.get("availability") or "")
        email = (profile.get("email") or "").strip()
        phone = (profile.get("phone") or "").strip()
        website = (profile.get("website") or "").strip()
        note = html.escape(settings.get("note") or "").replace("\n", "<br>")

        actions: list[str] = []
        if email and security.is_email(email):
            actions.append(
                f'<a class="action" href="mailto:{html.escape(email)}">'
                '<span class="action-icon" aria-hidden="true">✉</span>'
                f'<span>{html.escape(email)}</span></a>'
            )
        if phone:
            tel = html.escape(re.sub(r"[^\d+]", "", phone))
            actions.append(
                f'<a class="action" href="tel:{tel}">'
                '<span class="action-icon" aria-hidden="true">☎</span>'
                f'<span>{html.escape(phone)}</span></a>'
            )
            wa = re.sub(r"\D", "", phone)
            if wa:
                actions.append(
                    f'<a class="action" href="https://wa.me/{html.escape(wa)}" rel="noopener noreferrer" target="_blank">'
                    '<span class="action-icon" aria-hidden="true">◎</span>'
                    "<span>WhatsApp</span></a>"
                )
        if website.startswith(("http://", "https://")):
            label = re.sub(r"^https?://", "", website).rstrip("/")
            actions.append(
                f'<a class="action" href="{html.escape(website)}" rel="noopener noreferrer" target="_blank">'
                '<span class="action-icon" aria-hidden="true">↗</span>'
                f"<span>{html.escape(label)}</span></a>"
            )

        skills = "".join(
            f"<li>{html.escape(s)}</li>" for s in (profile.get("skills") or []) if s
        )
        links = "".join(
            f'<a class="chip" href="{html.escape(link.get("url") or "#")}" rel="noopener noreferrer" target="_blank">'
            f'{html.escape(link.get("label") or "Link")}</a>'
            for link in (profile.get("links") or [])
            if (link.get("url") or "").startswith(("http://", "https://"))
        )

        card_link = f"{self.app.cfg.public_url}/c/{card['token']}"
        initials = html.escape(monogram(profile.get("name") or "BB"))
        note_block = f'<p class="note">{note}</p>' if note else ""
        availability_block = (
            f'<p class="availability"><span class="dot" aria-hidden="true"></span>{availability}</p>'
            if availability
            else ""
        )
        location_block = f'<p class="location">{location}</p>' if location else ""
        tagline_block = f'<p class="tagline">{tagline}</p>' if tagline else ""
        actions_block = f'<div class="actions">{"".join(actions)}</div>' if actions else ""
        skills_block = f'<ul class="skills" aria-label="Skills">{skills}</ul>' if skills else ""
        links_block = f'<div class="links">{links}</div>' if links else ""

        return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex, nofollow">
<meta name="theme-color" content="#0a0810">
<title>{name} — Digital visiting card</title>
<style>
:root{{
  color-scheme: dark;
  --accent: {accent};
  --bg: #0a0810;
  --text: #f4f1fb;
  --muted: #a79fbe;
  --line: rgba(255,255,255,.09);
  --glass: rgba(22,18,33,.62);
}}
*{{box-sizing:border-box}}
html,body{{margin:0;min-height:100%}}
body{{
  font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;
  color:var(--text);
  background:var(--bg);
  display:grid;
  place-items:center;
  padding:clamp(18px,4vw,40px);
  overflow-x:hidden;
}}
.aurora{{position:fixed;inset:0;pointer-events:none;z-index:0;overflow:hidden}}
.aurora span{{position:absolute;width:55vmax;height:55vmax;border-radius:50%;filter:blur(90px);opacity:.42}}
.aurora .a{{background:var(--accent);top:-28vmax;left:-18vmax}}
.aurora .b{{background:#5b21b6;bottom:-32vmax;right:-20vmax;opacity:.35}}
.aurora .c{{background:#312e81;top:35%;left:45%;width:32vmax;height:32vmax;opacity:.25}}
.wrap{{position:relative;z-index:1;width:100%;max-width:440px}}
.card{{
  border-radius:28px;
  padding:clamp(26px,6vw,38px);
  background:linear-gradient(155deg,rgba(32,26,46,.9),rgba(14,11,22,.94)) padding-box,
    linear-gradient(145deg,rgba(255,255,255,.3),rgba(255,255,255,.05) 45%,color-mix(in srgb,var(--accent) 45%,transparent)) border-box;
  border:1px solid transparent;
  box-shadow:0 30px 80px rgba(0,0,0,.55), inset 0 1px 0 rgba(255,255,255,.08);
  backdrop-filter:blur(18px);
  -webkit-backdrop-filter:blur(18px);
}}
.top{{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:26px}}
.mono{{
  display:grid;place-items:center;width:58px;height:58px;border-radius:18px;
  font-weight:700;font-size:1.15rem;letter-spacing:.02em;
  background:linear-gradient(145deg,color-mix(in srgb,var(--accent) 38%,#1a1526),#140f1f);
  border:1px solid rgba(255,255,255,.16);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.18),0 10px 24px rgba(0,0,0,.35);
}}
.kicker{{margin:0;font-size:10px;letter-spacing:.22em;text-transform:uppercase;color:var(--muted);text-align:right;line-height:1.6}}
h1{{margin:0 0 6px;font-size:clamp(1.9rem,7vw,2.5rem);line-height:1.05;letter-spacing:-.035em;font-weight:600}}
.role{{margin:0;font-size:1rem;color:#d7cff0;font-weight:500}}
.meta{{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin:12px 0 0;font-size:.82rem;color:var(--muted)}}
.availability{{display:inline-flex;align-items:center;gap:8px;margin:0;color:#cfc7e6}}
.dot{{width:7px;height:7px;border-radius:50%;background:#34d399;box-shadow:0 0 0 4px rgba(52,211,153,.16)}}
.location{{margin:0;color:var(--muted)}}
.tagline{{margin:22px 0 0;font-size:1rem;line-height:1.65;color:#ded7ee}}
.note{{margin:18px 0 0;padding:14px 16px;border-radius:14px;background:rgba(255,255,255,.045);border:1px solid var(--line);font-size:.9rem;line-height:1.6;color:#cfc7e3}}
.actions{{display:grid;gap:10px;margin:24px 0 0}}
.action{{
  display:flex;align-items:center;gap:12px;
  padding:13px 16px;border-radius:14px;
  background:rgba(255,255,255,.05);
  border:1px solid var(--line);
  color:var(--text);text-decoration:none;font-size:.92rem;
  transition:background .2s ease,border-color .2s ease,transform .2s ease;
  overflow:hidden;
}}
.action span:last-child{{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.action:hover{{background:rgba(255,255,255,.09);border-color:rgba(255,255,255,.2);transform:translateY(-1px)}}
.action-icon{{display:grid;place-items:center;width:30px;height:30px;flex:0 0 auto;border-radius:9px;background:color-mix(in srgb,var(--accent) 20%,transparent);color:#ddd3ff;font-size:.9rem}}
.skills{{display:flex;flex-wrap:wrap;gap:7px;list-style:none;margin:22px 0 0;padding:0}}
.skills li{{padding:6px 11px;border-radius:999px;border:1px solid var(--line);background:rgba(255,255,255,.04);font-size:.74rem;letter-spacing:.02em;color:#cfc7e3}}
.links{{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0 0}}
.chip{{padding:7px 12px;border-radius:999px;font-size:.76rem;color:#d9d1ef;text-decoration:none;border:1px solid color-mix(in srgb,var(--accent) 32%,transparent);background:color-mix(in srgb,var(--accent) 10%,transparent)}}
.chip:hover{{background:color-mix(in srgb,var(--accent) 20%,transparent)}}
.save{{
  display:flex;align-items:center;justify-content:center;gap:10px;margin-top:26px;
  padding:14px 18px;border-radius:14px;text-decoration:none;font-weight:600;font-size:.94rem;
  color:#0d0917;
  background:linear-gradient(120deg,#fff,color-mix(in srgb,var(--accent) 55%,#fff));
  box-shadow:0 10px 30px color-mix(in srgb,var(--accent) 30%,transparent);
}}
.save:hover{{filter:brightness(1.05)}}
.foot{{margin:18px 2px 0;display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:.7rem;color:#7f778f;letter-spacing:.04em}}
.foot a{{color:#9d94b3;text-decoration:none}}
@media (prefers-reduced-motion: reduce){{*{{transition:none!important}}}}
</style>
</head>
<body>
<div class="aurora" aria-hidden="true"><span class="a"></span><span class="b"></span><span class="c"></span></div>
<main class="wrap">
  <article class="card">
    <div class="top">
      <div class="mono" aria-hidden="true">{initials}</div>
      <p class="kicker">Digital<br>visiting card</p>
    </div>
    <h1>{name}</h1>
    <p class="role">{role}</p>
    <div class="meta">
      {availability_block}
      {location_block}
    </div>
    {tagline_block}
    {note_block}
    {actions_block}
    {skills_block}
    {links_block}
    <a class="save" href="/c/{card['token']}.vcf">＋ Save contact</a>
  </article>
  <p class="foot"><span>Shared privately by {name}</span><span>Please don't forward</span></p>
</main>
</body>
</html>"""

    def _serve_vcard(self, token: str) -> None:
        if not TOKEN_RE.match(token):
            raise HttpError(404, "Not found.")
        db = self.app.store.read()
        card = next((c for c in db["cards"] if c["token"] == token), None)
        if not card or card_state(card) != "active":
            raise HttpError(404, "Not found.")
        profile = db["settings"]["profile"]
        name = profile.get("name") or "Bibhushan Shree Bastola"
        parts = name.split()
        first = parts[0] if parts else name
        last = " ".join(parts[1:]) if len(parts) > 1 else ""
        lines = [
            "BEGIN:VCARD",
            "VERSION:3.0",
            f"FN:{vcard_escape(name)}",
            f"N:{vcard_escape(last)};{vcard_escape(first)};;;",
            f"TITLE:{vcard_escape(profile.get('role') or '')}",
        ]
        if profile.get("email"):
            lines.append(f"EMAIL;TYPE=INTERNET:{vcard_escape(profile['email'])}")
        if profile.get("phone"):
            lines.append(f"TEL;TYPE=CELL:{vcard_escape(profile['phone'])}")
        if (profile.get("website") or "").startswith(("http://", "https://")):
            lines.append(f"URL:{vcard_escape(profile['website'])}")
        location = profile.get("location") or ""
        if location:
            lines.append(f"ADR;TYPE=WORK:;;{vcard_escape(location)};;;;")
        lines.append(f"NOTE:{vcard_escape(profile.get('tagline') or '')}")
        lines.append("END:VCARD")
        body = "\r\n".join(vcard_fold(line) for line in lines) + "\r\n"
        filename = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower() or "contact"
        self._send(
            200,
            body.encode("utf-8"),
            "text/vcard; charset=utf-8",
            {
                "Content-Disposition": f'attachment; filename="{filename}.vcf"',
                "Cache-Control": "no-store",
            },
        )

    # -- API --------------------------------------------------------------
    def _api(self, method: str, path: str) -> None:
        public = path in {"/api/contact", "/api/public/card"}
        cors = self._cors_headers() if public else None

        if method == "GET" and path == "/api/health":
            self._json(200, {
                "ok": True,
                "service": "portfolio-backend",
                "time": iso(now_epoch()),
                "smtp": self.app.cfg.smtp.describe(),
                "public_url": self.app.cfg.public_url,
                "password_set": self.app.password_set,
                "storage": "redis" if self.app.cfg.uses_redis else "file",
            })
            return

        if method == "GET" and path == "/api/public/card":
            db = self.app.store.read()
            active = next((c for c in db["cards"] if card_state(c) == "active"), None)
            profile = db["settings"]["profile"]
            self._json(200, {
                "ok": True,
                "profile": {
                    "name": profile.get("name"),
                    "role": profile.get("role"),
                    "tagline": profile.get("tagline"),
                    "availability": profile.get("availability"),
                    "location": profile.get("location"),
                },
                "card_url": f"{self.app.cfg.public_url}/c/{active['token']}" if active else None,
            }, headers=cors)
            return

        if path == "/api/contact":
            if method == "OPTIONS":
                self._send(204, b"", "text/plain; charset=utf-8", cors)
                return
            if method != "POST":
                raise HttpError(405, "Method not allowed.")
            self._same_origin()
            self._contact(cors)
            return

        if method == "POST" and path == "/api/login":
            self._same_origin()
            self._login()
            return

        if method == "POST" and path == "/api/logout":
            session = self._session()
            if session:
                self.app.drop_session(session["key"])
            self._json(200, {"ok": True}, cookie=self._clear_session_cookie())
            return

        session = self._require_session()

        if method == "GET" and path == "/api/me":
            self._json(200, {"ok": True, "csrf": session["csrf"], "smtp": self.app.cfg.smtp.describe(),
                             "public_url": self.app.cfg.public_url})
            return

        if method == "POST" and path == "/api/logout-all":
            self._require_csrf(session)
            self._same_origin()
            self.app.drop_all_sessions()
            self._json(200, {"ok": True}, cookie=self._clear_session_cookie())
            return

        if path == "/api/settings":
            self._require_csrf(session) if method in {"PUT", "POST"} else None
            if method == "GET":
                db = self.app.store.read()
                self._json(200, {"ok": True, "settings": db["settings"], "public_url": self.app.cfg.public_url,
                                 "smtp": self.app.cfg.smtp.describe()})
                return
            if method == "PUT":
                self._same_origin()
                self._save_settings()
                return
            raise HttpError(405, "Method not allowed.")

        if method == "POST" and path == "/api/password":
            self._require_csrf(session)
            self._same_origin()
            self._change_password(session)
            return

        if path == "/api/cards":
            if method == "GET":
                self._list_cards()
                return
            if method == "POST":
                self._require_csrf(session)
                self._same_origin()
                self._create_card()
                return
            raise HttpError(405, "Method not allowed.")

        if path.startswith("/api/cards/"):
            rest = path[len("/api/cards/"):].strip("/")
            if rest.endswith("/revoke") and method == "POST":
                self._require_csrf(session)
                self._same_origin()
                self._revoke_card(rest[: -len("/revoke")])
                return
            if method == "DELETE":
                self._require_csrf(session)
                self._same_origin()
                self._delete_card(rest)
                return
            raise HttpError(405, "Method not allowed.")

        if method == "GET" and path == "/api/sends":
            self._list_sends()
            return

        if method == "POST" and path == "/api/send":
            self._require_csrf(session)
            self._same_origin()
            self._send_card()
            return

        if method == "GET" and path == "/api/messages":
            self._list_messages()
            return

        if path.startswith("/api/messages/"):
            rest = path[len("/api/messages/"):].strip("/")
            if rest == "read-all" and method == "POST":
                self._require_csrf(session)
                self._same_origin()
                self.app.store.update(lambda data: [m.__setitem__("read", True) for m in data["messages"]])
                self._json(200, {"ok": True})
                return
            message_id = rest
            if method == "POST" and message_id.endswith("/read"):
                self._require_csrf(session)
                self._same_origin()
                self._mark_message(message_id[: -len("/read")], True)
                return
            if method == "DELETE":
                self._require_csrf(session)
                self._same_origin()
                self._delete_message(message_id)
                return
            raise HttpError(405, "Method not allowed.")

        if method == "GET" and path == "/api/stats":
            self._stats()
            return

        raise HttpError(404, "Unknown endpoint.")

    # -- API handlers -----------------------------------------------------
    def _login(self) -> None:
        if not self.app.password_set:
            raise HttpError(503, "No admin password is set yet. Run: python3 backend/server.py --set-password")
        key = f"login:{self.client_ip}"
        wait = self.app.limiter.blocked_for(key, 5, 900)
        if wait:
            raise HttpError(429, f"Too many attempts. Try again in {wait} seconds.", {"retry_after": wait})
        body = self._body()
        password = str(body.get("password") or "")
        db = self.app.store.read()
        if not password or not security.verify_password(password, db["auth"]):
            self.app.limiter.hit(key, 900)
            raise HttpError(401, "That password is not correct.")
        self.app.limiter.reset(key)
        token, session = self.app.create_session()
        self._json(200, {"ok": True, "csrf": session["csrf"]}, cookie=self._set_session_cookie(token))

    def _change_password(self, session: dict) -> None:
        body = self._body()
        current = str(body.get("current") or "")
        new = str(body.get("new") or "")
        confirm = str(body.get("confirm") or "")
        db = self.app.store.read()
        if not security.verify_password(current, db["auth"]):
            raise HttpError(400, "Current password is incorrect.")
        if len(new) < 10:
            raise HttpError(400, "New password must be at least 10 characters.")
        if new != confirm:
            raise HttpError(400, "The new passwords do not match.")
        if current == new:
            raise HttpError(400, "Choose a password different from the current one.")
        self.app.set_password(new)
        self.app.drop_all_sessions()
        token, fresh = self.app.create_session()
        self._json(200, {"ok": True, "csrf": fresh["csrf"], "message": "Password updated. Other devices were signed out."},
                   cookie=self._set_session_cookie(token))

    def _save_settings(self) -> None:
        body = self._body()
        profile_in = body.get("profile")
        card_in = body.get("card")
        if not isinstance(profile_in, dict) or not isinstance(card_in, dict):
            raise HttpError(400, "Expected profile and card settings.")
        name = security.clean_text(profile_in.get("name"), limit=80)
        role = security.clean_text(profile_in.get("role"), limit=80)
        email = security.clean_text(profile_in.get("email"), limit=200)
        if not name or not role:
            raise HttpError(400, "Name and role are required.")
        if email and not security.is_email(email):
            raise HttpError(400, "That email address doesn't look valid.")
        website = security.clean_text(profile_in.get("website"), limit=300)
        if website and not website.startswith(("http://", "https://")):
            raise HttpError(400, "Website must start with http:// or https://.")
        phone = security.clean_text(profile_in.get("phone"), limit=40)
        skills_in = profile_in.get("skills") or []
        if not isinstance(skills_in, list):
            raise HttpError(400, "Skills must be a list.")
        skills = [s for s in (security.clean_text(item, limit=30) for item in skills_in[:12]) if s]
        links_in = profile_in.get("links") or []
        if not isinstance(links_in, list):
            raise HttpError(400, "Links must be a list.")
        links = []
        for link in links_in[:8]:
            if not isinstance(link, dict):
                continue
            label = security.clean_text(link.get("label"), limit=30)
            url = security.clean_text(link.get("url"), limit=300)
            if label and url.startswith(("http://", "https://")):
                links.append({"label": label, "url": url})
        accent = security.clean_text(card_in.get("accent"), limit=7)
        if not HEX_COLOR_RE.match(accent):
            accent = "#a78bfa"
        try:
            expires_days = int(card_in.get("expires_days") or 0)
        except (TypeError, ValueError):
            expires_days = 90
        expires_days = max(0, min(3650, expires_days))
        note = security.clean_text(card_in.get("note"), limit=500, allow_newlines=True)

        settings = {
            "profile": {
                "name": name,
                "role": role,
                "tagline": security.clean_text(profile_in.get("tagline"), limit=160),
                "email": email,
                "phone": phone,
                "location": security.clean_text(profile_in.get("location"), limit=80),
                "website": website,
                "availability": security.clean_text(profile_in.get("availability"), limit=100),
                "skills": skills,
                "links": links,
            },
            "card": {"accent": accent, "expires_days": expires_days, "note": note},
        }
        self.app.store.update(lambda data: data.__setitem__("settings", settings))
        self._json(200, {"ok": True, "settings": settings})

    def _public_card(self, db: dict) -> dict:
        card = db["cards"][0] if db["cards"] else None
        if not card:
            raise HttpError(400, "Create a card first.")
        return card

    def _new_card(self, label: str, expires_days: int | None = None) -> dict:
        db = self.app.store.read()
        if expires_days is None:
            expires_days = int(db["settings"]["card"].get("expires_days") or 0)
        card = {
            "id": store_module.new_id("card_"),
            "token": secrets.token_urlsafe(16),
            "label": security.clean_text(label, limit=60) or "Visiting card",
            "created_at": now_epoch(),
            "expires_at": (now_epoch() + expires_days * 86400) if expires_days else None,
            "revoked_at": None,
        }

        def mutate(data: dict) -> None:
            data["cards"].insert(0, card)
            del data["cards"][200:]

        self.app.store.update(mutate)
        return card

    def _create_card(self) -> None:
        body = self._body()
        label = security.clean_text(body.get("label"), limit=60) or "Visiting card"
        try:
            expires = int(body.get("expires_days")) if body.get("expires_days") not in (None, "") else None
        except (TypeError, ValueError):
            expires = None
        card = self._new_card(label, expires)
        self._json(200, {"ok": True, "card": self._card_json(card)})

    def _card_json(self, card: dict) -> dict:
        return {
            **{k: card[k] for k in ("id", "token", "label", "created_at", "expires_at", "revoked_at")},
            "state": card_state(card),
            "url": f"{self.app.cfg.public_url}/c/{card['token']}",
            "created": iso(card["created_at"]),
            "expires": iso(card.get("expires_at")),
        }

    def _list_cards(self) -> None:
        db = self.app.store.read()
        self._json(200, {"ok": True, "cards": [self._card_json(c) for c in db["cards"]]})

    def _revoke_card(self, card_id: str) -> None:
        def mutate(data: dict) -> dict | None:
            for card in data["cards"]:
                if card["id"] == card_id:
                    card["revoked_at"] = card.get("revoked_at") or now_epoch()
                    return card
            return None

        card = self.app.store.update(mutate)
        if not card:
            raise HttpError(404, "Card not found.")
        self._json(200, {"ok": True, "card": self._card_json(card)})

    def _delete_card(self, card_id: str) -> None:
        def mutate(data: dict) -> bool:
            before = len(data["cards"])
            data["cards"] = [c for c in data["cards"] if c["id"] != card_id]
            return len(data["cards"]) != before

        removed = self.app.store.update(mutate)
        if not removed:
            raise HttpError(404, "Card not found.")
        self._json(200, {"ok": True})

    def _send_card(self) -> None:
        key = f"send:{self.client_ip}"
        wait = self.app.limiter.blocked_for(key, 30, 3600)
        if wait:
            raise HttpError(429, f"Too many emails sent. Try again in {wait} seconds.")
        body = self._body()
        to_email = security.clean_text(body.get("email"), limit=200)
        recipient = security.clean_text(body.get("name"), limit=60)
        note = security.clean_text(body.get("note"), limit=500, allow_newlines=True)
        if not security.is_email(to_email):
            raise HttpError(400, "Enter a valid recipient email address.")
        self.app.limiter.hit(key, 3600)

        db = self.app.store.read()
        card = self._new_card(recipient or to_email)
        profile = db["settings"]["profile"]
        url = f"{self.app.cfg.public_url}/c/{card['token']}"
        subject, text, html_body = mailer.card_email(profile, url, recipient, note)
        status, detail = mailer.send_email(self.app.cfg, self.app.cfg.data_dir, to_email, subject, text, html_body)

        record = {
            "id": store_module.new_id("send_"),
            "email": to_email,
            "name": recipient,
            "card_id": card["id"],
            "card_url": url,
            "note": note[:200],
            "status": status,
            "detail": detail[:300],
            "created_at": now_epoch(),
            "ip": self.client_ip,
        }

        def mutate(data: dict) -> None:
            data["sends"].insert(0, record)
            del data["sends"][500:]

        self.app.store.update(mutate)
        payload = {
            "ok": status != "failed",
            "status": status,
            "detail": detail,
            "url": url,
            "send": self._send_json(record),
        }
        if status == "failed":
            self._json(502, {**payload, "error": detail})
        else:
            self._json(200, payload)

    def _send_json(self, record: dict) -> dict:
        return {**record, "created": iso(record["created_at"])}

    def _list_sends(self) -> None:
        db = self.app.store.read()
        self._json(200, {"ok": True, "sends": [self._send_json(r) for r in db["sends"]]})

    def _list_messages(self) -> None:
        db = self.app.store.read()
        messages = [
            {**m, "created": iso(m["created_at"])} for m in db["messages"]
        ]
        self._json(200, {"ok": True, "messages": messages})

    def _mark_message(self, message_id: str, read: bool = True) -> None:
        def mutate(data: dict) -> bool:
            for message in data["messages"]:
                if message["id"] == message_id:
                    message["read"] = read
                    return True
            return False

        if not self.app.store.update(mutate):
            raise HttpError(404, "Message not found.")
        self._json(200, {"ok": True})

    def _delete_message(self, message_id: str) -> None:
        def mutate(data: dict) -> bool:
            before = len(data["messages"])
            data["messages"] = [m for m in data["messages"] if m["id"] != message_id]
            return len(data["messages"]) != before

        if not self.app.store.update(mutate):
            raise HttpError(404, "Message not found.")
        self._json(200, {"ok": True})

    def _stats(self) -> None:
        db = self.app.store.read()
        cards = db["cards"]
        sends = db["sends"]
        messages = db["messages"]
        self._json(200, {
            "ok": True,
            "stats": {
                "cards_active": sum(1 for c in cards if card_state(c) == "active"),
                "cards_total": len(cards),
                "sends_total": len(sends),
                "sends_sent": sum(1 for s in sends if s.get("status") == "sent"),
                "messages_total": len(messages),
                "messages_unread": sum(1 for m in messages if not m.get("read")),
            },
            "smtp": self.app.cfg.smtp.describe(),
            "public_url": self.app.cfg.public_url,
        })

    def _contact(self, cors: dict | None) -> None:
        key = f"contact:{self.client_ip}"
        wait = self.app.limiter.blocked_for(key, 5, 600)
        if wait:
            raise HttpError(429, f"Too many messages. Please try again in {wait} seconds.", {"retry_after": wait})
        body = self._body()
        if str(body.get("company") or "").strip():
            self._json(200, {"ok": True}, headers=cors)
            return
        name = security.clean_text(body.get("name"), limit=80)
        email = security.clean_text(body.get("email"), limit=200)
        message = security.clean_text(body.get("message"), limit=4000, allow_newlines=True)
        if len(name) < 2:
            raise HttpError(400, "Please enter your name.")
        if not security.is_email(email):
            raise HttpError(400, "Please enter a valid email address.")
        if len(message) < 10:
            raise HttpError(400, "Please write a slightly longer message.")
        self.app.limiter.hit(key, 600)

        record = {
            "id": store_module.new_id("msg_"),
            "name": name,
            "email": email,
            "message": message,
            "created_at": now_epoch(),
            "read": False,
            "ip": self.client_ip,
            "user_agent": security.clean_text(self.headers.get("User-Agent"), limit=200),
        }

        def mutate(data: dict) -> None:
            data["messages"].insert(0, record)
            del data["messages"][500:]

        self.app.store.update(mutate)

        db = self.app.store.read()
        profile = db["settings"]["profile"]
        admin_email = (profile.get("email") or "").strip()
        if self.app.cfg.smtp.configured and security.is_email(admin_email):
            subject, text, html_body = mailer.contact_email(profile, name, email, message)

            def notify() -> None:
                mailer.send_email(self.app.cfg, self.app.cfg.data_dir, admin_email, subject, text, html_body)

            threading.Thread(target=notify, daemon=True).start()

        self._json(200, {"ok": True, "message": "Message received."}, headers=cors)


# ---------------------------------------------------------------------------
# startup
# ---------------------------------------------------------------------------


def prompt_password(store: store_module.Store) -> None:
    print("Create the admin password (minimum 10 characters).")
    first = getpass.getpass("Password: ")
    if len(first) < 10:
        print("Too short — nothing changed.")
        return
    second = getpass.getpass("Repeat password: ")
    if first != second:
        print("Passwords did not match — nothing changed.")
        return
    auth = security.hash_password(first)
    store.update(lambda data: data.__setitem__("auth", auth))
    store.update(lambda data: data.__setitem__("sessions", {}))
    print("Password saved. Start the server with: python3 backend/server.py")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Portfolio backend with admin panel and digital cards.")
    parser.add_argument("--host", help="Bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, help="Port (default 8787)")
    parser.add_argument("--data-dir", help="Where db.json and outbox.jsonl live")
    parser.add_argument("--public-url", help="Public base URL used in card links")
    parser.add_argument("--set-password", action="store_true", help="Set or reset the admin password, then exit")
    args = parser.parse_args(argv)

    cfg = Config(host=args.host, port=args.port, data_dir=args.data_dir, public_url=args.public_url)

    if args.set_password:
        prompt_password(store_module.open_store(cfg))
        return 0

    global APP
    APP = App(cfg)
    app = APP

    admin_url = f"{cfg.public_url}/admin"
    print("")
    print("  Portfolio backend")
    print(f"  Admin panel   {admin_url}")
    print(f"  Storage       {'Redis (Upstash)' if cfg.uses_redis else 'JSON file: ' + str(cfg.data_dir)}")
    print(f"  Email         {'SMTP: ' + cfg.smtp.host if cfg.smtp.configured else 'dry-run (no SMTP configured)'}")
    if not app.password_set:
        print("")
        print("  ! No admin password yet. Run:")
        print("      python3 backend/server.py --set-password")
    print("")

    try:
        server = ThreadingHTTPServer((cfg.host, cfg.port), Handler)
    except OSError as exc:
        print(f"Could not start on {cfg.host}:{cfg.port} — {exc}")
        print("Try a different port: python3 backend/server.py --port 8788")
        return 1
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
