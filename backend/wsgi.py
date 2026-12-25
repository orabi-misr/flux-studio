# -*- coding: utf-8 -*-
"""WSGI adapter, for hosts that want a ``application`` callable.

    gunicorn backend.wsgi:application

The same dispatch function the local server uses handles every request, so a
deployment is a configuration change, not a rewrite.
"""

from __future__ import annotations

from .app import Context, dispatch
from .config import load
from .http_types import Request

_CONTEXT = None


def application(environ, start_response):
    global _CONTEXT
    if _CONTEXT is None:
        _CONTEXT = Context(load())

    method = environ.get("REQUEST_METHOD", "GET")
    path = environ.get("PATH_INFO", "/") or "/"
    query = environ.get("QUERY_STRING", "")
    target = path + (("?" + query) if query else "")

    headers = {}
    for key, value in environ.items():
        if key.startswith("HTTP_"):
            headers[key[5:].replace("_", "-")] = value
    if environ.get("CONTENT_TYPE"):
        headers["Content-Type"] = environ["CONTENT_TYPE"]
    if environ.get("CONTENT_LENGTH"):
        headers["Content-Length"] = environ["CONTENT_LENGTH"]

    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    body = environ["wsgi.input"].read(length) if length else b""

    forwarded = environ.get("HTTP_X_FORWARDED_FOR", "")
    client_ip = forwarded.split(",")[0].strip() if forwarded else environ.get("REMOTE_ADDR", "")

    request = Request.parse(method, target, headers, body, client_ip=client_ip,
                            scheme=environ.get("wsgi.url_scheme", "http"))
    response = dispatch(_CONTEXT, request)

    start_response("%d %s" % (response.status, _reason(response.status)),
                   list(response.headers))
    return [response.body]


def _reason(status: int) -> str:
    import http
    try:
        return http.HTTPStatus(status).phrase
    except ValueError:
        return "OK"
