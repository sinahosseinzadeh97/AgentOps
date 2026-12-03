# Implementation status

Last updated 2026-12-03, after M1.

**Status words.** *Implemented*: the code exists. *Tested*: an automated check
ran in this repository and passed. *Externally verified*: confirmed against a
real third party, such as a paid agent run. *Blocked*: cannot proceed, with the
reason. *Planned*: not started.

## What the checks say today

| Command | Result on 2026-12-03 |
|---|---|
| `make test` | 69 passed (unit, database, API) |
| `make e2e` | 3 passed in 98 s, on real containers |
| `make spikes` | 25 passed, 0 failed, 1 known gap |
| `uv run ruff check src tests migrations harbor_ext` | clean |
| `cd web && npm run lint && npm run build` | clean; 84 kB JavaScript and 5 kB CSS gzipped |

## Areas

| Area | Status | Evidence |
|---|---|---|
| Demo repository with reproducible history | Tested | `demo/ledgerly/build.sh` twice gives the same commit ids |
| One evaluation task from a historical fix | Tested | upstream `check_task.py` ok; `controls.py` 9 of 9; Harbor `oracle` all 1.0; `nop` primary 0.0 |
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
| Repository import and intelligence, task builder | Planned | M2 |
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
| M2 datasets and the task builder | Next | `uv run aes tasks build demo --all --check-reproducible` and a fixture matrix |

**Where M1 departed from the plan.** It runs on the one validated task, with
two agents and two attempts, instead of two tasks. Building a second by hand
would repeat steps the M2 builder automates.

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
- The API departs from the house FastAPI rule on `async` endpoints. ADR 0005 is
  waiting for Sina's decision.
- M0 and M1 are committed on `main` (five commits, 2026-12-03). There is no
  remote, and nothing has been pushed. M2 work happens on `m2-task-builder`.
