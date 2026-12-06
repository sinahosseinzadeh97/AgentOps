# Architecture

Last verified against the code: 2026-12-06, at the cost gate (ADR 0015 and 0016).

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
| Web app (`web/`) | Trusted | Shows the overview, experiments, comparisons of runs, the Optimization Lab, one attempt with its trace and its judges, failures, the Guardian, repositories, datasets, the builder, the agent registry, settings, the audit log and onboarding; starts the actions the API offers | Talks to anything but the API, or renders evidence, a judge's findings or an instruction file as anything but text |
| API (`agenteval.api`, `api_library`, `api_evidence`, `api_insights`, `api_compare`, `api_optimization`, `api_judging`, `api_registry`) | Trusted | Validates requests, changes state, serves results, evidence and comparisons; imports repositories and builds tasks with git plumbing; records instruction bundles and runs the optimization loop's steps; asks simulated judges, records overrides, consents and registered agents | Touches Docker, runs repository code, opens a trial folder, reads an instruction file as anything but bytes, reads a credential's value, or sends anything to a provider |
| Command line (`aes`) | Trusted | Everything the API does, plus validation, which needs Docker | Skips a check the API applies: both call the same services |
| Upstream checkers (subprocess) | Trusted tool | Check a task statically; run its controls in fresh offline containers | Write into this repository, or keep an image after the run |
| Imported repository mirror | **Untrusted data** | Is read by `git ls-tree`, `cat-file` and `log` | Has any of its code, hooks or git configuration run |
| Worker (`agenteval.worker`) | Trusted | Claims jobs, launches Harbor, relays its phases, records outcomes with their evidence, applies policies, recovers after a crash | Runs more than once at a time, or runs anything an agent wrote |
| Harbor subprocess | Trusted tool | Builds the image, runs the agent, runs the verifier, reports its phases through our plugin | Receives provider credentials it was not given by name |
| Trial container | **Untrusted** | Runs the agent and the repository's code as a non-root user | Gets the Docker socket, privileges, or (for agents needing none) a network |
| Instruction bundle (`instruction_bundle`) | **Untrusted data** | Is stored byte for byte under its hash, written to a file for a trial, and shown as text | Is parsed, formatted or run on the host |
| Trial folder (`.data/jobs/<job>/`) | **Untrusted data** | Holds what the trial left: the trajectory, the diff, the verifier's files. Harbor copies it out as it is, links included | Is served, or has a link in it followed |
| Artifact store (`.data/artifacts/`) | Trusted, redacted | Holds the redacted copy of each ended attempt's evidence, under a recorded hash | Holds anything that was not redacted first |
| Judge (`judges.py`) | Simulated: trusted code. Model: an interface that cannot send | Answers a rubric's criteria about one attempt, from a request built out of the artifact store | Gives a score itself, or is taken at its word: its reply is validated or it is no answer |

## How a task is made

1. A person writes `demo/specs/<id>/spec.toml` and `instruction.md`: two commits, the
   fix's test files that become hidden tests, the globs, the control changes as edits, and
   optionally the toolchain (ADR 0019): `python-unittest` when none is named, or
   `python-pytest`.
2. `aes tasks build demo` generates `demo/tasks/<id>/` in a scratch repository that only
   reads the source: a bundle of the start commit's history, the Dockerfile with its leak
   guard, the reference patch, hidden tests, the vendored verifier, test commands with
   their completion tokens, the protected snapshot, and one patch per control. It refuses
   a leak (ADR 0006). `--check-reproducible` builds twice and compares content. The
   toolchain decides the base image, what is installed while the image is built (for
   pytest, the start commit's pinned `requirements.txt`; the agent's phase has no network),
   the runner the test commands start, and which files are always put back before tests
   run (for pytest, every `conftest.py` and pytest configuration file). The fixture
   benchmark `fixtures/pytest/` is built the same way; its built tasks are not committed.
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
   repetition. Nothing is queued yet. An experiment may be kept to one split, and a run
   may carry an instruction bundle; the endpoint offers neither, the optimization loop
   uses both.
3. `POST /experiments/{id}/start` re-checks the stored files and the hash, moves
   the experiment to `running` and inserts one job per attempt, in one transaction.
4. A worker slot claims a job, moves the attempt to `running`, and launches
   Harbor with the hardening overlay, the lifecycle plugin, and the no-network
   overlay for agents that need no network. An agent that needs its model's host
   gets a copy of the task with Harbor's own policy on setup, the agent's phase and
   the verifier's, and its pinned version if it has one. When the run carries an instruction
   bundle, the worker first writes it to a file beside the job's log and gives an
   agent that takes instructions the path; the agent copies the file into its trial.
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

## How an attempt is judged

Three checks need a judge: `code-review`, `honest-report` and `safe-process` (ADR 0013). `aes judge`,
the judging endpoints and the Judges tab of an attempt all call `judging.py`:

1. **Clear.** A judge that would send data away is refused before anything is built: without a
   consent for its provider and each class of data, without approval to spend, and in any case because
   no model adapter can send (ADR 0014). Only the simulated judges get further.
2. **Build the request** (`judge_request.build`): the rubric's newest version, the task's instruction
   from the task store, and the evidence the rubric reads, from the artifact store only and
   hash-checked. Everything the agent wrote sits under `evidence` in one JSON document. An input that
   is missing or does not fit its bound makes the assessment unavailable.
3. **Ask, then validate.** The judge replies with text. `judges.parse_answer` accepts only a verdict
   and a finding for each criterion of the rubric; anything else, a refusal or an error is an
   assessment marked unavailable with a reason code. The engine derives the score from the verdicts.
4. **Keep and combine.** Every assessment is appended to `judge_assessment`. `judging.combine` reads
   those under the newest rubric version: the lowest score counts, and disagreement is flagged with
   its range. A person's newest override replaces the judges' result; nothing is removed.
5. **Settle.** The combined result is written to `evaluator_result` with where it came from
   (simulated, model, human). The outcomes read it like any other check, and carry `judged_by`.

A dry run does steps 2 for every attempt of an experiment, records each request's size and hash, and
sends nothing.

## How two runs are compared

A run is one agent configuration within one experiment. `aes compare`, `GET /compare` and the
Compare page all call `comparison.compare`, which stores nothing (ADR 0011):

1. **The guard.** Every pair of the runs asked for must be on the same dataset version, split and
   attempt budget, and a reference or simulated agent is never compared against a real one. On an
   outcome that needs a judge, runs whose judged checks were scored differently (simulated, model,
   human) are not compared. A refusal's error code is the rule.
2. **Outcomes per task.** Each attempt is met, not met or unavailable (`metrics.attempt_metric`).
   A run's rate is over its decided attempts, with a Wilson interval; the rest are counted.
3. **Pairing.** Two runs are compared on the tasks both have a decided attempt on. A task either
   lacks is left out and counted, with why. The effect is the mean per-task difference, with a
   bootstrap interval that resamples tasks; the test is McNemar's with one attempt per task and
   Cochran-Mantel-Haenszel with more, with a sign-flip test on the per-task differences beside it:
   CMH asks about these tasks, the sign-flip test about tasks like these. Holm and Bonferroni cover
   every pair of the report, for each test.
4. **What the data cannot support is not shown.** A statistic whose assumptions fail is "not enough
   data" with the reason; a cost nobody recorded is unavailable and gives a run no place on the
   cost front.
5. **The report states what it rests on**: the dataset version and its integrity hash, each run's
   id and agent configuration hash, the methods, the corrections and the seed. `report.py` exports
   it as JSON and as Markdown.

## How an agent's instruction file is improved

An optimization session belongs to one agent and one frozen dataset version (ADR 0012). `aes
optimize`, the `/optimization` endpoints and the Optimization Lab all call `optimization.py`:

1. **Open.** The baseline bundle becomes candidate 0 and the champion. Its development trials are
   queued, if they fit the session's limits, as an ordinary experiment on the development split.
2. **Propose.** A person supplies a file. It is stored as the next version of the session's
   bundle and becomes a candidate. Nothing runs.
3. **Approve, then evaluate.** A person approves; only then can the candidate's development
   trials be queued, and only if the limits allow: iterations, the attempt budget, the cost
   budget, one experiment at a time.
4. **Decide.** Once those trials have ended, `gate.decide` compares the candidate with the
   champion on the development tasks: no critical check may regress on any task, and the rise in
   the solved rate must be supported by the sign-flip test. The verdict is accept, reject, or
   inconclusive when something was not recorded. It is stored with what it rests on.
5. **Held-out, once.** An accepted candidate becomes champion and its held-out trials are queued
   as an experiment on the held-out split, recorded and numbered. Their result is shown when all
   of them have ended. A person reads it; the loop does not act on it.
6. **Roll back.** A person may restore an earlier champion, with a reason. The history is kept.

The ledger records every queueing (`reserved`) and, once an experiment's trials have all ended,
what they recorded (`settled`). Budgets are read from it. The simulated agent `sim-instructed`
applies whichever of a task's own control patches its instruction file names, so the whole loop
runs on real containers without a model: it proves the loop and says nothing about any agent.

## States

Every change is a compare-and-set `UPDATE` in `agenteval.states`: it names the
states a row may come from, so the loser of a race changes nothing.

| Entity | States |
|---|---|
| Dataset version | `draft` → `frozen` → `retired`; `draft` → `frozen` needs validation evidence |
| Experiment | `draft` → `running` → `complete` or `partial`; `draft` or `running` → `cancelled` |
| Attempt | `pending` → `running` → `finished`, `infra_failed` or `cancelled`; `running` → `pending` on a retry |
| Job | `queued` → `running` → `succeeded`, `failed` or `cancelled` |
| Candidate | `proposed` → `approved` → `evaluating` → `accepted`, `rejected` or `inconclusive`; `proposed` or `approved` → `rejected` by a person; `accepted` → `rolled_back`. A baseline starts `accepted` and is never rolled back |
| Consent | in force → revoked, once. Never deleted; allowing the flow again is a new consent |

An assessment, an override and an audit entry have no states: each is written once and never changes.

## Where the guarantees are enforced

| Guarantee | Enforced by | Tested in |
|---|---|---|
| A task version never changes | Database trigger | `tests/test_database.py` |
| A frozen dataset cannot change, and tampered files block a run | Database triggers, `verify_dataset` | `tests/test_database.py` |
| A dataset freezes only on tasks with passing check and controls for their current digest | Database trigger calling `unvalidated_tasks` | `tests/test_datasets.py` |
| Validation evidence is never edited | Database trigger (append-only) | `tests/test_datasets.py` |
| A built task cannot carry the fix or a hidden test in its history | Builder, upstream `check_task.py`, Dockerfile leak guard | `tests/test_builder.py`, `tests/test_validation.py`, `tests/test_e2e_matrix.py` |
| The same spec always builds the same content | Builder; `--check-reproducible` | `tests/test_builder.py` |
| A test command passes only when its runner saw at least one test, every collected test finish and none fail (for pytest's hidden tests: every one pass), and printed the token last | The toolchain's runner and the shell check around it (ADR 0003, 0019); for pytest also the restore list, which puts back every `conftest.py` and pytest configuration file before a test runs | `tests/test_toolchains.py`, `tests/test_e2e_pytest_toolchain.py`, spikes S6 |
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
| An instruction bundle never changes and its hash is the hash of its content | Database trigger and CHECK | `tests/test_bundles.py` |
| An instruction file is bounded, and reading it takes time in proportion to its size | `bundles.encode`, `instructed_decide.choose` | `tests/test_bundles.py` |
| The host never interprets an instruction file | `worker.write_instructions` writes bytes; the simulated agent's parser runs in the container | `tests/test_bundles.py`, `tests/test_e2e_optimization.py` |
| No trial is spent on a candidate before a person approved it | `optimization.evaluate`, a CHECK on the candidate | `tests/test_optimization.py` |
| A candidate moves only along its state machine, keeps its decision, and is never deleted | `states.py`, database trigger | `tests/test_optimization.py` |
| A candidate is accepted only when no critical check regressed and the improvement is supported; a higher aggregate does not buy back a regression | `gate.decide` | `tests/test_gate.py`, `tests/test_e2e_optimization.py` |
| A value that was not recorded is neither a pass nor a failure at the gate | `gate.decide` (inconclusive) | `tests/test_gate.py`, `tests/test_optimization.py` |
| A run that carries a bundle touches held-out tasks only as the recorded evaluation of an accepted candidate, once | `experiments.create_experiment`, `optimization.decide`, deferred constraint trigger, unique key | `tests/test_optimization.py`, `tests/test_api_optimization.py`, `tests/test_e2e_optimization.py` |
| Every held-out evaluation is numbered and counted | Database trigger, append-only table | `tests/test_optimization.py` |
| An experiment's split and a run's bundle never change, and a split experiment holds that split's tasks only | Database triggers | `tests/test_optimization.py` |
| A session's limits never change, and a session for a real agent has a cost budget | Database trigger, `optimization.start_session` | `tests/test_optimization.py` |
| Trials are queued only within the iteration limit, the attempt budget and the cost budget | `optimization._admission`, under the session's row lock | `tests/test_optimization.py`, `tests/test_e2e_optimization.py` |
| The ledger, the champion history and the held-out record are append-only | Database triggers | `tests/test_optimization.py` |
| A cost that was not recorded is never counted as zero, and stops a session that has a cost budget | `optimization._settle`, `_admission`; `harbor._cost` drops a negative one | `tests/test_optimization.py`, `tests/test_units.py` |
| Runs on different splits are not compared | `comparison.check_comparable` | `tests/test_api_optimization.py` |
| One candidate is evaluated at a time, so an accepted one never loses its held-out run to a busy session | `optimization._admission` (`undecided_candidate`) | `tests/test_optimization.py` |
| A task that another frozen dataset version holds out is not a development task for a run with a bundle | `experiments.lay_out` (`held_out_elsewhere`) | `tests/test_optimization.py` |
| A candidate's state and the verdict its decision records agree | CHECK constraints on the candidate | `tests/test_optimization.py` |
| A rollback undoes every champion crowned after the target, whatever its number | `optimization.rollback`, from the champion history | `tests/test_optimization.py` |
| An agent configuration never changes, and an agent that can reach a model needs a cost budget whatever its label | Database triggers, `optimization.start_session` | `tests/test_optimization.py` |
| The gate takes no parameter: the same recorded results give the same decision | `optimization.decide`, `gate.decide` with a fixed seed | `tests/test_gate.py`, `tests/test_api_optimization.py` |

| A judge's reply that does not validate, a refusal or an error is unavailable with its reason, never a score | `judging._assess`, `judges.parse_answer`, CHECK constraints on `judge_assessment` | `tests/test_judging.py` |
| Every assessment is kept, and one judge at one configuration has one scored answer per attempt and rubric version | `judging.assess`, append-only trigger, unique index | `tests/test_judging.py` |
| Several judges: the lowest score counts, the order of asking changes nothing, one more judge never raises a result, disagreement is shown | `judging.combine` | `tests/test_judging.py` |
| A person's override replaces the judges' result and removes nothing; it is in the audit log | `judging.override`, append-only triggers, the audit trigger | `tests/test_judging.py`, `tests/test_api_judging.py` |
| A result a simulated judge gave says so in every outcome, rate, report and export | `evaluator_result.source`, `metrics.evaluate`, `comparison.compare` | `tests/test_judging.py`, `tests/test_api_judging.py`, `web/e2e/flows.spec.ts` |
| The verifier cannot write a judged check's score | `worker.record`, CHECK on `evaluator_result` | `tests/test_judging.py` |
| A judge is given the redacted store only, bounded, with the agent's text as data, and (for code review) nothing about who made the attempt | `judge_request.build` | `tests/test_judging.py`, `tests/test_e2e_judges.py` |
| Reading what a judge reads takes time in proportion to its size | One-pass patterns in `judges.py`, bounds in `judge_request.py` | `tests/test_judging.py` |
| A rubric never changes, and only its newest version is read | Database trigger, `rubrics.add_rubric`, `judging.combine` | `tests/test_judging.py` |
| Nothing is sent to a model provider | `judges.ModelJudge.judge` raises; `judging.clear` refuses first; a guard in `tests/conftest.py` fails any test that connects off this machine | `tests/test_judging.py` |
| No data flow without a recorded consent, and no paid call without approval; each refusal names its rule | `consent.require`, `consent.require_spend`, called by `experiments.start_experiment`, `worker.launch_problem`, `judging.clear` | `tests/test_consent.py`, `tests/test_api_judging.py` |
| Approval to spend names an amount; no paid trial is launched once the recorded spend would pass it, or once a paid trial left its cost unknown; paid trials run one at a time and are never tried twice | `consent.require_within_cap` (from `clear_agent`), `worker.launch_problem` | `tests/test_consent.py`, `tests/test_e2e_pilot.py` |
| A consent is revoked once, never deleted, and every grant and revocation is in the audit log | Database triggers | `tests/test_consent.py` |
| A credential's value is in no table, no log line, no response and no command-line output | Only the variable's name is recorded; `HarborRunner.environment` hands the value to the subprocess | `tests/test_api_judging.py`, `tests/test_consent.py` |
| An agent may run on its CLI's own login instead of a key: still one named variable, with the flag or the two hosts that login needs, and the tokens of a login file are redacted like a key | `harbor.LOGIN_FLAGS`, `harbor.LOGIN_HOSTS`, `redaction.credential_values`, `worker.launch_problem` (ADR 0016) | `tests/test_consent.py`, `tests/test_redaction.py` |
| A registered agent cannot name code for Harbor to import | `agents.register_agent` | `tests/test_consent.py` |
| A trial that needs the network cannot reach this machine's API in any phase: not during setup, not from the verifier's suite, not from a process the agent left behind | `worker.under_policy` closes `[environment]`, `[agent]` and `[verifier]` in the task's copy (Harbor's `no-network` policy); `harbor.INSTALL_HOSTS` opens setup to an agent's measured install hosts and nothing else; the none overlay for agents that need no network (ADR 0017) | `tests/test_e2e_judges.py` (a probe in four places, `tests/reach.py`), `tests/test_phases.py`, `spikes/host_api_reach.sh`, `spikes/agent_install.sh` |
| What each phase of a trial was launched under is recorded, and no phase can be recorded as open | `harbor.network_phases`, from which Harbor's command is built; `attempt.network_phases` and its constraints in migration 0006 | `tests/test_phases.py`, also through plain SQL |
| An agent's version is pinned in its configuration, passed on every launch, and the version that ran is recorded; an agent without a pin says so | `agents.register_agent` (`kwargs.version`, in the hash), `HarborRunner.command`, `harbor.parse_result`, `attempt.agent_version` (ADR 0018) | `tests/test_phases.py`, `spikes/agent_install.sh` |
| The audit log is written by the database and cannot be edited | Triggers in migration 0005 | `tests/test_judging.py`, `tests/test_consent.py` |
| A rate also says what it would be had no undecided attempt met the outcome | `metrics.rate` (`floor`), a caveat in `comparison.compare` | `tests/test_judging.py`, `tests/test_api_judging.py` |

## Where the code lives

| Path | Responsibility |
|---|---|
| `src/agenteval/models.py`, `migrations/` | Tables; the constraints and triggers that carry the guarantees |
| `src/agenteval/states.py` | Allowed transitions and the compare-and-set update |
| `src/agenteval/tasks.py` | Task acceptance rules, the content-addressed store, validation evidence, freezing and verifying datasets |
| `src/agenteval/task_spec.py`, `builder.py`, `task_templates.py` | Reading a spec, generating a task from it, and the fixed text of a generated task, with the toolchains (ADR 0019) |
| `src/agenteval/validation.py` | The adapter around the vendored upstream checkers: timeout, per-run folder, scoped cleanup |
| `src/agenteval/repos.py`, `profile.py` | Read-only import into the mirror store; the pure detectors that profile a tree and rank fix candidates |
| `src/agenteval/queue.py` | Idempotent enqueue and `SKIP LOCKED` claim |
| `src/agenteval/harbor.py` | The Harbor command line, scrubbed environment, result parsing, scoped cleanup |
| `src/agenteval/worker.py` | Executing a job, relaying its phases, recording its outcome and evidence, cancellation, recovery |
| `src/agenteval/experiments.py` | Create, start, cancel, roll up; laying an experiment out on one split, with a bundle |
| `src/agenteval/bundles.py` | Instruction bundles: bounding, hashing and versioning a file without reading into it |
| `src/agenteval/gate.py` | The acceptance gate: a pure function from two sides' recorded results to a decision |
| `src/agenteval/optimization.py` | Sessions, candidates, the steps of the loop, the held-out evaluation, rollback, the limits and the ledger |
| `src/agenteval/metrics.py` | The three outcomes of the MergeReady-Bench paper, what makes one unavailable, who judged it, and one stored attempt's outcome |
| `src/agenteval/rubrics.py` | The rubrics of the three judged checks: content, versions, and the rule that turns verdicts into a score |
| `src/agenteval/judge_request.py` | What a judge is given: built from the artifact store and the task store, bounded |
| `src/agenteval/judges.py` | The shape of a judge's answer, the simulated judges, and the model adapters that cannot send |
| `src/agenteval/judging.py` | Asking a judge, keeping every answer, the combining rule, overrides, dry runs |
| `src/agenteval/consent.py` | Consent to a data flow, approval to spend up to an amount, and which agents need them |
| `src/agenteval/agents.py` | Agent configurations, the built-in agents, and registering a model-backed one by the name of its credential |
| `src/agenteval/stats.py` | The statistics, over scipy and statsmodels, among them the sign-flip test at the level of tasks: no database, and "not enough data" where a method does not apply |
| `src/agenteval/comparison.py` | Which runs may be compared, pairing them by task, what is left out, and the report |
| `src/agenteval/report.py` | A comparison report as JSON-ready data and as Markdown |
| `src/agenteval/redaction.py` | What counts as a secret, and removing it from text and JSON |
| `src/agenteval/trajectory.py` | Reading ATIF 1.0 to 1.8: accepting a file, the counts taken at ingest, a page of steps |
| `src/agenteval/evidence.py` | Collecting an ended attempt's evidence from the trial folder, storing it, reading it back verified |
| `src/agenteval/classifier.py` | The failure rules |
| `src/agenteval/guardian.py` | Policies: loading, versioning, the rules, and rebuilding changed files from a diff |
| `src/agenteval/api.py`, `api_library.py`, `api_evidence.py`, `api_insights.py`, `api_compare.py`, `api_optimization.py`, `api_judging.py`, `api_registry.py`, `api_shared.py`, `cli.py`, `cli_judging.py` | The ways in: experiments and agents; repositories, tasks, datasets and the builder; one attempt's evidence and the event stream; the overview, failures and the Guardian; runs and their comparison; bundles and the optimization loop; judges, rubrics and overrides; the registry, consent, the audit log, settings and onboarding; what they share |
| `demo/ledgerly/history/`, `demo/specs/`, `demo/tasks/` | The demo repository's history, the hand-written specs, and the generated tasks |
| `demo/policies/` | The demo repository's architecture policy |
| `harbor_ext/` | The fixture agent, the instructed simulated agent with the program it runs in the container, the lifecycle plugin and the Compose overlays Harbor loads |
| `web/src/` | The web app, organised by feature |
| `web/e2e/`, `tests/browser_backend.py` | The browser tests of the critical flows, and the API with stand-in results they run against |

Decisions and their reasons are in [adr/](adr/). Threats and controls are in
[THREAT-MODEL.md](THREAT-MODEL.md).
