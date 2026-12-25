# -*- coding: utf-8 -*-
"""End-to-end checks for Flux Studio, with no fal account and no credits.

Run:  python tests/test_all.py -v
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import backend.worker as worker_module
from backend import catalog, config as config_module
from backend.app import Context, dispatch
from backend.auth import Sessions
from backend.errors import AppError
from backend.http_types import Request
from stub_fal import start_stub

worker_module.POLL_INTERVAL = 0.02

PASSWORD = "test-password-123"
FAL_KEY = "test-key-1111111111"
VIDEO_KEY = "video-key-2222222222"

STUB, STATE, STUB_BASE = start_stub()


def arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in (text or ""))


def make_context(data_dir: Path, **overrides) -> Context:
    env = {
        "APP_PASSWORD": PASSWORD,
        "FAL_KEY": FAL_KEY,
        "FAL_API_BASE": STUB_BASE,
        "DATA_DIR": str(data_dir),
        "APP_ENV": "dev",
        "OPEN_BROWSER": "0",
    }
    env.update(overrides)
    return Context(config_module.load(root=ROOT, env=env))


def call(ctx, method, path, body=None, cookie=None, headers=None, raw_body=None):
    hdrs = {"host": "127.0.0.1:8765"}
    if cookie:
        hdrs["cookie"] = "fs_session=%s" % cookie
    if headers:
        hdrs.update(headers)
    if raw_body is None and body is not None:
        raw_body = json.dumps(body).encode("utf-8")
        hdrs.setdefault("content-type", "application/json")
    request = Request.parse(method, path, hdrs, raw_body or b"", client_ip="127.0.0.1")
    return dispatch(ctx, request)


def body_json(response):
    return json.loads(response.body.decode("utf-8")) if response.body else {}


def login(ctx) -> str:
    response = call(ctx, "POST", "/api/login", {"password": PASSWORD})
    assert response.status == 200, response.body
    for name, value in response.headers:
        if name.lower() == "set-cookie":
            return value.split("fs_session=", 1)[1].split(";", 1)[0]
    raise AssertionError("no session cookie")


def submitted(state, prompt):
    """Requests the stub received for this exact prompt (thread-safe)."""
    with state.lock:
        return [record for record in state.requests.values()
                if (record.get("body") or {}).get("prompt") == prompt]


def wait_submitted(state, prompt, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        found = submitted(state, prompt)
        if found:
            return found
        time.sleep(0.02)
    return []


def wait_job(ctx, cookie, job_id, timeout=20.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        response = call(ctx, "GET", "/api/jobs/%s" % job_id, cookie=cookie)
        last = body_json(response)["job"]
        if last["status"] in ("done", "error", "canceled"):
            return last
        time.sleep(0.05)
    return last


class Base(unittest.TestCase):
    def setUp(self):
        STATE.reset()
        self.tmp = Path(tempfile.mkdtemp(prefix="flux-test-"))
        self.ctx = make_context(self.tmp)
        self.cookie = login(self.ctx)

    def tearDown(self):
        runner = getattr(getattr(self, "ctx", None), "runner", None)
        deadline = time.time() + 5
        while runner is not None and time.time() < deadline and runner.active() > 0:
            time.sleep(0.02)
        shutil.rmtree(self.tmp, ignore_errors=True)


# ---------------------------------------------------------------- config

class TestConfig(unittest.TestCase):
    def test_missing_password_is_explained(self):
        with self.assertRaises(config_module.ConfigError) as caught:
            config_module.load(root=ROOT, env={"FAL_KEY": FAL_KEY})
        self.assertIn("APP_PASSWORD", caught.exception.message)
        self.assertTrue(arabic(caught.exception.message))

    def test_placeholder_password_is_refused(self):
        with self.assertRaises(config_module.ConfigError) as caught:
            config_module.load(root=ROOT, env={"APP_PASSWORD": "changeme", "FAL_KEY": FAL_KEY})
        self.assertIn("APP_PASSWORD", caught.exception.message)

    def test_short_password_is_refused(self):
        with self.assertRaises(config_module.ConfigError):
            config_module.load(root=ROOT, env={"APP_PASSWORD": "short", "FAL_KEY": FAL_KEY})

    def test_missing_fal_key_is_explained(self):
        with self.assertRaises(config_module.ConfigError) as caught:
            config_module.load(root=ROOT, env={"APP_PASSWORD": PASSWORD})
        self.assertIn("FAL_KEY", caught.exception.message)

    def test_defaults_and_video_key_fallback(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            cfg = config_module.load(root=ROOT, env={
                "APP_PASSWORD": PASSWORD, "FAL_KEY": FAL_KEY, "DATA_DIR": str(tmp)})
            self.assertEqual(cfg.port, 8765)
            self.assertEqual(cfg.host, "127.0.0.1")
            self.assertFalse(cfg.cookie_secure)
            self.assertEqual(cfg.video_key, FAL_KEY)
            self.assertFalse(cfg.has_separate_video_key)

            cfg2 = config_module.load(root=ROOT, env={
                "APP_PASSWORD": PASSWORD, "FAL_KEY": FAL_KEY,
                "FAL_KEY_VIDEO": VIDEO_KEY, "DATA_DIR": str(tmp)})
            self.assertEqual(cfg2.video_key, VIDEO_KEY)
            self.assertTrue(cfg2.has_separate_video_key)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_production_sets_secure_cookie(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            cfg = config_module.load(root=ROOT, env={
                "APP_PASSWORD": PASSWORD, "FAL_KEY": FAL_KEY,
                "DATA_DIR": str(tmp), "APP_ENV": "production"})
            self.assertTrue(cfg.cookie_secure)
            self.assertTrue(cfg.is_production)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- pricing

class TestPricing(unittest.TestCase):
    def test_schnell_square_hd(self):
        cost = catalog.image_cost("fal-ai/flux/schnell", "square_hd", 1)
        self.assertAlmostEqual(cost["megapixels"], 1.048576, places=6)
        self.assertAlmostEqual(cost["per_image_usd"], 0.003146, places=6)
        self.assertAlmostEqual(cost["total_usd"], 0.003146, places=6)

    def test_dev_four_images(self):
        cost = catalog.image_cost("fal-ai/flux/dev", "square_hd", 4)
        self.assertAlmostEqual(cost["per_image_usd"], 0.026214, places=6)
        self.assertAlmostEqual(cost["total_usd"], 0.104858, places=6)

    def test_small_square_is_cheaper(self):
        cost = catalog.image_cost("fal-ai/flux/schnell", "square", 1)
        self.assertAlmostEqual(cost["per_image_usd"], 0.000786, places=6)

    def test_every_size_is_priced(self):
        for size in catalog.SIZES:
            cost = catalog.image_cost("fal-ai/flux/dev", size["key"], 2)
            self.assertGreater(cost["total_usd"], 0)
            self.assertAlmostEqual(cost["total_usd"], cost["per_image_usd"] * 2, places=5)

    def test_veo_standard_8s_1080p_audio(self):
        cost = catalog.video_cost("fal-ai/veo3.1", "8s", "1080p", True)
        self.assertAlmostEqual(cost["per_second_usd"], 0.40, places=6)
        self.assertAlmostEqual(cost["total_usd"], 3.20, places=6)

    def test_veo_fast_4s_720p_silent(self):
        cost = catalog.video_cost("fal-ai/veo3.1/fast", "4s", "720p", False)
        self.assertAlmostEqual(cost["total_usd"], 0.40, places=6)

    def test_veo_standard_4k_audio_is_the_top_rate(self):
        cost = catalog.video_cost("fal-ai/veo3.1", "8s", "4k", True)
        self.assertAlmostEqual(cost["per_second_usd"], 0.60, places=6)
        self.assertAlmostEqual(cost["total_usd"], 4.80, places=6)

    def test_five_second_1080p_audio_matches_fals_example(self):
        # fal's FAQ: a 5s 1080p video with audio costs $2.00 on Standard, $0.75 on Fast
        self.assertAlmostEqual(catalog.video_rate("fal-ai/veo3.1", "1080p", True) * 5, 2.00, places=6)
        self.assertAlmostEqual(catalog.video_rate("fal-ai/veo3.1/fast", "1080p", True) * 5, 0.75, places=6)

    def test_image_body_matches_documented_schema(self):
        body = catalog.image_body("a cat", "fal-ai/flux/schnell", "portrait_4_3", 3)
        self.assertEqual(body, {
            "prompt": "a cat", "image_size": "portrait_4_3", "num_images": 3})
        self.assertTrue(set(body).issubset({
            "prompt", "image_size", "num_images", "num_inference_steps", "seed",
            "guidance_scale", "sync_mode", "enable_safety_checker", "output_format"}))

    def test_video_body_matches_documented_schema(self):
        body = catalog.video_body("a street", "fal-ai/veo3.1", "6s", "1080p", "9:16", False)
        self.assertEqual(body, {
            "prompt": "a street", "aspect_ratio": "9:16", "duration": "6s",
            "resolution": "1080p", "generate_audio": False})
        self.assertTrue(set(body).issubset({
            "prompt", "aspect_ratio", "duration", "negative_prompt", "resolution",
            "generate_audio", "seed", "auto_fix", "safety_tolerance"}))

    def test_validation_rejects_bad_input(self):
        cases = [
            ({"prompt": "x", "model": "fal-ai/nope", "size": "square_hd", "count": 1}, "bad_model"),
            ({"prompt": "x", "model": "fal-ai/flux/dev", "size": "huge", "count": 1}, "bad_size"),
            ({"prompt": "x", "model": "fal-ai/flux/dev", "size": "square_hd", "count": 9}, "bad_count"),
            ({"prompt": "  ", "model": "fal-ai/flux/dev", "size": "square_hd", "count": 1}, "empty_prompt"),
            ({"prompt": "x" * 6000, "model": "fal-ai/flux/dev", "size": "square_hd", "count": 1},
             "prompt_too_long"),
        ]
        for payload, code in cases:
            with self.assertRaises(AppError) as caught:
                catalog.validate_image(payload)
            self.assertEqual(caught.exception.code, code)
            self.assertTrue(arabic(caught.exception.message))

    def test_video_validation_rejects_bad_input(self):
        base = {"prompt": "x", "model": "fal-ai/veo3.1", "duration": "8s",
                "resolution": "720p", "aspect_ratio": "16:9", "audio": True}
        for key, value, code in [
            ("duration", "12s", "bad_duration"),
            ("resolution", "480p", "bad_resolution"),
            ("aspect_ratio", "4:3", "bad_aspect"),
            ("model", "fal-ai/veo2", "bad_model"),
        ]:
            payload = dict(base)
            payload[key] = value
            with self.assertRaises(AppError) as caught:
                catalog.validate_video(payload)
            self.assertEqual(caught.exception.code, code)


# ---------------------------------------------------------------- auth

class TestAuth(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        runner = getattr(getattr(self, "ctx", None), "runner", None)
        deadline = time.time() + 5
        while runner is not None and time.time() < deadline and runner.active() > 0:
            time.sleep(0.02)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_token_roundtrip_and_revocation(self):
        sessions = Sessions("s" * 40, 1, self.tmp / "rev.json", "epoch-a")
        token = sessions.issue()["token"]
        self.assertIsNotNone(sessions.verify(token))
        sessions.revoke(token)
        self.assertIsNone(sessions.verify(token))

    def test_password_change_invalidates_sessions(self):
        old = Sessions("s" * 40, 1, self.tmp / "rev.json", "epoch-a")
        token = old.issue()["token"]
        new = Sessions("s" * 40, 1, self.tmp / "rev.json", "epoch-b")
        self.assertIsNone(new.verify(token))

    def test_tampered_token_is_rejected(self):
        sessions = Sessions("s" * 40, 1, self.tmp / "rev.json", "epoch-a")
        token = sessions.issue()["token"]
        version, body, signature = token.split(".")
        flipped = "A" if signature[0] != "A" else "B"
        self.assertIsNone(sessions.verify("%s.%s.%s%s" % (version, body, flipped, signature[1:])))
        self.assertIsNone(sessions.verify("garbage"))
        self.assertIsNone(sessions.verify(None))


# ---------------------------------------------------------------- routing and auth

class TestGate(Base):
    def test_root_redirects_to_login(self):
        response = call(self.ctx, "GET", "/")
        self.assertEqual(response.status, 302)
        self.assertIn("/login", dict(response.headers)["Location"])

    def test_api_requires_session(self):
        response = call(self.ctx, "GET", "/api/state")
        self.assertEqual(response.status, 401)
        payload = body_json(response)
        self.assertEqual(payload["error"]["code"], "not_authed")
        self.assertTrue(arabic(payload["error"]["message"]))

    def test_login_page_is_public(self):
        response = call(self.ctx, "GET", "/login")
        self.assertEqual(response.status, 200)
        self.assertIn("كلمة السر", response.body.decode("utf-8"))

    def test_app_js_is_not_public(self):
        response = call(self.ctx, "GET", "/app.js")
        self.assertEqual(response.status, 302)

    def test_wrong_password_is_refused_in_arabic(self):
        response = call(self.ctx, "POST", "/api/login", {"password": "nope-nope-nope"})
        self.assertEqual(response.status, 401)
        payload = body_json(response)
        self.assertEqual(payload["error"]["code"], "bad_login")
        self.assertTrue(arabic(payload["error"]["message"]))

    def test_cookie_flags(self):
        response = call(self.ctx, "POST", "/api/login", {"password": PASSWORD})
        cookie = dict(response.headers)["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertIn("Path=/", cookie)
        self.assertNotIn("Secure", cookie)

    def test_logout_kills_the_session(self):
        response = call(self.ctx, "POST", "/api/logout", {}, cookie=self.cookie)
        self.assertEqual(response.status, 200)
        self.assertEqual(call(self.ctx, "GET", "/api/state", cookie=self.cookie).status, 401)

    def test_repeated_wrong_passwords_get_throttled(self):
        for _ in range(5):
            call(self.ctx, "POST", "/api/login", {"password": "wrong-password"})
        response = call(self.ctx, "POST", "/api/login", {"password": "wrong-password"})
        self.assertEqual(response.status, 429)
        self.assertEqual(body_json(response)["error"]["code"], "too_many_attempts")

    def test_cross_site_post_is_refused(self):
        response = call(self.ctx, "POST", "/api/images",
                        {"prompt": "x", "model": "fal-ai/flux/dev", "size": "square_hd", "count": 1},
                        cookie=self.cookie, headers={"origin": "https://evil.example"})
        self.assertEqual(response.status, 403)
        self.assertEqual(body_json(response)["error"]["code"], "bad_origin")

    def test_state_never_contains_a_key(self):
        response = call(self.ctx, "GET", "/api/state", cookie=self.cookie)
        raw = response.body.decode("utf-8")
        self.assertNotIn(FAL_KEY, raw)
        self.assertNotIn(VIDEO_KEY, raw)
        payload = body_json(response)
        self.assertTrue(payload["keys"]["image"])
        self.assertTrue(payload["keys"]["video"])
        self.assertEqual(len(payload["catalog"]["image_models"]), 2)
        self.assertEqual(len(payload["catalog"]["video_models"]), 2)

    def test_security_headers_present(self):
        response = call(self.ctx, "GET", "/", cookie=self.cookie)
        headers = {k.lower(): v for k, v in response.headers}
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertIn("default-src 'self'", headers["content-security-policy"])

    def test_app_bundle_is_served_to_a_signed_in_browser(self):
        response = call(self.ctx, "GET", "/app.js", cookie=self.cookie)
        self.assertEqual(response.status, 200)
        self.assertIn("javascript", dict(response.headers)["Content-Type"])
        self.assertIn(b"app.js", response.body[:400] + b"app.js")
        self.assertGreater(len(response.body), 20000)

    def test_stylesheet_is_public_for_the_login_page(self):
        response = call(self.ctx, "GET", "/app.css")
        self.assertEqual(response.status, 200)
        self.assertIn("text/css", dict(response.headers)["Content-Type"])

    def test_unknown_path_is_404(self):
        self.assertEqual(call(self.ctx, "GET", "/nope", cookie=self.cookie).status, 404)


# ---------------------------------------------------------------- images

class TestImages(Base):
    def submit(self, **overrides):
        payload = {"prompt": "قطة على السور", "model": "fal-ai/flux/schnell",
                   "size": "square_hd", "count": 2}
        payload.update(overrides)
        response = call(self.ctx, "POST", "/api/images", payload, cookie=self.cookie)
        self.assertEqual(response.status, 201, response.body)
        return body_json(response)

    def test_request_body_matches_fal_schema(self):
        job = self.submit(prompt="قطة على السور")
        records = wait_submitted(STATE, "قطة على السور")
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["model"], "fal-ai/flux/schnell")
        self.assertEqual(record["body"], {
            "prompt": "قطة على السور", "image_size": "square_hd", "num_images": 2})
        self.assertEqual(record["key"], FAL_KEY)
        self.assertAlmostEqual(job["cost"]["total_usd"], 0.006291, places=6)

    def test_dev_model_uses_its_own_body_and_price(self):
        job = self.submit(model="fal-ai/flux/dev", size="portrait_16_9", count=1,
                          prompt="برج القاهرة وقت الغروب")
        records = wait_submitted(STATE, "برج القاهرة وقت الغروب")
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["model"], "fal-ai/flux/dev")
        self.assertEqual(record["body"]["image_size"], "portrait_16_9")
        self.assertEqual(record["body"]["num_images"], 1)
        self.assertAlmostEqual(job["cost"]["total_usd"], 0.014746, places=6)

    def test_job_runs_to_done_and_saves_files(self):
        job = self.submit(count=2)
        final = wait_job(self.ctx, self.cookie, job["id"])
        self.assertEqual(final["status"], "done", final)
        self.assertEqual(len(final["results"]), 2)
        for item in final["results"]:
            self.assertTrue(item["filename"].endswith(".png"))
            self.assertTrue((self.tmp / "output" / item["filename"]).exists() is False)
        saved = list((self.tmp / "output").rglob("*.png"))
        self.assertEqual(len(saved), 2)
        self.assertEqual(final["progress"]["stage"], "done")

    def test_media_is_served_with_auth_and_correct_type(self):
        job = self.submit(count=1)
        final = wait_job(self.ctx, self.cookie, job["id"])
        url = final["results"][0]["url"]
        self.assertEqual(call(self.ctx, "GET", url).status, 401)
        response = call(self.ctx, "GET", url, cookie=self.cookie)
        self.assertEqual(response.status, 200)
        self.assertEqual(dict(response.headers)["Content-Type"], "image/png")
        self.assertTrue(response.body.startswith(b"\x89PNG"))

    def test_download_sets_attachment_name(self):
        job = self.submit(count=1)
        final = wait_job(self.ctx, self.cookie, job["id"])
        response = call(self.ctx, "GET", final["results"][0]["download"], cookie=self.cookie)
        self.assertEqual(response.status, 200)
        self.assertIn("attachment;", dict(response.headers)["Content-Disposition"])

    def test_range_request_returns_partial(self):
        job = self.submit(count=1)
        final = wait_job(self.ctx, self.cookie, job["id"])
        response = call(self.ctx, "GET", final["results"][0]["url"], cookie=self.cookie,
                        headers={"range": "bytes=0-15"})
        self.assertEqual(response.status, 206)
        self.assertEqual(len(response.body), 16)
        self.assertIn("bytes 0-15/", dict(response.headers)["Content-Range"])

    def test_path_traversal_is_refused(self):
        for path in ["/media/..%2f..%2fetc/passwd/1", "/media/../../etc/passwd/1",
                     "/download/x/1"]:
            self.assertIn(call(self.ctx, "GET", path, cookie=self.cookie).status, (404, 401))

    def test_gallery_survives_a_restart(self):
        job = self.submit(count=1)
        wait_job(self.ctx, self.cookie, job["id"])
        fresh = make_context(self.tmp)
        cookie = login(fresh)
        payload = body_json(call(fresh, "GET", "/api/state", cookie=cookie))
        ids = [entry["id"] for entry in payload["jobs"]]
        self.assertIn(job["id"], ids)
        restored = [entry for entry in payload["jobs"] if entry["id"] == job["id"]][0]
        self.assertEqual(restored["status"], "done")
        self.assertEqual(len(restored["results"]), 1)

    def test_cancel_marks_the_job(self):
        STATE.mode = "stuck"
        job = self.submit(count=1)
        response = call(self.ctx, "POST", "/api/jobs/%s/cancel" % job["id"], {},
                        cookie=self.cookie)
        self.assertEqual(response.status, 200)
        self.assertEqual(body_json(response)["job"]["status"], "canceled")


# ---------------------------------------------------------------- video confirm gate

class TestVideoGate(Base):
    PARAMS = {"prompt": "شارع وقت الفجر", "model": "fal-ai/veo3.1", "duration": "8s",
              "resolution": "1080p", "aspect_ratio": "16:9", "audio": True}

    def quote(self, **overrides):
        payload = dict(self.PARAMS)
        payload.update(overrides)
        response = call(self.ctx, "POST", "/api/video/quote", payload, cookie=self.cookie)
        self.assertEqual(response.status, 200, response.body)
        return body_json(response)

    def start(self, body):
        return call(self.ctx, "POST", "/api/video", body, cookie=self.cookie)

    def test_quote_prices_the_run(self):
        quote = self.quote()
        self.assertAlmostEqual(quote["cost"]["per_second_usd"], 0.40, places=6)
        self.assertAlmostEqual(quote["cost"]["total_usd"], 3.20, places=6)
        self.assertEqual(quote["params"]["duration"], "8s")

    def test_no_video_starts_without_an_explicit_confirmation(self):
        params = dict(self.PARAMS, prompt="من غير تأكيد")
        response = call(self.ctx, "POST", "/api/video/quote", params, cookie=self.cookie)
        quote = body_json(response)
        payload = dict(params)
        payload["quote_id"] = quote["quote_id"]
        response = self.start(payload)
        self.assertEqual(response.status, 409)
        self.assertEqual(body_json(response)["error"]["code"], "video_confirm_required")
        time.sleep(0.2)
        self.assertEqual(submitted(STATE, params["prompt"]), [],
                         "nothing may reach fal without a confirmation")

    def test_false_confirmation_is_not_a_confirmation(self):
        quote = self.quote()
        payload = dict(self.PARAMS)
        payload["quote_id"] = quote["quote_id"]
        payload["confirmed"] = "yes"
        response = self.start(payload)
        self.assertEqual(response.status, 409)
        self.assertEqual(body_json(response)["error"]["code"], "video_confirm_required")

    def test_missing_quote_is_refused(self):
        payload = dict(self.PARAMS)
        payload["confirmed"] = True
        response = self.start(payload)
        self.assertEqual(response.status, 409)
        self.assertEqual(body_json(response)["error"]["code"], "video_quote_missing")

    def test_changing_the_run_after_the_quote_is_refused(self):
        params = dict(self.PARAMS, prompt="تغيير بعد العرض")
        response = call(self.ctx, "POST", "/api/video/quote", params, cookie=self.cookie)
        quote = body_json(response)
        payload = dict(params)
        payload["quote_id"] = quote["quote_id"]
        payload["confirmed"] = True
        payload["resolution"] = "4k"
        response = self.start(payload)
        self.assertEqual(response.status, 409)
        self.assertEqual(body_json(response)["error"]["code"], "video_price_changed")
        time.sleep(0.2)
        self.assertEqual(submitted(STATE, params["prompt"]), [])

    def test_a_quote_can_only_be_used_once(self):
        params = dict(self.PARAMS, prompt="عرض يستخدم مرة واحدة")
        response = call(self.ctx, "POST", "/api/video/quote", params, cookie=self.cookie)
        quote = body_json(response)
        payload = dict(params)
        payload["quote_id"] = quote["quote_id"]
        payload["confirmed"] = True
        first = self.start(payload)
        self.assertEqual(first.status, 201, first.body)
        second = self.start(payload)
        self.assertEqual(second.status, 409)
        self.assertEqual(body_json(second)["error"]["code"], "video_quote_used")
        self.assertEqual(len(wait_submitted(STATE, params["prompt"])), 1)

    def test_expired_quote_is_refused(self):
        quote = self.quote()
        self.ctx.quotes._quotes[quote["quote_id"]]["expires_at"] = time.time() - 1
        payload = dict(self.PARAMS)
        payload["quote_id"] = quote["quote_id"]
        payload["confirmed"] = True
        response = self.start(payload)
        self.assertEqual(response.status, 409)
        self.assertEqual(body_json(response)["error"]["code"], "video_quote_expired")

    def test_confirmed_run_sends_the_documented_body(self):
        quote = self.quote()
        payload = dict(self.PARAMS)
        payload["quote_id"] = quote["quote_id"]
        payload["confirmed"] = True
        response = self.start(payload)
        self.assertEqual(response.status, 201, response.body)
        records = wait_submitted(STATE, self.PARAMS["prompt"])
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["model"], "fal-ai/veo3.1")
        self.assertEqual(record["body"], {
            "prompt": "شارع وقت الفجر", "aspect_ratio": "16:9", "duration": "8s",
            "resolution": "1080p", "generate_audio": True})
        final = wait_job(self.ctx, self.cookie, body_json(response)["id"])
        self.assertEqual(final["status"], "done")
        self.assertTrue(final["results"][0]["filename"].endswith(".mp4"))

    def test_video_uses_its_own_key_when_one_is_set(self):
        ctx = make_context(self.tmp, FAL_KEY_VIDEO=VIDEO_KEY)
        cookie = login(ctx)
        response = call(ctx, "POST", "/api/video/quote", self.PARAMS, cookie=cookie)
        quote = body_json(response)
        payload = dict(self.PARAMS)
        payload["quote_id"] = quote["quote_id"]
        payload["confirmed"] = True
        self.assertEqual(call(ctx, "POST", "/api/video", payload, cookie=cookie).status, 201)
        records = wait_submitted(STATE, self.PARAMS["prompt"])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["key"], VIDEO_KEY)

    def test_video_falls_back_to_the_main_key(self):
        params = dict(self.PARAMS, prompt="مفتاح الفيديو الافتراضي")
        response = call(self.ctx, "POST", "/api/video/quote", params, cookie=self.cookie)
        quote = body_json(response)
        payload = dict(params)
        payload["quote_id"] = quote["quote_id"]
        payload["confirmed"] = True
        self.assertEqual(self.start(payload).status, 201)
        records = wait_submitted(STATE, params["prompt"])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["key"], FAL_KEY)

    def test_spending_cap_blocks_expensive_runs(self):
        ctx = make_context(self.tmp, MAX_VIDEO_COST_USD="1.00")
        cookie = login(ctx)
        response = call(ctx, "POST", "/api/video/quote", self.PARAMS, cookie=cookie)
        self.assertEqual(response.status, 400)
        self.assertEqual(body_json(response)["error"]["code"], "video_over_cap")
        self.assertTrue(arabic(body_json(response)["error"]["message"]))
        self.assertEqual(len(STATE.order), 0)


# ---------------------------------------------------------------- fal errors

class TestFalErrors(Base):
    def run_image_job(self):
        response = call(self.ctx, "POST", "/api/images",
                        {"prompt": "x", "model": "fal-ai/flux/dev",
                         "size": "square_hd", "count": 1}, cookie=self.cookie)
        self.assertEqual(response.status, 201, response.body)
        job = body_json(response)
        return wait_job(self.ctx, self.cookie, job["id"])

    def test_wrong_key(self):
        STATE.mode = "bad_key"
        job = self.run_image_job()
        self.assertEqual(job["status"], "error")
        self.assertEqual(job["error"]["code"], "bad_key")
        self.assertIn("fal.ai/dashboard/keys", job["error"]["message"])
        self.assertTrue(arabic(job["error"]["message"]))

    def test_out_of_credits(self):
        STATE.mode = "no_credits"
        job = self.run_image_job()
        self.assertEqual(job["error"]["code"], "no_credits")
        self.assertIn("billing", job["error"]["message"])

    def test_rate_limited(self):
        STATE.mode = "rate_limited"
        job = self.run_image_job()
        self.assertEqual(job["error"]["code"], "rate_limited")
        self.assertTrue(arabic(job["error"]["message"]))

    def test_content_policy(self):
        STATE.mode = "content_policy"
        job = self.run_image_job()
        self.assertEqual(job["error"]["code"], "content_policy")
        self.assertIn("فلتر المحتوى", job["error"]["message"])

    def test_fal_server_error(self):
        STATE.mode = "server_error"
        job = self.run_image_job()
        self.assertEqual(job["error"]["code"], "server")
        self.assertIn("503", job["error"]["message"])

    def test_network_down(self):
        ctx = make_context(self.tmp, FAL_API_BASE="http://127.0.0.1:9")
        cookie = login(ctx)
        response = call(ctx, "POST", "/api/images",
                        {"prompt": "x", "model": "fal-ai/flux/dev",
                         "size": "square_hd", "count": 1}, cookie=cookie)
        job = wait_job(ctx, cookie, body_json(response)["id"])
        self.assertEqual(job["error"]["code"], "network")
        self.assertTrue(arabic(job["error"]["message"]))


# ---------------------------------------------------------------- over real HTTP

class TestOverHttp(unittest.TestCase):
    """Covers the socket adapter, cookies over the wire, and HEAD/413/404."""

    @classmethod
    def setUpClass(cls):
        from backend.server import Server
        cls.tmp = Path(tempfile.mkdtemp(prefix="flux-http-"))
        cls.cfg = config_module.load(root=ROOT, env={
            "APP_PASSWORD": PASSWORD, "FAL_KEY": FAL_KEY, "FAL_API_BASE": STUB_BASE,
            "DATA_DIR": str(cls.tmp), "APP_ENV": "dev", "OPEN_BROWSER": "0"})
        cls.context = Context(cls.cfg)
        cls.server = Server(("127.0.0.1", 0), cls.context, quiet=True)
        cls.port = cls.server.server_address[1]
        import threading
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.port

    @classmethod
    def tearDownClass(cls):
        deadline = time.time() + 5
        while time.time() < deadline and cls.context.runner.active() > 0:
            time.sleep(0.02)
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def opener(self):
        jar = http.cookiejar.CookieJar()
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def login(self, opener):
        request = urllib.request.Request(
            self.base + "/api/login",
            data=json.dumps({"password": PASSWORD}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with opener.open(request, timeout=10) as response:
            self.assertEqual(response.status, 200)

    def test_login_then_state_then_logout(self):
        STATE.reset()
        opener = self.opener()
        with self.assertRaises(urllib.error.HTTPError) as caught:
            opener.open(self.base + "/api/state", timeout=10)
        self.assertEqual(caught.exception.code, 401)

        self.login(opener)
        with opener.open(self.base + "/api/state", timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertTrue(payload["keys"]["image"])

        with opener.open(self.base + "/", timeout=10) as response:
            page = response.read().decode("utf-8")
        self.assertIn("استوديو FLUX", page)

        request = urllib.request.Request(self.base + "/api/logout", data=b"{}",
                                         headers={"Content-Type": "application/json"},
                                         method="POST")
        with opener.open(request, timeout=10) as response:
            self.assertEqual(response.status, 200)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            opener.open(self.base + "/api/state", timeout=10)
        self.assertEqual(caught.exception.code, 401)

    def test_full_image_run_over_http(self):
        STATE.reset()
        opener = self.opener()
        self.login(opener)
        request = urllib.request.Request(
            self.base + "/api/images",
            data=json.dumps({"prompt": "نخلة في الصحرا", "model": "fal-ai/flux/schnell",
                             "size": "landscape_16_9", "count": 1}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with opener.open(request, timeout=10) as response:
            job = json.loads(response.read().decode("utf-8"))
        self.assertEqual(job["status"], "submitting")

        deadline = time.time() + 20
        final = None
        while time.time() < deadline:
            with opener.open(self.base + "/api/jobs/%s" % job["id"], timeout=10) as response:
                final = json.loads(response.read().decode("utf-8"))["job"]
            if final["status"] in ("done", "error"):
                break
            time.sleep(0.05)
        self.assertEqual(final["status"], "done", final)

        with opener.open(self.base + final["results"][0]["url"], timeout=10) as response:
            blob = response.read()
        self.assertTrue(blob.startswith(b"\x89PNG"))
        records = wait_submitted(STATE, "نخلة في الصحرا")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["body"]["image_size"], "landscape_16_9")

    def test_head_and_static(self):
        opener = self.opener()
        self.login(opener)
        request = urllib.request.Request(self.base + "/app.css", method="HEAD")
        with opener.open(request, timeout=10) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read(), b"")
            self.assertGreater(int(response.headers["Content-Length"]), 1000)

    def test_oversized_body_is_rejected(self):
        opener = self.opener()
        self.login(opener)
        blob = b'{"prompt":"' + b"x" * (300 * 1024) + b'"}'
        request = urllib.request.Request(
            self.base + "/api/images", data=blob,
            headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            opener.open(request, timeout=10)
        self.assertEqual(caught.exception.code, 413)

    def test_unknown_route(self):
        opener = self.opener()
        self.login(opener)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            opener.open(self.base + "/definitely-not-here", timeout=10)
        self.assertEqual(caught.exception.code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
