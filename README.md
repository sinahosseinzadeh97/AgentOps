# AgentEval Studio

AI agent evaluation, observability and optimization: a local-first control plane
that measures, compares and improves the reliability of AI coding agents.

> We do not build another AI coding assistant. We build the infrastructure that
> measures, controls, compares and improves the reliability of AI coding assistants.

**Status: M0 to M6 built, and the cost gate passed with one real trial (2026-12-06).**
Evaluation tasks are generated from small specs and proved on real containers before
they can enter a frozen dataset. Every attempt that ends leaves its evidence, redacted:
the trajectory, the diff, the verifier's output, labels saying why it fell short, and
the result of the repository's architecture rules. Two runs are compared task by task,
with an interval beside every rate; a comparison that must not be made is refused with
the rule's name, and a number the data cannot support is replaced by the reason. An
agent's instruction file can be improved in a loop behind a deterministic gate and a
sealed held-out split. Three checks that no test can compute are scored by judges;
today's judges are fixed keyword rules, labelled simulated wherever their result is
shown. Nothing is sent to a model provider without a recorded consent, and nothing is
spent without an approval that names an amount.

One real agent has run here, once: Codex, on one demo task, and it did not solve it.
Every other number comes from reference and simulated agents and is evidence about no
agent. [docs/FINAL-REPORT.md](docs/FINAL-REPORT.md) says what was built, what each
review found, what is tested and what is not.
[docs/IMPLEMENTATION-STATUS.md](docs/IMPLEMENTATION-STATUS.md) is the current state,
row by row. Nothing here reports a result that was not produced by a command run in
this repository.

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

### A first result

Open the page, choose "New experiment", pick the dataset `demo`, the agents `oracle` and
`nop`, one attempt per task, and start it. Or do the same through the API:
[docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) has the commands and the output this machine
gave. On 2026-12-06 the 22 trials took 106 seconds here: `oracle`, which applies each
task's own reference fix, solved 11 of 11, and `nop`, which does nothing, solved 0 of 11.
Those two are controls. Merge-ready and trustworthy show as unavailable, not as zero,
until a judge has assessed the attempts.

To compare runs once an experiment has ended, by `experiment/agent` or by run id:

```bash
uv run aes compare first-result/oracle first-result/nop          # a Markdown report
uv run aes compare first-result/oracle first-result/nop --json   # the same report as the API returns it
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
simulated judges: fixed keyword rules, labelled simulated wherever their result is shown. No judge
adapter can send anything to a model.

### A real agent

A model-backed agent is one of Harbor's own agents, registered by the name of its credential. It
sends repository content to a provider, so it starts only after a recorded consent and an approval
that names an amount, and it runs one trial at a time under Harbor's network policy. Read
[docs/PILOT-GATE.md](docs/PILOT-GATE.md) first: it says what leaves the machine, what stays open,
and what the one trial run so far showed.

```bash
# Codex as it is already signed in on this machine (ChatGPT sign-in), or with CODEX_API_KEY for a key
uv run aes agent add my-codex --harbor-agent codex --model gpt-6.2-sol --provider openai \
    --credential-env CODEX_AUTH_JSON_PATH --by you
uv run aes consent grant openai repository-content --by you
CODEX_AUTH_JSON_PATH=$HOME/.codex/auth.json AES_PAID_CALLS_APPROVED=1 AES_PAID_CALLS_CAP_USD=5 \
    AES_WORKER_CONCURRENCY=1 make worker
```

A sign-in puts the account's own login inside the trial container, where the agent and the code it
runs can read it: use it for repositories you trust, and a capped API key for anything else
([ADR 0016](docs/adr/0016-a-cli-s-own-login.md)). Claude Code takes the token `claude setup-token`
prints, as `--harbor-agent claude-code --credential-env CLAUDE_CODE_OAUTH_TOKEN`; that path has not
run here.

## Check it

```bash
make test     # unit, database and API tests
make e2e      # the whole pipeline, the fixture matrix, evidence and redaction, a killed worker, a cancellation, one optimization loop, the simulated judges and the pilot's rehearsal, on real containers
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

- [Final engineering report](docs/FINAL-REPORT.md)
- [One experiment, start to finish](docs/WALKTHROUGH.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Implementation status](docs/IMPLEMENTATION-STATUS.md)
- [The cost gate and the one real trial](docs/PILOT-GATE.md)
- [Integration feasibility](docs/research/INTEGRATION-FEASIBILITY.md)
- [Spike results](docs/research/SPIKES.md)
- [Threat model](docs/THREAT-MODEL.md)
- [Decision records](docs/adr/)
- [Learning log](docs/LEARNING-LOG.md)
