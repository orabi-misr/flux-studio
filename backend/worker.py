# -*- coding: utf-8 -*-
"""Runs a generation job on a background thread.

One job = one fal request: submit, poll the queue, download the files, record
the result. The thread updates the job on disk as it goes, so the browser can
poll for queue position and progress, and a restart still shows the history.
"""

from __future__ import annotations

import threading
import time

from .errors import AppError

POLL_INTERVAL = 1.5
IMAGE_TIMEOUT = 420        # 7 minutes
VIDEO_TIMEOUT = 1500       # 25 minutes
MAX_CONCURRENT = 3

EXT_BY_TYPE = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
}
KNOWN_EXT = (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".mov")


class Canceled(Exception):
    """The person cancelled the job while it was running."""


def file_extension(url: str, content_type: str, fallback: str) -> str:
    kind = (content_type or "").split(";")[0].strip().lower()
    if kind in EXT_BY_TYPE:
        return EXT_BY_TYPE[kind]
    path = (url or "").split("?")[0].lower()
    for ext in KNOWN_EXT:
        if path.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    return fallback


class Runner:
    def __init__(self, config, store, fal):
        self.config = config
        self.store = store
        self.fal = fal
        self.max_concurrent = MAX_CONCURRENT
        self._lock = threading.Lock()
        self._active = 0

    # -- public ----------------------------------------------------------

    def start(self, job: dict) -> dict:
        with self._lock:
            if self._active >= self.max_concurrent:
                raise AppError("busy", 429)
            self._active += 1
        thread = threading.Thread(target=self._run, args=(job,), daemon=True,
                                  name="job-%s" % job["id"])
        thread.start()
        return job

    def cancel(self, job: dict) -> dict:
        job["cancel_requested"] = True
        cancel_url = (job.get("fal") or {}).get("cancel_url")
        if cancel_url:
            self.fal.cancel(cancel_url, self._key(job))
        if job.get("status") in ("submitting", "queued", "running", "downloading"):
            job["status"] = "canceled"
            job["finished_at"] = time.time()
            job["progress"] = {
                "stage": "canceled",
                "queue_position": None,
                "message": "المهمة اتلغت. لو fal بدأ التوليد قبل الإلغاء ممكن يكون حسب عليك.",
                "updated_at": time.time(),
                "elapsed": 0,
            }
            self.store.save(job)
        return job

    def active(self) -> int:
        with self._lock:
            return self._active

    # -- internals -------------------------------------------------------

    def _key(self, job: dict) -> str:
        if job.get("kind") == "video":
            return self.config.video_key
        return self.config.fal_key

    def _progress(self, job: dict, stage: str, message: str, queue_position=None) -> None:
        started = job.get("started_at") or job.get("created_at") or time.time()
        job["progress"] = {
            "stage": stage,
            "queue_position": queue_position,
            "message": message,
            "updated_at": time.time(),
            "elapsed": round(time.time() - started, 1),
        }
        self.store.save(job)

    def _fail(self, job: dict, error: AppError) -> None:
        job["status"] = "error"
        job["error"] = {"code": error.code, "message": error.message}
        job["finished_at"] = time.time()
        job["progress"] = {
            "stage": "error",
            "queue_position": None,
            "message": error.message,
            "updated_at": time.time(),
            "elapsed": round(time.time() - (job.get("created_at") or time.time()), 1),
        }
        self.store.save(job)

    def _run(self, job: dict) -> None:
        job["started_at"] = time.time()
        try:
            if job["kind"] == "video":
                self._video(job)
            else:
                self._image(job)
        except Canceled:
            job["status"] = "canceled"
            job["finished_at"] = time.time()
            self.store.save(job)
        except AppError as error:
            self._fail(job, error)
        except Exception as error:  # never leave a job stuck in "running"
            self._fail(job, AppError("unexpected", 500, None, str(error)[:180]))
        finally:
            with self._lock:
                self._active -= 1

    def _submit(self, job: dict) -> dict:
        key = self._key(job)
        if not key:
            raise AppError("no_video_key" if job["kind"] == "video" else "no_key", 500)
        submitted = self.fal.submit(job["model"], job["request_body"], key)
        job["fal"] = {
            "request_id": submitted.get("request_id"),
            "status_url": submitted.get("status_url"),
            "response_url": submitted.get("response_url"),
            "cancel_url": submitted.get("cancel_url"),
        }
        self._progress(job, "queued", "الطلب وصل fal، مستني دورك في الطابور…",
                       queue_position=submitted.get("queue_position"))
        return submitted

    def _poll(self, job: dict, timeout: float) -> dict:
        key = self._key(job)
        deadline = time.time() + timeout
        last_stage = None
        while time.time() < deadline:
            if job.get("cancel_requested"):
                raise Canceled()
            status_payload = self.fal.status(job["fal"]["status_url"], key)
            status = str(status_payload.get("status") or "").upper()
            if status == "IN_QUEUE":
                position = status_payload.get("queue_position")
                if last_stage != ("queued", position):
                    self._progress(job, "queued", "مستني دورك في طابور fal…",
                                   queue_position=position)
                    last_stage = ("queued", position)
            elif status == "IN_PROGRESS":
                if last_stage != "running":
                    message = ("fal بيولّد الفيديو دلوقتي. الفيديو بياخد من دقيقة لأكتر، سيبه شغال…"
                               if job["kind"] == "video" else "fal بيولّد الصور دلوقتي…")
                    self._progress(job, "running", message)
                    last_stage = "running"
            elif status == "COMPLETED":
                return self.fal.result(job["fal"]["response_url"], key)
            elif status in ("ERROR", "FAILED", "CANCELED", "CANCELLED"):
                detail = str(status_payload.get("error") or status_payload.get("detail") or status)
                raise AppError("generation_failed", 502, None, detail[:180])
            time.sleep(POLL_INTERVAL)
        raise AppError("video_timeout" if job["kind"] == "video" else "timeout", 504)

    def _image(self, job: dict) -> None:
        self._submit(job)
        result = self._poll(job, IMAGE_TIMEOUT)
        images = result.get("images")
        if not isinstance(images, list) or not images:
            raise AppError("generation_failed", 502, None, "مفيش صور في رد fal")
        self._progress(job, "downloading", "بننزّل الصور ونحفظها على الجهاز…")
        for index, image in enumerate(images, start=1):
            url = image.get("url") if isinstance(image, dict) else None
            if not url:
                continue
            ext = file_extension(url, image.get("content_type"), ".png")
            dest = self.store.output_path(job, index, ext)
            info = self.fal.download(url, dest)
            job["results"].append({
                "index": index,
                "filename": dest.name,
                "path": str(dest.relative_to(self.store.output_dir)),
                "bytes": info["bytes"],
                "content_type": info["content_type"] or "image/png",
                "width": image.get("width"),
                "height": image.get("height"),
                "source_url": url,
            })
            self.store.save(job)
        if not job["results"]:
            raise AppError("download_failed", 502)
        job["status"] = "done"
        job["finished_at"] = time.time()
        self._progress(job, "done", "خلصت. الصور اتحفظت في مجلد output.")

    def _video(self, job: dict) -> None:
        self._submit(job)
        result = self._poll(job, VIDEO_TIMEOUT)
        video = result.get("video")
        if not isinstance(video, dict):
            videos = result.get("videos")
            video = videos[0] if isinstance(videos, list) and videos else None
        if not isinstance(video, dict) or not video.get("url"):
            raise AppError("generation_failed", 502, None, "مفيش فيديو في رد fal")
        self._progress(job, "downloading", "بننزّل الفيديو ونحفظه على الجهاز…")
        url = video["url"]
        ext = file_extension(url, video.get("content_type"), ".mp4")
        dest = self.store.output_path(job, 1, ext)
        info = self.fal.download(url, dest, max_bytes=600 * 1024 * 1024)
        job["results"].append({
            "index": 1,
            "filename": dest.name,
            "path": str(dest.relative_to(self.store.output_dir)),
            "bytes": info["bytes"],
            "content_type": info["content_type"] or "video/mp4",
            "width": video.get("width"),
            "height": video.get("height"),
            "source_url": url,
        })
        job["status"] = "done"
        job["finished_at"] = time.time()
        self._progress(job, "done", "الفيديو خلص واتحفظ في مجلد output.")
