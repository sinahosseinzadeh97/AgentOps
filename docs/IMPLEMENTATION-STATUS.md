# Implementation status

Last updated 2026-12-04, after M4 and its independent review.

**Status words.** *Implemented*: the code exists. *Tested*: an automated check
ran in this repository and passed. *Externally verified*: confirmed against a
real third party, such as a paid agent run. *Blocked*: cannot proceed, with the
reason. *Planned*: not started.

## What the checks say today

| Command | Result on 2026-12-04 |
|---|---|
| `make test` | 646 passed (the 563 of M3 and 83 new for M4: statistics, comparison, the compare endpoints and command) |
| `make e2e` | 9 passed in 454 s, on real containers (no new container test in M4: comparing reads stored attempts) |
| `uv run pytest tests/test_stats.py tests/test_comparison.py tests/test_api_compare.py` | the M4 acceptance tests, 83 passed: part of `make test` above |
| `uv run aes compare m3-evidence/oracle m3-evidence/fixture-wrong-fix --json` | on `demo` v2, 11 tasks: 11 of 11 against 0 of 11; Wilson 0.741 to 1.0 and 0.0 to 0.259; exact McNemar p = 0.000977 on 11 discordant pairs; the difference is 1.0 with no interval and no minimum detectable effect, each with its reason; cost unavailable |
| `uv run ruff check src tests migrations harbor_ext` | clean; `ruff format --check` clean (68 files) |
| `cd web && npm run lint && npm run build` | clean; 100 kB JavaScript and 6 kB CSS gzipped |
| `uv run aes dataset verify --all` | not run again for M4 (datasets did not change). At M3: `demo` v2 verified |
| One experiment started from the page on `demo` v2: three agents, two attempts per task, 66 trials (`m4-repeat`) | complete; 22 of 22 for `oracle` and `fixture-alt-fix`, 0 of 22 for `fixture-wrong-fix` |
| The Compare page, driven in a browser against the real API | a report on three runs of `m3-evidence` and of `m4-repeat`; a refusal (`different attempt budget`) between the two; merge-ready, where every number is missing with its reason. The two export buttons were not clicked: they save a file. The endpoint behind the Markdown one was fetched with `curl` (200, `text/markdown`) |
| `make spikes` | not run again since M2: 25 passed, 0 failed, 1 known gap |
| `uv run aes tasks build demo --all --check-reproducible` | not run again since M2 (`make test` still checks the committed tasks against a fresh build): 11 tasks identical |
| `uv run aes tasks validate demo --all` | not run again since M2: 87 of 87 controls as expected |

**None of the numbers above is evidence about an agent.** The fixture and reference agents are
deterministic: on a task they always pass or always fail. The statistics were checked on
synthetic outcomes in the tests, never on these runs.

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
| A test at the level of tasks for repeated attempts | Not built | CMH takes the tasks as given (ADR 0011); to be decided before the M5 gate reads its p-value |
| Optimization loop and budgets | Planned | M5 |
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
| M5 optimization loop and budgets | Next | `uv run pytest tests/e2e/test_optimization_loop.py` |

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
- CMH, the test for repeated attempts, takes the tasks as given. A test at the level of tasks
  (a sign-flip permutation test on per-task differences) would hold its level where CMH does not.
  To be decided before the M5 gate reads a p-value from repeated attempts. See ADR 0011.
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
