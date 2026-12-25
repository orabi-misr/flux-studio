# -*- coding: utf-8 -*-
"""A stand-in for fal's queue API, so the whole app can be exercised with no
account and no credits.

It speaks the same shapes as the real thing (submit returns request_id plus
status/response/cancel URLs, status walks IN_QUEUE -> IN_PROGRESS -> COMPLETED,
the result carries images or a video, files are served over HTTP) and it records
every request body it receives so the tests can assert on the exact JSON.
"""

from __future__ import annotations

import json
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def make_png(width: int = 320, height: int = 320, seed: int = 1) -> bytes:
    """A small gradient PNG built with the standard library only."""
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            red = (x * 255 // max(width - 1, 1) + seed * 45) % 256
            green = (y * 255 // max(height - 1, 1) + seed * 90) % 256
            blue = ((x + y) * 255 // max(width + height - 2, 1) + seed * 130) % 256
            row += bytes((red, green, blue))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


class StubState:
    def __init__(self):
        self.lock = threading.Lock()
        self.requests = {}          # request_id -> record
        self.order = []             # request_ids in submit order
        self.mode = "ok"            # ok | bad_key | no_credits | rate_limited |
                                    # content_policy | server_error | stuck
        self.polls = {}             # request_id -> count
        self.canceled = set()
        self.assets = {}            # filename -> (content_type, bytes)
        self.assets["img-1.png"] = ("image/png", make_png(seed=1))
        self.assets["img-2.png"] = ("image/png", make_png(seed=2))
        self.assets["img-3.png"] = ("image/png", make_png(seed=3))
        self.assets["img-4.png"] = ("image/png", make_png(seed=4))
        self.assets["clip.mp4"] = ("video/mp4", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 512)
        self.base = ""

    def reset(self):
        with self.lock:
            self.requests.clear()
            self.order.clear()
            self.polls.clear()
            self.canceled.clear()
            self.mode = "ok"

    def last(self):
        with self.lock:
            return self.requests[self.order[-1]] if self.order else None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "StubFal"

    def log_message(self, *args):
        pass

    # -- helpers ---------------------------------------------------------

    def _send(self, status, payload=None, raw=None, content_type="application/json"):
        if raw is None:
            raw = json.dumps(payload or {}).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _fail(self, status, detail, kind="validation_error"):
        body = {"detail": [{"loc": ["body"], "msg": detail, "type": kind}]}
        self._send(status, body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            return json.loads(raw) if raw else {}
        except ValueError:
            return {}

    def _key(self):
        header = self.headers.get("Authorization") or ""
        return header[4:].strip() if header.lower().startswith("key ") else ""

    # -- verbs -----------------------------------------------------------

    def do_POST(self):
        state = self.server.state
        path = self.path.split("?")[0].strip("/")
        body = self._body()
        key = self._key()

        if not key:
            return self._fail(401, "No API key provided", "unauthorized")
        if key.startswith("bad"):
            return self._fail(401, "Invalid API key", "unauthorized")
        if state.mode == "bad_key":
            return self._fail(401, "Invalid API key", "unauthorized")
        if state.mode == "no_credits":
            return self._fail(403, "User is locked. Reason: EXHAUSTED_BALANCE", "forbidden")
        if state.mode == "rate_limited":
            return self._fail(429, "Too many requests", "rate_limited")
        if state.mode == "content_policy":
            return self._fail(422, "content policy violation", "content_policy_violation")
        if state.mode == "server_error":
            return self._fail(503, "Service unavailable", "unavailable")

        model_id = path
        request_id = "req-%03d" % (len(state.order) + 1)
        owner_app = "/".join(model_id.split("/")[:2])
        with state.lock:
            state.requests[request_id] = {
                "model": model_id,
                "body": body,
                "key": key,
                "status": "IN_QUEUE",
            }
            state.order.append(request_id)
        self._send(200, {
            "request_id": request_id,
            "response_url": "%s/%s/requests/%s" % (state.base, owner_app, request_id),
            "status_url": "%s/%s/requests/%s/status" % (state.base, owner_app, request_id),
            "cancel_url": "%s/%s/requests/%s/cancel" % (state.base, owner_app, request_id),
            "queue_position": 1,
        })

    def do_PUT(self):
        state = self.server.state
        parts = self.path.split("?")[0].strip("/").split("/")
        if parts and parts[-1] == "cancel":
            state.canceled.add(parts[-2])
            return self._send(200, {"status": "CANCELED"})
        return self._send(404, {"detail": "not found"})

    def do_GET(self):
        state = self.server.state
        raw_path = self.path.split("?")[0]
        parts = raw_path.strip("/").split("/")

        if parts[0] == "files":
            name = parts[-1]
            asset = state.assets.get(name)
            if not asset:
                return self._send(404, {"detail": "no file"})
            content_type, blob = asset
            return self._send(200, raw=blob, content_type=content_type)

        if not self._key():
            return self._fail(401, "No API key provided", "unauthorized")

        if len(parts) >= 3 and parts[-1] == "status":
            request_id = parts[-2]
            with state.lock:
                record = state.requests.get(request_id)
                if record is None:
                    return self._send(404, {"detail": "unknown request"})
                if state.mode == "stuck":
                    return self._send(200, {
                        "status": "IN_QUEUE", "request_id": request_id, "queue_position": 4})
                count = state.polls.get(request_id, 0)
                state.polls[request_id] = count + 1
                record["status"] = "IN_QUEUE" if count == 0 else (
                    "IN_PROGRESS" if count < 3 else "COMPLETED")
                status = record["status"]
                model_id = record["model"]
            payload = {"status": status, "request_id": request_id,
                       "response_url": "%s/%s/requests/%s" % (
                           state.base, "/".join(model_id.split("/")[:2]), request_id)}
            if status == "IN_QUEUE":
                payload["queue_position"] = 2
            return self._send(200, payload)

        if len(parts) >= 3 and parts[-2] == "requests":
            request_id = parts[-1]
            with state.lock:
                record = state.requests.get(request_id)
            if record is None:
                return self._send(404, {"detail": "unknown request"})
            if request_id in state.canceled:
                return self._send(400, {"detail": "request canceled"})
            model_id = record["model"]
            if "video" in model_id or "veo" in model_id:
                return self._send(200, {"video": {
                    "url": "%s/files/clip.mp4" % state.base,
                    "content_type": "video/mp4",
                    "width": 1280, "height": 720,
                }})
            count = int(record["body"].get("num_images") or 1)
            images = [{
                "url": "%s/files/img-%d.png" % (state.base, (i % 4) + 1),
                "width": 1024, "height": 1024,
                "content_type": "image/png",
            } for i in range(count)]
            return self._send(200, {"images": images, "prompt": record["body"].get("prompt", "")})

        return self._send(404, {"detail": "not found"})


class StubServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, state):
        ThreadingHTTPServer.__init__(self, address, Handler)
        self.state = state


def start_stub(port: int = 0):
    """Start the stub on a free port. Returns (server, state, base_url)."""
    state = StubState()
    server = StubServer(("127.0.0.1", port), state)
    host, real_port = server.server_address[:2]
    state.base = "http://%s:%d" % (host, real_port)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05},
                              daemon=True)
    thread.start()
    return server, state, state.base
