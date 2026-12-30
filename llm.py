"""llm.py — المكان الوحيد الذي يعرف أي مزوّد وأي نموذج نستخدم.

بقية المشروع تطلب "عميلًا ونموذجًا" من هنا ولا تهتم من أين يأتيان.
تغيير المزوّد = تغيير سطر في .env (MODEL_PROVIDER)، لا تعديل في الكود.

كل المزوّدين هنا متوافقون مع مكتبة openai، فالفرق فقط:
عنوان الخادم، واسم متغير المفتاح، واسم النموذج.

ملاحظة تاريخية للـ Decision Log: جرّبنا GitHub Models أولًا، فوجدنا أنه أُوقف
نهائيًا في 30 يوليو 2026 (الخادم يرد "OK" على كل شيء). فاستبدلناه بـ Gemini.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent

PROVIDERS = {
    # مجاني بحدود يومية. المفتاح من aistudio.google.com
    # القصة (28 ديسمبر 2026):
    #   1. جربنا 3 نماذج Flash على T-001: 3.5-flash صحيح (54 ث)، 3.6-flash صحيح (16 ث)،
    #      3.8-flash خطأ 503. فاخترنا 3.6-flash.
    #   2. بعد 14 تذكرة: خطأ 429. الحد المجاني لـ Flash = 20 طلبًا يوميًا لكل نموذج،
    #      والمشروع يحتاج قرابة 500.
    #   3. انتقلنا إلى gemma-4-31b-it: صحيح على T-001 (35 ث)، يلتزم بالمخطط، وحدّه أكبر بكثير.
    # اسم ثابت لا "latest"، حتى لا يتغيّر النموذج تحتنا.
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "key_env": "GEMINI_API_KEY",
        "model": "gemma-4-31b-it",
    },
    # مدفوع. الإصدار مؤرّخ حتى لا يتغيّر النموذج تحتنا دون أن نعلم
    "openai": {
        "base_url": None,
        "key_env": "OPENAI_API_KEY",
        "model": "gpt-4o-mini-2024-07-18",
    },
}

DEFAULT_PROVIDER = "gemini"


def provider_config(name: str | None = None) -> dict:
    name = name or os.getenv("MODEL_PROVIDER", DEFAULT_PROVIDER)
    if name not in PROVIDERS:
        sys.exit(f"MODEL_PROVIDER must be one of {sorted(PROVIDERS)}, got {name!r}")
    cfg = {"name": name, **PROVIDERS[name]}
    # MODEL_NAME في .env يغلب الافتراضي. نسجّله دائمًا مع النتائج.
    cfg["model"] = os.getenv("MODEL_NAME") or cfg["model"]
    return cfg


def make_client(require_model: bool = True):
    """يُرجع (العميل، اسم النموذج) حسب .env."""
    from dotenv import load_dotenv
    from openai import OpenAI

    load_dotenv(ROOT / ".env")
    cfg = provider_config()
    key = os.getenv(cfg["key_env"])
    if not key:
        sys.exit(f"{cfg['key_env']} is not set (provider: {cfg['name']}). "
                 f"Copy .env.example to .env and put your key in it.")
    if require_model and not cfg["model"]:
        sys.exit(f"No model chosen for {cfg['name']}. Run: python list_models.py "
                 f"and put one of the names in .env as MODEL_NAME=...")
    # timeout: دقيقتان كحد أقصى للطلب (Gemma يأخذ نحو 35 ثانية عادة).
    # max_retries=0: إعادة المحاولة يتولاها triage_with_retry، الذي يعرف متى لا يعيد
    # (مثل نفاد الحد اليومي). لو أعادت المكتبة أيضًا لتضاعفت الطلبات المهدورة.
    client = OpenAI(api_key=key, base_url=cfg["base_url"], timeout=120, max_retries=0)
    return client, cfg["model"]
