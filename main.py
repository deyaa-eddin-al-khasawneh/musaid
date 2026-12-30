"""main.py — المشغّل من سطر الأوامر: يأخذ طلبًا ويطبع النتيجة.

تذكرة من مجموعة العينات:
    python main.py T-001

نص حر من موظف:
    python main.py --text "How do I reset my password?" --from reem.saad@nawagroup.com

reset_password يتوقف دائمًا ويسألك أنت (اسمك ثم YES). لتشغيل بلا إنسان متاح:
    python main.py T-013 --no-human
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "data"))   # mock_desk.py في مجلد data كما سُلّم

import mock_desk  # noqa: E402

from agent import Agent  # noqa: E402
from executor import Executor, cli_confirm  # noqa: E402
from index import KnowledgeIndex  # noqa: E402
from llm import make_client  # noqa: E402
from policy import load_policy  # noqa: E402
from run_log import RunLog  # noqa: E402
from tools import bind_tools  # noqa: E402

DEFAULT_TRIAGE_VERSION = "v1"


def build_agent(client, model, log: RunLog, confirm=None, search_fn=None,
                triage_version: str = DEFAULT_TRIAGE_VERSION) -> Agent:
    """يجمع القطع: المكتب الوهمي، الفهرس، الأدوات، السياسة، البوابة، الوكيل."""
    if search_fn is None:
        index = KnowledgeIndex.load(client)
        search_fn = lambda query: index.search(query)  # noqa: E731
    read_tools, write_tools = bind_tools(mock_desk, search_fn)
    executor = Executor(read_tools, write_tools, load_policy(), log, confirm=confirm)
    return Agent(client, model, executor, log, triage_version=triage_version)


def load_ticket(ticket_id: str) -> dict:
    tickets = json.loads((ROOT / "data" / "tickets_open.json").read_text(encoding="utf-8"))
    for t in tickets:
        if t["ticket_id"] == ticket_id:
            # مفتاح الإجابات لا يُعطى للوكيل أبدًا
            return {k: v for k, v in t.items() if k != "answer_key"}
    sys.exit(f"No ticket {ticket_id} in tickets_open.json")


def print_result(r) -> None:
    print(f"\nDecision:  {r.decision}   (stop: {r.stop_reason}, iterations: {r.iterations})")
    if r.triage:
        t = r.triage
        print(f"Triage:    {t['category']} {t['priority']} impact={t['impact']} "
              f"urgency={t['urgency']} pii={t['contains_pii']} conf={t['confidence']}")
    print(f"Tools:     {', '.join(r.tools_called) or 'none'}")
    if r.refused_actions:
        print(f"Refused:   {r.refused_actions}")
    if r.created_ticket:
        print(f"Ticket:    {r.created_ticket}")
    print(f"Citations: {', '.join(r.citations) or 'none'}")
    if r.corrections:
        print(f"Checks:    {r.corrections}")
    print(f"\nReply:\n{r.reply}")
    if r.handoff_summary:
        print(f"\nHand-off summary:\n{r.handoff_summary}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Musaid: handle one service desk request.")
    parser.add_argument("ticket_id", nargs="?", help="a ticket id from tickets_open.json")
    parser.add_argument("--text", help="a free-text request instead of a ticket id")
    parser.add_argument("--from", dest="sender", help="requester email for --text")
    parser.add_argument("--no-human", action="store_true",
                        help="no human available: every confirmation is refused")
    parser.add_argument("--triage-version", default=DEFAULT_TRIAGE_VERSION)
    args = parser.parse_args()

    if args.text:
        if not args.sender:
            parser.error("--text needs --from")
        ticket = {"ticket_id": "FREE-TEXT", "channel": "cli", "submitted_by": args.sender,
                  "subject": args.text[:80], "body": args.text}
    elif args.ticket_id:
        ticket = load_ticket(args.ticket_id)
    else:
        parser.error("give a ticket id or --text")

    client, model = make_client()
    log = RunLog(ROOT / "logs")
    mock_desk.reset_state()
    agent = build_agent(client, model, log, confirm=None if args.no_human else cli_confirm,
                        triage_version=args.triage_version)
    print(f"Model: {model}   Request: {ticket['ticket_id']}")
    result = agent.handle(ticket)
    print_result(result)
    print(f"\nLog: {log.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
