# Architecture

Last verified against the code: 2026-12-03, after M1.

## The pieces

```mermaid
flowchart LR
    Web["Web app<br/>Vite, React"] -->|HTTP JSON| API["API<br/>FastAPI"]
    CLI["aes command line"] --> DB
    API --> DB[("Postgres")]
    Worker["Worker<br/>host process"] --> DB
    Worker -->|one subprocess per try| Harbor["harbor run<br/>pinned 0.27.0"]
    Harbor -->|Docker| Trial["Trial container<br/>agent, then verifier"]
    Worker --> Files[("Task store and job output<br/>.data/")]
    API -. integrity check .-> Files
```

| Piece | Trust | Does | Never |
|---|---|---|---|
| Web app (`web/`) | Trusted | Shows experiments; creates, starts and cancels them | Talks to anything but the API |
| API (`agenteval.api`) | Trusted | Validates requests, changes state, serves results | Touches Docker or runs repository code |
| Worker (`agenteval.worker`) | Trusted | Claims jobs, launches Harbor, records outcomes, recovers after a crash | Runs more than once at a time |
| Harbor subprocess | Trusted tool | Builds the image, runs the agent, runs the verifier | Receives provider credentials it was not given by name |
| Trial container | **Untrusted** | Runs the agent and the repository's code as a non-root user | Gets the Docker socket, privileges, or (for agents needing none) a network |

## How one experiment travels

1. `aes dataset import` copies each task into `.data/tasks/<key>/<digest>/` and
   records a `task_version`. `aes dataset freeze` records one hash over the list.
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
| Dataset version | `draft` → `frozen` → `retired` |
| Experiment | `draft` → `running` → `complete` or `partial`; `draft` or `running` → `cancelled` |
| Attempt | `pending` → `running` → `finished`, `infra_failed` or `cancelled`; `running` → `pending` on a retry |
| Job | `queued` → `running` → `succeeded`, `failed` or `cancelled` |

## Where the guarantees are enforced

| Guarantee | Enforced by | Tested in |
|---|---|---|
| A task version never changes | Database trigger | `tests/test_database.py` |
| A frozen dataset cannot change, and tampered files block a run | Database triggers, `verify_dataset` | `tests/test_database.py` |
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
| `src/agenteval/tasks.py` | Task acceptance rules, the content-addressed store, freezing and verifying datasets |
| `src/agenteval/queue.py` | Idempotent enqueue and `SKIP LOCKED` claim |
| `src/agenteval/harbor.py` | The Harbor command line, scrubbed environment, result parsing, scoped cleanup |
| `src/agenteval/worker.py` | Executing a job, recording its outcome, cancellation, recovery |
| `src/agenteval/experiments.py` | Create, start, cancel, roll up |
| `src/agenteval/metrics.py` | Outcome definitions from the MergeReady-Bench paper |
| `src/agenteval/api.py`, `cli.py` | The two ways in |
| `harbor_ext/` | The fixture agent and Compose overlays Harbor loads |
| `web/src/` | The results page |

Decisions and their reasons are in [adr/](adr/). Threats and controls are in
[THREAT-MODEL.md](THREAT-MODEL.md).
