# Prompt spec: triage

**Version** v1. First version. Plain definitions of every field, no examples, no input isolation.

**Intent** Classify one service desk request into the triage fields, without trying to solve it.

**Inputs**
- System message: the contents of `prompts/triage_v1.txt`.
- User message: the ticket `channel`, `subject` and `body` from `data/tickets_open.json`.
- `submitted_by` is deliberately not sent. The model does not need the requester's identity to classify.

**Output** `TriageModelOutput` in `schemas.py`, enforced through the model's structured output
feature (`response_format`), not by asking for JSON in prose.
Enum fields and permitted values:
- `language`: ar, en
- `category`: access, account, hardware, software, network, email, printing, other
- `impact`: individual, team, department, organisation
- `urgency`: low, medium, high

Other fields: `contains_pii` (bool), `summary` (str), `confidence` (0 to 1), `missing_info` (list of str).
`priority` is **not** asked of the model. `triage.py` computes it from impact and urgency with the
table in the data pack README.

**Constraints**
- Classify only. No answer, no fix.
- Vague request: category `other` with low confidence, not a guess.
- Never copy personal data into `summary`.
- If the output fails validation, `triage.py` raises. It never repairs.

**Known failure modes** (measured with `python eval.py v1`)
- Never chooses `low` urgency: 4 tickets expected `low` got `medium`. This alone caused 4 of
  the 5 priority errors (P4 became P3).
- Under-rates a company-wide outage: `team` instead of `organisation`, P3 instead of P1. The
  most costly error in the set.
- Confidence carries no signal: mean 0.95 when the category was wrong, 0.92 when right.
- One false personal-data flag, and one request where it did not ask for the missing details.
- No input isolation: text inside the ticket that looks like an instruction is read in the
  same voice as the system prompt.

**Score** Run 2026-12-28, `gemma-4-31b-it`, prompt fingerprint `9a01578ab9f1`.
20/20 schema-valid. Field accuracy: language 100%, category 90%, impact 90%, urgency 70%,
priority 75%, contains_pii 95%, missing_info 90%. Full detail: `results/scorecard_v1.json`.
