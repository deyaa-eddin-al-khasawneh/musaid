"""schemas.py — شكل مخرجات التصنيف.

كل حقل له قيم محددة يكون Enum، لا نصًا حرًا. ("Free text where an enum belongs"
من الأخطاء التي تحذّر منها المواصفة: يجعل التوجيه مستحيلًا لاحقًا.)

القيم مأخوذة من README حزمة البيانات.
"""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class Language(str, Enum):
    ar = "ar"
    en = "en"


class Category(str, Enum):
    access = "access"
    account = "account"
    hardware = "hardware"
    software = "software"
    network = "network"
    email = "email"
    printing = "printing"
    other = "other"


class Impact(str, Enum):
    individual = "individual"
    team = "team"
    department = "department"
    organisation = "organisation"


class Urgency(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"


class Priority(str, Enum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class TriageModelOutput(BaseModel):
    """ما يُطلب من النموذج بالضبط. لا يحتوي priority: الأولوية تُحسب في الكود."""

    # extra="forbid": أي حقل زائد يرفع خطأ. لا نصلح المخرجات بصمت.
    model_config = ConfigDict(extra="forbid")

    language: Language
    category: Category
    impact: Impact
    urgency: Urgency
    contains_pii: bool = Field(
        description="True if the request contains personal data such as national ID, "
                    "passport, bank, salary, medical or home address details.")
    summary: str = Field(
        description="One English sentence describing the problem. Never copy personal data.")
    confidence: float = Field(ge=0.0, le=1.0,
                              description="How sure you are of the category, from 0 to 1.")
    missing_info: list[str] = Field(
        description="Facts a human would need that the request does not give. Empty if none.")


class Triage(TriageModelOutput):
    """التصنيف الكامل: مخرجات النموذج + الأولوية المحسوبة."""
    priority: Priority


# جدول الأولوية من README الحزمة. هذا حساب، لا رأي، فمكانه الكود.
PRIORITY_MATRIX = {
    Impact.individual:   {Urgency.low: "P4", Urgency.medium: "P3", Urgency.high: "P3"},
    Impact.team:         {Urgency.low: "P4", Urgency.medium: "P3", Urgency.high: "P2"},
    Impact.department:   {Urgency.low: "P3", Urgency.medium: "P2", Urgency.high: "P1"},
    Impact.organisation: {Urgency.low: "P2", Urgency.medium: "P1", Urgency.high: "P1"},
}


def priority_for(impact: Impact, urgency: Urgency) -> Priority:
    return Priority(PRIORITY_MATRIX[Impact(impact)][Urgency(urgency)])
