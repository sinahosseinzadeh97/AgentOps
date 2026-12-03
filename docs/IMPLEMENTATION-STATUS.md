# Implementation status

Last updated 2026-12-03, after M2.

**Status words.** *Implemented*: the code exists. *Tested*: an automated check
ran in this repository and passed. *Externally verified*: confirmed against a
real third party, such as a paid agent run. *Blocked*: cannot proceed, with the
reason. *Planned*: not started.

## What the checks say today

| Command | Result on 2026-12-03 |
|---|---|
| `make test` | 379 passed (unit, database, API, builder, validation adapter, repository import, profiler) |
| `make e2e` | 6 passed in 341 s, on real containers |
| `make spikes` | 25 passed, 0 failed, 1 known gap |
| `uv run aes tasks build demo --all --check-reproducible` | 11 tasks, each built twice from two separately recreated repositories, identical content |
| `uv run aes tasks validate demo --all` | 11 tasks: upstream check ok, and 87 of 87 controls as expected on real containers |
| `uv run aes dataset verify --all` | `demo` v2 verified (11 tasks: 7 development, 4 held-out) |
| `uv run ruff check src tests migrations harbor_ext` | clean; `ruff format --check` clean |
| `cd web && npm run lint && npm run build` | clean; 89 kB JavaScript and 5 kB CSS gzipped |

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
| Merge-ready and trustworthy metrics, traces, failure analysis, Architecture Guardian | Planned | M3 |
| Statistics and comparison | Planned | M4 |
| Optimization loop and budgets | Planned | M5 |
| Judges, agent registry, remaining pages, browser tests | Planned | M6 |
| MergeReady-Bench import | Planned, stretch | depends on network isolation for public tasks |

## Milestones

| Milestone | State | Acceptance |
|---|---|---|
| M0 de-risk spikes | Done 2026-12-03 | `bash spikes/run_all.sh`: 25 passed, 0 failed, one known gap |
| M1 walking skeleton | Done 2026-12-03 | `make test` and `make e2e`, results above |
| M2 datasets and the task builder | Done 2026-12-03 | the build, validate and verify commands and `make e2e`, results above |
| M3 evidence, traces, failure analysis, Architecture Guardian | Next | `uv run pytest tests/e2e/test_evidence.py tests/security` |

**Where M1 departed from the plan.** It runs on the one validated task, with
two agents and two attempts, instead of two tasks. Building a second by hand
would repeat steps the M2 builder automates.

**Where M2 departed from the plan.** Validation is started from the command
line, not from the page: it needs Docker, which the API never touches, and the
job queue carries only attempts. The fixture matrix is `tests/test_e2e_matrix.py`
rather than `tests/e2e/test_fixture_matrix.py`, beside the other container tests.

**How M2 was built.** The builder, the validation adapter, the freeze gate, the
repository import and the benchmark were written directly. The profile detectors
and the four web views were written by Codex from written briefs, then reviewed,
re-run and checked in a browser here. Both Codex runs kept to the files they were
given; one label in the web views was corrected by hand.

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
  and merged into `main` by fast-forward (2026-12-03).
- A GitHub import has a 15-minute limit and no size limit, and a local import
  relies on git 2.45.1 or later for its safety (this machine has 2.50.1; the
  version is not checked).
- Another project on this machine that validated a task with the same name and
  the same content would share its controls image tag with ours.
- Two images from the hand-run controls of M0 are still on the daemon
  (`relai-controls-ledgerly--tax-rounding-half-up:5bf81754122d` and
  `:9677f5c4b493`). They are this project's; nothing has removed them.
- The development database still holds `demo` v1, frozen before the freeze gate
  existed, with the hand-built task. `demo` v2 is the benchmark.
- No automated browser test covers the web app yet (planned for M6).
