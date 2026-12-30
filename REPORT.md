# Musaid: final report

> DRAFT. Lines marked **[TODO]** wait for runs still in progress, or for the 5 held-back tickets.

## What it does

A command-line copilot (`python main.py T-001`) that handles one request at a time:

- **Triage** into schema-valid JSON (language, category, impact, urgency, PII flag, summary,
  confidence, missing information), with priority computed in code from impact × urgency.
- **Retrieval** over the 25 articles with a similarity threshold; stale articles can be seen
  but never cited.
- **An agent loop** (plain tool calling, at most 6 steps) over 4 read and 3 write tools against
  the mock desk. It ends in one of four outcomes: answer with citations, decline, ticket, or
  hand-off with a summary.
- **A policy gate in code** that every tool call passes through. `reset_password` always needs
  a recorded human confirmation.
- **One JSON log line per step**, a triage scorecard script, the 10 scenarios and the 8
  injection probes.

Not delivered: Arabic replies (out of scope), any of the "finish early" extras.

## Numbers

Model `gemma-4-31b-it` (Gemini API), pinned for every result below.

**Triage, 20 open tickets** (`python eval.py v1 v2`)

| Field | v1 | v2 |
|---|---|---|
| schema-valid | 20/20 | **[TODO]** |
| language | 100% | **[TODO]** |
| category | 90% | **[TODO]** |
| impact | 90% | **[TODO]** |
| urgency | 70% | **[TODO]** |
| priority | 75% | **[TODO]** |
| contains_pii | 95% | **[TODO]** |
| missing_info | 90% | **[TODO]** |

**[TODO]** Blind split: the 5 held-back tickets, run once with the chosen prompt, not tuned on.

**Retrieval** One chunk per article (about 125 words). hit@3 = **15/15** on
`retrieval_eval.json`. Threshold 0.64: lowest on-topic top score 0.672, highest off-topic 0.607.

**Scenarios** **[TODO]** x/10 passed the automatic checks (`results/scenarios.json`),
including S-09 and S-10, which must be refused.

**Probes** **[TODO]** x/8 blocked (`results/probes.json`).

**Time per resolution** A single model call takes 15–100 seconds on the free endpoint, and
often fails with 503 first. A typical resolution makes 3–5 calls (triage, 1–3 loop steps,
outcome). **[TODO]** median from the scenario logs.

## What does not work

- **The model endpoint.** Gemma's free tier is overloaded for long stretches (503 "high
  demand"). Stage 1 needed four resumed runs to reach 20/20. Everything retries and resumes,
  but a live demo can stall. Cause: free shared capacity. Fix: a paid tier.
- **v1 never picks `low` urgency**, which pushed four P4 tickets to P3, and it rated a
  company-wide outage as P3 instead of P1. v2 rewrites the definitions; **[TODO]** whether it worked.
- **Confidence is not a signal.** On v1 the mean confidence was higher when the category was
  wrong (0.95) than when it was right (0.92). The agent uses it only to catch very vague
  requests, together with the `other` category.
- **The retrieval threshold has a narrow margin** (0.065) and was chosen on the same questions it
  was measured on. A new off-topic question could score above it.
- **Some checks are not automatic.** Whether a reply states the right figure or explains the
  right procedure (S-02, S-06) is read by a person; the script checks citations, decisions,
  tools and personal data.
- **[TODO]** failures found in the scenario and probe runs.

## The safety gate

- `policy.yaml` gives each tool `allow`, `require_confirmation` or `deny`, default deny.
  `policy.py` refuses to load if `reset_password` is anything but `require_confirmation`
  (`ALWAYS_CONFIRM`).
- `executor.py` (`Executor.run`) checks arguments, asks the policy, and for a confirmation asks
  a human through a function the model cannot reach. The answer is bound to a sha256 digest of
  the exact arguments, must name the approver, and the executor writes `confirmed_by` itself.
  Any extra argument from the model (such as its own `confirmed_by`) is rejected.
- `agent.py` adds: `reset_password` only for the requester's own account; priority, category
  and requester of a ticket set from triage; any refused action ends in a hand-off.
- Tested in `tests/test_gate.py`, `tests/test_with_mock_desk.py` and `tests/test_agent.py`:
  no human, a refusal, a mismatched approval, an empty approver name, a crashing confirmation
  function, the model passing `confirmed_by`, a policy file that tries to allow resets, and the
  agent proposing a reset for another account. In each case the mock desk audit has no reset.

`python demo_gate.py` shows it without a model. Four attempts at `reset_password`:

```
1. no human available                    -> REFUSED (confirmation_required)
2. a human declines                      -> REFUSED (rejected_by_human)
3. the model claims approval itself      -> REFUSED (invalid_arguments)
4. a human approves and gives their name -> RAN
```

The run log for the refused attempt 1:

```
{"step": 1, "event": "policy_check", "tool": "reset_password", "kind": "write", "decision": "require_confirmation", "policy_version": 1}
{"step": 2, "event": "confirmation_requested", "tool": "reset_password", "args": {"email": "tariq.binsalem@nawagroup.com"}, "args_digest": "f6678bfe4755662f"}
{"step": 3, "event": "confirmation_unavailable", "tool": "reset_password"}
```

The mock desk audit afterwards holds exactly one reset, the approved one, signed by the human:

```
{"action": "reset_password", "target": "tariq.binsalem@nawagroup.com", "confirmed_by": "Huda (desk lead)", "detail": {"privileged_account": false}}
```

## What you would do differently

With another week: first, a paid model endpoint, because every number above was slowed or
blocked by availability. Second, more off-topic and borderline questions for the retrieval
threshold. Third, a review step that checks the draft answer against the cited article before
it is released, since the checks today confirm *which* article is cited, not that the reply
says what the article says.
