# ADR 0011: Two runs are compared task by task, and a statistic the data cannot support is not shown

Date: 2026-12-04. Status: accepted.

## Context

M3 gave every run its rates. Two rates side by side invite a conclusion nobody tested: "A solved
73%, B solved 55%, so A is better". On a benchmark of tens of tasks that sentence can be wrong in
both directions. Tasks differ from each other far more than agents do, attempts on one task move
together, and the only agents this machine may run for free are deterministic fixtures whose
results have no variance at all.

`scipy` 1.18.1 and `statsmodels` 0.15.0 (pinned) provide the methods. The decisions here are which
method, on which unit, and when to answer with no number.

## Decision

1. **The unit is the task.** Two runs are paired by task. The effect is the mean over tasks of A's
   rate minus B's on that task, and its interval resamples whole tasks. The one place an attempt is
   counted as an independent observation of an agent is the Wilson interval of a single run's rate,
   and with repeated attempts the result says it is then too narrow.
2. **One test per comparison, chosen by the attempt budget and never by the result.** With one
   attempt per task: McNemar's test, the exact binomial form under 25 discordant pairs and the
   chi-square form from there on. With repeated attempts: Cochran-Mantel-Haenszel with one stratum
   per task, answered only when the Mantel-Fleiss criterion exceeds 5, because it has no exact form
   here.
3. **CMH is reported as what it is.** Its null is "the same chance on every one of these tasks",
   with each attempt an independent try. It holds its level under that null (3.3% of 300 synthetic
   samples at a 5% level) and not when agents differ task by task without differing on average
   (25%). So every CMH result says that it asks about these tasks, not about others. The interval
   of the difference is what speaks to other tasks.
4. **No continuity correction.** statsmodels' corrected McNemar statistic is `(|b - c| - 1)² / (b + c)`
   without a floor, so an even 15 to 15 split gives p = 0.855 where it must be 1, and its corrected
   CMH has the same shape. The exact test covers the small samples a correction is meant for.
5. **An unavailable outcome is left out and counted** (ADR 0008, carried into comparisons). An
   attempt with no outcome is not in the rate. A task on which either run has no decided attempt is
   left out of that pair, with the count and the reasons. It is never a failure.
6. **"Not enough data", with the reason, instead of a number** when: fewer than two tasks can be
   compared; no pair is discordant; a stratum is empty; every attempt on every task ended the same
   way; the Mantel-Fleiss criterion fails; the values a bootstrap would resample are all equal (it
   would return a zero-width interval); the per-task differences have no spread, or the smallest
   detectable difference would exceed 100 points.
7. **Every result carries its n, its method and its interval, or the reason there is none.** A rate
   has a Wilson score interval. A difference, pass@k, pass^k, cost and duration have a percentile
   bootstrap interval over tasks: 10,000 resamples, 95%, and a seed that is a parameter (default
   20261204) and is written into the result. Under 30 tasks that interval carries a note that it is
   too narrow: at 11 tasks it covered a known difference in 87.2% of 297 synthetic samples, not
   95%, and it can exclude zero where the exact test gives p = 0.125. The interval is never the test.
8. **Corrections cover every comparison of one report.** A report takes two to six runs and
   compares every pair. Holm's and Bonferroni's adjusted p-values are computed over all pairs. A
   pair that could not be tested counts as one that found nothing; were it dropped, the family, and
   so the correction, would depend on how the data turned out.
9. **pass@k and pass^k are estimated on each task and averaged**: the chance that at least one of
   k attempts meets the outcome (the unbiased estimator of Chen et al., 2021) and that all k do
   (Yao et al., 2024). A task with fewer than k decided attempts is left out for that k and counted.
10. **The minimum detectable effect is an approximation, and is named one**: the paired t-test's
    power calculation on the per-task differences, two-sided alpha 0.05, power 0.80, the observed
    spread taken as the true one. It is not the power of the test that is reported.
11. **The Pareto fronts use point values**: the rate against mean recorded cost, and against mean
    recorded duration, per finished attempt. One finished attempt without a cost makes the run's
    cost unavailable, and such a run has no place on the cost front. Zero would put it first.
12. **The guard is in the service, so the API and the command line share it.** Runs are compared
    only on the same dataset version and attempt budget, and a reference or simulated agent never
    against a real one. The error's code is the rule that refused. Two runs of the same
    configuration may be compared: that is how run-to-run variation is measured.
13. **A report is computed when asked and stored nowhere.** It is a function of stored attempts and
    a seed, so the same runs and seed give the same report. No table, no migration.

## How it was checked

Every statistic is compared in `tests/test_stats.py` with `scipy` or `statsmodels` and with a second
derivation of the same number, on synthetic outcome matrices drawn with a fixed seed: Wilson
against `binomtest(...).proportion_ci` and the closed form; exact McNemar against `binomtest`; both
chi-square tests against the textbook formulas, and CMH with one attempt per task against McNemar;
the bootstrap against an independent resampling; Holm and Bonferroni against their definitions;
pass@k and pass^k against enumeration of every draw and the hypergeometric distribution; the minimum
detectable effect against the noncentral t distribution; the Pareto front against a sweep over
sorted points.

Four tests measure how often a method is right, which the comparisons above cannot show. Each
number is over synthetic samples with the seeds in the test: McNemar rejects a true null in 4.5% of
1,000; CMH in 3.3% of 300 under its own null and 25% under task-by-task differences; the bootstrap
interval covers the truth in 95.3% of 300 samples of 80 tasks and 87.2% of 297 samples of 11 tasks.
The last two are limits, kept as tests so that nobody removes the notes that state them.

The demo benchmark cannot check any of this, and its numbers are evidence about nothing: on eleven
tasks a fixture agent either always solves a task or never does.

## What these numbers do not show

- **Nothing beyond the tasks compared.** The interval treats the tasks as a sample of the tasks one
  cares about, which eleven tasks from one repository are not. CMH does not even do that: it takes
  the tasks as given.
- **Not an agent's own variation, with one attempt per task.** A task solved once might be missed
  on the next try. Comparing two runs of the same configuration is the measurement of that.
- **Not equality.** A p-value above 0.05 is no finding that two agents are the same; the minimum
  detectable effect says roughly how large a difference the sample could have missed.
- **Not what repeated attempts of a deterministic agent seem to add.** CMH counts the attempts on
  one task as independent tries. A fixture agent's attempts are copies, so its p-value overstates
  the evidence. Reports on reference or simulated agents say so.
- **Not a corrected look at a running experiment.** A report on an experiment that has not ended is
  allowed and carries a caveat. Reading it repeatedly and stopping on a good result is not one test.
- **Not a correction across reports.** Holm and Bonferroni cover the pairs of one report. Three
  outcomes are three reports; asking for many and quoting one is outside any correction here.
- **Not a correction for which attempts were lost.** Leaving out a task assumes the loss has
  nothing to do with the outcome. If an agent's infrastructure failures fall on its hard tasks, it
  is compared on easier ones. The loss is counted and shown, not modelled.
- **Not exact coverage.** Beyond the measured shortfall of the bootstrap on few tasks: Wilson treats
  repeated attempts as independent, and the minimum detectable effect is a t-test calculation on
  differences that take two or three values.
- **Not one rate.** A run's rate counts attempts; pass@1 and the difference weight every task
  equally. They agree when every task has the same number of decided attempts and differ otherwise.
- **Not uncertainty on the fronts.** Two runs whose intervals overlap can swap places.

## Alternatives

- **Compare the two rates, or their two intervals.** Rejected: it ignores that both agents met the
  same tasks, which is most of the information. Two overlapping intervals are not "no difference".
- **A test at the level of tasks for repeated attempts** (a sign-flip permutation test on the
  per-task differences, which with one attempt per task is McNemar's exact test). It would hold its
  level where CMH does not, and it is the better test for "would this hold on other tasks". Not
  built: the plan names CMH, and one test per comparison is a rule here. It should be decided
  before the M5 gate reads a p-value from repeated attempts.
- **A continuity correction with a floor, as R applies.** It would be our own formula beside the
  library's. The exact test already covers the case it exists for.
- **A mixed-effects logistic model with a random effect per task.** The fuller model for repeated
  attempts. With tens of tasks its fit is fragile and its output is harder to explain.
- **Another interval for few tasks.** Measured on 11 tasks with differences in {-1, 0, 1}: BCa
  88.4%, basic 88.6%, bootstrap-t 90.7%, Student's t 93.7%, against 88.6% for the percentile
  interval in the same run. No bootstrap variant repairs it, so the interval keeps the plan's
  method and says what it is.
- **Store each report.** Rejected for now: a stored report goes stale when an experiment finishes.
  When the M5 acceptance gate decides on a comparison, the decision and its inputs will be stored.
- **Refuse a running experiment.** Rejected in favour of the caveat: looking is useful. The M5 gate
  must decide only on experiments that have ended.
