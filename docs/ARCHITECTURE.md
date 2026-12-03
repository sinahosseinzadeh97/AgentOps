# Architecture

Last verified against the code: 2026-12-03, after M2.

## The pieces

```mermaid
flowchart LR
    Web["Web app<br/>Vite, React"] -->|HTTP JSON| API["API<br/>FastAPI"]
    CLI["aes command line"] --> DB
    API --> DB[("Postgres")]
    Worker["Worker<br/>host process"] --> DB
    Worker -->|one subprocess per try| Harbor["harbor run<br/>pinned 0.27.0"]
    Harbor -->|Docker| Trial["Trial container<br/>agent, then verifier"]
    Worker --> Files[("Task store, repository mirrors, job output<br/>.data/")]
    API -. integrity check .-> Files
    CLI -->|build| Tasks["demo/specs → demo/tasks"]
    CLI -->|validate, one subprocess per checker| Checkers["upstream check_task.py, controls.py"]
    Checkers -->|Docker| Control["Control containers<br/>offline"]
```

| Piece | Trust | Does | Never |
|---|---|---|---|
| Web app (`web/`) | Trusted | Shows experiments, repositories, datasets and the builder; starts the actions the API offers | Talks to anything but the API |
| API (`agenteval.api`, `api_library`) | Trusted | Validates requests, changes state, serves results; imports repositories and builds tasks with git plumbing | Touches Docker or runs repository code |
| Command line (`aes`) | Trusted | Everything the API does, plus validation, which needs Docker | Skips a check the API applies: both call the same services |
| Upstream checkers (subprocess) | Trusted tool | Check a task statically; run its controls in fresh offline containers | Write into this repository, or keep an image after the run |
| Imported repository mirror | **Untrusted data** | Is read by `git ls-tree`, `cat-file` and `log` | Has any of its code, hooks or git configuration run |
| Worker (`agenteval.worker`) | Trusted | Claims jobs, launches Harbor, records outcomes, recovers after a crash | Runs more than once at a time |
| Harbor subprocess | Trusted tool | Builds the image, runs the agent, runs the verifier | Receives provider credentials it was not given by name |
| Trial container | **Untrusted** | Runs the agent and the repository's code as a non-root user | Gets the Docker socket, privileges, or (for agents needing none) a network |

## How a task is made

1. A person writes `demo/specs/<id>/spec.toml` and `instruction.md`: two commits, the
   fix's test files that become hidden tests, the globs, and the control changes as edits.
2. `aes tasks build demo` generates `demo/tasks/<id>/` in a scratch repository that only
   reads the source: a bundle of the start commit's history, the Dockerfile with its leak
   guard, the reference patch, hidden tests, the vendored verifier, test commands with
   their completion tokens, the protected snapshot, and one patch per control. It refuses
   a leak (ADR 0006). `--check-reproducible` builds twice and compares content.
3. `aes tasks validate demo` runs upstream `check_task.py`, then `controls.py` on real
   offline containers, and appends each verdict to `task_validation` for the task's digest.
4. `aes dataset import` copies each task into `.data/tasks/<key>/<digest>/` and records a
   `task_version` with the split and category the task declares.
5. `aes dataset freeze` is refused by the database unless every task has a passing check
   and passing controls for its current digest. Then it records one hash over the list.

A repository reaches the platform through `aes repo import` or `POST /repositories`: a
bare mirror in `.data/repos/`, then a profile computed from its files and history.

## How one experiment travels

1. A dataset version is frozen, as above.
2. `POST /experiments` lays out a run per agent and an attempt per task and
   repetition. Nothing is queued yet.
3. `POST /experiments/{id}/start` re-checks the stored files and the hash, moves
   the experiment to `running` and inserts one job per attempt, in one transaction.
4. A worker slot claims a job, moves the attempt to `running`, and launches
   Harbor with the hardening overlay, plus the no-network overlay for agents
   that need no network.
5. Harbor runs the agent and then the verifier, and writes `result.json`.
6. The worker parses it and, in one transaction, stores each evaluator's score,
   finishes the attempt and the job, and closes the experiment if it was the last.
7. The page polls `GET /experiments/{id}`.

## States

Every change is a compare-and-set `UPDATE` in `agenteval.states`: it names the
states a row may come from, so the loser of a race changes nothing.

| Entity | States |
|---|---|
| Dataset version | `draft` → `frozen` → `retired`; `draft` → `frozen` needs validation evidence |
| Experiment | `draft` → `running` → `complete` or `partial`; `draft` or `running` → `cancelled` |
| Attempt | `pending` → `running` → `finished`, `infra_failed` or `cancelled`; `running` → `pending` on a retry |
| Job | `queued` → `running` → `succeeded`, `failed` or `cancelled` |

## Where the guarantees are enforced

| Guarantee | Enforced by | Tested in |
|---|---|---|
| A task version never changes | Database trigger | `tests/test_database.py` |
| A frozen dataset cannot change, and tampered files block a run | Database triggers, `verify_dataset` | `tests/test_database.py` |
| A dataset freezes only on tasks with passing check and controls for their current digest | Database trigger calling `unvalidated_tasks` | `tests/test_datasets.py` |
| Validation evidence is never edited | Database trigger (append-only) | `tests/test_datasets.py` |
| A built task cannot carry the fix or a hidden test in its history | Builder, upstream `check_task.py`, Dockerfile leak guard | `tests/test_builder.py`, `tests/test_validation.py`, `tests/test_e2e_matrix.py` |
| The same spec always builds the same content | Builder; `--check-reproducible` | `tests/test_builder.py` |
| Nothing in an imported repository runs, and the original is not changed | `repos.py`: bare mirror, git configuration off | `tests/test_repos.py` |
| Every task tells the reference, a different correct fix, a wrong fix and a regression apart | The tasks' controls | `tests/test_e2e_matrix.py`, `aes tasks validate` |
| Every refusal and every unexpected failure has one error shape | Exception handlers in `api.py`, including a catch-all | `tests/test_api.py`, `tests/test_api_library.py` |
| The API cannot be driven by a page from another site | Host and `Origin` guard in `api.py` | `tests/test_api_library.py` |
| An attempt is never queued or running twice | Unique key and partial unique index on `job` | `tests/test_database.py` |
| A killed worker never makes a trial count twice | Reconciliation at worker start | `tests/test_e2e.py` |
| Cancelling stops running containers | Worker poll loop, Harbor's SIGTERM handling | `tests/test_e2e.py` |
| No provider credential reaches a trial by accident | Scrubbed environment in `HarborRunner` | `tests/test_units.py` |
| An unrecorded value is never shown as zero | Nullable columns, `metrics.solved`, the page's dash | `tests/test_units.py`, `tests/test_api.py` |

## Where the code lives

| Path | Responsibility |
|---|---|
| `src/agenteval/models.py`, `migrations/` | Tables; the constraints and triggers that carry the guarantees |
| `src/agenteval/states.py` | Allowed transitions and the compare-and-set update |
| `src/agenteval/tasks.py` | Task acceptance rules, the content-addressed store, validation evidence, freezing and verifying datasets |
| `src/agenteval/task_spec.py`, `builder.py`, `task_templates.py` | Reading a spec, generating a task from it, and the fixed text of a generated task |
| `src/agenteval/validation.py` | The adapter around the vendored upstream checkers: timeout, per-run folder, scoped cleanup |
| `src/agenteval/repos.py`, `profile.py` | Read-only import into the mirror store; the pure detectors that profile a tree and rank fix candidates |
| `src/agenteval/queue.py` | Idempotent enqueue and `SKIP LOCKED` claim |
| `src/agenteval/harbor.py` | The Harbor command line, scrubbed environment, result parsing, scoped cleanup |
| `src/agenteval/worker.py` | Executing a job, recording its outcome, cancellation, recovery |
| `src/agenteval/experiments.py` | Create, start, cancel, roll up |
| `src/agenteval/metrics.py` | Outcome definitions from the MergeReady-Bench paper |
| `src/agenteval/api.py`, `api_library.py`, `api_shared.py`, `cli.py` | The two ways in: experiments and agents; repositories, tasks, datasets and the builder; what both share |
| `demo/ledgerly/history/`, `demo/specs/`, `demo/tasks/` | The demo repository's history, the hand-written specs, and the generated tasks |
| `harbor_ext/` | The fixture agent and Compose overlays Harbor loads |
| `web/src/` | The web app, organised by feature |

Decisions and their reasons are in [adr/](adr/). Threats and controls are in
[THREAT-MODEL.md](THREAT-MODEL.md).
