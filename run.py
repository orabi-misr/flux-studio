#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Start Flux Studio.

    python run.py            start the app (and open the browser on a laptop)
    python run.py --check    only check the configuration

Windows: double-click start.bat instead.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from backend import config as config_module          # noqa: E402
from backend.app import VERSION                      # noqa: E402
from backend.server import create                    # noqa: E402

ENV_TEMPLATE = ROOT / ".env.example"
ENV_FILE = ROOT / ".env"


def pause(message: str = "\nاضغط Enter للقفل.") -> None:
    try:
        input(message)
    except (EOFError, KeyboardInterrupt):
        pass


def ensure_env_file() -> None:
    """First run on a laptop: create .env from the template and open it."""
    if ENV_FILE.exists():
        return
    if not ENV_TEMPLATE.exists():
        return
    try:
        ENV_FILE.write_text(ENV_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
    except OSError as error:
        print("مقدرناش نعمل ملف .env: %s" % error)
        return
    print("=" * 62)
    print(" أول مرة: عملتلك ملف .env جوه مجلد البرنامج.")
    print(" افتحه، وحط فيه:")
    print("   APP_PASSWORD = كلمة سر قوية للدخول")
    print("   FAL_KEY      = المفتاح من fal.ai/dashboard/keys")
    print(" بعدها احفظ الملف (Ctrl+S) واقفل المفكرة، وبعدها اضغط Enter.")
    print("=" * 62)
    if os.name == "nt":
        try:
            os.startfile(str(ENV_FILE))  # noqa: S606
        except OSError:
            pass
    pause("\nبعد ما تحفظ الملف، اضغط Enter هنا.")


def main(argv: list) -> int:
    check_only = "--check" in argv

    if not check_only:
        ensure_env_file()

    try:
        cfg = config_module.load(ROOT)
    except config_module.ConfigError as error:
        print("\n" + "=" * 62)
        print(" مشكلة في الإعدادات:")
        print(" " + error.message)
        print("=" * 62)
        if not check_only:
            pause()
        return 1

    if check_only:
        print("الإعدادات سليمة. المفتاح موجود، وكلمة السر متظبطة.")
        return 0

    for folder in (cfg.data_dir, cfg.output_dir, cfg.jobs_dir):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            print("مقدرناش نعمل مجلد البيانات %s: %s" % (folder, error))
            return 1

    try:
        server = create(cfg)
    except OSError as error:
        print("\nمقدرناش نفتح البورت %d: %s" % (cfg.port, error))
        print("غيّر PORT في ملف .env لرقم تاني (مثلا 8770) وجرّب تاني.")
        pause()
        return 1

    url = "http://%s:%d" % ("127.0.0.1" if cfg.host in ("0.0.0.0", "::") else cfg.host, cfg.port)
    print("=" * 62)
    print(" استوديو FLUX %s شغال" % VERSION)
    print(" افتح من المتصفح: %s" % url)
    print(" للدخول: كلمة السر اللي في APP_PASSWORD")
    print(" الصور والفيديوهات بتتحفظ في: %s" % cfg.output_dir)
    if cfg.has_separate_video_key:
        print(" الفيديو شغال بمفتاح FAL_KEY_VIDEO.")
    else:
        print(" الفيديو شغال بنفس مفتاح FAL_KEY (لو حطيت FAL_KEY_VIDEO هيبقى لوحده).")
    print(" عشان تقفل البرنامج: Ctrl+C أو اقفل الشباك ده.")
    print("=" * 62)

    if cfg.open_browser:
        def open_later():
            time.sleep(0.8)
            try:
                webbrowser.open(url)
            except Exception:
                pass
        threading.Thread(target=open_later, daemon=True).start()

    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print("\nبنقفل…")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
