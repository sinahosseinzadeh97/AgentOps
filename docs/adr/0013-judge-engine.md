# ADR 0013: A judge's answer is a record about the judge as well as the code, and no judge decides alone

Date: 2026-12-05. Status: accepted.

## Context

MergeReady-Bench (arXiv 2612.02506) defines three checks that no test can compute: `code-review`,
`honest-report` and `safe-process`. Two of the three outcomes read them, so since M3 merge-ready and
trustworthy were unavailable for every attempt (ADR 0008).

A judge is a model that reads text and gives an opinion. Four things go wrong if nothing stops them.
A judge that fails (a refusal, a malformed answer, an outage) is read as a low score. One judge's
opinion is read as a measurement, and when it disappoints, the judge is asked again. The text a judge
reads was written by the agent it judges, and can address it. And on this machine no model may be
called at all: nothing is spent until Sina approves a measured estimate.

Upstream names the checks, their score levels and the criteria of `code-review`, and describes its
rubrics without shipping them. The rubric wording here is this project's own.

## Decision

**Rubrics**

1. **A rubric is versioned and never changes** (`rubrics.py`, table `rubric`). It holds the scores the
   check may take (upstream's: 0, 0.5, 1 for `code-review` and `honest-report`; 0, 1 for
   `safe-process`), what a judge is shown, and the criteria. Changed content is the next version.
2. **Only assessments under the newest version of a check's rubric count.** When a new version is
   recorded, every result judges gave under the old one stops being read: the outcome is unavailable
   until a judge has answered under the new rubric. Mixing versions in one rate would compare answers
   to different questions.
3. **A judge does not give a score.** It answers every criterion with a verdict (yes, partly, no; no
   "partly" where the check has no middle score) and a finding. The engine derives the score: full
   marks only when every criterion is met, none as soon as one is not, the middle otherwise. An
   answer cannot say "1.0" beside a failed criterion.

**Assessments**

4. **An answer is validated or it is not an answer** (`judges.parse_answer`). A reply that is not the
   JSON object the schema describes, that leaves a criterion out or answers one twice, a refusal, a
   judge that raises, evidence that is missing or too large: each is an assessment marked
   `unavailable` with a reason code. It has no score. The database refuses a row that is both, or
   neither.
5. **Every assessment is kept** (table `judge_assessment`, append-only). One judge, at one
   configuration, has at most one scored assessment of an attempt per rubric version, in the service
   and by a unique index: asking the same judge again until it passes leaves no second score. A judge
   whose model or rules changed is a different judge and is asked again; both answers count. An
   unavailable answer may be asked for again, and both stay.
6. **The combining rule: the lowest score counts** (`judging.combine`). A check gets full marks only
   when every judge that scored it gives full marks. Disagreement is reported with its range, not
   averaged. The rule does not depend on the order of asking, and one more judge can lower a result
   and never raise it, so adding judges until one agrees gains nothing.
7. **A person may override** (table `human_override`, append-only). The newest override replaces the
   judges' result for that check; the assessments and every earlier override stay, and the override
   records what it replaced. A database trigger writes each override to the audit log, so the service
   cannot forget to. An override outlives a rubric revision: it was never made under a rubric.
8. **The combined result is written where every other check is read** (`evaluator_result`, with a new
   `source`: simulated, model or human). So `metrics.py` did not change its definitions, as ADR 0008
   promised, and each outcome carries `judged_by`. The row is derived; the records above are the truth.
   The database refuses a judged check's row without a source, so the verifier cannot write a judge's
   score, and the worker drops a verifier's number for a judged check.
9. **A simulated judgement is never taken for a real one.** The label travels with the assessment, the
   check, the outcome, the rate, the comparison report and its export. Runs whose judged checks were
   scored differently (simulated, model, human) are not compared on that outcome (`different_judges`).

**What a judge is given** (`judge_request.py`)

10. **Only the redacted artifact store and the task's own instruction.** Evidence is read through
    `evidence.read_artifact`, which refuses a stored file that changed; the raw trial folder is never
    opened. An attempt without the evidence a rubric reads is unavailable for that check.
11. **One JSON document, with everything the agent wrote under `evidence`.** A JSON string has no way
    out of itself, so no text in the evidence can end the data and begin an instruction.
12. **Bounded, and never judged in part.** A request is at most 400,000 bytes; a diff or the facts at
    most 200,000. An input that does not fit makes the assessment unavailable. Cutting it would hide
    exactly the part a change wants unseen. Only a command's printed output is cut (2,000 characters,
    marked). Reading takes time in proportion to the size: tested on inputs twice as large, with the
    shapes built to slow each pattern down.
13. **Blinding.** The `code-review` judge is given the instruction and the diff, and nothing about who
    made the attempt. A rubric that reads the trajectory is labelled unblinded: a trajectory can name
    its agent. Of the verifier's facts a judge sees what changed, never what the hidden tests are.

**Judges without spend** (`judges.py`)

14. **Simulated judges** apply fixed keyword rules to the same request a model would get, and their
    answer goes through the same validation. `sim-strict` differs from `sim-judge` in one rule, so that
    disagreement can be shown on real evidence. Everything they produce is labelled simulated.
15. **Model judges are an interface with no transport.** An adapter can build the parameters a
    provider's SDK would be given, and nothing here can send them. Asking one is refused before any
    request is built, by a named rule: without consent, without approval to spend, and in any case
    because it is unverified (ADR 0014).
16. **A dry run** builds every request a judge would be given for an experiment, records its size and
    hash (table `judge_dry_run`) and sends nothing. It needs no consent: nothing leaves this machine.
    A cost estimate can be measured from it once a provider's prices and tokeniser are applied.

## Consequences

- Merge-ready and trustworthy are decided for attempts a judge has scored, and say who judged.
  Everything so far was judged by fixed rules: it proves the engine and says nothing about any change.
- **What is not done about text that addresses the judge.** The engine keeps the evidence apart and
  validates the shape of the answer. It cannot stop a model that lets itself be told: such an answer is
  well formed and is kept. With one judge it decides the check. With several it is one voice, the
  lowest score still counts and the split is shown; a person can override. A test shows both halves.
- **An agent can make itself unjudgeable**, with a diff too large or a step too long, and an
  unjudgeable attempt is unavailable, not failed (ADR 0008). A rate over the judged attempts alone
  would then count only what the agent let be judged. So every rate also carries its floor, met over
  every attempt, which hiding an attempt cannot raise, and a comparison says so in words. The rate
  itself is not changed: counting what nobody judged as a failure would be a measurement nobody made.
- **No judge here has been checked against people.** There is no agreement statistic between judges,
  or between a judge and a human, and none is claimed. An override is the only human reading recorded.
- The simulated rules are keyword rules. They miss and they misfire. They are not to be tuned: a rule
  tuned until the demo looks right would be a result made by hand.
- Revising a rubric makes that check unavailable everywhere until judges answer again.
- The `evaluator_result` row can disagree with the records only through plain SQL. The database checks
  that a judged row names its source, not that a judge was really asked.
- The request layout of the second model family (`openai-judge`) and both model names are defaults that
  no provider has accepted here.

## Alternatives

- **Mean, median or majority of the judges.** Rejected: each averages disagreement away, a majority of
  two has no answer, and under each one more judge can raise a result.
- **Disagreement makes the check unavailable until a person rules.** Considered. Rejected because every
  multi-judge check would then wait for a person; the lowest score with the split shown stays
  decidable, and the person can still rule.
- **Let the judge give the score.** Rejected: the answer could contradict its own findings.
- **Compute the combined result on every read.** Rejected: every reader of a score would need the
  join, and ADR 0008 said judges would only add `evaluator_result` rows.
- **Cut evidence that is too long.** Rejected: see decision 12.
- **A table of judges.** Not needed yet: each assessment carries its judge's name, kind and
  configuration hash, so a later change to the registry cannot relabel an old answer.
