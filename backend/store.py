# -*- coding: utf-8 -*-
"""Job and quote storage.

A job is one generation the person started. It is kept as a small JSON file
under data/jobs/, and the generated files live under data/output/<date>/. That
means the gallery survives a restart, and nothing is held only in memory.

A quote is the price shown in the video confirm dialog. It is single use and
short lived, and it is what makes the confirm step impossible to skip: a video
job can only start by redeeming a quote that was shown to the person first.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path

from .errors import AppError

MAX_JOBS_KEPT = 500
QUOTE_TTL_SECONDS = 300

ACTIVE_STATUSES = ("submitting", "queued", "running", "downloading")


def fingerprint(params: dict) -> str:
    blob = json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def model_slug(model_id: str) -> str:
    slug = model_id.split("fal-ai/")[-1]
    return slug.replace("/", "-").replace(".", "")


def new_job(kind: str, model: str, model_label: str, params: dict,
            request_body: dict, cost: dict, key_kind: str) -> dict:
    now = time.time()
    job_id = "%s-%s" % (time.strftime("%Y%m%d%H%M%S", time.localtime(now)),
                        secrets.token_hex(3))
    return {
        "id": job_id,
        "kind": kind,                      # image | video
        "created_at": now,
        "created_iso": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
        "status": "submitting",
        "model": model,
        "model_label": model_label,
        "params": params,
        "request_body": request_body,
        "cost": cost,
        "key_kind": key_kind,
        "progress": {"stage": "submitting", "queue_position": None,
                     "message": "بنبعت الطلب لـ fal…", "updated_at": now},
        "fal": {},
        "results": [],
        "error": None,
        "cancel_requested": False,
        "finished_at": None,
    }


class JobStore:
    def __init__(self, jobs_dir: Path, output_dir: Path):
        self.jobs_dir = Path(jobs_dir)
        self.output_dir = Path(output_dir)
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._jobs = {}
        self._load()

    # -- disk ------------------------------------------------------------

    def _path(self, job_id: str) -> Path:
        safe = "".join(ch for ch in job_id if ch.isalnum() or ch in "-_")
        return self.jobs_dir / ("%s.json" % safe)

    def _load(self) -> None:
        files = sorted(self.jobs_dir.glob("*.json"), key=lambda p: p.name, reverse=True)
        for path in files[:MAX_JOBS_KEPT]:
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(job, dict) and job.get("id"):
                self._jobs[job["id"]] = job

    def _write(self, job: dict) -> None:
        path = self._path(job["id"])
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)

    # -- api -------------------------------------------------------------

    def create(self, job: dict) -> dict:
        with self._lock:
            self._jobs[job["id"]] = job
            self._write(job)
            self._prune()
        return job

    def save(self, job: dict) -> dict:
        with self._lock:
            job["progress"]["updated_at"] = time.time()
            self._jobs[job["id"]] = job
            self._write(job)
        return job

    def update(self, job_id: str, **fields) -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise AppError("job_not_found", 404)
            for key, value in fields.items():
                job[key] = value
            return self.save(job)

    def get(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                # Maybe written by another process: look on disk once.
                path = self._path(job_id)
                if path.exists():
                    try:
                        job = json.loads(path.read_text(encoding="utf-8"))
                        self._jobs[job["id"]] = job
                    except (OSError, ValueError):
                        job = None
            if job is None:
                raise AppError("job_not_found", 404)
            return job

    def recent(self, kind: str = None, limit: int = 60) -> list:
        with self._lock:
            jobs = [j for j in self._jobs.values() if kind is None or j.get("kind") == kind]
        jobs.sort(key=lambda j: j.get("created_at") or 0, reverse=True)
        return jobs[:limit]

    def active_count(self) -> int:
        with self._lock:
            return sum(1 for j in self._jobs.values() if j.get("status") in ACTIVE_STATUSES)

    def _prune(self) -> None:
        files = sorted(self.jobs_dir.glob("*.json"), key=lambda p: p.name, reverse=True)
        for path in files[MAX_JOBS_KEPT:]:
            try:
                path.unlink()
            except OSError:
                pass

    # -- output files ----------------------------------------------------

    def output_path(self, job: dict, index: int, ext: str) -> Path:
        day = time.strftime("%Y-%m-%d", time.localtime(job.get("created_at") or time.time()))
        stamp = time.strftime("%H%M%S", time.localtime(job.get("created_at") or time.time()))
        folder = self.output_dir / day
        folder.mkdir(parents=True, exist_ok=True)
        name = "%s-%s-%s-%02d%s" % (stamp, model_slug(job["model"]), job["id"][-6:], index, ext)
        return folder / name

    def media_file(self, job: dict, index: int) -> Path:
        for item in job.get("results") or []:
            if int(item.get("index", -1)) == int(index):
                return self.output_dir / item["path"]
        raise AppError("not_found", 404)


class QuoteStore:
    """Single-use, short-lived price quotes for video runs."""

    def __init__(self, ttl_seconds: int = QUOTE_TTL_SECONDS):
        self.ttl = ttl_seconds
        self._lock = threading.Lock()
        self._quotes = {}

    def issue(self, params: dict, cost: dict) -> dict:
        quote = {
            "id": secrets.token_hex(16),
            "fingerprint": fingerprint(params),
            "params": params,
            "cost": cost,
            "created_at": time.time(),
            "expires_at": time.time() + self.ttl,
            "used": False,
        }
        with self._lock:
            self._sweep()
            self._quotes[quote["id"]] = quote
        return quote

    def claim(self, quote_id, params: dict) -> dict:
        """Redeem a quote for these exact params, or refuse with an Arabic reason."""
        if not isinstance(quote_id, str) or not quote_id:
            raise AppError("video_quote_missing", 409)
        with self._lock:
            self._sweep()
            quote = self._quotes.get(quote_id)
            if quote is None:
                raise AppError("video_quote_missing", 409)
            if quote["used"]:
                raise AppError("video_quote_used", 409)
            if time.time() > quote["expires_at"]:
                raise AppError("video_quote_expired", 409)
            if quote["fingerprint"] != fingerprint(params):
                raise AppError("video_price_changed", 409)
            quote["used"] = True
        return quote

    def peek(self, quote_id: str):
        with self._lock:
            return self._quotes.get(quote_id)

    def _sweep(self) -> None:
        now = time.time()
        for key in [k for k, q in self._quotes.items() if now > q["expires_at"] + 600]:
            self._quotes.pop(key, None)
