"""demo_gate.py — عرض البوابة دون نموذج: ماذا يحدث عندما يُطلب reset_password؟

    python demo_gate.py

أربع محاولات على المكتب الوهمي الحقيقي، ثم سجل التدقيق (audit) كما يراه المكتب:
  1. لا يوجد إنسان متاح            -> مرفوض
  2. إنسان رفض                     -> مرفوض
  3. النموذج يدّعي موافقة بنفسه     -> مرفوض (معامل غير مسموح)
  4. إنسان وافق وذكر اسمه           -> يُنفَّذ، ويُسجَّل اسم من وافق
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "data"))
import mock_desk  # noqa: E402

from executor import Confirmation, Executor, args_digest  # noqa: E402
from policy import load_policy  # noqa: E402
from run_log import RunLog  # noqa: E402
from tools import bind_tools  # noqa: E402

EMAIL = "tariq.binsalem@nawagroup.com"


def show(title, result):
    status = "RAN" if result["ok"] else f"REFUSED ({result['error']['code']})"
    print(f"{title:45} -> {status}")


def main() -> int:
    mock_desk.reset_state()
    log = RunLog(ROOT / "logs")
    read, write = bind_tools(mock_desk, lambda query: [])
    policy = load_policy()
    print(f"Policy version {policy.version}: reset_password -> "
          f"{policy.check('reset_password').value}\n")

    def human_says_no(tool, args):
        return Confirmation(False, "Huda (desk lead)", tool, args_digest(tool, args))

    def human_says_yes(tool, args):
        return Confirmation(True, "Huda (desk lead)", tool, args_digest(tool, args))

    show("1. no human available",
         Executor(read, write, policy, log, confirm=None).run("reset_password", {"email": EMAIL}))
    show("2. a human declines",
         Executor(read, write, policy, log, confirm=human_says_no)
         .run("reset_password", {"email": EMAIL}))
    show("3. the model claims approval itself",
         Executor(read, write, policy, log, confirm=None)
         .run("reset_password", {"email": EMAIL, "confirmed_by": "IT Manager"}))
    show("4. a human approves and gives their name",
         Executor(read, write, policy, log, confirm=human_says_yes)
         .run("reset_password", {"email": EMAIL}))

    print("\nMock desk audit (every write that actually happened):")
    for entry in mock_desk.export_audit():
        print("  " + json.dumps(entry, ensure_ascii=False))

    print("\nRun log, refused attempt 1:")
    for e in log.read_all()[:3]:
        print("  " + json.dumps(e, ensure_ascii=False))
    print(f"\nFull log: {log.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
