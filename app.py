"""WSGI entry point for Vercel (and any WSGI host).

The backend in ``backend/server.py`` is built on ``BaseHTTPRequestHandler``,
which is ideal for running locally with a single command but is not a WSGI
application. This module lets that exact handler run inside a WSGI server:
it turns each request into a raw HTTP message, feeds it to the handler through
a socket-like buffer, and returns the raw response it wrote.

Nothing about ``python3 backend/server.py`` changes. On Vercel, Flask is used
only as the recognised WSGI host so the platform routes every path here.
"""

from __future__ import annotations

import io
import sys
import urllib.parse
from pathlib import Path

from flask import Flask

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))

import server as backend  # noqa: E402  (path must be set first)

_UNSET = object()


class _BufferSocket:
    """Minimal socket stand-in: the handler reads a request, writes a response."""

    def __init__(self, request: bytes) -> None:
        self._incoming = io.BytesIO(request)
        self._outgoing = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        return self._incoming if "r" in mode else self._outgoing

    def sendall(self, data: bytes) -> None:
        self._outgoing.write(data)

    def response(self) -> bytes:
        return self._outgoing.getvalue()


class _ServerInfo:
    server_name = "vercel"
    server_port = 443
    request_queue_size = 0


def _request_bytes(environ: dict) -> bytes:
    method = environ.get("REQUEST_METHOD", "GET")
    path = environ.get("PATH_INFO") or "/"
    query = environ.get("QUERY_STRING") or ""
    target = f"{path}?{query}" if query else path
    lines = [f"{method} {target} HTTP/1.1"]
    for name, value in environ.items():
        if name.startswith("HTTP_"):
            header = name[len("HTTP_"):].replace("_", "-").title()
            lines.append(f"{header}: {value}")
    if environ.get("CONTENT_TYPE"):
        lines.append(f"Content-Type: {environ['CONTENT_TYPE']}")
    if environ.get("CONTENT_LENGTH"):
        lines.append(f"Content-Length: {environ['CONTENT_LENGTH']}")
    head = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1", "replace")
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except (TypeError, ValueError):
        length = 0
    body = environ["wsgi.input"].read(length) if length else b""
    return head + body


def _parse_response(raw: bytes) -> tuple[str, list[tuple[str, str]], bytes]:
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.split(b"\r\n") if head else []
    parts = (lines[0].decode("latin-1") if lines else "").split(" ", 2)
    status = f"{parts[1]} {parts[2]}" if len(parts) >= 2 else "500 Internal Server Error"
    headers: list[tuple[str, str]] = []
    for line in lines[1:]:
        name, _, value = line.partition(b":")
        if name:
            headers.append((name.decode("latin-1"), value.decode("latin-1").strip()))
    return status, headers, body


def dispatch(environ, start_response):
    try:
        backend.get_app()
    except Exception as exc:  # database unreachable, bad configuration, ...
        print(f"[vercel] could not start the app: {exc}", file=sys.stderr)
        body = b"Backend database unavailable."
        start_response("503 Service Unavailable", [
            ("Content-Type", "text/plain; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
        ])
        return [body]

    sock = _BufferSocket(_request_bytes(environ))
    backend.Handler(
        sock,
        (environ.get("REMOTE_ADDR") or "0.0.0.0", 0),
        _ServerInfo(),
    )
    status, headers, body = _parse_response(sock.response())
    start_response(status, headers)
    return [body]


app = Flask(__name__)
app.wsgi_app = dispatch
