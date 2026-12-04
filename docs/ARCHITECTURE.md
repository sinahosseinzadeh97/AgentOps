# Architecture

Last verified against the code: 2026-12-04, after M4.

## The pieces

```mermaid
flowchart LR
    Web["Web app<br/>Vite, React"] -->|HTTP JSON, one event stream| API["API<br/>FastAPI"]
    CLI["aes command line"] --> DB
    API --> DB[("Postgres")]
    Worker["Worker<br/>host process"] --> DB
    Worker -->|one subprocess per try| Harbor["harbor run<br/>pinned 0.27.0"]
    Harbor -->|Docker| Trial["Trial container<br/>agent, then verifier"]
    Harbor -->|lifecycle lines| Jobs[("Job output<br/>.data/jobs, raw")]
    Worker -->|reads after each phase| Jobs
    Worker -->|redacted copies| Store[("Artifact store<br/>.data/artifacts")]
    API -->|hash-checked reads| Store
    Worker --> Files[("Task store, repository mirrors<br/>.data/")]
    API -. integrity check .-> Files
    CLI -->|build| Tasks["demo/specs → demo/tasks"]
    CLI -->|validate, one subprocess per checker| Checkers["upstream check_task.py, controls.py"]
    Checkers -->|Docker| Control["Control containers<br/>offline"]
```

| Piece | Trust | Does | Never |
|---|---|---|---|
| Web app (`web/`) | Trusted | Shows the overview, experiments, comparisons of runs, one attempt with its trace, failures, the Guardian, repositories, datasets and the builder; starts the actions the API offers | Talks to anything but the API, or renders evidence as anything but text |
| API (`agenteval.api`, `api_library`, `api_evidence`, `api_insights`, `api_compare`) | Trusted | Validates requests, changes state, serves results, evidence and comparisons; imports repositories and builds tasks with git plumbing | Touches Docker, runs repository code, or opens a trial folder |
| Command line (`aes`) | Trusted | Everything the API does, plus validation, which needs Docker | Skips a check the API applies: both call the same services |
| Upstream checkers (subprocess) | Trusted tool | Check a task statically; run its controls in fresh offline containers | Write into this repository, or keep an image after the run |
| Imported repository mirror | **Untrusted data** | Is read by `git ls-tree`, `cat-file` and `log` | Has any of its code, hooks or git configuration run |
| Worker (`agenteval.worker`) | Trusted | Claims jobs, launches Harbor, relays its phases, records outcomes with their evidence, applies policies, recovers after a crash | Runs more than once at a time, or runs anything an agent wrote |
| Harbor subprocess | Trusted tool | Builds the image, runs the agent, runs the verifier, reports its phases through our plugin | Receives provider credentials it was not given by name |
| Trial container | **Untrusted** | Runs the agent and the repository's code as a non-root user | Gets the Docker socket, privileges, or (for agents needing none) a network |
| Trial folder (`.data/jobs/<job>/`) | **Untrusted data** | Holds what the trial left: the trajectory, the diff, the verifier's files. Harbor copies it out as it is, links included | Is served, or has a link in it followed |
| Artifact store (`.data/artifacts/`) | Trusted, redacted | Holds the redacted copy of each ended attempt's evidence, under a recorded hash | Holds anything that was not redacted first |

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
   Harbor with the hardening overlay, the lifecycle plugin, and the no-network
   overlay for agents that need no network.
5. Harbor runs the agent and then the verifier, and writes `result.json`. Its
   plugin appends one line per phase to a file; the worker relays those lines
   into `attempt_event` while it waits.
6. When Harbor exits, the worker collects the evidence (next section), then in
   one transaction stores each evaluator's score, the evidence, finishes the
   attempt and the job, and closes the experiment if it was the last.
7. The page reads `GET /experiments/{id}` and listens to
   `GET /experiments/{id}/events`, a server-sent event stream of the phases.

## What an ended attempt leaves

Collected by the worker from the trial folder, which is untrusted (ADR 0007):

1. **Four artifacts**, each redacted and then written to the artifact store under
   its SHA-256: the ATIF trajectory, the diff, the verifier's facts and its output.
   A file that is missing, linked, too large or malformed becomes an `unavailable`
   artifact with the reason.
2. **Counts from the trajectory** (steps, tool calls, test runs), taken once. Steps
   themselves are parsed from the stored file when a page of the trace is asked for.
3. **Failure labels** from fixed rules, each with the rule and its evidence
   (ADR 0008). Only an attempt that fell short is labelled; `unclassified` when no
   rule explains why.
4. **Policy results**: the newest version of each policy for the task's repository,
   applied to the start commit plus the diff (ADR 0009). Violations carry the policy
   version, file and line; a result that could not be computed is `unavailable`.

The three outcomes (solved, merge-ready, trustworthy) are not stored. They are
computed from `evaluator_result` rows when asked, and an outcome whose definition
reads an evaluator with no score is unavailable (ADR 0008). `GET
/attempts/{id}/explain/{metric}` returns the evaluator results and artifacts behind
one value.

## How two runs are compared

A run is one agent configuration within one experiment. `aes compare`, `GET /compare` and the
Compare page all call `comparison.compare`, which stores nothing (ADR 0011):

1. **The guard.** Every pair of the runs asked for must be on the same dataset version and attempt
   budget, and a reference or simulated agent is never compared against a real one. A refusal's
   error code is the rule.
2. **Outcomes per task.** Each attempt is met, not met or unavailable (`metrics.attempt_metric`).
   A run's rate is over its decided attempts, with a Wilson interval; the rest are counted.
3. **Pairing.** Two runs are compared on the tasks both have a decided attempt on. A task either
   lacks is left out and counted, with why. The effect is the mean per-task difference, with a
   bootstrap interval that resamples tasks; the test is McNemar's with one attempt per task and
   Cochran-Mantel-Haenszel with more. Holm and Bonferroni cover every pair of the report.
4. **What the data cannot support is not shown.** A statistic whose assumptions fail is "not enough
   data" with the reason; a cost nobody recorded is unavailable and gives a run no place on the
   cost front.
5. **The report states what it rests on**: the dataset version and its integrity hash, each run's
   id and agent configuration hash, the methods, the corrections and the seed. `report.py` exports
   it as JSON and as Markdown.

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
| An unrecorded value is never shown as zero | Nullable columns, `metrics.evaluate`, the page's dash | `tests/test_units.py`, `tests/test_api.py` |
| An outcome that reads an unscored evaluator is unavailable with the reason, and a rate with nothing decided is null | `metrics.evaluate`, `metrics.rate` | `tests/test_metrics.py`, `tests/test_api_evidence.py` |
| A secret an agent showed never reaches the database, the artifact store or a response | Redaction at ingest (`redaction.py`, `evidence.py`) | `tests/test_security.py`, `tests/test_e2e_evidence.py` |
| The API serves evidence only from the redacted store, and refuses a stored file that changed | `evidence.read_artifact` (size and hash) | `tests/test_security.py` |
| A link or an oversized file in a trial folder is never followed or read | `evidence._read` | `tests/test_evidence.py` |
| A result is never lost to its own evidence | Savepoint in `worker.record`; `worker.gather` never raises | `tests/test_evidence.py` |
| A failure label comes only from a rule whose input was recorded, and only for an attempt that fell short | `classifier.py` | `tests/test_classifier.py` |
| One file an agent shaped cannot stall the worker or cost an attempt its other evidence | One-pass redaction patterns, bounded sizes and nesting, a savepoint per part | `tests/test_redaction.py`, `tests/test_evidence.py` |
| A policy result that could not be computed is unavailable, never clean | `guardian.py`, `evidence._apply_policies` | `tests/test_guardian.py`, `tests/test_evidence.py` |
| Nothing an agent wrote runs on the host when policies are applied | Git plumbing in a private index, `ast` parsing | `tests/test_guardian.py` |
| A recorded policy version never changes | Database trigger | `tests/test_guardian.py` |
| A task cannot join a dataset version while it is being frozen | Share lock in the membership trigger (migration 0003), row lock in `freeze_dataset` | `tests/test_datasets.py` |
| Exactly one endpoint is `async`, it reaches the database through a thread, and it stops when nobody listens | `api_evidence.experiment_events` | `tests/test_api_evidence.py` |
| Runs are compared only on the same dataset version and attempt budget, and never a reference or simulated agent against a real one | `comparison.check_comparable`, inside the one `compare` the API and the command line share | `tests/test_comparison.py`, `tests/test_api_compare.py` |
| An attempt whose outcome is unavailable is left out of a comparison and counted, never treated as a failure | `comparison.pair`, `metrics.rate` | `tests/test_comparison.py` |
| A statistic whose assumptions do not hold is "not enough data" with the reason, never a number | `stats.py` | `tests/test_stats.py` |
| A cost that was not recorded is unavailable, and gives a run no place on the cost front | `comparison.recorded_mean`, `comparison._front` | `tests/test_comparison.py` |
| The same runs and seed give the same report | Tasks in key order, a seed that is recorded | `tests/test_comparison.py` |
| A stored name cannot add Markdown to an exported report | `report._plain` | `tests/test_comparison.py` |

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
| `src/agenteval/worker.py` | Executing a job, relaying its phases, recording its outcome and evidence, cancellation, recovery |
| `src/agenteval/experiments.py` | Create, start, cancel, roll up |
| `src/agenteval/metrics.py` | The three outcomes of the MergeReady-Bench paper, what makes one unavailable, and one stored attempt's outcome |
| `src/agenteval/stats.py` | The statistics, over scipy and statsmodels: no database, and "not enough data" where a method does not apply |
| `src/agenteval/comparison.py` | Which runs may be compared, pairing them by task, what is left out, and the report |
| `src/agenteval/report.py` | A comparison report as JSON-ready data and as Markdown |
| `src/agenteval/redaction.py` | What counts as a secret, and removing it from text and JSON |
| `src/agenteval/trajectory.py` | Reading ATIF 1.0 to 1.8: accepting a file, the counts taken at ingest, a page of steps |
| `src/agenteval/evidence.py` | Collecting an ended attempt's evidence from the trial folder, storing it, reading it back verified |
| `src/agenteval/classifier.py` | The failure rules |
| `src/agenteval/guardian.py` | Policies: loading, versioning, the rules, and rebuilding changed files from a diff |
| `src/agenteval/api.py`, `api_library.py`, `api_evidence.py`, `api_insights.py`, `api_compare.py`, `api_shared.py`, `cli.py` | The ways in: experiments and agents; repositories, tasks, datasets and the builder; one attempt's evidence and the event stream; the overview, failures and the Guardian; runs and their comparison; what they share |
| `demo/ledgerly/history/`, `demo/specs/`, `demo/tasks/` | The demo repository's history, the hand-written specs, and the generated tasks |
| `demo/policies/` | The demo repository's architecture policy |
| `harbor_ext/` | The fixture agent, the lifecycle plugin and the Compose overlays Harbor loads |
| `web/src/` | The web app, organised by feature |

Decisions and their reasons are in [adr/](adr/). Threats and controls are in
[THREAT-MODEL.md](THREAT-MODEL.md).
