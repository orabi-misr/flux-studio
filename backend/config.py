# -*- coding: utf-8 -*-
"""Configuration.

Every value comes from the environment. A local ``.env`` file is read only as a
convenience for running on a laptop, and it never wins over a real environment
variable. Nothing secret is ever written into the repo: ``.env`` is ignored by
git, and ``.env.example`` holds placeholders only.
"""

from __future__ import annotations

import hashlib
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PORT = 8765

PLACEHOLDER_VALUES = {
    "",
    "changeme",
    "change-me",
    "password",
    "your-password",
    "your-password-here",
    "replace-me",
    "your-fal-key",
    "your-fal-key-here",
    "xxxx",
}

MIN_PASSWORD_LEN = 8
MIN_KEY_LEN = 10


class ConfigError(Exception):
    """Something the person running the app has to fix. The text is Arabic."""

    def __init__(self, message: str) -> None:
        Exception.__init__(self, message)
        self.message = message


def parse_dotenv(text: str) -> dict:
    """Parse KEY=VALUE lines. Comments and blank lines are skipped."""
    values = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def as_bool(value, default: bool = False) -> bool:
    if value is None or str(value).strip() == "":
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def as_int(value, default: int, minimum: int, maximum: int, label: str) -> int:
    if value is None or str(value).strip() == "":
        return default
    try:
        number = int(str(value).strip())
    except ValueError:
        raise ConfigError("قيمة %s في الإعدادات مش رقم صحيح: %s" % (label, value))
    if not minimum <= number <= maximum:
        raise ConfigError("قيمة %s لازم تكون بين %d و %d، واللي مكتوب %d."
                          % (label, minimum, maximum, number))
    return number


def as_float(value, default: float, label: str) -> float:
    if value is None or str(value).strip() == "":
        return default
    try:
        number = float(str(value).strip())
    except ValueError:
        raise ConfigError("قيمة %s في الإعدادات مش رقم صحيح: %s" % (label, value))
    if number <= 0:
        raise ConfigError("قيمة %s لازم تكون أكبر من صفر." % label)
    return number


@dataclass
class Config:
    password: str
    fal_key: str
    fal_key_video: str
    session_secret: str
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    app_env: str = "dev"
    root: Path = ROOT
    data_dir: Path = field(default_factory=lambda: ROOT / "data")
    session_ttl_hours: int = 12
    cookie_secure: bool = False
    trust_proxy: bool = False
    max_video_cost_usd: float = 5.0
    open_browser: bool = True
    fal_api_base: str = "https://queue.fal.run"

    # -- derived ---------------------------------------------------------

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def static_dir(self) -> Path:
        return self.root / "frontend"

    @property
    def output_dir(self) -> Path:
        return self.data_dir / "output"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def video_key(self) -> str:
        """The key used for video jobs: its own key, else the main one."""
        return self.fal_key_video or self.fal_key

    @property
    def has_separate_video_key(self) -> bool:
        return bool(self.fal_key_video)

    @property
    def password_epoch(self) -> str:
        """Changing APP_PASSWORD invalidates every open session."""
        return hashlib.sha256(("flux-studio:" + self.password).encode("utf-8")).hexdigest()[:16]

    @property
    def is_loopback(self) -> bool:
        return self.host in ("127.0.0.1", "localhost", "::1")


def _pick(env: dict, name: str) -> str:
    return str(env.get(name) or "").strip()


def _load_session_secret(env: dict, data_dir: Path) -> str:
    given = _pick(env, "SESSION_SECRET")
    if given:
        if len(given) < 16:
            raise ConfigError("SESSION_SECRET قصير أوي. خلّيه 32 حرف على الأقل، أو سيبّه فاضي والبرنامج يعمل واحد.")
        return given
    path = data_dir / "session_secret"
    try:
        if path.exists():
            saved = path.read_text(encoding="utf-8").strip()
            if len(saved) >= 16:
                return saved
    except OSError:
        pass
    generated = secrets.token_hex(32)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(generated, encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except OSError:
        # Read-only filesystem: keep the secret in memory for this run only.
        pass
    return generated


def load(root: Path = None, env: dict = None) -> Config:
    """Build the configuration, or raise ConfigError with an Arabic fix."""
    root = Path(root).resolve() if root else ROOT
    merged = dict(os.environ) if env is None else dict(env)

    env_file = root / ".env"
    if env_file.exists():
        try:
            from_file = parse_dotenv(env_file.read_text(encoding="utf-8"))
        except OSError:
            from_file = {}
        for key, value in from_file.items():
            merged.setdefault(key, value)

    app_env = (_pick(merged, "APP_ENV") or "dev").lower()
    if app_env not in ("dev", "production"):
        raise ConfigError("APP_ENV لازم يكون dev أو production، واللي مكتوب: %s" % app_env)

    password = _pick(merged, "APP_PASSWORD")
    if password.lower() in PLACEHOLDER_VALUES:
        raise ConfigError(
            "مفيش كلمة سر. افتح ملف .env وحط APP_PASSWORD=كلمة سر قوية (8 حروف على الأقل)."
        )
    if len(password) < MIN_PASSWORD_LEN:
        raise ConfigError(
            "كلمة السر في APP_PASSWORD قصيرة أوي (%d حرف). خلّيها %d حروف على الأقل."
            % (len(password), MIN_PASSWORD_LEN)
        )

    fal_key = _pick(merged, "FAL_KEY")
    if fal_key.lower() in PLACEHOLDER_VALUES:
        raise ConfigError(
            "مفيش مفتاح fal. افتح ملف .env وحط FAL_KEY=المفتاح اللي من fal.ai/dashboard/keys."
        )
    if len(fal_key) < MIN_KEY_LEN:
        raise ConfigError("مفتاح FAL_KEY مش كامل. انسخه كله من fal.ai/dashboard/keys.")

    fal_key_video = _pick(merged, "FAL_KEY_VIDEO")
    if fal_key_video.lower() in PLACEHOLDER_VALUES:
        fal_key_video = ""
    elif len(fal_key_video) < MIN_KEY_LEN:
        raise ConfigError("مفتاح FAL_KEY_VIDEO مش كامل. امسحه لو مش مستخدم، أو الصق المفتاح كله.")

    data_dir_raw = _pick(merged, "DATA_DIR")
    data_dir = Path(data_dir_raw).expanduser() if data_dir_raw else root / "data"
    if not data_dir.is_absolute():
        data_dir = (root / data_dir).resolve()
    else:
        data_dir = data_dir.resolve()

    host = _pick(merged, "HOST") or "127.0.0.1"
    port = as_int(merged.get("PORT"), DEFAULT_PORT, 1, 65535, "PORT")
    cookie_secure = as_bool(merged.get("COOKIE_SECURE"), app_env == "production")

    config = Config(
        password=password,
        fal_key=fal_key,
        fal_key_video=fal_key_video,
        session_secret=_load_session_secret(merged, data_dir),
        host=host,
        port=port,
        app_env=app_env,
        root=root,
        data_dir=data_dir,
        session_ttl_hours=as_int(merged.get("SESSION_TTL_HOURS"), 12, 1, 720, "SESSION_TTL_HOURS"),
        cookie_secure=cookie_secure,
        trust_proxy=as_bool(merged.get("TRUST_PROXY"), False),
        max_video_cost_usd=as_float(merged.get("MAX_VIDEO_COST_USD"), 5.0, "MAX_VIDEO_COST_USD"),
        open_browser=as_bool(merged.get("OPEN_BROWSER"), host in ("127.0.0.1", "localhost", "::1")),
        fal_api_base=(_pick(merged, "FAL_API_BASE") or "https://queue.fal.run").rstrip("/"),
    )
    return config
