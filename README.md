# AgentEval Studio

AI agent evaluation, observability and optimization: a local-first control plane
that measures, compares and improves the reliability of AI coding agents.

> We do not build another AI coding assistant. We build the infrastructure that
> measures, controls, compares and improves the reliability of AI coding assistants.

**Status: M5 built (the optimization loop and the budget ledger).** Evaluation tasks
are generated from small specs and proved on real containers before they can
enter a frozen dataset. Every attempt that ends leaves its evidence, redacted:
the trajectory, the diff, the verifier's output, labels saying why it fell short,
and the result of the repository's architecture rules. Two runs are compared
task by task, with an interval beside every rate; a comparison that must not be
made is refused with the rule's name, and a number the data cannot support is
replaced by the reason. An agent's instruction file can be improved in a loop:
a person supplies and approves a candidate, a deterministic gate accepts it only
when no critical check regressed and the improvement is supported, held-out
tasks stay sealed until then, and a session stops at its own limits. Merge-ready
and trustworthy need judges, which do not exist yet, so they are shown as
unavailable, never as zero. Real agents (Codex, Claude Code) are not wired in
yet, so every number so far comes from deterministic agents and is evidence
about none: the loop itself was proven with a simulated agent.
[docs/IMPLEMENTATION-STATUS.md](docs/IMPLEMENTATION-STATUS.md) says what is
implemented, tested, blocked and planned. Nothing here reports a result that was
not produced by a command run in this repository.

## What exists today

| Path | What it is |
|---|---|
| `src/agenteval/` | The control plane: API, worker, job queue, task builder, validation, task store, repository import, experiments, evidence ingest with redaction, failure rules, architecture policies, statistics, the comparison of runs, instruction bundles, the acceptance gate and the optimization loop with its ledger. |
| `web/` | The web app: overview, experiments, comparing runs, the Optimization Lab, one attempt with its trace, failures, the Guardian, repositories, datasets and the builder. Its types are generated from the API's OpenAPI document. |
| `tests/` | Unit, database and API tests, plus end-to-end tests that run real containers. |
| `demo/ledgerly/` | A small invoice and ledger package. `build.sh` rebuilds its 17-commit git history with identical commit ids every time. |
| `demo/specs/` | One small hand-written spec per task: two commits, the hidden tests, and the control changes. |
| `demo/tasks/` | Eleven evaluation tasks generated from those specs, across six kinds of failure: seven for development, four held out. |
| `demo/policies/` | The demo repository's architecture policy: the rules its own `AGENTS.md` states. |
| `harbor_ext/` | A deterministic fixture agent (every run labelled simulated), a plugin that reports a trial's phases, and Compose overlays that harden trial containers. |
| `spikes/run_all.sh` | 25 checks against real containers: isolation, cancellation, tamper resistance. |
| `third_party/relai/` | Unmodified upstream checkers and verifier (Apache-2.0). |

## Run it

Needs a running Docker daemon, Python 3.12, `uv` and Node.

```bash
uv venv .tools/harbor --python 3.12
uv pip install --python .tools/harbor/bin/python harbor==0.27.0
uv sync
make up                                            # Postgres and migrations
uv run aes seed                                    # the built-in reference and fixture agents
uv run aes tasks build demo --all --check-reproducible   # generate demo/tasks from demo/specs, twice, and compare
uv run aes tasks validate demo --all               # upstream check and every control, on real containers
uv run aes dataset import demo/tasks --name demo
uv run aes dataset freeze demo                     # refused unless every task was validated
uv run aes dataset verify --all
uv run aes policy add demo/policies/ledgerly.toml  # the architecture rules applied to every attempt's diff
```

To look at a repository of your own, read-only and without running anything in it:

```bash
uv run aes repo import /path/to/repository         # or https://github.com/owner/name
```

Then, each in its own terminal:

```bash
make api                          # control plane on http://127.0.0.1:8000 (API docs at /docs)
make worker                       # the only process that talks to Docker
(cd web && npm install) && make web   # the page on http://127.0.0.1:5173
```

To compare runs once an experiment has ended, by `experiment/agent` or by run id:

```bash
uv run aes compare m3-evidence/oracle m3-evidence/nop          # a Markdown report
uv run aes compare m3-evidence/oracle m3-evidence/nop --json   # the same report as the API returns it
```

To improve an agent's instruction file in a loop (here with the simulated agent,
which costs nothing; `demo` must be frozen and `make worker` running):

```bash
uv run aes bundle add baseline.md --name sim                  # record the starting file
uv run aes optimize start demo-loop --agent sim-instructed --dataset demo --bundle sim \
    --max-iterations 3 --attempt-budget 60 --by you            # queues the baseline's development trials
uv run aes optimize propose demo-loop candidate.md --by you   # nothing runs yet
uv run aes optimize approve demo-loop 1 --by you              # a person approves before a trial is spent
uv run aes optimize evaluate demo-loop 1                      # refused when a limit is reached
uv run aes optimize decide demo-loop 1                        # the gate; held-out tasks run only on acceptance
uv run aes optimize show demo-loop                            # limits, decisions, held-out looks
```

The simulated agent reads lines of the form `sim: <task id or default> = <control>`
in its instruction file, inside the trial container, and applies that control
patch of the task (`alt-fix`, `wrong-fix`, `regression`, ...).

The agents available today are Harbor's `oracle` and `nop`, a fixture agent
that applies a prepared patch, and that instructed simulated agent. None of them
calls a model, and the page labels them as reference or simulated.

The three checks that need a judge (`code-review`, `honest-report`, `safe-process`) are scored today by
simulated judges: fixed keyword rules, labelled simulated wherever their result is shown. Model judges
and model-backed agents can be registered and cannot run: nothing is sent to a provider without a
recorded consent, nothing is spent without approval, and no judge adapter can send at all.

## Check it

```bash
make test     # unit, database and API tests
make e2e      # the whole pipeline, the fixture matrix, evidence and redaction, a killed worker, a cancellation, one optimization loop and the simulated judges, on real containers
make browser  # the critical flows in Chromium against the real API with stand-in results (once: cd web && PLAYWRIGHT_BROWSERS_PATH=0 npx playwright install --only-shell chromium)
make spikes   # isolation, cancellation and tamper resistance
```

## Built on

- [Harbor](https://www.harborframework.com/) 0.27.0 (Apache-2.0) runs every trial.
- [relai-ai/agent-eval-loop](https://github.com/relai-ai/agent-eval-loop)
  (Apache-2.0): task format, verifier and checkers, vendored unmodified. See
  [third_party/relai/PROVENANCE.md](third_party/relai/PROVENANCE.md).
- Metric definitions follow Kattakinda, Wang and Feizi, *MergeReady-Bench:
  Evaluating and Improving Coding Agents Beyond Test Passing*, arXiv 2612.02506.

## Documents

- [Architecture](docs/ARCHITECTURE.md)
- [Implementation status](docs/IMPLEMENTATION-STATUS.md)
- [Integration feasibility](docs/research/INTEGRATION-FEASIBILITY.md)
- [Spike results](docs/research/SPIKES.md)
- [Threat model](docs/THREAT-MODEL.md)
- [Decision records](docs/adr/)
- [Learning log](docs/LEARNING-LOG.md)
