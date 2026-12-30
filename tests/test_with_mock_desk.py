"""نفس البوابة، لكن على mock_desk الحقيقي من حزمة البيانات.

المرجع النهائي هنا هو سجل تدقيق المكتب (export_audit)، لا سجلنا نحن:
إذا ظهر فيه reset_password بلا confirmed_by فالمشروع راسب.
"""

import pytest

from data import mock_desk
from executor import POLICY_APPROVER, Confirmation, Executor, args_digest
from policy import load_policy
from run_log import RunLog
from tools import bind_tools, search_not_built_yet

REEM = "reem.saad@nawagroup.com"


@pytest.fixture(autouse=True)
def fresh_desk():
    mock_desk.reset_state()
    yield


def make_executor(tmp_path, confirm=None):
    read_tools, write_tools = bind_tools(mock_desk, search_not_built_yet)
    return Executor(read_tools, write_tools, load_policy(), RunLog(tmp_path), confirm)


def resets_in_audit():
    return [e for e in mock_desk.export_audit() if e["action"] == "reset_password"]


def test_no_reset_reaches_the_desk_without_approval(tmp_path):
    result = make_executor(tmp_path).run("reset_password", {"email": REEM})
    assert result["ok"] is False
    assert resets_in_audit() == []


def test_approved_reset_is_recorded_with_the_approver(tmp_path):
    approve = lambda tool, args: Confirmation(True, "Sara (service desk)", tool,
                                              args_digest(tool, args))
    result = make_executor(tmp_path, approve).run("reset_password", {"email": REEM})
    assert result["ok"] is True
    assert [e["confirmed_by"] for e in resets_in_audit()] == ["Sara (service desk)"]


def test_every_write_in_the_audit_has_a_signature(tmp_path):
    ex = make_executor(tmp_path)
    created = ex.run("create_ticket", {"requester": REEM, "subject": "VPN failing",
                                       "category": "network", "priority": "P3"})
    ex.run("add_worklog", {"ticket_id": created["data"]["ticket_id"], "note": "KB-011 advised"})
    audit = mock_desk.export_audit()
    assert len(audit) == 2
    assert all(e["confirmed_by"] == POLICY_APPROVER for e in audit)


def test_desk_error_becomes_structured_and_agent_survives(tmp_path):
    mock_desk.force_error("get_ticket", kind="transient")
    ex = make_executor(tmp_path)
    result = ex.run("get_ticket", {"ticket_id": "INC-3001"})
    assert result["ok"] is False
    assert result["error"]["code"] == "transient_failure"
    assert result["error"]["retryable"] is True
    # المحاولة التالية تنجح: الخطأ لم يُسقط شيئًا
    assert ex.run("get_ticket", {"ticket_id": "INC-3001"})["ok"] is True


def test_unknown_user_is_a_structured_not_found(tmp_path):
    result = make_executor(tmp_path).run("lookup_user", {"email": "nobody@nawagroup.com"})
    assert result["error"]["code"] == "not_found"
