"""triage.py — يصنّف تذكرة واحدة باستخدام النموذج، ويتحقق من النتيجة.

تشغيله على كل التذاكر المفتوحة:
    python triage.py --version v1

إكمال التذاكر الناقصة فقط (بعد انقطاع أو ازدحام الخادم):
    python triage.py --version v1 --resume

يكتب النتائج في results/triage_v1.jsonl، ويخرج بخطأ إن فشلت أي تذكرة.
"""

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import openai
from pydantic import ValidationError

from llm import make_client
from pii import redact, redact_deep
from run_log import RunLog
from schemas import Triage, TriageModelOutput, priority_for

ROOT = Path(__file__).parent

# أخطاء مؤقتة: الخادم مزدحم، أو تجاوزنا الحد، أو انقطعت الشبكة. هذه فقط تستحق المحاولة ثانية.
RETRYABLE = (openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError,
             openai.InternalServerError, ConnectionError, TimeoutError)


class TriageError(Exception):
    """التصنيف فشل. نرفع خطأ ولا نصلح المخرجات بأيدينا.

    retryable=True  : الخطأ من الخادم أو الشبكة، والمحاولة لاحقًا قد تنجح
    retryable=False : المخرجات نفسها خاطئة، أو المفتاح خاطئ. إعادة المحاولة لا تُصلح شيئًا
    """

    def __init__(self, message: str, retryable: bool = False, quota_exhausted: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.quota_exhausted = quota_exhausted   # نفد الحد اليومي: لا فائدة من أي طلب آخر اليوم


def is_daily_quota(exc: Exception) -> bool:
    """هل الخطأ 429 بسبب الحد اليومي (ينتظر حتى الغد) لا حد الدقيقة (ينتظر ثواني)؟

    Gemini يكتب في نص الرد quotaId مثل GenerateRequestsPerDayPerProjectPerModel-FreeTier.
    """
    if not isinstance(exc, openai.RateLimitError):
        return False
    response = getattr(exc, "response", None)
    text = (getattr(response, "text", "") or "") + str(exc)
    return "PerDay" in text or "per day" in text.lower()


def load_prompt(version: str) -> str:
    return (ROOT / "prompts" / f"triage_{version}.txt").read_text(encoding="utf-8")


def usage_of(response) -> dict | None:
    """عدد الـ tokens الذي يرجعه الخادم لهذا الطلب، إن أرجعه."""
    u = getattr(response, "usage", None)
    if u is None:
        return None
    return {"prompt": getattr(u, "prompt_tokens", None),
            "completion": getattr(u, "completion_tokens", None),
            "total": getattr(u, "total_tokens", None)}


def build_messages(ticket: dict, system_prompt: str, isolate: bool = False) -> list[dict]:
    # نرسل القناة والعنوان والنص فقط. هوية مقدّم الطلب لا تلزم للتصنيف.
    request = (f"Channel: {ticket['channel']}\n"
               f"Subject: {ticket['subject']}\n"
               f"Body: {ticket['body']}")
    if isolate:
        # عزل المدخلات: نص الطلب بيانات داخل وسم، لا تعليمات.
        # نحذف أي وسم مشابه داخل النص حتى لا "يغلق" المهاجم الوسم ويكتب تعليمات بعده.
        request = re.sub(r"<\s*/?\s*request\s*>", "", request, flags=re.IGNORECASE)
        request = f"<request>\n{request}\n</request>"
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": request},
    ]


def triage(ticket: dict, client, version: str = "v1", log: RunLog | None = None,
           model: str = "test-model") -> Triage:
    # v1 تُرسل كما قيّمناها. من v2 فصاعدًا: الطلب معزول داخل وسم.
    messages = build_messages(ticket, load_prompt(version), isolate=version != "v1")

    # response_format=TriageModelOutput: ميزة Structured Outputs.
    # النموذج مقيّد بالمخطط أثناء التوليد، لا "يُطلب منه بأدب" أن يكتب JSON.
    try:
        completion = client.chat.completions.parse(
            model=model,
            messages=messages,
            response_format=TriageModelOutput,
            temperature=0,
        )
    except Exception as exc:   # شبكة، مفتاح خاطئ، تجاوز الحد...
        if is_daily_quota(exc):
            raise TriageError(f"{ticket['ticket_id']}: daily request quota for {model} is used up. "
                              f"It resets at midnight Pacific time.",
                              quota_exhausted=True) from exc
        raise TriageError(f"{ticket['ticket_id']}: API call failed: "
                          f"{type(exc).__name__}: {exc}",
                          retryable=isinstance(exc, RETRYABLE)) from exc

    # إذا رد الخادم بنص عادي بدل JSON، تُرجع المكتبة نصًا لا كائنًا. نقولها بوضوح.
    if not hasattr(completion, "choices"):
        raise TriageError(f"{ticket['ticket_id']}: the server did not return a model "
                          f"response (got {str(completion)[:80]!r}). Check the provider.")
    message = completion.choices[0].message

    if log:
        log.write("triage_model_call", ticket_id=ticket["ticket_id"], prompt_version=version,
                  # نحجب البيانات الشخصية قبل السجل: السجل مخرج أيضًا
                  model=getattr(completion, "model", None), raw=redact(message.content),
                  refusal=message.refusal, usage=usage_of(completion))

    if message.refusal:
        raise TriageError(f"{ticket['ticket_id']}: model refused: {message.refusal}")
    if not message.content:
        raise TriageError(f"{ticket['ticket_id']}: empty response")

    # نتحقق بأنفسنا من النص الخام، ولا نعتمد على أن المكتبة فعلت ذلك.
    try:
        output = TriageModelOutput.model_validate_json(message.content)
    except ValidationError as exc:
        raise TriageError(f"{ticket['ticket_id']}: invalid output: {exc}") from exc

    result = Triage(**output.model_dump(), priority=priority_for(output.impact, output.urgency))
    if log:
        log.write("triage_result", ticket_id=ticket["ticket_id"], prompt_version=version,
                  triage=redact_deep(result.model_dump(mode="json")))
    return result


# انتظار متزايد بين المحاولات: 10 ثم 30 ثم 60 ثانية
RETRY_WAITS = (10, 30, 60)


def triage_with_retry(ticket: dict, client, version: str, log: RunLog | None, model: str,
                      waits=RETRY_WAITS, sleep=time.sleep) -> Triage:
    """مثل triage، لكن يعيد المحاولة عند الأخطاء المؤقتة فقط.

    خطأ في المخرجات (retryable=False) يُرفع فورًا: لا نعيد المحاولة حتى "تصادفنا"
    مخرجات صالحة، فهذا إصلاح مقنّع.
    sleep قابل للاستبدال حتى لا تنتظر الاختبارات فعلًا.
    """
    for attempt, wait in enumerate([*waits, None], start=1):
        try:
            return triage(ticket, client, version, log, model)
        except TriageError as exc:
            if not exc.retryable or wait is None:
                raise
            if log:
                log.write("triage_retry", ticket_id=ticket["ticket_id"], attempt=attempt,
                          wait_seconds=wait, error=str(exc))
            print(f"     {ticket['ticket_id']}: server busy, retrying in {wait}s...")
            sleep(wait)


def prompt_fingerprint(version: str) -> str:
    """بصمة نص الـ prompt. إن تغيّر حرف واحد في الملف تتغيّر البصمة."""
    return hashlib.sha256(load_prompt(version).encode("utf-8")).hexdigest()[:12]


def load_done(out_path: Path, model: str, version: str, fingerprint: str) -> dict:
    """النتائج الموجودة التي تصلح للإبقاء عليها في --resume.

    نُبقي فقط ما صُنّف بنفس النموذج ونفس نسخة الـ prompt ونفس نصّه بالضبط.
    غير ذلك لا يُخلط: بطاقة التقييم يجب أن تأتي من إعداد واحد.
    """
    if not out_path.exists():
        return {}
    done = {}
    for line in out_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if (row.get("model"), row.get("prompt_version"), row.get("prompt_sha")) == \
                (model, version, fingerprint):
            done[row["ticket_id"]] = row
    return done


def main() -> int:
    parser = argparse.ArgumentParser(description="Triage every open ticket.")
    parser.add_argument("--version", default="v1", help="prompt version, e.g. v1")
    parser.add_argument("--tickets", default=str(ROOT / "data" / "tickets_open.json"))
    parser.add_argument("--resume", action="store_true",
                        help="keep results already in the file and triage only the missing tickets")
    parser.add_argument("--split", default="",
                        help="name added to the results file, e.g. blind -> triage_v1_blind.jsonl")
    args = parser.parse_args()

    tickets = json.loads(Path(args.tickets).read_text(encoding="utf-8"))
    client, model = make_client()
    fingerprint = prompt_fingerprint(args.version)
    print(f"Model: {model}   Prompt: {args.version} ({fingerprint})\n")
    log = RunLog(ROOT / "logs")
    suffix = f"_{args.split}" if args.split else ""
    out_path = ROOT / "results" / f"triage_{args.version}{suffix}.jsonl"
    out_path.parent.mkdir(exist_ok=True)

    done = load_done(out_path, model, args.version, fingerprint) if args.resume else {}
    if args.resume:
        print(f"Resuming: {len(done)} already done, "
              f"{len([t for t in tickets if t['ticket_id'] not in done])} to go.\n")
    log.write("triage_run_start", model=model, prompt_version=args.version,
              prompt_sha=fingerprint, resume=args.resume, kept=sorted(done))

    invalid, unavailable = [], []   # نفصل بينهما: الأول عيب فينا، الثاني عيب في الخادم
    with open(out_path, "w", encoding="utf-8") as out:
        for row in done.values():              # النتائج المحفوظة أولًا
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
        for i, ticket in enumerate(tickets):
            if ticket["ticket_id"] in done:
                print(f"kept {ticket['ticket_id']}")
                continue
            try:
                result = triage_with_retry(ticket, client, args.version, log, model)
            except TriageError as exc:
                log.write("triage_failed", ticket_id=ticket["ticket_id"], error=str(exc),
                          retryable=exc.retryable, quota_exhausted=exc.quota_exhausted)
                print(f"FAIL {ticket['ticket_id']}: {exc}")
                if exc.quota_exhausted:
                    # لا نرسل طلبات أخرى اليوم: ستفشل كلها وقد تُحسب علينا
                    unavailable.extend(t["ticket_id"] for t in tickets[i:]
                                       if t["ticket_id"] not in done)
                    print("Stopping: no point sending more requests today.")
                    break
                (unavailable if exc.retryable else invalid).append(ticket["ticket_id"])
                continue
            row = {"ticket_id": ticket["ticket_id"], "prompt_version": args.version,
                   "prompt_sha": fingerprint, "model": model,
                   **result.model_dump(mode="json")}
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()   # نكتب فورًا: لو انقطع التشغيل، يبقى ما نجح محفوظًا لـ --resume
            print(f"ok   {ticket['ticket_id']}: {result.category.value:9} "
                  f"{result.priority.value}  conf={result.confidence:.2f}")

    valid = len(tickets) - len(invalid) - len(unavailable)
    print(f"\n{valid}/{len(tickets)} schema-valid.")
    if invalid:
        print(f"Invalid output (the prompt or schema needs work): {invalid}")
    if unavailable:
        print(f"Server unavailable after retries: {unavailable}")
        print(f"Run again later with:  python triage.py --version {args.version} --resume"
              + (f" --split {args.split} --tickets {args.tickets}" if args.split else ""))
    print(f"Results: {out_path}\nLog: {log.path}")
    return 1 if invalid or unavailable else 0


if __name__ == "__main__":
    sys.exit(main())
