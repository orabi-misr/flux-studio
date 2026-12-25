# -*- coding: utf-8 -*-
"""The local HTTP server: a thin socket adapter around app.dispatch."""

from __future__ import annotations

import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .app import MAX_BODY, Context, dispatch
from .errors import AppError
from .http_types import Request, Response, json_response

QUIET_PATHS = ("/api/health", "/app.css", "/app.js", "/login.js", "/favicon.svg")


class Handler(BaseHTTPRequestHandler):
    server_version = "FluxStudio"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 30

    # -- plumbing --------------------------------------------------------

    def log_message(self, fmt, *args):
        if self.server.quiet:
            return
        if any(str(a).startswith(QUIET_PATHS) for a in args):
            return
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def client_address_text(self) -> str:
        if self.server.context.config.trust_proxy:
            forwarded = self.headers.get("X-Forwarded-For") or ""
            if forwarded:
                return forwarded.split(",")[0].strip()
        return self.client_address[0] if self.client_address else ""

    def _handle(self, method: str) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY:
            body = json_response(
                {"error": {"code": "body_too_large", "message": AppError("body_too_large").message}},
                413)
            self._write(body)
            return
        raw = self.rfile.read(length) if length else b""
        request = Request.parse(
            method,
            self.path,
            dict(self.headers.items()),
            raw,
            client_ip=self.client_address_text(),
            scheme="https" if self.headers.get("X-Forwarded-Proto") == "https" else "http",
        )
        self._write(dispatch(self.server.context, request))

    def _write(self, response: Response) -> None:
        self.send_response(response.status)
        for name, value in response.headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(response.content_length))
        self.end_headers()
        if self.command != "HEAD" and response.body:
            try:
                self.wfile.write(response.body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    # -- verbs -----------------------------------------------------------

    def do_GET(self):
        self._handle("GET")

    def do_HEAD(self):
        self._handle("HEAD")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, context: Context, quiet: bool = False):
        ThreadingHTTPServer.__init__(self, address, Handler)
        self.context = context
        self.quiet = quiet


def create(config, quiet: bool = False) -> Server:
    context = Context(config)
    return Server((config.host, config.port), context, quiet=quiet)
