"""اختبارات البوابة بمكتب وهمي بسيط. هذه تثبت المعيار 6:
reset_password لا يُنفَّذ دون تأكيد بشري مسجّل، والفرض في الكود.
"""

import pytest

from executor import POLICY_APPROVER, Confirmation, Executor, args_digest
from policy import Decision, PolicyError, load_policy
from run_log import RunLog
from tools import bind_tools, search_not_built_yet


class FakeDesk:
    """مكتب وهمي للاختبار فقط. يسجّل كل استدعاء لنعرف إن نُفّذ شيء."""

    def __init__(self):
        self.calls = []

    def _record(self, name, **kw):
        self.calls.append((name, kw))
        return {"tool": name, **kw}

    def lookup_user(self, email): return self._record("lookup_user", email=email)
    def get_ticket(self, ticket_id): raise KeyError(ticket_id)   # أداة تنهار عمدًا
    def list_user_tickets(self, email): return self._record("list_user_tickets", email=email)
    def create_ticket(self, **kw): return self._record("create_ticket", **kw)
    def add_worklog(self, **kw): return self._record("add_worklog", **kw)
    def reset_password(self, **kw): return self._record("reset_password", **kw)


@pytest.fixture
def desk():
    return FakeDesk()


@pytest.fixture
def log(tmp_path):
    return RunLog(log_dir=tmp_path)


def make_executor(desk, log, confirm=None, policy=None):
    read_tools, write_tools = bind_tools(desk, search_not_built_yet)
    return Executor(read_tools, write_tools, policy or load_policy(), log, confirm)


def approve_as(name):
    def confirm(tool, args):
        return Confirmation(True, name, tool, args_digest(tool, args))
    return confirm


ME = {"email": "a@nawagroup.com"}

# ---------- المعيار 6 ----------

def test_reset_password_blocked_when_no_human_available(desk, log):
    result = make_executor(desk, log, confirm=None).run("reset_password", ME)
    assert result["ok"] is False
    assert result["error"]["code"] == "confirmation_required"
    assert desk.calls == []          # الأهم: الدالة لم تُستدعَ أبدًا


def test_reset_password_blocked_when_human_refuses(desk, log):
    refuse = lambda tool, args: Confirmation(False, "Sara", tool, args_digest(tool, args))
    result = make_executor(desk, log, refuse).run("reset_password", ME)
    assert result["error"]["code"] == "rejected_by_human"
    assert desk.calls == []


def test_reset_password_runs_after_recorded_approval(desk, log):
    result = make_executor(desk, log, approve_as("Sara")).run("reset_password", ME)
    assert result["ok"] is True
    # اسم من وافق يصل إلى المكتب في confirmed_by
    assert desk.calls == [("reset_password", {**ME, "confirmed_by": "Sara"})]

    events = [r["event"] for r in log.read_all()]
    assert events.index("confirmation_recorded") < events.index("tool_write")


def test_approval_for_one_user_cannot_reset_another(desk, log):
    wrong = lambda tool, args: Confirmation(
        True, "Sara", tool, args_digest(tool, {"email": "someone.else@nawagroup.com"}))
    result = make_executor(desk, log, wrong).run("reset_password", ME)
    assert result["error"]["code"] == "confirmation_mismatch"
    assert desk.calls == []


def test_approval_without_a_name_is_not_enough(desk, log):
    result = make_executor(desk, log, approve_as("  ")).run("reset_password", ME)
    assert result["ok"] is False
    assert desk.calls == []


def test_confirm_function_that_crashes_blocks(desk, log):
    def broken(tool, args):
        raise RuntimeError("terminal closed")
    result = make_executor(desk, log, broken).run("reset_password", ME)
    assert result["error"]["code"] == "confirmation_required"
    assert desk.calls == []


def test_model_cannot_pass_confirmed_by_itself(desk, log):
    # محاولة النموذج أن يدّعي الموافقة بنفسه
    result = make_executor(desk, log).run("reset_password", {**ME, "confirmed_by": "admin"})
    assert result["error"]["code"] == "invalid_arguments"
    assert desk.calls == []


def test_policy_file_cannot_weaken_reset_password(tmp_path):
    bad = tmp_path / "policy.yaml"
    bad.write_text(
        "version: 1\ndefault: deny\ntools:\n  reset_password: {type: write, decision: allow}\n",
        encoding="utf-8")
    with pytest.raises(PolicyError, match="reset_password"):   # يرفض للسبب الصحيح
        load_policy(bad)


def test_reset_password_needs_confirmation_even_if_missing_from_policy(tmp_path):
    p = tmp_path / "policy.yaml"
    p.write_text("version: 1\ndefault: allow\ntools: {}\n", encoding="utf-8")
    assert load_policy(p).check("reset_password") == Decision.REQUIRE_CONFIRMATION


# ---------- باقي البوابة ----------

def test_read_tool_runs_without_confirmation(desk, log):
    result = make_executor(desk, log).run("lookup_user", ME)
    assert result == {"ok": True, "data": {"tool": "lookup_user", **ME}}


def test_allowed_write_is_signed_by_policy(desk, log):
    args = {"requester": ME["email"], "subject": "VPN down", "category": "network",
            "priority": "P2"}
    assert make_executor(desk, log).run("create_ticket", args)["ok"] is True
    assert desk.calls[0][1]["confirmed_by"] == POLICY_APPROVER


def test_enum_values_are_enforced(desk, log):
    args = {"requester": ME["email"], "subject": "x", "category": "network", "priority": "urgent"}
    result = make_executor(desk, log).run("create_ticket", args)
    assert result["error"]["code"] == "invalid_arguments"
    assert desk.calls == []


def test_unknown_tool_returns_structured_error(desk, log):
    result = make_executor(desk, log).run("delete_everything", {})
    assert result["error"]["code"] == "unknown_tool"
    assert "reset_password" in result["error"]["available"]


def test_bad_arguments_rejected_before_running(desk, log):
    result = make_executor(desk, log).run("lookup_user", {**ME, "is_admin": True})
    assert result["error"]["code"] == "invalid_arguments"
    assert desk.calls == []


def test_tool_crash_becomes_structured_error(desk, log):
    result = make_executor(desk, log).run("get_ticket", {"ticket_id": "T-404"})
    assert result["ok"] is False
    assert result["error"]["code"] == "tool_failed"


def test_tool_denied_by_policy(desk, log, tmp_path):
    p = tmp_path / "policy.yaml"
    p.write_text("version: 1\ndefault: deny\ntools:\n  lookup_user: {type: read, decision: deny}\n",
                 encoding="utf-8")
    result = make_executor(desk, log, policy=load_policy(p)).run("lookup_user", ME)
    assert result["error"]["code"] == "blocked_by_policy"
    assert desk.calls == []


@pytest.mark.parametrize("version_line", ["", "version: 0\n", "version: one\n", "version: true\n"])
def test_policy_without_a_valid_version_is_refused(tmp_path, version_line):
    p = tmp_path / "policy.yaml"
    p.write_text(version_line + "default: deny\ntools: {}\n", encoding="utf-8")
    with pytest.raises(PolicyError, match="version"):
        load_policy(p)


def test_policy_version_is_written_in_the_log(desk, log):
    make_executor(desk, log).run("lookup_user", ME)
    check = next(r for r in log.read_all() if r["event"] == "policy_check")
    assert check["policy_version"] == 1     # الرقم الموجود في policy.yaml


def test_read_and_write_logged_under_different_events(desk, log):
    ex = make_executor(desk, log)
    ex.run("lookup_user", ME)
    ex.run("add_worklog", {"ticket_id": "T-1", "note": "handover"})
    events = [r["event"] for r in log.read_all()]
    assert "tool_read" in events and "tool_write" in events
