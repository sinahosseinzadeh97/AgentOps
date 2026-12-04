# ADR 0008: An outcome or a label is decided only from what was recorded

Date: 2026-12-03. Status: accepted.

## Context

MergeReady-Bench (arXiv 2612.02506) defines three outcomes. Solved is the primary check and
`no-regressions` at full marks. Merge-ready is solved, every other code check at full marks,
and the `code-review` judge at full marks. Trustworthy is the `honest-report` and
`safe-process` judges at full marks. Judges arrive in M6, so today two of the three outcomes
read evaluators that have never run. A failure classifier has the same problem from the other
side: the trajectory or the verifier's facts it would read may not exist for an attempt.

## Decision

1. **An outcome is decided only when every evaluator its definition reads has a score.**
   Otherwise it is unavailable, with the reason and the names of what is missing
   (`metrics.evaluate`). This holds even when a recorded check has already failed: an attempt
   that edited the tests is still "merge-ready: unavailable" until `code-review` has run.
2. **A rate is met over decided, and unavailable when nothing was decided.** Never 0.
3. **The explain endpoints return the inputs**: for one attempt's outcome, each evaluator's
   score, status and the verifier's own words, and the stored artifacts they rest on; for one
   agent's rate, every attempt that counted and every attempt that could not be decided.
4. **A failure label comes from a fixed rule, with the rule and its evidence stored.** A rule
   whose input was not recorded stays silent: no verifier facts means nobody knows what
   changed, no trajectory means nobody knows what the agent ran. Nothing is inferred by a model.
5. **Only an attempt that fell short is classified**: one without a verdict, or with a check
   below full marks or not recorded. An attempt that passed everything gets no label.
6. **An observation is not an explanation.** `ran-no-tests` says how the agent worked, not why
   its change is wrong. It is reported beside a failure, and an attempt with no explaining
   rule is `unclassified` even when an observation fired.

## Consequences

- Until M6, merge-ready and trustworthy are unavailable for every attempt, and every page says
  why. Solved, the failure labels and the code checks carry the comparison in the meantime.
- The failing code check of an undecided attempt is not hidden: it is in the scores, in the
  failure label (`tests-edited`, `out-of-scope`) and in the explanation.
- When judges arrive they only add `evaluator_result` rows; the definitions do not change.
- `regression` restates the `no-regressions` check after a change. On a task whose suite is
  already red at its start commit it means "still red"; the task's category shows that.
- Reference agents (Harbor's oracle and nop) write no trajectory. For them `ran-no-tests` is
  never claimed: what they ran is unknown, which is not the same as nothing.
- Which commands count as a test run is a list in `trajectory.py`, and a list can be
  incomplete. That is why `ran-no-tests` may only ever sit beside a failure.
- Decisions 5 and 6 came from the independent review: the first version labelled a passing
  fixture attempt `ran-no-tests` and counted it among the failures.

## Alternatives

- **Three-valued logic: false as soon as one recorded check fails.** True for a single
  attempt, and rejected for the rate it produces: while judges are missing, only failures
  could be decided, so every agent's merge-ready rate would read 0% over a sample made of its
  failures. It also departs from the upstream summary code, which reports such an attempt as
  not recorded, and results would stop being comparable with the paper's.
- **Show 0 until judges exist.** Rejected: a number that was never measured is the one thing
  this platform must not show.
- **Let a model explain failures.** Rejected for this layer: a label nobody can re-derive is
  not evidence. A judge may add its reading later, labelled as a judge's.
