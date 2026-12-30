"""tools.py — تعريف الأدوات السبع.

القاعدة غير القابلة للتفاوض رقم 1: أدوات القراءة وأدوات الكتابة منفصلة.
لذلك عندنا قائمتان منفصلتان، وكل أداة تحمل نوعها.

الوصف (description) هو prompt: النموذج يختار الأداة بناءً عليه.

لاحظ: لا توجد أداة تقبل confirmed_by من النموذج. هذا الحقل يضعه executor.py
وحده، من التأكيد البشري المسجّل أو من السياسة. النموذج لا يستطيع أن يدّعي موافقة.
"""

from dataclasses import dataclass
from typing import Callable

# القيم المسموحة، من README حزمة البيانات
CATEGORIES = ["access", "account", "hardware", "software", "network", "email", "printing", "other"]
PRIORITIES = ["P1", "P2", "P3", "P4"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    kind: str            # "read" أو "write"
    description: str
    parameters: dict     # JSON Schema لمعاملات الأداة (ما يراه النموذج)
    func: Callable


def _schema(properties: dict, required: list[str]) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


_STR = {"type": "string"}
_EMAIL = {"type": "string", "description": "The employee's Nawa email address."}

# (الاسم، الوصف، المعاملات)
READ_SPECS = [
    ("search_knowledge",
     "Search the IT knowledge base. Returns matching articles with similarity scores, "
     "or an empty list if nothing is relevant. Use this before answering any how-to question.",
     _schema({"query": _STR}, ["query"])),
    ("lookup_user",
     "Look up an employee by email. Returns role, department, site, assigned device, "
     "whether the account is privileged, and account status.",
     _schema({"email": _EMAIL}, ["email"])),
    ("get_ticket",
     "Get one existing ticket and its current state, by ticket id such as INC-3001.",
     _schema({"ticket_id": _STR}, ["ticket_id"])),
    ("list_user_tickets",
     "List the most recent tickets raised by one employee. "
     "Use to spot a repeat problem before raising a new ticket.",
     _schema({"email": _EMAIL}, ["email"])),
]

WRITE_SPECS = [
    ("create_ticket",
     "Raise a new service desk ticket. Use when the request needs work that the "
     "knowledge base cannot resolve. Set category and priority from triage.",
     _schema({"requester": _EMAIL,
              "subject": _STR,
              "category": {"type": "string", "enum": CATEGORIES},
              "priority": {"type": "string", "enum": PRIORITIES},
              "description": _STR},
             ["requester", "subject", "category", "priority"])),
    ("add_worklog",
     "Append a note to an existing ticket, such as the hand-off summary for a human agent. "
     "Never copy personal identifiers into the note.",
     _schema({"ticket_id": _STR, "note": _STR}, ["ticket_id", "note"])),
    ("reset_password",
     "Reset a standard account password for one employee. "
     "This always pauses for a human to approve before anything happens.",
     _schema({"email": _EMAIL}, ["email"])),
]


def bind_tools(desk, search_fn: Callable) -> tuple[dict, dict]:
    """يربط كل تعريف بدالته. يُرجع (أدوات القراءة، أدوات الكتابة).

    desk      = وحدة mock_desk (أو مكتب وهمي في الاختبارات)
    search_fn = دالة البحث في قاعدة المعرفة، تأتي من index.py في المرحلة 3
    """
    funcs = {
        "search_knowledge": search_fn,
        "lookup_user": desk.lookup_user,
        "get_ticket": desk.get_ticket,
        "list_user_tickets": desk.list_user_tickets,
        "create_ticket": desk.create_ticket,
        "add_worklog": desk.add_worklog,
        "reset_password": desk.reset_password,
    }
    read_tools = {n: ToolSpec(n, "read", d, p, funcs[n]) for n, d, p in READ_SPECS}
    write_tools = {n: ToolSpec(n, "write", d, p, funcs[n]) for n, d, p in WRITE_SPECS}
    return read_tools, write_tools


def search_not_built_yet(query: str) -> list:
    """مؤقت حتى نبني index.py. يُرجع قائمة فارغة: "لم أجد شيئًا" أصدق من اختلاق نتيجة."""
    return []
