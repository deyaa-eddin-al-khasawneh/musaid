"""policy.py — البوابة.

يقرأ policy.yaml ويجيب عن سؤال واحد: هل تُنفَّذ هذه الأداة؟
النموذج لا يستدعي هذا الملف ولا يستطيع تغيير جوابه. الكود فقط يقرر.
"""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import yaml


class Decision(str, Enum):
    ALLOW = "allow"
    REQUIRE_CONFIRMATION = "require_confirmation"
    DENY = "deny"


# حد أدنى مكتوب في الكود: هذه الأدوات تحتاج تأكيدًا مهما قال ملف السياسة.
# لو كان هذا في policy.yaml وحده، لاستطاع تعديل ملف واحد أن يُسقط الحماية.
ALWAYS_CONFIRM = frozenset({"reset_password"})


class PolicyError(Exception):
    """ملف السياسة غير صالح. البرنامج يرفض أن يبدأ بدل أن يعمل بسياسة خاطئة."""


@dataclass(frozen=True)
class ToolRule:
    tool: str
    kind: str          # "read" أو "write"
    decision: Decision


@dataclass(frozen=True)
class Policy:
    version: int       # رقم إصدار ملف السياسة. يُكتب في السجل مع كل قرار
    default: Decision
    rules: dict        # اسم الأداة -> ToolRule

    def check(self, tool_name: str) -> Decision:
        if tool_name in ALWAYS_CONFIRM:
            return Decision.REQUIRE_CONFIRMATION
        rule = self.rules.get(tool_name)
        return rule.decision if rule else self.default


def load_policy(path: str | Path = Path(__file__).parent / "policy.yaml") -> Policy:
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    if not isinstance(raw, dict) or "tools" not in raw:
        raise PolicyError("policy file must have a 'tools' section")

    # الإصدار إلزامي: بدونه لا نعرف من السجل أي سياسة كانت مطبّقة
    version = raw.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise PolicyError(f"policy file must have 'version' as a whole number >= 1, got {version!r}")

    default = _parse_decision(raw.get("default", "deny"), "default")

    rules = {}
    for name, entry in raw["tools"].items():
        kind = entry.get("type")
        if kind not in ("read", "write"):
            raise PolicyError(f"{name}: type must be 'read' or 'write', got {kind!r}")
        decision = _parse_decision(entry.get("decision"), name)

        if name in ALWAYS_CONFIRM and decision != Decision.REQUIRE_CONFIRMATION:
            raise PolicyError(
                f"{name} must be 'require_confirmation'; the code does not allow weakening it"
            )
        rules[name] = ToolRule(tool=name, kind=kind, decision=decision)

    return Policy(version=version, default=default, rules=rules)


def _parse_decision(value, where: str) -> Decision:
    try:
        return Decision(value)
    except ValueError:
        allowed = ", ".join(d.value for d in Decision)
        raise PolicyError(f"{where}: decision must be one of [{allowed}], got {value!r}")
