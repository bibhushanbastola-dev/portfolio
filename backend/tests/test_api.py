#!/usr/bin/env python3
"""End-to-end checks for the portfolio backend.

Runs a real server on a random port with a throwaway data directory.
    python3 backend/tests/test_api.py
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SITE_ORIGIN = "https://bibhushanbastola-dev.github.io"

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


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Client:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def request(self, method: str, path: str, body=None, headers=None, csrf=False):
        data = None
        all_headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            all_headers["Content-Type"] = "application/json"
        if csrf:
            all_headers["X-CSRF-Token"] = self.csrf
        all_headers.update(headers or {})
        req = urllib.request.Request(base_url + path, data=data, headers=all_headers, method=method)
        try:
            with self.opener.open(req, timeout=10) as response:
                raw = response.read()
                status = response.status
                resp_headers = dict(response.headers)
        except urllib.error.HTTPError as error:
            raw = error.read()
            status = error.code
            resp_headers = dict(error.headers)
        parsed = None
        if raw:
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                parsed = raw.decode("utf-8", "replace")
        return status, resp_headers, parsed


base_url = ""
tmpdir = ""


def main() -> int:
    global base_url, tmpdir
    port = free_port()
    tmpdir = tempfile.mkdtemp(prefix="portfolio-backend-test-")
    base_url = f"http://127.0.0.1:{port}"

    env = {
        **os.environ,
        "PORTFOLIO_ADMIN_PASSWORD": "first-password-123",
        "PORTFOLIO_PUBLIC_URL": base_url,
    }
    server = subprocess.Popen(
        [sys.executable, str(BASE / "server.py"), "--port", str(port), "--data-dir", tmpdir,
         "--public-url", base_url, "--host", "127.0.0.1"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )

    try:
        for _ in range(80):
            try:
                with urllib.request.urlopen(base_url + "/api/health", timeout=0.5) as response:
                    if response.status == 200:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            print("server did not start")
            output = server.stdout.read() if server.stdout else ""
            print(output[-2000:])
            return 1

        client = Client()

        status, _, health = client.request("GET", "/api/health")
        check("health responds", status == 200 and health.get("ok") is True, health)
        check("health reports password set", health.get("password_set") is True, health)
        check("health reports dry-run smtp", health["smtp"]["configured"] is False, health.get("smtp"))

        status, _, _ = client.request("GET", "/api/me")
        check("admin api requires login", status == 401)

        status, _, _ = client.request("GET", "/admin")
        check("admin page is served", status == 200)

        status, _, _ = client.request("POST", "/api/login", {"password": "wrong-password"})
        check("wrong password is rejected", status == 401)

        status, _, data = client.request("POST", "/api/login", {"password": "first-password-123"})
        check("correct password signs in", status == 200 and data.get("csrf"), data)
        client.csrf = (data or {}).get("csrf", "")

        status, _, me = client.request("GET", "/api/me")
        check("session cookie works", status == 200 and me.get("csrf") == client.csrf, me)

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
                "links": [{"label": "Portfolio", "url": "https://bibhushanbastola-dev.github.io/portfolio/"}],
            },
            "card": {"accent": "#a78bfa", "expires_days": 30, "note": "Great meeting you."},
        }

        status, _, _ = client.request("PUT", "/api/settings", settings)
        check("settings update needs a csrf token", status == 403)

        status, _, saved = client.request("PUT", "/api/settings", settings, csrf=True)
        check("settings save with csrf", status == 200 and saved["settings"]["profile"]["phone"] == "+977 9800000000", saved)

        status, _, bad = client.request("PUT", "/api/settings",
                                        {"profile": {**settings["profile"], "email": "nope"}, "card": settings["card"]},
                                        csrf=True)
        check("invalid email is rejected", status == 400, bad)

        status, _, cards = client.request("GET", "/api/cards")
        check("cards list starts empty", status == 200 and cards["cards"] == [], cards)

        status, _, created = client.request("POST", "/api/cards", {"label": "Test link", "expires_days": 5}, csrf=True)
        check("card link can be created", status == 200 and created["card"]["state"] == "active", created)
        card = created["card"]
        token = card["token"]

        status, headers, page = client.request("GET", "/c/" + token)
        check("public card renders", status == 200 and "Bibhushan Shree Bastola" in page, status)
        check("card page is noindex", "noindex" in page)

        status, headers, vcf = client.request("GET", "/c/" + token + ".vcf")
        check("vcard downloads", status == 200 and "BEGIN:VCARD" in vcf and "FN:Bibhushan" in vcf, vcf[:80])
        check("vcard is an attachment", "attachment" in headers.get("Content-Disposition", ""), headers)

        status, _, bad_send = client.request("POST", "/api/send", {"email": "not-an-email"}, csrf=True)
        check("send rejects invalid email", status == 400, bad_send)

        status, _, sent = client.request("POST", "/api/send",
                                         {"email": "visitor@example.com", "name": "Alex", "note": "Hello"},
                                         csrf=True)
        check("send works in dry-run mode", status == 200 and sent["status"] == "dry-run", sent)
        check("send returns a card link", sent.get("url", "").startswith(base_url + "/c/"), sent.get("url"))

        outbox = Path(tmpdir) / "outbox.jsonl"
        check("dry-run email is written to the outbox", outbox.exists() and "visitor@example.com" in outbox.read_text(),
              outbox)

        status, _, sends = client.request("GET", "/api/sends")
        check("send history records the email", status == 200 and len(sends["sends"]) == 1, sends)

        status, headers, contact = client.request(
            "POST", "/api/contact",
            {"name": "Recruiter", "email": "recruiter@example.com", "message": "I would like to talk about a role."},
            headers={"Origin": SITE_ORIGIN},
        )
        check("public contact form accepts a message", status == 200 and contact.get("ok") is True, contact)
        check("contact response allows the portfolio origin",
              headers.get("Access-Control-Allow-Origin") == SITE_ORIGIN, headers.get("Access-Control-Allow-Origin"))

        status, headers, _ = client.request("OPTIONS", "/api/contact", headers={
            "Origin": SITE_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        check("cors preflight succeeds", status == 204 and headers.get("Access-Control-Allow-Origin") == SITE_ORIGIN,
              (status, headers.get("Access-Control-Allow-Origin")))

        status, _, _ = client.request(
            "POST", "/api/contact",
            {"name": "Bot", "email": "bot@example.com", "message": "spam spam spam", "company": "spam inc"},
            headers={"Origin": SITE_ORIGIN},
        )
        check("honeypot silently accepts bots", status == 200)

        status, _, messages = client.request("GET", "/api/messages")
        check("contact messages land in the inbox", status == 200 and len(messages["messages"]) == 1, messages)

        status, _, stats = client.request("GET", "/api/stats")
        check("stats count unread messages", status == 200 and stats["stats"]["messages_unread"] == 1, stats)

        status, _, _ = client.request("POST", "/api/messages/%s/read" % messages["messages"][0]["id"], {}, csrf=True)
        check("message can be marked read", status == 200)

        status, _, _ = client.request("GET", "/static/../server.py")
        check("static path traversal is blocked", status == 404, status)

        status, _, revoked = client.request("POST", "/api/cards/%s/revoke" % card["id"], {}, csrf=True)
        check("card can be revoked", status == 200 and revoked["card"]["state"] == "revoked", revoked)
        status, _, _ = client.request("GET", "/c/" + token)
        check("revoked card no longer renders", status == 404)

        status, _, _ = client.request("POST", "/api/password",
                                      {"current": "wrong", "new": "second-password-456", "confirm": "second-password-456"},
                                      csrf=True)
        check("password change verifies the current password", status == 400)

        status, _, changed = client.request(
            "POST", "/api/password",
            {"current": "first-password-123", "new": "second-password-456", "confirm": "second-password-456"},
            csrf=True,
        )
        check("password can be changed", status == 200 and changed.get("csrf"), changed)
        client.csrf = changed["csrf"]

        status, _, _ = client.request("POST", "/api/logout-all", {}, csrf=True)
        check("sign out everywhere works", status == 200)

        status, _, _ = client.request("POST", "/api/login", {"password": "first-password-123"})
        check("old password no longer works", status == 401)

        status, _, data = client.request("POST", "/api/login", {"password": "second-password-456"})
        check("new password works", status == 200 and data.get("csrf"), data)

        # login rate limit, isolated with a spoofed forwarding IP
        limited = Client()
        headers = {"X-Forwarded-For": "203.0.113.9"}
        statuses = []
        for _ in range(6):
            status, _, _ = limited.request("POST", "/api/login", {"password": "nope"}, headers=headers)
            statuses.append(status)
        check("login is rate limited after five failures", statuses[-1] == 429, statuses)

        # queue/contact limits
        limited_contact = Client()
        codes = []
        for _ in range(7):
            status, _, _ = limited_contact.request(
                "POST", "/api/contact",
                {"name": "Spammer", "email": "spam@example.com", "message": "This is a spam message."},
                headers={"Origin": SITE_ORIGIN, "X-Forwarded-For": "203.0.113.10"},
            )
            codes.append(status)
        check("contact form is rate limited", codes[-1] == 429, codes)

        status, _, _ = client.request("GET", "/api/health")
        check("server still healthy at the end", status == 200)

    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
        if server.stdout:
            tail = server.stdout.read()
            if tail:
                print("\n--- server log (tail) ---")
                print("\n".join(tail.strip().splitlines()[-8:]))

    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
