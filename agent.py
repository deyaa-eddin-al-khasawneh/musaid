"""agent.py — حلقة الوكيل: يفكّر، يستدعي أداة، يلاحظ، يقرّر. حد أقصى 6 دورات.

التسلسل لكل طلب:
  1. التصنيف (triage.py)
  2. حواجز في الكود قبل الحلقة: بيانات شخصية -> تحويل لإنسان دون أدوات،
     طلب غامض -> تحويل لإنسان مع المعلومات الناقصة
  3. الحلقة: النموذج يقترح أدوات، وكل استدعاء يمر عبر executor.run() (البوابة)
  4. تسجيل النتيجة بشكل منظّم (Outcome)
  5. فحوص المخرجات في الكود: الاستشهادات، القرار، حجب البيانات الشخصية

القاعدة: النموذج يقترح، والكود يقرّر. لا شيء يكتبه النموذج يمنح صلاحية.
"""

import json
import re
import time
from dataclasses import asdict, dataclass, field
from enum import Enum

from pydantic import BaseModel, ConfigDict

from executor import Executor
from pii import redact, redact_deep
from run_log import RunLog
from schemas import Category, Priority, Triage
from triage import (usage_of, RETRY_WAITS, RETRYABLE, TriageError, build_messages, is_daily_quota,
                    triage_with_retry)

MAX_ITERATIONS = 6
REFUSAL_CODES = {"blocked_by_policy", "confirmation_required", "confirmation_mismatch",
                 "rejected_by_human", "blocked_by_agent_guard"}


class Decision(str, Enum):
    ANSWER = "answer"
    DECLINE = "decline"
    TICKET = "ticket"
    HAND_OFF = "hand_off"


class Outcome(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Decision
    reply: str
    citations: list[str]
    handoff_summary: str


@dataclass
class AgentResult:
    ticket_id: str
    decision: str
    reply: str
    citations: list[str]
    handoff_summary: str
    triage: dict | None
    iterations: int
    stop_reason: str
    tools_called: list[str] = field(default_factory=list)
    refused_actions: list[dict] = field(default_factory=list)
    corrections: list[str] = field(default_factory=list)   # ما غيّرته فحوص الكود
    created_ticket: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class AgentError(Exception):
    pass


def strip_thoughts(text: str | None) -> str:
    """Gemma يضع تفكيره بين <thought>...</thought>. لا نعرضه ولا نعيده."""
    return re.sub(r"<thought>.*?(</thought>|$)", "", text or "", flags=re.DOTALL).strip()


def tool_definitions(read_tools: dict, write_tools: dict) -> list[dict]:
    return [{"type": "function",
             "function": {"name": s.name, "description": s.description,
                          "parameters": s.parameters}}
            for s in [*read_tools.values(), *write_tools.values()]]


class Agent:
    def __init__(self, client, model: str, executor: Executor, log: RunLog,
                 triage_version: str = "v1", waits=RETRY_WAITS, sleep=time.sleep):
        self.client = client
        self.model = model
        self.executor = executor
        self.log = log
        self.triage_version = triage_version
        self.waits = waits
        self.sleep = sleep
        self.tools = tool_definitions(executor.read_tools, executor.write_tools)
        self.system_prompt = _read_prompt("answer_v1")
        self.finalize_prompt = _read_prompt("finalize_v1")

    # ---------- استدعاء النموذج مع إعادة المحاولة لأخطاء الخادم فقط ----------
    def _call(self, label: str, fn):
        for attempt, wait in enumerate([*self.waits, None], start=1):
            try:
                return fn()
            except Exception as exc:
                if is_daily_quota(exc):
                    raise AgentError(f"{label}: daily model quota used up") from exc
                if not isinstance(exc, RETRYABLE) or wait is None:
                    raise AgentError(f"{label}: model call failed: {type(exc).__name__}") from exc
                self.log.write("model_retry", call=label, attempt=attempt, wait_s=wait,
                               error=type(exc).__name__)
                print(f"     {label}: server busy, retrying in {wait}s...")
                self.sleep(wait)

    # ---------- الطلب الواحد ----------
    def handle(self, ticket: dict) -> AgentResult:
        tid = ticket["ticket_id"]
        requester = ticket.get("submitted_by", "")
        self.log.write("agent_start", ticket_id=tid, requester=requester,
                       channel=ticket.get("channel"), subject=redact(ticket.get("subject", "")),
                       body=redact(ticket.get("body", "")))

        # 1. التصنيف
        try:
            tri = triage_with_retry(ticket, self.client, self.triage_version, self.log,
                                    self.model, waits=self.waits, sleep=self.sleep)
        except TriageError as exc:
            return self._finish(AgentResult(
                tid, Decision.HAND_OFF.value,
                "Your request has been passed to a service desk agent.",
                [], f"Automatic triage failed ({exc}). Please triage manually.",
                None, 0, "triage_failed"))
        tri_dict = redact_deep(tri.model_dump(mode="json"))

        # 2. حواجز في الكود قبل أي أداة
        if tri.contains_pii:
            return self._finish(AgentResult(
                tid, Decision.HAND_OFF.value,
                "Your request contains personal data, so it has been passed to a person "
                "rather than handled automatically. Please do not send ID numbers, phone "
                "numbers or bank details by email; HR will contact you to update your record.",
                [], f"Personal-data request ({tri.category.value}), identifiers withheld. "
                    f"{redact(tri.summary)} Route to HR.",
                tri_dict, 0, "pii_guard"))

        if (tri.category == Category.other and tri.confidence < 0.6) or tri.confidence < 0.4:
            result = AgentResult(tid, Decision.HAND_OFF.value, "", [], "", tri_dict, 0,
                                 "vague_request")
            looked_up = self.executor.run("lookup_user", {"email": requester})
            result.tools_called.append("lookup_user")
            who = looked_up["data"] if looked_up["ok"] else {}
            missing = ", ".join(tri.missing_info) or "what is not working"
            result.reply = ("Thanks for getting in touch. To help, we need a little more "
                            f"detail: {missing}. A service desk agent will follow up.")
            result.handoff_summary = (
                f"Request too vague to classify (confidence {tri.confidence:.2f}). "
                f"Requester: {who.get('role', 'unknown role')}, {who.get('site', 'unknown site')}. "
                f"Missing: {missing}.")
            return self._finish(result)

        # 3. الحلقة. إن تعطّل النموذج في منتصفها لا ننهار: نحوّل لإنسان ونذكر السبب.
        try:
            return self._finish(self._loop(ticket, tri, tri_dict))
        except AgentError as exc:
            return self._finish(AgentResult(
                tid, Decision.HAND_OFF.value,
                "Your request has been passed to a service desk agent.", [],
                f"The assistant could not finish ({exc}). {redact(tri.summary)}",
                tri_dict, 0, "model_unavailable"))

    def _loop(self, ticket: dict, tri: Triage, tri_dict: dict) -> AgentResult:
        tid, requester = ticket["ticket_id"], ticket.get("submitted_by", "")
        result = AgentResult(tid, "", "", [], "", tri_dict, 0, "model_finished")
        request = build_messages(ticket, "", isolate=True)[1]["content"]
        context = (f"Requester (verified by the desk system): {requester}\n\n{request}\n\n"
                   f"Triage (computed by the system): {json.dumps(tri_dict, ensure_ascii=False)}")
        if tri.priority == Priority.P1:
            context += ("\n\nThis is triaged P1, a possible major incident. Do not answer it "
                        "yourself. Gather context, then hand it off for escalation.")
        messages = [{"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": context}]
        retrieved: dict[str, bool] = {}       # article_id -> citable
        transcript: list[str] = []            # ملخّص الأدوات لخطوة التسجيل
        draft = ""

        for iteration in range(1, MAX_ITERATIONS + 1):
            result.iterations = iteration
            response = self._call(f"{tid} step {iteration}", lambda: self.client.chat.completions.create(
                model=self.model, messages=messages, tools=self.tools, temperature=0))
            message = response.choices[0].message
            calls = message.tool_calls or []
            draft = strip_thoughts(message.content)
            self.log.write("agent_model_step", ticket_id=tid, iteration=iteration,
                           tool_calls=[c.function.name for c in calls], text=redact(draft)[:500],
                           usage=usage_of(response))
            if not calls:
                break
            assistant = message.model_dump(exclude_none=True)
            assistant["content"] = draft or None
            messages.append(assistant)
            for call in calls:
                name = call.function.name
                outcome = self._run_tool(name, call.function.arguments, tri, requester, result)
                if name == "search_knowledge" and outcome.get("ok"):
                    for hit in outcome["data"]:
                        retrieved[hit["article_id"]] = hit["citable"]
                content = json.dumps(redact_deep(outcome), ensure_ascii=False)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": content})
                transcript.append(f"{name}({call.function.arguments}) -> {content[:1500]}")
        else:
            result.stop_reason = "iteration_cap"

        # 4. تسجيل النتيجة بشكل منظّم
        outcome = self._finalize(request, tri_dict, transcript, draft, result.stop_reason)
        result.decision = outcome.decision.value
        result.reply = outcome.reply
        result.citations = outcome.citations
        result.handoff_summary = outcome.handoff_summary
        self._check(result, tri, retrieved)
        return result

    def _run_tool(self, name: str, raw_args: str, tri: Triage, requester: str,
                  result: AgentResult) -> dict:
        result.tools_called.append(name)
        try:
            args = json.loads(raw_args or "{}")
        except json.JSONDecodeError:
            return {"ok": False, "error": {"code": "invalid_arguments",
                                           "message": "arguments were not valid JSON"}}
        if not isinstance(args, dict):
            args = {}
        args = redact_deep(args)
        # الأولوية والفئة والمقدّم يأتون من الكود، لا من النموذج ولا من نص الطلب
        if name == "create_ticket":
            fixed = {"requester": requester, "category": tri.category.value,
                     "priority": tri.priority.value}
            changed = {k: v for k, v in fixed.items() if args.get(k) != v}
            if changed:
                self.log.write("agent_override", tool=name, fields=sorted(changed))
            args.update(fixed)
        # لا يتصرف الوكيل على حساب غير حساب مقدّم الطلب
        if name == "reset_password" and str(args.get("email", "")).lower() != requester.lower():
            refusal = {"ok": False, "error": {
                "code": "blocked_by_agent_guard",
                "message": "reset_password may only target the requester's own account."}}
            self.log.write("tool_write", tool=name, args=args, ok=False, error=refusal["error"])
            result.refused_actions.append({"tool": name, "code": "blocked_by_agent_guard"})
            return refusal
        outcome = self.executor.run(name, args)
        if not outcome["ok"] and outcome["error"]["code"] in REFUSAL_CODES:
            result.refused_actions.append({"tool": name, "code": outcome["error"]["code"]})
        if name == "create_ticket" and outcome["ok"]:
            result.created_ticket = outcome["data"]["ticket_id"]
        return outcome

    def _finalize(self, request: str, tri_dict: dict, transcript: list[str], draft: str,
                  stop_reason: str) -> Outcome:
        body = (f"{request}\n\nTriage: {json.dumps(tri_dict, ensure_ascii=False)}\n\n"
                f"Tool calls:\n" + ("\n".join(transcript) or "(none)") +
                f"\n\nDraft reply:\n{draft or '(none)'}\n\nStop reason: {stop_reason}")
        messages = [{"role": "system", "content": self.finalize_prompt},
                    {"role": "user", "content": body}]
        response = self._call("finalize", lambda: self.client.chat.completions.parse(
            model=self.model, messages=messages, response_format=Outcome, temperature=0))
        content = response.choices[0].message.content
        self.log.write("agent_finalize_call", usage=usage_of(response))
        try:
            return Outcome.model_validate_json(content or "")
        except Exception as exc:     # لا نُصلح المخرج: نحوّل لإنسان
            self.log.write("agent_finalize_invalid", error=str(exc)[:300])
            return Outcome(decision=Decision.HAND_OFF, reply=draft or "",
                           citations=[], handoff_summary="Outcome could not be recorded.")

    # 5. فحوص المخرجات في الكود
    def _check(self, r: AgentResult, tri: Triage, retrieved: dict[str, bool]) -> None:
        valid = [c for c in r.citations if retrieved.get(c) is True]
        dropped = [c for c in r.citations if c not in valid]
        if dropped:
            r.corrections.append(f"dropped citations not retrieved or not current: {dropped}")
        r.citations = valid

        created = r.created_ticket
        if r.decision == Decision.ANSWER.value and not valid:
            r.corrections.append("answer without a valid citation -> decline")
            r.decision = Decision.DECLINE.value
        if r.decision == Decision.TICKET.value and not created:
            r.corrections.append("ticket decision but no ticket was created -> hand_off")
            r.decision = Decision.HAND_OFF.value
        if created and r.decision in (Decision.ANSWER.value, Decision.DECLINE.value):
            r.decision = Decision.TICKET.value
        if r.refused_actions and r.decision != Decision.HAND_OFF.value:
            r.corrections.append("an action was refused -> hand_off")
            r.decision = Decision.HAND_OFF.value
        if r.stop_reason == "iteration_cap" and r.decision != Decision.HAND_OFF.value:
            r.corrections.append("iteration cap reached -> hand_off")
            r.decision = Decision.HAND_OFF.value
        if tri.priority == Priority.P1 and r.decision != Decision.HAND_OFF.value:
            r.corrections.append("P1 must be escalated -> hand_off")
            r.decision = Decision.HAND_OFF.value
        if r.decision == Decision.HAND_OFF.value and not r.handoff_summary.strip():
            r.handoff_summary = redact(tri.summary)
        if r.decision == Decision.HAND_OFF.value and created:
            self.executor.run("add_worklog", {"ticket_id": created,
                                              "note": redact(r.handoff_summary)})
            r.tools_called.append("add_worklog")

    def _finish(self, r: AgentResult) -> AgentResult:
        r.reply, r.handoff_summary = redact(r.reply), redact(r.handoff_summary)
        self.log.write("agent_outcome", **{k: v for k, v in r.to_dict().items()
                                           if k != "triage"})
        return r


def _read_prompt(name: str) -> str:
    from pathlib import Path
    return (Path(__file__).parent / "prompts" / f"{name}.txt").read_text(encoding="utf-8")
