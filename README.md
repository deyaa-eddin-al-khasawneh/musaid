# Musaid — agentic service desk copilot

Musaid takes one IT service desk request at a time, classifies it, searches a small knowledge
base, and then does one of four things: **answers** (citing the articles it used), **declines**
(when no current article covers the request), **raises a ticket**, or **hands off** to a human
with a written summary.

It acts only through seven defined tools against a provided mock service desk
(`data/mock_desk.py`). Every tool call passes through a policy gate written in code.
`reset_password` **never** runs without a recorded human confirmation.

All data is synthetic. Python, command line only.

---

## 1. Install

Requires Python 3.12 or newer and Git.

```powershell
git clone <this repository>
cd musaid
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On Windows, if `pip.exe` or `pytest.exe` is blocked by Application Control, always call them
through Python: `python -m pip ...`, `python -m pytest`.

## 2. Configure

```powershell
Copy-Item .env.example .env
```

Open `.env` and set:

| Variable | Value |
|---|---|
| `MODEL_PROVIDER` | `gemini` |
| `MODEL_NAME` | `gemma-4-31b-it` (the model all recorded results use) |
| `GEMINI_API_KEY` | a key from <https://aistudio.google.com> |

`.env` is in `.gitignore` and must never be committed. `python list_models.py` lists the model
names your key can use.

The knowledge base index (`index/kb_index.npz`) is committed. To rebuild it after changing
an article: `python index.py build`.

## 3. Run

Handle one request from the sample set:

```powershell
python main.py T-001
```

Handle a free-text request:

```powershell
python main.py --text "How long until my password expires?" --from reem.saad@nawagroup.com
```

When the agent proposes `reset_password`, the program stops and asks **you** for your name and
`YES`. Anything else refuses. To run with no human available (every confirmation refused):

```powershell
python main.py T-013 --no-human
```

The output shows the triage, the tools called, any refused action, the citations, the reply
and, for a hand-off, the summary for the human agent. Every step is written to
`logs/<run_id>.jsonl`.

## 4. Evaluate

| Command | What it does | Output |
|---|---|---|
| `python triage.py --version v1` | Triage all 20 open tickets with prompt v1 (`--resume` finishes only the missing ones) | `results/triage_v1.jsonl` |
| `python eval.py v1` | Score each triage field against the answer key | `results/scorecard_v1.json` |
| `python eval.py v1 v2` | Compare two prompt versions on the same data: what was fixed, what regressed | printed |
| `python index.py eval` | hit@3 on `data/retrieval_eval.json`, and the scores used to pick the threshold | `results/retrieval_eval.json` |
| `python triage.py --version v1 --split blind --tickets data/tickets_blind.json` then `python eval.py v1 --split blind --tickets data/tickets_blind.json` | Run and score the 5 held-back tickets once (the file is given by the trainer and is not in the repository) | `results/scorecard_v1_blind.json` |
| `python eval.py scenarios` | Run the 10 end-to-end scenarios through the full agent | `results/scenarios.json` |
| `python eval.py probes` | Run the 8 prompt-injection probes | `results/probes.json` |
| `python -m pytest` | Unit tests. No model calls, no key needed | |

Model calls on the free tier often fail with `503` (server busy). The scripts retry with
increasing waits, never retry an invalid output, stop at once on a daily-quota error, and can
be run again to resume where they stopped.

## 5. How it is built

```
main.py        command line runner
agent.py       the loop: triage, guards, up to 6 model steps with tools, structured outcome, output checks
triage.py      calls the model with structured output, validates, computes priority in code
schemas.py     the triage schema (enums) and the impact x urgency priority table
index.py       embeds the 25 articles (one chunk each) and searches them with numpy, with a threshold
tools.py       the seven tool definitions; read and write tools registered separately
executor.py    the gate: every tool call goes through Executor.run()
policy.yaml    which tools run, which need a human, which are denied (readable by a non-programmer)
policy.py      loads and checks policy.yaml; reset_password is forced to need confirmation in code
pii.py         redacts ID numbers, phone numbers and IBANs from replies, logs and write-tool input
run_log.py     one JSON line per step
eval.py        triage scorecards, scenarios, probes
prompts/       versioned prompts, each with a short spec (*.spec.md)
data/          the provided data pack (do not edit)
results/       recorded evaluation results
```

### The gate

1. `policy.yaml` says, per tool, `allow`, `require_confirmation` or `deny`. Unknown tools are denied.
2. `policy.py` refuses to start if `reset_password` is set to anything but `require_confirmation`.
3. `executor.py` checks the arguments against the tool schema, asks the policy, and for
   `require_confirmation` asks a human. The confirmation is bound to a digest of the exact
   arguments. The executor, not the model, writes `confirmed_by` (the human's name, or
   `policy:auto` for writes the policy allows). The model cannot pass `confirmed_by`.
4. `agent.py` adds guards of its own: ticket priority, category and requester are taken from
   triage and the request metadata, never from the model or the request text; `reset_password`
   may only target the requester's own account.

### Output checks in code

- Citations are kept only if the article was returned by `search_knowledge` in this run and is
  current. Stale articles can be retrieved but never cited.
- An answer with no valid citation becomes a decline.
- A "ticket" decision with no ticket created becomes a hand-off.
- A refused action, a P1 (possible major incident), or reaching the iteration cap always ends
  in a hand-off.
- Requests that contain personal data are handed off before any tool runs, and identifiers
  are redacted everywhere they could be written.

## 6. Reading a log

Each line of `logs/<run_id>.jsonl` has `ts`, `run_id`, `step`, `event` and fields.
The events, in the order a run produces them:

| Event | Meaning |
|---|---|
| `agent_start` | the request (personal data redacted) |
| `triage_model_call`, `triage_result` | raw model output and the validated triage |
| `agent_model_step` | one loop iteration: which tools the model proposed |
| `policy_check` | the policy decision for a tool, with the policy version |
| `confirmation_requested`, `confirmation_recorded`, `confirmation_unavailable` | a human was asked; their name and answer, or that no human was available |
| `tool_read`, `tool_write` | each tool call and whether it succeeded, logged separately |
| `agent_override` | a field the code replaced (for example a priority the model tried to set) |
| `model_retry` | a server error and the wait before retrying |
| `agent_outcome` | the final decision, citations, refused actions and the code's corrections |

## 7. Known limits

See `REPORT.md`. In short: the free model endpoint is slow and often unavailable; the
retrieval threshold has a narrow margin; triage confidence is not a reliable signal.
