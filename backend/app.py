# -*- coding: utf-8 -*-
"""The application core: routing, handlers, and the security envelope.

``dispatch(ctx, request)`` is the whole app. The socket server and the WSGI
adapter are thin shells around it, which is what lets the same code run on a
laptop and on a host without a rewrite.
"""

from __future__ import annotations

import mimetypes
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

from . import catalog
from .auth import COOKIE_NAME, LoginThrottle, Sessions, compare
from .errors import AppError
from .fal import FalClient
from .http_types import (Request, Response, html_response, json_response, redirect)
from .store import JobStore, QuoteStore, new_job
from .worker import Runner

VERSION = "1.0.0"
MAX_BODY = 256 * 1024

STATIC_FILES = {
    "app.css": "text/css; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
    "login.js": "application/javascript; charset=utf-8",
    "index.html": "text/html; charset=utf-8",
    "login.html": "text/html; charset=utf-8",
    "favicon.svg": "image/svg+xml",
}
PUBLIC_STATIC = {"app.css", "login.js", "favicon.svg"}

SECURITY_HEADERS = [
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("Permissions-Policy", "geolocation=(), microphone=(), camera=()"),
    ("Content-Security-Policy",
     "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
     "style-src 'self'; script-src 'self'; connect-src 'self'; font-src 'self'; "
     "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"),
]


class Context:
    """Everything a request handler needs, built once at startup."""

    def __init__(self, config):
        self.config = config
        self.fal = FalClient(config.fal_api_base)
        self.store = JobStore(config.jobs_dir, config.output_dir)
        self.sessions = Sessions(
            config.session_secret,
            config.session_ttl_hours,
            config.data_dir / "revoked_sessions.json",
            config.password_epoch,
        )
        self.throttle = LoginThrottle()
        self.quotes = QuoteStore()
        self.runner = Runner(config, self.store, self.fal)
        self.started_at = time.time()


# ---------------------------------------------------------------- helpers

def money_text(value) -> str:
    text = "%.6f" % float(value)
    return text.rstrip("0").rstrip(".")


def session_token(request: Request) -> str:
    raw = request.header("cookie")
    if not raw:
        return ""
    for part in raw.split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE_NAME:
            return value.strip()
    return ""


def cookie_header(config, value: str, max_age: int) -> str:
    bits = ["%s=%s" % (COOKIE_NAME, value), "Path=/", "HttpOnly",
            "SameSite=Strict", "Max-Age=%d" % max_age]
    if config.cookie_secure:
        bits.append("Secure")
    return "; ".join(bits)


def origin_ok(request: Request) -> bool:
    """Same-site check for state-changing requests, on top of SameSite=Strict."""
    origin = request.header("origin")
    if not origin:
        return True
    host = request.header("host")
    if not host:
        return False
    return origin.split("://", 1)[-1].split("/", 1)[0].lower() == host.lower()


def job_public(job: dict) -> dict:
    results = []
    for item in job.get("results") or []:
        results.append({
            "index": item.get("index"),
            "filename": item.get("filename"),
            "bytes": item.get("bytes"),
            "content_type": item.get("content_type"),
            "width": item.get("width"),
            "height": item.get("height"),
            "url": "/media/%s/%s" % (job["id"], item.get("index")),
            "download": "/download/%s/%s" % (job["id"], item.get("index")),
        })
    return {
        "id": job["id"],
        "kind": job.get("kind"),
        "status": job.get("status"),
        "created_at": job.get("created_at"),
        "created_iso": job.get("created_iso"),
        "model": job.get("model"),
        "model_label": job.get("model_label"),
        "params": job.get("params"),
        "cost": job.get("cost"),
        "progress": job.get("progress"),
        "results": results,
        "error": job.get("error"),
        "finished_at": job.get("finished_at"),
    }


# ---------------------------------------------------------------- handlers

def handle_state(ctx: Context, request: Request) -> Response:
    config = ctx.config
    payload = {
        "app": {"name": "استوديو FLUX", "version": VERSION},
        "catalog": catalog.catalog_payload(),
        "keys": {
            "image": bool(config.fal_key),
            "video": bool(config.video_key),
            "video_separate": config.has_separate_video_key,
        },
        "limits": {
            "max_video_cost_usd": config.max_video_cost_usd,
            "max_concurrent": ctx.runner.max_concurrent,
        },
        "active_jobs": ctx.runner.active(),
        "jobs": [job_public(job) for job in ctx.store.recent(limit=40)],
        "pricing_sources": list(catalog.PRICING_SOURCES),
    }
    if not config.is_production:
        payload["output_dir"] = str(config.output_dir)
    return json_response(payload)


def handle_login(ctx: Context, request: Request) -> Response:
    config = ctx.config
    address = request.client_ip or "unknown"
    wait = ctx.throttle.retry_after(address)
    if wait:
        raise AppError("too_many_attempts", 429, None, wait)
    payload = request.json()
    password = payload.get("password")
    if not isinstance(password, str) or not password:
        raise AppError("no_password", 400)
    if not compare(password, config.password):
        delay = ctx.throttle.record_failure(address)
        if delay:
            raise AppError("too_many_attempts", 429, None, delay)
        raise AppError("bad_login", 401)
    ctx.throttle.record_success(address)
    session = ctx.sessions.issue()
    response = json_response({"ok": True})
    response.header("Set-Cookie", cookie_header(config, session["token"], ctx.sessions.ttl_seconds))
    return response


def handle_logout(ctx: Context, request: Request) -> Response:
    token = session_token(request)
    if token:
        ctx.sessions.revoke(token)
    response = json_response({"ok": True})
    response.header("Set-Cookie", cookie_header(ctx.config, "", 0))
    return response


def handle_create_image(ctx: Context, request: Request) -> Response:
    params = catalog.validate_image(request.json())
    if ctx.runner.active() >= ctx.runner.max_concurrent:
        raise AppError("busy", 429)
    cost = catalog.image_cost(params["model"], params["size"], params["count"])
    body = catalog.image_body(params["prompt"], params["model"], params["size"], params["count"])
    label = catalog.IMAGE_MODEL_BY_ID[params["model"]]["label"]
    job = new_job("image", params["model"], label, params, body, cost, "image")
    ctx.store.create(job)
    ctx.runner.start(job)
    return json_response(job_public(job), 201)


def handle_video_quote(ctx: Context, request: Request) -> Response:
    params = catalog.validate_video(request.json())
    cost = catalog.video_cost(params["model"], params["duration"], params["resolution"],
                              params["audio"])
    cap = ctx.config.max_video_cost_usd
    if cost["total_usd"] > cap + 1e-9:
        raise AppError("video_over_cap", 400, None, money_text(cost["total_usd"]), money_text(cap))
    quote = ctx.quotes.issue(params, cost)
    return json_response({
        "quote_id": quote["id"],
        "expires_in": ctx.quotes.ttl,
        "params": params,
        "cost": cost,
        "max_cost_usd": cap,
    })


def handle_video_start(ctx: Context, request: Request) -> Response:
    payload = request.json()
    if payload.get("confirmed") is not True:
        raise AppError("video_confirm_required", 409)
    params = catalog.validate_video(payload)
    quote = ctx.quotes.claim(payload.get("quote_id"), params)
    cost = quote["cost"]
    cap = ctx.config.max_video_cost_usd
    if cost["total_usd"] > cap + 1e-9:
        raise AppError("video_over_cap", 400, None, money_text(cost["total_usd"]), money_text(cap))
    if ctx.runner.active() >= ctx.runner.max_concurrent:
        raise AppError("busy", 429)
    body = catalog.video_body(params["prompt"], params["model"], params["duration"],
                              params["resolution"], params["aspect_ratio"], params["audio"])
    label = catalog.VIDEO_MODEL_BY_ID[params["model"]]["label"]
    job = new_job("video", params["model"], label, params, body, cost, "video")
    ctx.store.create(job)
    ctx.runner.start(job)
    return json_response(job_public(job), 201)


def handle_jobs(ctx: Context, request: Request) -> Response:
    kind = request.query.get("kind")
    if kind not in (None, "image", "video"):
        raise AppError("bad_request")
    limit = 60
    return json_response({
        "jobs": [job_public(job) for job in ctx.store.recent(kind=kind, limit=limit)],
        "active_jobs": ctx.runner.active(),
    })


def handle_job(ctx: Context, request: Request, job_id: str) -> Response:
    job = ctx.store.get(job_id)
    return json_response({"job": job_public(job), "active_jobs": ctx.runner.active()})


def handle_cancel(ctx: Context, request: Request, job_id: str) -> Response:
    job = ctx.store.get(job_id)
    if job.get("status") in ("done", "error", "canceled"):
        return json_response({"job": job_public(job)})
    ctx.runner.cancel(job)
    return json_response({"job": job_public(job)})


def handle_open_folder(ctx: Context, request: Request) -> Response:
    if ctx.config.is_production:
        raise AppError("not_found", 404)
    folder = ctx.config.output_dir
    folder.mkdir(parents=True, exist_ok=True)
    try:
        if os.name == "nt":
            os.startfile(str(folder))  # noqa: S606 - opening a local folder for the user
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception:
        raise AppError("unexpected", 500, None, "مقدرناش نفتح المجلد من البرنامج")
    return json_response({"ok": True, "path": str(folder)})


def handle_media(ctx: Context, request: Request, job_id: str, index: str,
                 as_download: bool) -> Response:
    try:
        index_number = int(index)
    except (TypeError, ValueError):
        raise AppError("not_found", 404)
    job = ctx.store.get(job_id)
    path = ctx.store.media_file(job, index_number)
    if not path.exists():
        raise AppError("not_found", 404)
    total = path.stat().st_size
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    start, end = 0, total - 1
    status = 200
    range_header = request.header("range")
    if range_header.startswith("bytes=") and total > 0:
        spec = range_header[len("bytes="):].split(",")[0].strip()
        first, _, last = spec.partition("-")
        try:
            if first == "":
                start = max(0, total - int(last))
            else:
                start = int(first)
                if last:
                    end = min(int(last), total - 1)
            if start > end or start >= total:
                raise ValueError
            status = 206
        except ValueError:
            start, end, status = 0, total - 1, 200
    with open(path, "rb") as handle:
        handle.seek(start)
        body = handle.read(end - start + 1)
    response = Response(status, body, None, content_type)
    response.header("Accept-Ranges", "bytes")
    response.header("Cache-Control", "private, max-age=86400")
    if status == 206:
        response.header("Content-Range", "bytes %d-%d/%d" % (start, end, total))
    if as_download:
        response.header("Content-Disposition", 'attachment; filename="%s"' % path.name)
    return response


# ---------------------------------------------------------------- routing

def serve_static(ctx: Context, name: str) -> Response:
    if name not in STATIC_FILES:
        raise AppError("not_found", 404)
    path = ctx.config.static_dir / name
    if not path.exists():
        raise AppError("not_found", 404)
    body = path.read_bytes()
    content_type = STATIC_FILES[name]
    if content_type.startswith("text/html"):
        response = html_response(body)
    else:
        response = Response(200, body, None, content_type)
        response.header("Cache-Control", "no-cache")
    return response


def dispatch(ctx: Context, request: Request) -> Response:
    """Route one request. Always returns a Response, never raises."""
    try:
        response = _route(ctx, request)
    except AppError as error:
        response = json_response(error.as_dict(), error.status)
    except Exception as error:  # pragma: no cover - safety net
        if not ctx.config.is_production:
            traceback.print_exc()
        response = json_response(
            {"error": {"code": "unexpected", "message": "حصل خطأ غير متوقع في السيرفر: %s"
                       % str(error)[:180]}}, 500)
    for name, value in SECURITY_HEADERS:
        response.header(name, value)
    if ctx.config.cookie_secure:
        response.header("Strict-Transport-Security", "max-age=31536000")
    return response


def _route(ctx: Context, request: Request) -> Response:
    path = request.path
    method = request.method

    if method == "HEAD":
        method = "GET"
        request.method = "GET"

    if path == "/api/health":
        return json_response({"ok": True, "version": VERSION})

    if path.startswith("/static/"):
        return serve_static(ctx, path[len("/static/"):])

    if path == "/favicon.svg" or path == "/favicon.ico":
        return serve_static(ctx, "favicon.svg")

    session = ctx.sessions.verify(session_token(request))

    if path == "/api/login":
        if method != "POST":
            raise AppError("method_not_allowed", 405)
        if not origin_ok(request):
            raise AppError("bad_origin", 403)
        return handle_login(ctx, request)

    if path == "/login":
        if session:
            return redirect("/")
        return serve_static(ctx, "login.html")

    if path in ("/app.css", "/login.js"):
        return serve_static(ctx, path.lstrip("/"))

    if not session:
        if path == "/api/logout":
            return json_response({"ok": True})
        if path.startswith("/api/") or path.startswith("/media/") or path.startswith("/download/"):
            raise AppError("not_authed", 401)
        return redirect("/login")

    if method in ("POST", "PUT", "DELETE", "PATCH") and not origin_ok(request):
        raise AppError("bad_origin", 403)

    if path in ("/", "/index.html"):
        return serve_static(ctx, "index.html")

    if path == "/app.js":
        return serve_static(ctx, "app.js")

    if path == "/api/logout":
        if method != "POST":
            raise AppError("method_not_allowed", 405)
        return handle_logout(ctx, request)

    if path == "/api/state":
        return handle_state(ctx, request)

    if path == "/api/images":
        if method != "POST":
            raise AppError("method_not_allowed", 405)
        return handle_create_image(ctx, request)

    if path == "/api/video/quote":
        if method != "POST":
            raise AppError("method_not_allowed", 405)
        return handle_video_quote(ctx, request)

    if path == "/api/video":
        if method != "POST":
            raise AppError("method_not_allowed", 405)
        return handle_video_start(ctx, request)

    if path == "/api/jobs":
        return handle_jobs(ctx, request)

    if path == "/api/open-folder":
        if method != "POST":
            raise AppError("method_not_allowed", 405)
        return handle_open_folder(ctx, request)

    if path.startswith("/api/jobs/"):
        rest = path[len("/api/jobs/"):].strip("/")
        if rest.endswith("/cancel"):
            job_id = rest[:-len("/cancel")].strip("/")
            if method != "POST":
                raise AppError("method_not_allowed", 405)
            return handle_cancel(ctx, request, job_id)
        return handle_job(ctx, request, rest)

    if path.startswith("/media/") or path.startswith("/download/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) != 3:
            raise AppError("not_found", 404)
        return handle_media(ctx, request, parts[1], parts[2], as_download=parts[0] == "download")

    raise AppError("not_found", 404)
