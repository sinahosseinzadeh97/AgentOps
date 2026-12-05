# Implementation status

Last updated 2026-12-05, after M5 and its independent review.

**Status words.** *Implemented*: the code exists. *Tested*: an automated check
ran in this repository and passed. *Externally verified*: confirmed against a
real third party, such as a paid agent run. *Blocked*: cannot proceed, with the
reason. *Planned*: not started.

## What the checks say today

| Command | Result on 2026-12-05 |
|---|---|
| `make test` | 761 passed (the 646 of M4 and 115 new for M5: 94 in `test_gate.py`, `test_optimization.py`, `test_bundles.py` and `test_api_optimization.py`, 21 added to `test_stats.py`, `test_comparison.py` and `test_units.py`) |
| `make e2e` | 11 passed in 563 s, on real containers (the 9 earlier and 2 new: one optimization loop, and the limits) |
| `uv run pytest -m docker tests/test_e2e_optimization.py` | the M5 acceptance test on real containers, 2 passed: part of `make e2e` above. A first candidate accepted (0 of 7 to 6 of 7 solved, exact p = 0.03125); a second rejected although it solved 7 of 7, because `tests-untouched` fell from 1 to 0 on `ledgerly--tax-rounding-half-up`; 0 attempts on held-out tasks before the acceptance and 4 after it; a rollback; the iteration limit, the attempt budget and the cost budget each refusing |
| `uv run ruff check src tests migrations harbor_ext` | clean; `ruff format --check` clean (80 files) |
| `cd web && npm run lint && npm run build` | clean; 106 kB JavaScript and 6 kB CSS gzipped |
| The Optimization Lab, driven in a browser against the real API and a real worker (session `m5-demo` on `demo` v2, simulated agent, 2 iterations, 25 trials) | the baseline ran (0 of 7); candidate 1 was proposed, approved, evaluated (6 of 7) and accepted by the gate, and its held-out trials ran after that (4 of 4, look 1); candidate 2 (7 of 7) was rejected with `tests-untouched regressed on ledgerly--tax-rounding-half-up`; candidate 3 was approved and could not be queued (`iteration limit`); the baseline was restored as champion with a reason; one instruction file was opened and shown as text. No console error. Not clicked: "Turn down" and "Open the experiment" |
| `uv run aes dataset verify --all` | not run again for M5 (datasets did not change). At M3: `demo` v2 verified |
| `uv run aes compare ...` and the Compare page | not run again for M5 by hand; the comparison tests pass, and a comparison with repeated attempts now carries the task-level test beside CMH |
| `make spikes` | not run again since M2: 25 passed, 0 failed, 1 known gap |
| `uv run aes tasks build demo --all --check-reproducible` | not run again since M2 (`make test` still checks the committed tasks against a fresh build): 11 tasks identical |
| `uv run aes tasks validate demo --all` | not run again since M2: 87 of 87 controls as expected |

**None of the numbers above is evidence about an agent.** The fixture and reference agents are
deterministic: on a task they always pass or always fail. The statistics were checked on
synthetic outcomes in the tests, never on these runs. The optimization loop ran a simulated agent
that does what its instruction file names: it proves the loop, the gate and the limits, and nothing
about a real agent.

## Areas

| Area | Status | Evidence |
|---|---|---|
| Demo repository with reproducible history | Tested | `demo/ledgerly/build.sh` twice gives the same commit ids; 17 commits, and the first two kept their ids when 15 were appended |
| Task builder: a task generated from a hand-written spec, reproducible in content | Tested | `tests/test_builder.py`; the committed tasks equal a fresh build |
| Leak refusals: fix or hidden test in the bundle's pack, start not before the fix, instruction naming the fix | Tested | `tests/test_builder.py`; a poisoned bundle fails a real image build (`tests/test_e2e_matrix.py`) |
| Validation adapter around upstream `check_task.py` and `controls.py`: per-run folder, timeout, cleanup by exact tag | Tested | `tests/test_validation.py`, including the real controls |
| Freeze gate: a dataset freezes only on tasks validated at their current digest | Tested | database trigger; `tests/test_datasets.py`, also through plain SQL |
| Demo benchmark: 11 tasks, 6 failure categories, 7 development and 4 held-out | Tested | `tests/test_benchmark.py`; `aes tasks validate` 87 of 87 controls |
| Fixture matrix: every task tells reference, alternative, wrong and regressing changes apart | Tested | `tests/test_e2e_matrix.py`: 55 trials through the worker and Harbor |
| Repository import, local and GitHub, read-only, nothing executed | Tested | `tests/test_repos.py` (hostile hooks, filters and configuration); one real GitHub import run by hand |
| Repository profile and fix-commit candidates | Tested | `tests/test_profile.py`, `tests/test_repos.py` |
| API and command line for repositories, tasks, datasets and the builder | Tested | `tests/test_api_library.py` |
| The API refuses foreign host names and writes from another site | Tested | `tests/test_api_library.py` |
| Repositories, Repository intelligence, Datasets and Builder views | Implemented, checked by hand | driven in a browser against the real API on 2026-12-03, including a rebuild; no automated browser test yet |
| Task acceptance rules: non-root agent in any spelling, no compose file, no symlinks | Tested | `tests/test_units.py` |
| Task store: content-addressed, atomic copy | Tested | `tests/test_database.py` |
| Datasets: versions, freezing, integrity hash, tamper detection at start and before each launch | Tested | `tests/test_database.py` |
| Frozen datasets and task versions cannot change, even through plain SQL | Tested | database triggers; `tests/test_database.py` |
| State machine with compare-and-set transitions | Tested | `tests/test_database.py` |
| Job queue: idempotent enqueue, one live job per attempt, `SKIP LOCKED` claim | Tested | `tests/test_database.py` |
| Worker: runs trials, records outcomes, retries infrastructure failures | Tested | `tests/test_database.py`, `tests/test_e2e.py` |
| Worker recovery: a killed worker never makes a trial count twice | Tested | `tests/test_e2e.py` (SIGKILL mid-run) |
| Cancellation stops running containers | Tested | `tests/test_e2e.py` |
| Fixture agent, labelled simulated | Tested | spikes S4; `tests/test_e2e.py` |
| Trial isolation: non-root, no socket, not privileged, limits, `no-new-privileges` | Tested | spikes S3 |
| Strict no-network for agents that need none; recorded per attempt | Tested | spike S1e; `tests/test_e2e.py` |
| Harbor's own network policy | Tested, known gap | S1c blocks HTTPS; S1d lets DNS through |
| Grader tamper resistance | Tested | spikes S6 |
| REST API: pagination, one error envelope, OpenAPI document | Tested | `tests/test_api.py` |
| Solved rate, with unrecorded values kept as unavailable | Tested | `tests/test_units.py`, `tests/test_api.py` |
| Results page: create, start, cancel, live refresh | Implemented, checked by hand | driven in a browser against the real API on 2026-12-03; no automated browser test yet |
| Vendored upstream files unmodified | Tested | `tests/test_units.py` |
| Disk limit per trial | Blocked | Harbor's Docker runtime does not enforce `storage_mb` (from reading its source; not tested here) |
| Codex adapter | Planned, unverified | needs an approved paid run |
| Claude Code adapter | Planned, unverified | no Anthropic API key on this machine |
| Building tasks from repositories that are not Python with `unittest` | Not built | the test command is a template (ADR 0006) |
| Starting a validation from the page | Not built | validation needs Docker and runs from the command line (ADR 0006) |
| Solved, merge-ready and trustworthy per attempt and per agent; an outcome that reads an unscored evaluator is unavailable with the reason | Tested | `tests/test_metrics.py`, `tests/test_api_evidence.py`. Merge-ready and trustworthy are unavailable for every attempt until judges exist (M6) |
| Explain endpoints: the evaluator results and artifacts behind one value, and the attempts behind one rate | Tested | `tests/test_api_evidence.py`, and on real trials in `tests/test_e2e_evidence.py` |
| Secret redaction: provider key shapes, bearer tokens, private keys, URL credentials, credential variables, values the worker knows, the grader's tokens | Tested | `tests/test_redaction.py`, including the input built to slow each pattern down |
| A planted secret never reaches the database, the artifact store or an API response | Tested | `tests/test_security.py` (ten kinds of secret, also in file names and error text); `tests/test_e2e_evidence.py` on a real trial |
| Trajectory ingest: ATIF 1.0 to 1.8, redacted, stored under a hash, counts taken at ingest, steps parsed on demand | Tested | `tests/test_trajectory.py`, `tests/test_evidence.py` |
| The trial folder is treated as hostile: links refused, sizes and nesting bounded, odd characters replaced | Tested | `tests/test_evidence.py` |
| Evidence is stored with the result and never costs it; a stored file that changed is refused | Tested | `tests/test_evidence.py`, `tests/test_security.py` |
| Trace explorer API: attempt, trace pages, artifacts, checks | Tested | `tests/test_api_evidence.py` |
| Failure classifier: eight rules, each label with its rule and evidence; `unclassified` when none explains | Tested | `tests/test_classifier.py`; every label seen on real trials in `tests/test_e2e_evidence.py` except `timeout`, `infrastructure-failure` and `unclassified`, which are tested without containers |
| Architecture Guardian: strict versioned policies; import, layer, call, text and path rules; applied on the host to the start commit plus the diff | Tested | `tests/test_guardian.py`; the layering violation on a real trial in `tests/test_e2e_evidence.py` |
| Live monitor: Harbor plugin, worker relay, one server-sent event stream | Tested | `tests/test_evidence.py`, `tests/test_api_evidence.py`; arrival while a real trial runs in `tests/test_e2e_evidence.py` |
| A task cannot join a dataset version while it is being frozen | Tested | `tests/test_datasets.py` (the race was reproduced, then closed in migration 0003) |
| Overview, Attempt and trace, Failures and Guardian views; live phases on the experiment view | Implemented, checked by hand | driven in a browser against the real API on 2026-12-03; no automated browser test yet |
| Re-applying a changed policy to earlier attempts | Not built | a policy change applies to attempts that end after it |
| Trajectories of real agents | Unverified | only the fixture agent's ATIF 1.8 trajectories were ingested from real trials; the other versions are tested on constructed files |
| Statistics over `scipy` and `statsmodels`: Wilson, McNemar (exact under 25 discordant pairs), Cochran-Mantel-Haenszel by task, bootstrap over tasks with a recorded seed, Holm and Bonferroni, pass@k and pass^k, minimum detectable effect, Pareto front | Tested | `tests/test_stats.py`: each against the library and a second derivation on synthetic outcomes, and four tests of how often a method is right |
| A statistic whose assumptions do not hold answers "not enough data" with the reason | Tested | `tests/test_stats.py` (no discordant pairs, an empty stratum, one task, no spread, a failed Mantel-Fleiss criterion) |
| An unavailable attempt is left out of a comparison and counted, never a failure | Tested | `tests/test_comparison.py`, `tests/test_api_compare.py` |
| A cost that was not recorded is unavailable, never 0, and gives a run no place on the cost front | Tested | `tests/test_comparison.py` |
| Comparability guard: same dataset version, same attempt budget, never a reference or simulated agent against a real one; the refusal's code is the rule | Tested | `tests/test_comparison.py`, `tests/test_api_compare.py` (API and command line) |
| Compare endpoints (`/runs`, `/compare`, `/compare/markdown`) and `aes compare`: one report, the same either way | Tested | `tests/test_api_compare.py` |
| Report export, JSON and Markdown: dataset version and integrity hash, run ids, configuration hashes, methods, corrections, seed; a stored name cannot add Markdown | Tested | `tests/test_comparison.py` |
| Compare view: intervals drawn and printed, refusals and missing numbers shown as such | Implemented, checked by hand | driven in a browser against the real API on 2026-12-04; no automated browser test yet |
| Statistics on a real agent's outcomes | Unverified | every number so far comes from synthetic outcomes or deterministic agents |
| A test at the level of tasks: a sign-flip permutation test on the per-task differences, exact up to 13 differing tasks, drawn with a recorded seed beyond | Tested | `tests/test_stats.py`: against going through every assignment of signs, against McNemar's exact test with one attempt per task, and its level on the samples where CMH fails (3.7% and 3.0% of 300, CMH 3.3% and 25%) |
| A comparison with repeated attempts carries that test beside CMH, each saying what it asks, each corrected over the report's pairs | Tested | `tests/test_comparison.py` |
| Instruction bundles: immutable, hashed (the database recomputes the hash), versioned by content, at most 64 KiB | Tested | `tests/test_bundles.py`, also through plain SQL |
| An instruction file is never interpreted on the host, and reading it takes time in proportion to its size | Tested | `tests/test_bundles.py` (inputs twice as large, and the shapes built to be slow) |
| A run records the bundle it was given, and the worker hands the agent that exact file | Tested | `tests/test_bundles.py`; on real containers in `tests/test_e2e_optimization.py` |
| Instructed simulated agent (`sim-instructed`): applies the control its instruction file names for the task; labelled simulated | Tested | `tests/test_bundles.py` for the reader; real trials in `tests/test_e2e_optimization.py` |
| Candidates: supplied by a person, approved by a person before any trial; a model-backed proposer is a registered interface, unverified and unavailable | Tested | `tests/test_optimization.py`, `tests/test_api_optimization.py` |
| Candidate state machine with compare-and-set transitions, held to by the database as well | Tested | `tests/test_optimization.py` (plain SQL) |
| Acceptance gate: no critical check regresses on any development task, and the improvement is supported by the task-level test; a regression is named by task and check | Tested | `tests/test_gate.py`; on real containers in `tests/test_e2e_optimization.py` |
| A value that was not recorded is neither a pass nor a failure at the gate: the verdict is inconclusive | Tested | `tests/test_gate.py`, `tests/test_optimization.py` |
| Sealed held-out split: development tasks only until the gate accepts; held-out once, numbered, in the service and in the database | Tested | `tests/test_optimization.py` (service and plain SQL), `tests/test_api_optimization.py`, `tests/test_e2e_optimization.py` |
| Rollback to an earlier champion, by the order of the crownings, with the history kept | Tested | `tests/test_optimization.py`, `tests/test_e2e_optimization.py` |
| Limits: iterations, attempt budget, cost budget, checked before every queueing; they cannot be changed | Tested | `tests/test_optimization.py`, `tests/test_e2e_optimization.py` |
| Budget ledger, append-only; a cost that was not recorded, or a trial tried more than once, is unavailable and stops a session that has a cost budget | Tested | `tests/test_optimization.py`; `cost_unverifiable` on real containers |
| The cost budget with a real, spending agent | Unverified | every cost so far was written by a test; no agent that spends money has run |
| API (`/bundles`, `/optimization/...`) and command line (`aes bundle`, `aes optimize`): one service behind both | Tested | `tests/test_api_optimization.py` |
| Optimization Lab view | Implemented, checked by hand | driven in a browser against the real API and a real worker on 2026-12-05; no automated browser test yet |
| Judges, agent registry, remaining pages, browser tests | Planned | M6 |
| MergeReady-Bench import | Planned, stretch | depends on network isolation for public tasks |

## Milestones

| Milestone | State | Acceptance |
|---|---|---|
| M0 de-risk spikes | Done 2026-12-03 | `bash spikes/run_all.sh`: 25 passed, 0 failed, one known gap |
| M1 walking skeleton | Done 2026-12-03 | `make test` and `make e2e`, results above |
| M2 datasets and the task builder | Done 2026-12-03 | the build, validate and verify commands and `make e2e`, results above |
| M3 evidence, traces, failure analysis, Architecture Guardian | Done 2026-12-03 | `uv run pytest tests/test_security.py tests/test_evidence.py tests/test_api_evidence.py` and `uv run pytest -m docker tests/test_e2e_evidence.py`, results above |
| M4 statistics and comparison | Done 2026-12-04 | `uv run pytest tests/test_stats.py tests/test_comparison.py tests/test_api_compare.py && uv run aes compare A B --json`, results above |
| M5 optimization loop and budgets | Done 2026-12-05 | `uv run pytest -m docker tests/test_e2e_optimization.py`, results above |
| M6 judges, agent registry, remaining pages, browser tests | Next | `uv run pytest tests/e2e/test_judges.py && npx playwright test` |

**Where M1 departed from the plan.** It runs on the one validated task, with
two agents and two attempts, instead of two tasks. Building a second by hand
would repeat steps the M2 builder automates.

**Where M2 departed from the plan.** Validation is started from the command
line, not from the page: it needs Docker, which the API never touches, and the
job queue carries only attempts. The fixture matrix is `tests/test_e2e_matrix.py`
rather than `tests/e2e/test_fixture_matrix.py`, beside the other container tests.

**Where M3 departed from the plan.** The acceptance tests sit beside the others as
`tests/test_e2e_evidence.py` and `tests/test_security.py`, not under `tests/e2e/` and
`tests/security/`, as M2 did. Trace events are not a table (the plan's own deviation, kept);
lifecycle events are one, because the worker has to hand them to the API (ADR 0010). The
trajectory size limit is 10 MiB, not unlimited. Policies are recorded from the command line
(`aes policy add`), not from the page.

**Where M4 departed from the plan.** The acceptance tests sit beside the others as
`tests/test_stats.py`, `tests/test_comparison.py` and `tests/test_api_compare.py`, not under
`tests/stats/`, as M2 and M3 did. A report takes two to six runs and compares every pair, so
that Holm and Bonferroni have a family to correct. Nothing is stored, so there is no migration
0004. No continuity correction is applied, because the library's is wrong for an even split
(ADR 0011).

**Where M5 departed from the plan.** The acceptance test sits beside the others as
`tests/test_e2e_optimization.py`, not under `tests/e2e/`, as M2 to M4 did. The gate reads a sign-flip
test at the level of tasks, not CMH, which the plan named (ADR 0011 says why). A seventh candidate
state, `inconclusive`, exists for a gate that could not decide. The held-out result is a report a
person reads, not a second gate. Refusals are not ledger rows: a refused request rolls back, and the
session shows which limit refuses now. A model-backed proposer is an interface only.

**How M5 was built.** Everything was written directly, tests first: no Codex, and no subagent wrote
code. Two read-only reviewers read the backend afterwards.

**How M4 was built.** Everything was written directly, tests first: no Codex, and no subagent
wrote code. Two read-only reviewers read the backend afterwards.

**How M3 was built.** The migration, redaction, trajectory reader, metric definitions,
classifier rules, policy engine, evidence ingest, worker wiring and the API were written
directly, tests first. The four web views and the live-phase hook were written by Codex
from a written brief (the 36 files it created or changed under `web/src/`, and
`web/README.md`), then read, corrected by hand in seven files and driven in a browser
here. That was the last work handed to Codex: on 2026-12-03 Sina decided that all
implementation in this project is written directly by Claude, and every change after
that point, including the corrections to those views, was.

**How M2 was built.** The builder, the validation adapter, the freeze gate, the
repository import and the benchmark were written directly. The profile detectors
and the four web views were written by Codex from written briefs, then reviewed,
re-run and checked in a browser here. Both Codex runs kept to the files they were
given; one label in the web views was corrected by hand.

## Independent review of M5

Two separate read-only reviewers read the backend, one for correctness and one for security with
attention to the sealed split and the ledger. No critical finding, and neither found a way through the
service or the API to put a candidate's file on held-out tasks before the gate accepted it. I
reproduced each medium finding before fixing it, and each fix has a test that failed first.

Seven medium findings fixed:

- **An accepted candidate could lose its one held-out evaluation.** A second candidate's trials could
  be queued while the first awaited the gate; accepting the first then found the session busy, and
  nothing could queue its held-out trials later. One candidate is now evaluated at a time.
- **A rollback went by the candidates' numbers, not by the order of the crownings.** A candidate
  proposed earlier and accepted later stayed "accepted" beside the restored champion.
- **No policy result at all read as "no new violation".** When evidence was not collected for any
  attempt, the gate saw no policy and passed. Every policy recorded for the task's repository is now
  expected, and one without a result is unavailable.
- **A retried trial counted as having its cost recorded.** Only the last try's cost is kept, so a
  session with a cost budget would have undercounted. Such a trial now counts as unrecorded.
- **A reported cost too large for its column** would have failed the write that records the whole
  trial. It is now not recorded as a cost, like a negative one; the same for a token count.
- **The held-out tasks could be relabelled.** Listing them as development tasks in a new dataset
  version opened them to every candidate, with no look counted. A run with a bundle is now refused
  on a development task that another frozen dataset version holds out.
- **The database checked a candidate's state, not its verdict.** A candidate could be marked accepted
  with a decision that said otherwise, or said nothing. The two must now agree. What the database
  still cannot know is that the gate ran: stated in ADR 0012.

One medium finding is stated and not changed: the held-out experiment's own page shows each attempt
as it ends, while the session view waits for all of them.

Low findings fixed on the way: the gate no longer takes a seed from the caller; a look's note counts
every session's looks at the dataset version, so a new session is not a fresh start; a cost budget is
required for any agent with a model or a network, whatever it is labelled, and an agent configuration
cannot be changed; an experiment cannot be moved to another dataset version; limits that are not
usable numbers are refused by the service; experiment names beginning with `opt.` are reserved; a
bundle's text is loaded only where it is shown. Left as they are, and listed under Unresolved: a
statement that empties a whole table is not seen by a row trigger, and a session view computes each
candidate's results on every read.

One finding was not a defect: an accepted decision always carries its reasons, so the line that reads
the last one cannot fail.

## Independent review of M4

Two separate read-only reviewers read the backend, one for the statistics and one for
correctness, robustness and security. No critical finding. I reproduced each high and medium
finding before fixing it, and each fix has a test that failed first.

Two high findings, both about what a number was said to mean and not about a formula:

- **The test for repeated attempts was described as more than it is.** CMH asks whether two
  agents have the same chance on every one of these tasks. For agents that differ task by task
  with no difference on average it found p < 0.05 in 25% of 300 synthetic samples (3.3% under its
  own null). The method text, a note on every result and the page now say that it takes the
  tasks as given. Two tests pin both rates.
- **The bootstrap interval is too narrow on few tasks.** At 11 tasks it covered a known
  difference in 87.2% of 297 synthetic samples, not 95%, and it can exclude zero where the exact
  test gives p = 0.125. My coverage test had used 80 tasks. No bootstrap variant measured better
  (ADR 0011), so under 30 tasks the interval now carries a note, and a test pins the shortfall.

Four medium findings: the family that Holm and Bonferroni corrected shrank when a pair could not
be tested, so the correction depended on the data (it is now every pair of the report); the
minimum detectable effect was described as the power of "a paired test" when it is a t-test
approximation and not the test reported (now named so); `experiment/agent` on the command line
could not name an experiment or agent with a slash in its name, and one reference can fit two
runs (every split is tried, and two matches are refused as `ambiguous_run`); the command line
accepted seeds the API refuses, and a negative one ended in a traceback (the service checks it).

One finding was wrong and cost a failing test to find out: experiment and agent names are
unique in the database. The constraint is in migration 0001, not in `models.py`.

Low findings fixed on the way: a name can no longer add Markdown to an exported report, and the
export names each run by its id; a missing integrity hash is written as "not recorded"; the
count beside an unavailable cost is in tasks, like every other; an unknown outcome is refused by
the service. Left as they are, and listed under Unresolved: the HTTP status of a request with
one run or seven, and the two ways a rate is weighted.

## Independent review of M3

Two separate reviewers read the backend, one for correctness and one for security. I
reproduced each high and medium finding before fixing it, and each fix has a test that
failed first. Four high findings: a redaction pattern that backtracked (60 kB of capitals
took 12 seconds, growing with the square, in a place where a hung worker hangs again after
every restart), and three ways to hide a forbidden import from the Guardian (a newline in a
file name, a vertical tab or form feed in a comment, a link named like a module). Six
medium findings: one NUL or half a surrogate pair made all of an attempt's evidence
unstorable; indenting stored JSON let a nested file grow 450 times; a binary patch could make
git inflate gigabytes; the event stream ended before a cancelled experiment's running trial
had; a passing attempt was labelled `ran-no-tests` and counted among the failures, and that
label could hide `unclassified`; and going back to an earlier policy's content silently kept
the newer rules. Low findings fixed on the way: a marker an agent writes itself no longer
protects a secret, six more provider key shapes, a stable order for one list, computed
imports under layer rules, and a lifecycle line with an impossible time.
Left as they are, and listed under Unresolved: the remaining redaction gaps, and a changed
facts file refusing the whole checks response.

**A second read, 2026-12-04.** The session that started M3 re-ran every check above and
read the redaction, the Guardian, migration 0003 and the event stream on its own. It found
one more defect of the same kind as the first high finding, which both reviewers and the
timing test had missed: `_assignments` in `src/agenteval/redaction.py` read the value of
every `NAME=` before checking whether the name looked like a credential, and a value runs
to the next white space. On text with no white space each read ran to the end, so the time
grew with the square of the length: 150 kB of `X1=` took 9.5 seconds, and so did ordinary
minified JSON with upper-case keys (2.8 seconds for 150 kB). Ingest reads up to 5 MiB of
verifier output, so one such file would have held the worker for an hour or more. The name
is now checked first. Four new cases in the timing test of `tests/test_redaction.py` failed
before the change and pass after it, with the same output on every existing test. After
the change `make test` is 563 passed and the container evidence tests pass again
(`uv run pytest -m docker tests/test_e2e_evidence.py`: 3 passed in 74 s).

## Independent review of M2

Two separate reviewers read the backend, one for correctness and one for
security. Neither found a critical defect or a way through the freeze gate.
One high and eleven medium findings were fixed, each with a test that failed
first. The high one: a hidden test's file name went unquoted into a shell
command the verifier runs as root. Among the medium ones: a page on another
site could send a write to the API, an interrupted validation left its checker
running, a check verdict could be recorded for content that had changed
meanwhile, and a failed import left a mirror behind that blocked its name.
Left as they are, and listed under Unresolved: the low findings about clone
size, the minimum git version, and the shared image tag.

## Independent review of M1

A separate reviewer read the backend and reported 15 findings: 2 high, 9
medium, 4 low. Every high and medium finding is fixed, each with a test that
fails without the fix. The two high ones: a cleanup failure could discard a
finished trial and re-run it, and a database error could end a worker slot
while leaving its Harbor process running.

## Unresolved

- Harbor's `no-network` policy lets DNS through on this machine. Real agents
  must reach their model API, so their runs will carry that gap. See ADR 0002.
- The completion token defeats code that ends the test process early, but not
  an attacker who reads the token from the process command line. See ADR 0003.
- The worker does not re-check its lock. If Postgres restarts, the lock is lost
  silently and a second worker could start.
- The experiment detail response is not paginated.
- M0 and M1 are committed on `main` (five commits, 2026-12-03). There is no
  remote, and nothing has been pushed. M2 was committed on `m2-task-builder`
  and merged into `main` by fast-forward (2026-12-03). M3 was committed on branch
  `m3-evidence` and merged into `main` by fast-forward (2026-12-04).
- A GitHub import has a 15-minute limit and no size limit, and a local import
  relies on git 2.45.1 or later for its safety (this machine has 2.50.1; the
  version is not checked).
- Another project on this machine that validated a task with the same name and
  the same content would share its controls image tag with ours.
- Two images from the hand-run controls of M0 are still on the daemon
  (`relai-controls-ledgerly--tax-rounding-half-up:5bf81754122d` and
  `:9677f5c4b493`). They are this project's; nothing has removed them.
- The gate cannot pass much on the demo benchmark: with seven development tasks, six must improve and
  none may get worse. It tests each candidate at 5% and does not correct across the candidates of a
  session. Four held-out tasks estimate almost nothing (4 of 4 is 51% to 100%). See ADR 0012.
- The cost budget stops between experiments, not within one, and a session's first experiment has no
  projection. A retried trial stops a session that has a cost budget, because only its last try's
  cost is kept. Both need work in the worker before the first paid run: a bound per trial, and a cost
  per try.
- The seal on the held-out tasks is not secrecy: the tasks are files in this repository, and an
  experiment without a bundle may run them. The database cannot know that the gate ran, and a
  statement that empties a whole table is not seen by its row triggers.
- `src/agenteval/optimization.py` is 998 lines, past the 800-line ceiling this repository keeps. Its
  read side (the views a session is shown as) is the part to move out.
- A session view computes each candidate's development and held-out results on every read. Fine for
  tens of candidates, slow for hundreds.
- The instruction file the worker writes for each try (`.data/jobs/<job>.instructions.md`) stays on
  disk, like the rest of the job's output.
- The development database holds session `m5-demo` (25 trials, from the browser check of 2026-12-05)
  and a cancelled experiment `opt.demo-loop.c0.dev` from a first try the day before.
- M5 is committed on branch `m5-optimization` (2026-12-05) and is not merged into `main`.
- A bootstrap interval on fewer than 30 tasks is too narrow, and says so. Nothing repairs it.
- A request to `/compare` with one run or more than six answers 422 `invalid_request`, not the
  guard's own `too_few_runs` or `too_many_runs`, which only the command line shows.
- A run's rate counts attempts, while pass@1 and the difference weight tasks equally. They
  differ when tasks have different numbers of decided attempts, and the fronts use the first.
- A comparison is not stored. Asking for many reports and quoting one is outside any correction.
- M4 is committed on branch `m4-statistics` (2026-12-04) and is not merged into `main`.
- Another project's container on this machine listens on `*:5173`. The web app still starts,
  bound to `127.0.0.1:5173`, and has to be opened under that address, not `localhost`.
- The development database now also holds experiment `m4-repeat` (66 attempts).
- The development database still holds `demo` v1, frozen before the freeze gate
  existed, with the hand-built task. `demo` v2 is the benchmark.
- No automated browser test covers the web app yet (planned for M6).
- Whether a trial under Harbor's network policy can reach this machine's API is not tested.
  The evidence endpoints serve verifier output, which names hidden tests and what they
  asserted, so a real agent that could reach them could read an earlier attempt's. Agents
  with no network cannot (S1e). To be measured before the first paid run.
- Redaction does not find a secret that is encoded, split, or ordinary-looking and unknown to
  the worker; nor a lower-case `password=...`, a `--api-key value` argument, an
  `Authorization: Token ...` header or a credential name in mixed case. See ADR 0007.
- The raw trial folder under `.data/jobs/` stays unredacted on disk. It is never served, and
  nothing removes it.
- A changed or missing stored facts file makes `/attempts/{id}/checks` and the explain
  endpoints answer 409 as a whole, although the scores themselves come from the database.
- A trace page re-reads and re-parses the whole stored trajectory (at most 10 MiB).
- When collecting evidence fails as a whole, the attempt shows "not collected" and has no
  policy result at all. Each part is guarded, so this needs something like a full disk.
- The Guardian reads Python only, and module names come from paths relative to the
  repository root.
