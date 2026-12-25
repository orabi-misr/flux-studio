# -*- coding: utf-8 -*-
"""A small client for fal's REST queue API, using only the standard library.

Submit -> poll status -> fetch result -> download the file. Every HTTP failure
is turned into an AppError with an Arabic message, so the UI never shows a raw
status code on its own.
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from pathlib import Path

from .errors import AppError

USER_AGENT = "FluxStudio/1.0"
DEFAULT_TIMEOUT = 45
CHUNK = 64 * 1024


def detail_text(payload) -> str:
    """Pull a human sentence out of fal's error body."""
    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, str):
            return detail
        if isinstance(detail, list) and detail:
            first = detail[0]
            if isinstance(first, dict):
                return str(first.get("msg") or first.get("type") or "")
            return str(first)
        for key in ("error", "message"):
            if payload.get(key):
                value = payload[key]
                if isinstance(value, dict):
                    return str(value.get("message") or value.get("detail") or "")
                return str(value)
    if isinstance(payload, str):
        return payload
    return ""


def error_types(payload) -> list:
    types = []
    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, list):
            for item in detail:
                if isinstance(item, dict) and item.get("type"):
                    types.append(str(item["type"]))
        if payload.get("type"):
            types.append(str(payload["type"]))
    return types


def map_http_error(status: int, payload, raw: str = "") -> AppError:
    """HTTP failure from fal -> specific Arabic error."""
    blob = (detail_text(payload) + " " + (raw or "")).lower()
    types = [t.lower() for t in error_types(payload)]

    if status == 401:
        return AppError("bad_key", 502)
    if status in (402, 403):
        if ("exhaust" in blob or "balance" in blob or "credit" in blob
                or "billing" in blob or "locked" in blob or status == 402):
            return AppError("no_credits", 502)
        return AppError("forbidden", 502)
    if status == 429:
        return AppError("rate_limited", 429)
    if status in (400, 422):
        if any("content_policy" in t for t in types) or "moderat" in blob or "nsfw" in blob:
            return AppError("content_policy", 400)
        snippet = detail_text(payload)[:180]
        return AppError("bad_prompt", 400, None, snippet or "طلب غير مقبول")
    if status == 404:
        return AppError("bad_model", 502)
    if status >= 500:
        return AppError("server", 502, None, str(status))
    snippet = detail_text(payload)[:180]
    return AppError("unexpected", 502, None, snippet or ("HTTP %s" % status))


class FalClient:
    """Talks to https://queue.fal.run. The key never leaves this object."""

    def __init__(self, api_base: str = "https://queue.fal.run", timeout: int = DEFAULT_TIMEOUT):
        self.api_base = api_base.rstrip("/")
        self.timeout = timeout

    # -- transport -------------------------------------------------------

    def _open(self, method: str, url: str, key: str, body=None, timeout=None):
        headers = {
            "Authorization": "Key %s" % key,
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            return urllib.request.urlopen(request, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as exc:
            raw = ""
            try:
                raw = exc.read().decode("utf-8", "replace")
            except Exception:
                pass
            try:
                payload = json.loads(raw) if raw else {}
            except ValueError:
                payload = {"_raw": raw}
            raise map_http_error(exc.code, payload, raw)
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, socket.timeout) or "timed out" in str(reason).lower():
                raise AppError("timeout", 504)
            raise AppError("network", 502)
        except socket.timeout:
            raise AppError("timeout", 504)
        except (OSError, ValueError):
            raise AppError("network", 502)

    def _json(self, method: str, url: str, key: str, body=None, timeout=None) -> dict:
        response = self._open(method, url, key, body, timeout)
        try:
            raw = response.read().decode("utf-8", "replace")
        finally:
            response.close()
        try:
            payload = json.loads(raw) if raw else {}
        except ValueError:
            raise AppError("unexpected", 502, None, "رد غير مفهوم من fal")
        if isinstance(payload, dict) and payload.get("error") and not payload.get("status"):
            raise AppError("generation_failed", 502, None, str(payload["error"])[:180])
        return payload if isinstance(payload, dict) else {"_data": payload}

    # -- queue -----------------------------------------------------------

    def submit(self, model_id: str, body: dict, key: str) -> dict:
        payload = self._json("POST", "%s/%s" % (self.api_base, model_id), key, body)
        request_id = payload.get("request_id")
        if not request_id:
            raise AppError("unexpected", 502, None, "fal مبعتش رقم الطلب")
        owner_app = "/".join(model_id.split("/")[:2])
        return {
            "request_id": request_id,
            "status_url": payload.get("status_url")
            or "%s/%s/requests/%s/status" % (self.api_base, owner_app, request_id),
            "response_url": payload.get("response_url")
            or "%s/%s/requests/%s" % (self.api_base, owner_app, request_id),
            "cancel_url": payload.get("cancel_url")
            or "%s/%s/requests/%s/cancel" % (self.api_base, owner_app, request_id),
            "queue_position": payload.get("queue_position"),
        }

    def status(self, status_url: str, key: str) -> dict:
        return self._json("GET", status_url, key)

    def result(self, response_url: str, key: str) -> dict:
        return self._json("GET", response_url, key)

    def cancel(self, cancel_url: str, key: str) -> bool:
        try:
            self._json("PUT", cancel_url, key)
            return True
        except AppError:
            return False

    # -- files -----------------------------------------------------------

    def download(self, url: str, dest: Path, max_bytes: int = 120 * 1024 * 1024) -> dict:
        """Stream a result file to disk. Returns size and content type."""
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        tmp = dest.with_name(dest.name + ".part")
        total = 0
        content_type = ""
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip()
                with open(tmp, "wb") as handle:
                    while True:
                        chunk = response.read(CHUNK)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > max_bytes:
                            raise AppError("download_failed", 502)
                        handle.write(chunk)
        except AppError:
            tmp.unlink(missing_ok=True)
            raise
        except urllib.error.HTTPError:
            tmp.unlink(missing_ok=True)
            raise AppError("download_failed", 502)
        except (urllib.error.URLError, socket.timeout, OSError):
            tmp.unlink(missing_ok=True)
            raise AppError("download_failed", 502)
        tmp.replace(dest)
        return {"bytes": total, "content_type": content_type}
