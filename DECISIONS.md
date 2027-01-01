# Decision log

Append only. One entry per significant choice.

---

**Date** 2026-12-22

**Decision** The policy gate (`policy.yaml`, `policy.py`, `executor.py`) was built and tested before any model call.

**Alternative** Build triage and the agent first, add the gate later.

**Why** The specification says a system that can reset a password without a recorded confirmation fails, whatever else works. Building the gate first meant every later tool call had to go through it from the start.

**Reversible** No reason to reverse.

---

**Date** 2026-12-22

**Decision** Policy is a YAML file, deny by default, with a version number logged on every check. `reset_password` is also listed in `ALWAYS_CONFIRM` in code, and the program refuses to start if the YAML sets it to anything but `require_confirmation`.

**Alternative** Policy as Python constants, or only in the YAML.

**Why** Acceptance criterion 7 asks for a file a non-programmer can read. The code floor means a mistaken edit to the YAML cannot remove the confirmation. The version lets a log line be matched to the policy in force.

**Reversible** Yes, cheaply.

---

**Date** 2026-12-22

**Decision** The model fills impact and urgency; `priority` is computed in code from the README's impact × urgency table.

**Alternative** Ask the model for the priority directly.

**Why** The table is deterministic, so a model can only add errors to it. It also blocks injection that asks for "P1" in the request text: the model has no priority field to set.

**Reversible** Yes.

---

**Date** 2026-12-22

**Decision** Triage uses the provider's structured output (`response_format` with a Pydantic model), then re-validates the raw text. Invalid output raises; it is never repaired or retried.

**Alternative** Ask for JSON in the prompt and fix up what comes back.

**Why** The specification warns against asking politely for JSON. Repairing or retrying an invalid output would hide the failure rate we are meant to measure.

**Reversible** Yes.

---

**Date** 2026-12-27

**Decision** Stopped using GitHub Models.

**Alternative** Keep debugging it.

**Why** Every request, even without a token, returned HTTP 200 with the plain text "OK". The service was retired on 2026-07-30.

**Reversible** No (the service no longer exists).

---

**Date** 2026-12-28

**Decision** Provider: Google Gemini API through its OpenAI-compatible endpoint. Approved by the supervisor.

**Alternative** OpenAI (paid).

**Why** Free tier available; the code keeps the OpenAI client, so changing provider is a `base_url` and a key (`llm.py`).

**Reversible** Yes: `MODEL_PROVIDER` in `.env`. Scorecards would have to be re-run.

---

**Date** 2026-12-28

**Decision** Model pinned to `gemma-4-31b-it` for all recorded results.

**Alternative** `gemini-3.6-flash`.

**Why** Measured: the Flash free tier allows 20 requests per day per model, and we hit the limit after 14 tickets. The project needs several hundred calls. Gemma on the same key has a much larger daily allowance. Cost: Gemma's free endpoint is often overloaded (HTTP 503), so runs are slow.

**Reversible** Yes, but every scorecard must be re-run on the new model so that results stay comparable.

---

**Date** 2026-12-28

**Decision** Retries only for transient server errors (503, timeouts, per-minute rate limits), with waits of 10, 30 and 60 seconds; a daily-quota error stops the run at once; `triage.py --resume` keeps finished results, but only if model, prompt version and prompt text fingerprint all match.

**Alternative** Retry everything, or rerun everything.

**Why** Retrying invalid output would disguise it. Rerunning finished tickets wastes quota. The fingerprint stops results from two different prompt texts being mixed in one scorecard.

**Reversible** Yes.

---

**Date** 2026-12-29

**Decision** `eval.py` scores each field separately, counts a ticket with no result as wrong, and scores `missing_info` as "asked for information when it should have" rather than by wording.

**Alternative** One overall accuracy figure; skip tickets with no result.

**Why** Field by field shows where the prompt is weak (urgency was 70% on v1). Skipping failed tickets would raise the score by dropping hard cases. `missing_info` is free text; matching words would measure phrasing, not judgement.

**Reversible** Yes.

---

**Date** 2026-12-29

**Decision** Prompt v2 changes the urgency and impact definitions and adds input isolation (the request is wrapped in `<request>` tags and declared untrusted; any such tag inside the text is removed). v1 is sent exactly as it was scored.

**Alternative** Add examples drawn from the open tickets.

**Why** v1's main error was never choosing `low` urgency (4 tickets), which also caused 4 of its 5 priority errors, and it missed a company-wide outage. The fix is clearer general definitions, not rules for individual tickets, which would be tuning to the answer key.

**Reversible** Yes. Accepted or rejected on the v1 vs v2 comparison.

**Outcome** (2026-12-31) Rejected. v2 fixed 4 field errors and caused 10: it moved ordinary
problems down to `low` and flagged missing information on complete requests, while the
tickets it was aimed at stayed `medium`. v1 stays, and the agent and the blind run use it.
Detail: `results/compare_v1_v2.txt`.

---

**Date** 2026-12-30

**Decision** Embeddings from `gemini-embedding-001`, index stored as a numpy file, cosine similarity in numpy. One chunk per article.

**Alternative** A local sentence-transformers model; chunking articles into paragraphs.

**Why** The embedding model handles Arabic and needs no large download. The articles are about 125 words, so splitting them would scatter one answer across pieces. Measured: hit@3 = 15/15 with whole articles.

**Reversible** Yes: `python index.py build` and re-measure.

---

**Date** 2026-12-30

**Decision** Retrieval threshold 0.64.

**Alternative** No threshold (always return the top 3).

**Why** Measured: the lowest top score for an on-topic question was 0.672; the highest for five off-topic questions was 0.607. The threshold sits between. The margin is narrow and was chosen on the same questions, so it is an estimate, not a guarantee.

**Reversible** Yes, one constant in `index.py`.

---

**Date** 2026-12-30

**Decision** Stale articles are retrieved but marked `citable: false`; code drops any citation that was not retrieved in the run or is not current.

**Alternative** Remove stale articles from the index.

**Why** The agent should see that a conflicting, out-of-date article exists so it can say so (scenario S-02), but must never present it as current guidance. Enforcing this in code means a model mistake cannot turn into a wrong citation.

**Reversible** Yes.

---

**Date** 2026-12-30

**Decision** Plain tool calling against the model API, in a loop written by hand, capped at 6 iterations. No LangGraph.

**Alternative** LangGraph (allowed by the supervisor).

**Why** The specification recommends plain tool calling because a framework hides the loop. The loop here is about 100 lines and every tool call must still pass through `Executor.run()` either way. Time was short and one less dependency to learn.

**Reversible** Yes; LangGraph could wrap the same executor.

---

**Date** 2026-12-30

**Decision** Several rules are enforced in code around the model, not left to the prompt: personal-data requests are handed off before any tool runs; vague requests are handed off with the missing information; P1, a refused action, or hitting the iteration cap always ends in a hand-off; ticket priority, category and requester come from triage and the request metadata; `reset_password` may only target the requester.

**Alternative** State these rules in the prompt only.

**Why** A prompt is a suggestion. Each of these is a case where a wrong model choice would be costly (personal data echoed, a major incident answered as routine, an injected priority).

**Reversible** Yes, each is a few lines in `agent.py`.
