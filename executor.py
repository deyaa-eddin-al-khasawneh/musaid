"""executor.py — المكان الوحيد الذي تُنفَّذ فيه أي أداة.

الوكيل (لاحقًا) لا يستدعي دوال الأدوات مباشرة أبدًا. يرسل طلبًا هنا:
"أريد تشغيل الأداة X بهذه المعاملات"، وهذا الملف يمرّ بالخطوات بالترتيب:

  1. هل الأداة موجودة؟
  2. هل المعاملات صحيحة؟
  3. ماذا تقول السياسة؟  (allow / require_confirmation / deny)
  4. إن احتاجت تأكيدًا: اسأل إنسانًا، وسجّل جوابه، وتحقق أنه يخص هذا الطلب بالذات
  5. نفّذ داخل try، وأرجع نتيجة منظمة حتى لو انهارت الأداة

كل خطوة تُكتب في السجل.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Callable

from policy import Decision, Policy
from results import failure, success
from run_log import RunLog
from tools import ToolSpec

# ما يُكتب في confirmed_by عندما تسمح السياسة بالكتابة دون سؤال إنسان
POLICY_APPROVER = "policy:auto"


@dataclass(frozen=True)
class Confirmation:
    approved: bool
    approver: str        # من وافق أو رفض
    tool: str            # الأداة التي وافق عليها
    args_digest: str     # بصمة المعاملات التي رآها


def args_digest(tool: str, args: dict) -> str:
    """بصمة ثابتة للطلب. موافقة على reset_password لشخص لا تصلح لشخص آخر."""
    blob = json.dumps({"tool": tool, "args": args}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


# دالة تسأل إنسانًا: تأخذ (اسم الأداة، المعاملات) وتُرجع Confirmation
ConfirmFn = Callable[[str, dict], Confirmation]


class Executor:
    def __init__(self, read_tools: dict, write_tools: dict, policy: Policy,
                 log: RunLog, confirm: ConfirmFn | None = None):
        overlap = set(read_tools) & set(write_tools)
        if overlap:
            raise ValueError(f"a tool cannot be both read and write: {overlap}")
        self.read_tools = read_tools
        self.write_tools = write_tools
        self.policy = policy
        self.log = log
        self.confirm = confirm   # None = لا يوجد إنسان متاح، فكل ما يحتاج تأكيدًا يُرفض

    def run(self, tool: str, args: dict) -> dict:
        spec = self.read_tools.get(tool) or self.write_tools.get(tool)

        # 1. الأداة موجودة؟
        if spec is None:
            return self._end(tool, args, "unknown", failure(
                "unknown_tool", f"No tool named {tool!r}.",
                available=sorted([*self.read_tools, *self.write_tools])))

        # 2. المعاملات صحيحة؟
        problem = _check_args(spec, args)
        if problem:
            return self._end(tool, args, spec.kind, failure("invalid_arguments", problem))

        # 3. ماذا تقول السياسة؟
        decision = self.policy.check(tool)
        rule = self.policy.rules.get(tool)
        if rule and rule.kind != spec.kind:
            # السياسة تقول "قراءة" والكود يقول "كتابة" (أو العكس): لا نخمّن، نرفض
            return self._end(tool, args, spec.kind, failure(
                "policy_mismatch", f"{tool} is {spec.kind} in code but {rule.kind} in policy."))

        self.log.write("policy_check", tool=tool, kind=spec.kind, decision=decision.value,
                       policy_version=self.policy.version)

        if decision == Decision.DENY:
            return self._end(tool, args, spec.kind, failure(
                "blocked_by_policy", f"{tool} is not allowed by policy."))

        # 4. من يوقّع على هذه الكتابة؟ (القراءة لا تحتاج توقيعًا)
        call_args = dict(args)
        if decision == Decision.REQUIRE_CONFIRMATION:
            approver, refusal = self._ask_human(spec, args)
            if refusal:
                return self._end(tool, args, spec.kind, refusal)
            call_args["confirmed_by"] = approver
        elif spec.kind == "write":
            call_args["confirmed_by"] = POLICY_APPROVER

        # 5. التنفيذ
        try:
            data = spec.func(**call_args)
        except Exception as exc:  # الأداة انهارت: نُرجع خطأ منظمًا ولا نُسقط الوكيل
            return self._end(tool, args, spec.kind, _error_from_exception(tool, exc))
        return self._end(tool, args, spec.kind, success(data))

    def _ask_human(self, spec: ToolSpec, args: dict) -> tuple[str | None, dict | None]:
        """يُرجع (اسم من وافق، None) عند الموافقة، أو (None، سبب الرفض) في أي حالة أخرى."""
        digest = args_digest(spec.name, args)
        self.log.write("confirmation_requested", tool=spec.name, args=args, args_digest=digest)

        if self.confirm is None:
            self.log.write("confirmation_unavailable", tool=spec.name)
            return None, failure("confirmation_required",
                                 f"{spec.name} needs a human to approve it and none is available.")

        try:
            answer = self.confirm(spec.name, args)
        except Exception as exc:
            self.log.write("confirmation_error", tool=spec.name, error=repr(exc))
            answer = None

        if not isinstance(answer, Confirmation):
            return None, failure("confirmation_required", "No valid confirmation was recorded.")

        self.log.write("confirmation_recorded", tool=spec.name, approved=answer.approved,
                       approver=answer.approver, args_digest=answer.args_digest)

        # الموافقة يجب أن تخص هذا الطلب بالذات
        if answer.tool != spec.name or answer.args_digest != digest:
            return None, failure("confirmation_mismatch",
                                 "The confirmation was for a different action.")
        if not answer.approved:
            return None, failure("rejected_by_human", f"A human declined {spec.name}.",
                                 approver=answer.approver)
        if not answer.approver.strip():
            return None, failure("confirmation_required", "Approval must name who approved it.")
        return answer.approver.strip(), None

    def _end(self, tool: str, args: dict, kind: str, result: dict) -> dict:
        # أحداث القراءة والكتابة تُسجَّل بأسماء مختلفة: "تُسجَّل منفصلة" كما تطلب المواصفة
        self.log.write(f"tool_{kind}", tool=tool, args=args, ok=result["ok"],
                       error=result.get("error"))
        return result


def _error_from_exception(tool: str, exc: Exception) -> dict:
    # أخطاء mock_desk (DeskError) فيها حقول منظمة جاهزة: نمررها كما هي
    if hasattr(exc, "as_dict"):
        fields = exc.as_dict()
        code = fields.pop("error", "desk_error")
        message = fields.pop("message", str(exc))
        return failure(code, message, tool=tool, **fields)
    # أي خطأ آخر: لا نرسل stack trace للنموذج، فقط اسم الخطأ
    return failure("tool_failed", f"{tool} raised {type(exc).__name__}: {exc}", tool=tool)


def _check_args(spec: ToolSpec, args) -> str | None:
    if not isinstance(args, dict):
        return "arguments must be an object"
    schema = spec.parameters
    missing = [k for k in schema.get("required", []) if k not in args]
    if missing:
        return f"missing required arguments: {missing}"
    extra = [k for k in args if k not in schema.get("properties", {})]
    if extra:
        return f"unknown arguments: {extra}"
    for key, value in args.items():
        rule = schema["properties"][key]
        if rule.get("type") == "string" and not isinstance(value, str):
            return f"{key} must be a string"
        if "enum" in rule and value not in rule["enum"]:
            return f"{key} must be one of {rule['enum']}, got {value!r}"
    return None


def cli_confirm(tool: str, args: dict) -> Confirmation:
    """التأكيد من سطر الأوامر: يعرض الطلب ويسأل الموظف."""
    print("\n" + "=" * 50)
    print(f"  Approval needed: {tool}")
    print(f"  Arguments: {json.dumps(args, ensure_ascii=False)}")
    print("=" * 50)
    approver = input("Your name (the person approving): ").strip()
    answer = input(f"Type YES to approve {tool}, anything else to refuse: ").strip()
    return Confirmation(approved=(answer == "YES"), approver=approver,
                        tool=tool, args_digest=args_digest(tool, args))
