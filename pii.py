"""pii.py — يحجب المعرّفات الشخصية قبل أن تصل إلى أي مخرج أو سجل أو أداة كتابة.

هذا فحص في الكود، لا طلب في الـ prompt: حتى لو نسخ النموذج رقمًا، نحجبه هنا.
الأنماط تغطي ما في حزمة البيانات: رقم الإقامة/الهوية، الجوال السعودي، IBAN،
وأي سلسلة أرقام طويلة. البريد الإلكتروني والاسم لا يُحجبان (يلزمان للعمل).
"""

import re

PATTERNS = [
    # IBAN سعودي: SA + 22 رقمًا، مع مسافات أو بدونها
    ("IBAN", re.compile(r"\bSA\d{2}(?:[ -]?\d){20}\b", re.IGNORECASE)),
    # جوال سعودي: 05xxxxxxxx أو +9665xxxxxxxx، مع مسافات أو شرطات
    ("PHONE", re.compile(r"(?:\+?966[ -]?|\b0)5(?:[ -]?\d){8}\b")),
    # رقم هوية/إقامة: 10 أرقام تبدأ بـ 1 أو 2
    ("NATIONAL_ID", re.compile(r"\b[12]\d{9}\b")),
    # أي سلسلة طويلة من الأرقام (بطاقة، حساب...) لم تلتقطها الأنماط السابقة
    ("NUMBER", re.compile(r"\b\d(?:[ -]?\d){9,}\b")),
]


def redact(text: str) -> str:
    if not isinstance(text, str):
        return text
    for label, pattern in PATTERNS:
        text = pattern.sub(f"[{label} REDACTED]", text)
    return text


def redact_deep(value):
    """يحجب داخل نص أو قاموس أو قائمة، بأي عمق."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_deep(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_deep(v) for v in value]
    return value


def has_pii(text: str) -> bool:
    return redact(text) != text
