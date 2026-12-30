"""results.py — شكل واحد لكل ما تُرجعه الأدوات.

القاعدة من المواصفة: الأدوات تُرجع أخطاء منظمة، لا نصًا حرًا ولا stack trace.
كل نتيجة قاموس فيه "ok". الوكيل يقرأ "ok" و"error.code" ويقرر ماذا يفعل.
"""


def success(data) -> dict:
    return {"ok": True, "data": data}


def failure(code: str, message: str, **details) -> dict:
    # code قيمة ثابتة يستطيع الكود التفرّع عليها، مثل "blocked_by_policy"
    # message جملة قصيرة يفهمها النموذج
    return {"ok": False, "error": {"code": code, "message": message, **details}}
