# -*- coding: utf-8 -*-
"""One error type, and every message the app can show, in Egyptian Arabic.

The message text is what the person reads on screen, so each one names the
actual problem and the next step. ``code`` is a stable machine key used by the
frontend and the tests.
"""

from __future__ import annotations

MESSAGES = {
    # -- login ----------------------------------------------------------
    "bad_login": "كلمة السر غلط. جرّب تاني، وخد بالك من الحروف الكبيرة والصغيرة.",
    "too_many_attempts": "كلمة السر اتجربت غلط كتير. استنى %s ثانية وجرّب تاني.",
    "not_authed": "الجلسة انتهت أو مش مسجّل دخول. سجّل الدخول من جديد.",
    "no_password": "اكتب كلمة السر الأول.",

    # -- input ----------------------------------------------------------
    "empty_prompt": "اكتب وصف الأول، وبعدها اضغط الزر.",
    "prompt_too_long": "الوصف طويل أوي (أكتر من %s حرف). قصّره شوية وجرّب تاني.",
    "bad_request": "الطلب مش مفهوم. حدّث الصفحة وجرّب تاني.",
    "bad_model": "الموديل ده مش موجود في البرنامج. اختار موديل من القايمة.",
    "bad_size": "المقاس ده مش متاح. اختار مقاس من القايمة.",
    "bad_count": "عدد الصور لازم يكون من 1 لـ 4.",
    "bad_duration": "مدة الفيديو لازم تكون 4 أو 6 أو 8 ثواني.",
    "bad_resolution": "الدقة دي مش متاحة للفيديو. اختار 720p أو 1080p أو 4k.",
    "bad_aspect": "نسبة الشاشة لازم تكون 16:9 أو 9:16.",
    "body_too_large": "الطلب كبير أوي. قصّر الوصف وجرّب تاني.",
    "not_found": "الحاجة اللي بتطلبها مش موجودة.",
    "bad_origin": "الطلب اترفض لأن مصدره مش نفس الموقع. حدّث الصفحة وجرّب تاني.",
    "method_not_allowed": "الطلب ده مش مسموح.",

    # -- keys / fal -----------------------------------------------------
    "no_key": "مفيش مفتاح fal في الإعدادات. حط FAL_KEY في ملف .env وأعد تشغيل البرنامج.",
    "no_video_key": "مفيش مفتاح للفيديو. حط FAL_KEY_VIDEO في .env، أو سيبها فاضية والبرنامج يستخدم FAL_KEY.",
    "bad_key": "مفتاح fal مش مقبول. اتأكد إنك نسخته كامل من fal.ai/dashboard/keys، أو اطلع مفتاح جديد وحطه في .env.",
    "no_credits": "رصيد fal خلص فالحساب اتقفل. اشحن رصيد من fal.ai/dashboard/billing وبعدها جرّب تاني.",
    "forbidden": "fal رفض الطلب، دي مشكلة صلاحيات على الحساب. راجع fal.ai/dashboard.",
    "rate_limited": "في طلبات كتير على fal من حسابك دلوقتي. استنى دقيقة وجرّب تاني.",
    "bad_prompt": "fal مش قابلة الوصف: %s. جرّب تصيغ الوصف بطريقة تانية.",
    "content_policy": "الوصف اترفض من فلتر المحتوى في fal. شيل أي حاجة ممكن تتقري إنها مخالفة، وجرّب تاني.",
    "server": "سيرفر fal فيه مشكلة مؤقتة (%s). استنى دقيقة وجرّب تاني.",
    "network": "مفيش اتصال بسيرفر fal. اتأكد إن النت شغال وجرّب تاني.",
    "timeout": "التوليد خد وقت أطول من المتوقع. جرّب تاني، أو قلّل عدد الصور.",
    "video_timeout": "الفيديو خد وقت أطول من المتوقع. جرّب تاني بدقة أقل، أو استنى شوية.",
    "generation_failed": "fal وقف التوليد: %s",
    "download_failed": "الملف اتولد بس مفيش اتصال ينزّله. جرّب تاني.",
    "unexpected": "حصل خطأ غير متوقع: %s",
    "missing_field": "الطلب ناقص بيانات: %s.",

    # -- jobs -----------------------------------------------------------
    "job_not_found": "المهمة دي مش موجودة. يمكن اتمسحت من المجلد.",
    "job_canceled": "المهمة اتلغت.",
    "busy": "في مهام كتير شغالة دلوقتي. استنى شوية وجرّب تاني.",

    # -- video confirm gate --------------------------------------------
    "video_confirm_required": "الفيديو مش هيبدأ غير بعد ما تأكّد الطلب والسعر. اضغط «شغّل الفيديو» تاني وراجع نافذة التأكيد.",
    "video_quote_missing": "مفيش عرض سعر للفيديو ده. اضغط «شغّل الفيديو» تاني.",
    "video_quote_expired": "عرض السعر ده قديم (أكتر من 5 دقايق). اضغط «شغّل الفيديو» تاني وشوف السعر من جديد.",
    "video_quote_used": "الطلب ده اتبعت خلاص. لو عايز نسخة تانية، اضغط «شغّل الفيديو» من جديد.",
    "video_price_changed": "الإعدادات أو السعر اتغيروا بعد ما شفت العرض. راجع الطلب من جديد واضغط «شغّل الفيديو».",
    "video_over_cap": "سعر الفيديو ده %s دولار، وأعلى من الحد المسموح في الإعدادات (%s دولار). قلّل المدة أو الدقة، أو غيّر MAX_VIDEO_COST_USD في .env.",
    "video_no_prompt": "اكتب وصف الفيديو الأول.",
}


class AppError(Exception):
    """An error with an Arabic message and a stable code."""

    def __init__(self, code: str, status: int = 400, message: str = None, *args) -> None:
        template = MESSAGES.get(code)
        if message is None:
            if template is None:
                message = MESSAGES["unexpected"] % code
            elif args:
                message = template % args
            else:
                message = template
        Exception.__init__(self, message)
        self.code = code
        self.status = status
        self.message = message

    def as_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}
