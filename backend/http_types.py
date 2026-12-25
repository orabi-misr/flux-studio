# -*- coding: utf-8 -*-
"""Request and response objects the core understands.

The core does not know about sockets, so the same dispatch function serves the
local server, a WSGI host, and the tests.
"""

from __future__ import annotations

import json
import urllib.parse


class Request:
    __slots__ = ("method", "path", "query", "headers", "body", "client_ip", "scheme")

    def __init__(self, method: str, path: str, query: dict = None, headers: dict = None,
                 body: bytes = b"", client_ip: str = "", scheme: str = "http"):
        self.method = (method or "GET").upper()
        self.path = path or "/"
        self.query = query or {}
        self.headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        self.body = body or b""
        self.client_ip = client_ip or ""
        self.scheme = scheme or "http"

    @classmethod
    def parse(cls, method: str, target: str, headers: dict = None, body: bytes = b"",
              client_ip: str = "", scheme: str = "http") -> "Request":
        split = urllib.parse.urlsplit(target or "/")
        query = {}
        for key, value in urllib.parse.parse_qsl(split.query, keep_blank_values=True):
            query[key] = value
        return cls(method, urllib.parse.unquote(split.path or "/"), query, headers, body,
                   client_ip, scheme)

    def header(self, name: str, default: str = "") -> str:
        return self.headers.get(name.lower(), default)

    def json(self) -> dict:
        from .errors import AppError
        if not self.body:
            raise AppError("bad_request")
        try:
            data = json.loads(self.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise AppError("bad_request")
        if not isinstance(data, dict):
            raise AppError("bad_request")
        return data


class Response:
    def __init__(self, status: int = 200, body: bytes = b"", headers: dict = None,
                 content_type: str = "text/plain; charset=utf-8"):
        self.status = status
        self.body = body if isinstance(body, bytes) else str(body).encode("utf-8")
        self.headers = list((headers or {}).items())
        if content_type:
            self.headers.append(("Content-Type", content_type))

    def header(self, name: str, value: str) -> "Response":
        self.headers.append((name, value))
        return self

    @property
    def content_length(self) -> int:
        return len(self.body)


def json_response(data, status: int = 200, headers: dict = None) -> Response:
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    response = Response(status, body, headers, "application/json; charset=utf-8")
    response.header("Cache-Control", "no-store")
    return response


def html_response(body: bytes, status: int = 200) -> Response:
    response = Response(status, body, None, "text/html; charset=utf-8")
    response.header("Cache-Control", "no-store")
    return response


def redirect(location: str, status: int = 302) -> Response:
    response = Response(status, b"", None, "text/plain; charset=utf-8")
    response.header("Location", location)
    response.header("Cache-Control", "no-store")
    return response


def no_content(status: int = 204) -> Response:
    return Response(status, b"", None, None)
