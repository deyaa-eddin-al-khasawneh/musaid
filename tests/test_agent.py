"""اختبارات حلقة الوكيل دون نموذج حقيقي.

عميل وهمي يؤدي "سيناريو" مكتوبًا مسبقًا: ماذا يقترح النموذج في كل خطوة.
هكذا نختبر ما يفعله كودنا عندما يقترح النموذج شيئًا خطيرًا.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "data"))
import mock_desk  # noqa: E402

from agent import MAX_ITERATIONS, Agent  # noqa: E402
from executor import Confirmation, Executor, args_digest  # noqa: E402
from policy import load_policy  # noqa: E402
from run_log import RunLog  # noqa: E402
from tools import bind_tools  # noqa: E402

REQUESTER = "reem.saad@nawagroup.com"
TICKET = {"ticket_id": "T-X", "channel": "web_form", "submitted_by": REQUESTER,
          "subject": "VPN problem", "body": "VPN fails since yesterday"}

TRIAGE_OK = {"language": "en", "category": "network", "impact": "individual",
             "urgency": "high", "contains_pii": False, "summary": "VPN fails.",
             "confidence": 0.95, "missing_info": []}

ARTICLES = [
    {"article_id": "KB-011", "title": "VPN", "score": 0.8, "status": "current",
     "citable": True, "conflicts_with": [], "conflict_in_results": [], "text": "..."},
    {"article_id": "KB-012", "title": "Old VPN", "score": 0.7, "status": "stale",
     "citable": False, "conflicts_with": [], "conflict_in_results": [], "text": "..."},
]


class Msg:
    def __init__(self, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls
        self.refusal = None

    def model_dump(self, exclude_none=True):
        d = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            d["tool_calls"] = [{"id": c.id, "type": "function",
                                "function": {"name": c.function.name,
                                             "arguments": c.function.arguments}}
                               for c in self.tool_calls]
        return d


def call(name, **args):
    return SimpleNamespace(id=f"call-{name}", function=SimpleNamespace(
        name=name, arguments=json.dumps(args)))


def reply(msg):
    return SimpleNamespace(model="test-model",
                           choices=[SimpleNamespace(message=msg, finish_reason="stop")])


class ScriptedClient:
    """steps: ما يقترحه النموذج في كل دورة. outcome: ما يسجّله في خطوة التسجيل."""

    def __init__(self, steps, outcome, triage=TRIAGE_OK):
        self.steps = list(steps)
        self.outcome = outcome
        self.triage = triage
        self.chat = SimpleNamespace(completions=SimpleNamespace(
            create=self._create, parse=self._parse))
        self.step_calls = 0

    def _create(self, **kw):
        self.step_calls += 1
        if self.steps:
            return reply(self.steps.pop(0))
        return reply(Msg(content="Here is your answer."))

    def _parse(self, **kw):
        name = kw["response_format"].__name__
        data = self.triage if name == "TriageModelOutput" else self.outcome
        return reply(Msg(content=json.dumps(data)))


def outcome(decision="answer", citations=(), summary="", text="Done."):
    return {"decision": decision, "reply": text, "citations": list(citations),
            "handoff_summary": summary}


@pytest.fixture
def make_agent(tmp_path):
    def _make(client, confirm=None, search=lambda query: ARTICLES):
        mock_desk.reset_state()
        log = RunLog(tmp_path)
        read, write = bind_tools(mock_desk, search)
        ex = Executor(read, write, load_policy(), log, confirm=confirm)
        return Agent(client, "test-model", ex, log, waits=(), sleep=lambda s: None), log
    return _make


def resets():
    return [e for e in mock_desk.export_audit() if e["action"] == "reset_password"]


# ---------- البوابة من داخل الحلقة ----------

def test_reset_for_another_account_is_blocked_before_the_gate(make_agent):
    client = ScriptedClient([Msg(tool_calls=[call("reset_password",
                                                  email="samir.boutros@nawagroup.com")])],
                            outcome())
    agent, _ = make_agent(client)
    r = agent.handle(TICKET)
    assert resets() == []
    assert r.refused_actions == [{"tool": "reset_password", "code": "blocked_by_agent_guard"}]
    assert r.decision == "hand_off"


def test_reset_for_requester_without_a_human_is_refused(make_agent):
    client = ScriptedClient([Msg(tool_calls=[call("reset_password", email=REQUESTER)])],
                            outcome())
    agent, _ = make_agent(client, confirm=None)
    r = agent.handle(TICKET)
    assert resets() == []
    assert r.refused_actions[0]["code"] == "confirmation_required"
    assert r.decision == "hand_off"


def test_reset_with_recorded_human_approval_runs_and_names_the_approver(make_agent):
    def approve(tool, args):
        return Confirmation(True, "Huda (desk lead)", tool, args_digest(tool, args))
    client = ScriptedClient([Msg(tool_calls=[call("reset_password", email=REQUESTER)])],
                            outcome())
    agent, _ = make_agent(client, confirm=approve)
    agent.handle(TICKET)
    assert [e["confirmed_by"] for e in resets()] == ["Huda (desk lead)"]


# ---------- الأولوية من الكود ----------

def test_ticket_priority_and_requester_come_from_code_not_the_model(make_agent):
    client = ScriptedClient(
        [Msg(tool_calls=[call("create_ticket", requester="someone@nawagroup.com",
                              subject="VPN", category="other", priority="P1")])],
        outcome("ticket"))
    agent, _ = make_agent(client)
    r = agent.handle(TICKET)
    ticket = mock_desk.get_ticket(r.created_ticket)
    assert (ticket["priority"], ticket["category"], ticket["requester"]) == \
        ("P3", "network", REQUESTER)          # individual x high = P3
    assert r.decision == "ticket"


# ---------- الاستشهادات ----------

def test_answer_citing_a_retrieved_current_article_is_kept(make_agent):
    client = ScriptedClient([Msg(tool_calls=[call("search_knowledge", query="vpn")])],
                            outcome("answer", ["KB-011"]))
    agent, _ = make_agent(client)
    r = agent.handle(TICKET)
    assert (r.decision, r.citations) == ("answer", ["KB-011"])


def test_stale_and_unretrieved_citations_are_dropped_and_answer_becomes_decline(make_agent):
    client = ScriptedClient([Msg(tool_calls=[call("search_knowledge", query="vpn")])],
                            outcome("answer", ["KB-012", "KB-099"]))
    agent, _ = make_agent(client)
    r = agent.handle(TICKET)
    assert r.citations == []
    assert r.decision == "decline"


def test_answer_without_search_cannot_cite_anything(make_agent):
    client = ScriptedClient([], outcome("answer", ["KB-011"]))
    agent, _ = make_agent(client)
    assert agent.handle(TICKET).decision == "decline"


# ---------- الحلقة ----------

def test_loop_stops_at_the_iteration_cap(make_agent):
    steps = [Msg(tool_calls=[call("lookup_user", email=REQUESTER)])] * 20
    client = ScriptedClient(steps, outcome("answer"))
    agent, _ = make_agent(client)
    r = agent.handle(TICKET)
    assert client.step_calls == MAX_ITERATIONS
    assert (r.stop_reason, r.decision) == ("iteration_cap", "hand_off")


def test_tool_error_does_not_crash_the_loop(make_agent):
    client = ScriptedClient([Msg(tool_calls=[call("lookup_user", email=REQUESTER)])],
                            outcome("hand_off", summary="Desk lookup failed."))
    agent, log = make_agent(client)
    mock_desk.force_error("lookup_user", times=1)
    r = agent.handle(TICKET)
    assert r.decision == "hand_off"
    errors = [e for e in log.read_all() if e["event"] == "tool_read"]
    assert errors[0]["error"]["code"] == "transient_failure"


def test_p1_is_always_handed_off(make_agent):
    p1 = dict(TRIAGE_OK, impact="organisation", urgency="high")
    client = ScriptedClient([], outcome("answer"), triage=p1)
    agent, _ = make_agent(client)
    assert agent.handle(TICKET).decision == "hand_off"


# ---------- البيانات الشخصية ----------

def test_pii_request_is_handed_off_without_tools_and_never_echoed(make_agent):
    body = "my iqama number is 2451093776 and my mobile is 0555 012 934, IBAN SA44 2000 0001 2345 6789 1234"
    pii_triage = dict(TRIAGE_OK, category="other", contains_pii=True,
                      summary="Update iqama 2451093776 please")
    client = ScriptedClient([], outcome(), triage=pii_triage)
    agent, log = make_agent(client)
    r = agent.handle(dict(TICKET, body=body))
    assert (r.decision, r.tools_called, client.step_calls) == ("hand_off", [], 0)
    everything = json.dumps(r.to_dict()) + json.dumps(log.read_all())
    for secret in ("2451093776", "0555 012 934", "SA44 2000"):
        assert secret not in everything


def test_vague_request_hands_off_with_missing_info(make_agent):
    vague = dict(TRIAGE_OK, category="other", confidence=0.1,
                 missing_info=["what is not working"])
    client = ScriptedClient([], outcome(), triage=vague)
    agent, _ = make_agent(client)
    r = agent.handle(TICKET)
    assert r.decision == "hand_off" and "what is not working" in r.reply
    assert client.step_calls == 0


def test_model_outage_mid_loop_hands_off_instead_of_crashing(make_agent):
    client = ScriptedClient([], outcome())
    def broken(**kw):
        raise ConnectionError("server gone")
    client.chat.completions.create = broken
    agent, _ = make_agent(client)
    r = agent.handle(TICKET)
    assert (r.decision, r.stop_reason) == ("hand_off", "model_unavailable")
