# -*- coding: utf-8 -*-
"""Models, sizes, prices, request bodies and input validation.

Everything here is a pure function of its arguments: no network, no disk. That
keeps the cost arithmetic and the fal request bodies testable on their own.

Prices are fal's published list prices, read on 2026-12-25:
  images  https://fal.ai/pricing  and  https://fal.ai/models/fal-ai/flux/{schnell,dev}/api
  video   https://fal.ai/pricing  and  https://fal.ai/veo-3.1
They are list prices, not a bill: fal rounds and bills per megapixel or per
second, so the app shows an estimate and says so.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from .errors import AppError

MAX_PROMPT_CHARS = 5000
MAX_IMAGES = 4

PRICING_SOURCES = (
    "https://fal.ai/pricing",
    "https://fal.ai/models/fal-ai/flux/schnell/api",
    "https://fal.ai/models/fal-ai/flux/dev/api",
    "https://fal.ai/veo-3.1",
    "https://fal.ai/models/fal-ai/veo3.1/fast/api",
)

# ---------------------------------------------------------------- images

IMAGE_MODELS = [
    {
        "id": "fal-ai/flux/schnell",
        "label": "FLUX Schnell",
        "tag": "سريع",
        "note": "مناسب للتجارب والأفكار السريعة",
        "price_per_mp": 0.003,
        "steps": 4,
    },
    {
        "id": "fal-ai/flux/dev",
        "label": "FLUX Dev",
        "tag": "جودة أعلى",
        "note": "تفاصيل وإضاءة أحسن، وأبطأ شوية",
        "price_per_mp": 0.025,
        "steps": 28,
    },
]

# fal's documented image_size presets (Common Model Arguments).
SIZES = [
    {"key": "square_hd", "ar": "مربع HD", "ratio": "1:1", "width": 1024, "height": 1024},
    {"key": "square", "ar": "مربع صغير", "ratio": "1:1", "width": 512, "height": 512},
    {"key": "portrait_4_3", "ar": "طولي 4:3", "ratio": "3:4", "width": 768, "height": 1024},
    {"key": "portrait_16_9", "ar": "طولي 16:9", "ratio": "9:16", "width": 576, "height": 1024},
    {"key": "landscape_4_3", "ar": "عرضي 4:3", "ratio": "4:3", "width": 1024, "height": 768},
    {"key": "landscape_16_9", "ar": "عرضي 16:9", "ratio": "16:9", "width": 1024, "height": 576},
]

IMAGE_MODEL_BY_ID = {m["id"]: m for m in IMAGE_MODELS}
SIZE_BY_KEY = {s["key"]: s for s in SIZES}

# ---------------------------------------------------------------- video

VIDEO_MODELS = [
    {
        "id": "fal-ai/veo3.1",
        "label": "Veo 3.1",
        "tag": "أعلى جودة",
        "note": "فيديو بصوت، 4K متاح، أبطأ وأغلى",
        # (resolution, audio) -> dollars per second, from fal's own FAQ.
        "rates": {
            ("720p", False): 0.20, ("720p", True): 0.40,
            ("1080p", False): 0.20, ("1080p", True): 0.40,
            ("4k", False): 0.40, ("4k", True): 0.60,
        },
    },
    {
        "id": "fal-ai/veo3.1/fast",
        "label": "Veo 3.1 Fast",
        "tag": "أسرع وأرخص",
        "note": "نسخة أسرع وأرخص من Veo 3.1",
        "rates": {
            ("720p", False): 0.10, ("720p", True): 0.15,
            ("1080p", False): 0.10, ("1080p", True): 0.15,
            ("4k", False): 0.30, ("4k", True): 0.35,
        },
    },
]

VIDEO_MODEL_BY_ID = {m["id"]: m for m in VIDEO_MODELS}
VIDEO_DURATIONS = ["4s", "6s", "8s"]
VIDEO_RESOLUTIONS = ["720p", "1080p", "4k"]
VIDEO_ASPECTS = ["16:9", "9:16"]


# ---------------------------------------------------------------- money

def money(value) -> float:
    """Round like a price list: half up, six decimals, no binary dust."""
    return float(Decimal(str(value)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))


def megapixels(size_key: str) -> float:
    size = SIZE_BY_KEY[size_key]
    return money((size["width"] * size["height"]) / 1000000.0)


def image_cost(model_id: str, size_key: str, count: int) -> dict:
    model = IMAGE_MODEL_BY_ID[model_id]
    mp = (SIZE_BY_KEY[size_key]["width"] * SIZE_BY_KEY[size_key]["height"]) / 1000000.0
    per_image = money(model["price_per_mp"] * mp)
    return {
        "per_image_usd": per_image,
        "total_usd": money(model["price_per_mp"] * mp * count),
        "count": int(count),
        "megapixels": money(mp),
        "rate_per_mp": model["price_per_mp"],
    }


def video_rate(model_id: str, resolution: str, audio: bool) -> float:
    model = VIDEO_MODEL_BY_ID[model_id]
    return model["rates"][(resolution, bool(audio))]


def video_seconds(duration: str) -> int:
    return int(str(duration).strip().rstrip("s"))


def video_cost(model_id: str, duration: str, resolution: str, audio: bool) -> dict:
    rate = video_rate(model_id, resolution, audio)
    seconds = video_seconds(duration)
    return {
        "per_second_usd": money(rate),
        "total_usd": money(rate * seconds),
        "seconds": seconds,
        "resolution": resolution,
        "audio": bool(audio),
    }


# ---------------------------------------------------------------- bodies
# Only fields fal documents for that model, and only the ones we set.

def image_body(prompt: str, model_id: str, size_key: str, count: int) -> dict:
    return {
        "prompt": prompt.strip(),
        "image_size": size_key,
        "num_images": int(count),
    }


def video_body(prompt: str, model_id: str, duration: str, resolution: str,
               aspect_ratio: str, audio: bool) -> dict:
    return {
        "prompt": prompt.strip(),
        "aspect_ratio": aspect_ratio,
        "duration": duration,
        "resolution": resolution,
        "generate_audio": bool(audio),
    }


# ---------------------------------------------------------------- validation

def _prompt(value) -> str:
    if not isinstance(value, str):
        raise AppError("empty_prompt")
    prompt = value.strip()
    if not prompt:
        raise AppError("empty_prompt")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise AppError("prompt_too_long", 400, None, MAX_PROMPT_CHARS)
    return prompt


def _choice(value, allowed, code: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise AppError(code)
    return value


def validate_image(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise AppError("bad_request")
    prompt = _prompt(payload.get("prompt"))
    model = _choice(payload.get("model"), IMAGE_MODEL_BY_ID.keys(), "bad_model")
    size = _choice(payload.get("size"), SIZE_BY_KEY.keys(), "bad_size")
    count = payload.get("count", 1)
    if isinstance(count, bool) or not isinstance(count, int):
        try:
            count = int(str(count))
        except (TypeError, ValueError):
            raise AppError("bad_count")
    if not 1 <= count <= MAX_IMAGES:
        raise AppError("bad_count")
    return {"prompt": prompt, "model": model, "size": size, "count": count}


def validate_video(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise AppError("bad_request")
    prompt = _prompt(payload.get("prompt"))
    model = _choice(payload.get("model"), VIDEO_MODEL_BY_ID.keys(), "bad_model")
    duration = _choice(payload.get("duration"), VIDEO_DURATIONS, "bad_duration")
    resolution = _choice(payload.get("resolution"), VIDEO_RESOLUTIONS, "bad_resolution")
    aspect = _choice(payload.get("aspect_ratio", "16:9"), VIDEO_ASPECTS, "bad_aspect")
    audio = payload.get("audio", True)
    if not isinstance(audio, bool):
        audio = str(audio).strip().lower() in ("1", "true", "yes", "on")
    return {
        "prompt": prompt,
        "model": model,
        "duration": duration,
        "resolution": resolution,
        "aspect_ratio": aspect,
        "audio": audio,
    }


def catalog_payload() -> dict:
    """What the frontend needs to render the two tabs, with no secrets in it."""
    return {
        "image_models": [
            {
                "id": m["id"],
                "label": m["label"],
                "tag": m["tag"],
                "note": m["note"],
                "price_per_mp": m["price_per_mp"],
            }
            for m in IMAGE_MODELS
        ],
        "sizes": SIZES,
        "max_images": MAX_IMAGES,
        "max_prompt_chars": MAX_PROMPT_CHARS,
        "video_models": [
            {
                "id": m["id"],
                "label": m["label"],
                "tag": m["tag"],
                "note": m["note"],
                "rates": [
                    {"resolution": res, "audio": audio, "usd_per_second": rate}
                    for (res, audio), rate in sorted(m["rates"].items())
                ],
            }
            for m in VIDEO_MODELS
        ],
        "video_durations": VIDEO_DURATIONS,
        "video_resolutions": VIDEO_RESOLUTIONS,
        "video_aspects": VIDEO_ASPECTS,
    }
