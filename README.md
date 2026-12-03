# AgentEval Studio

AI agent evaluation, observability and optimization: a local-first control plane
that measures, compares and improves the reliability of AI coding agents.

> We do not build another AI coding assistant. We build the infrastructure that
> measures, controls, compares and improves the reliability of AI coding assistants.

**Status: M1 complete (walking skeleton).** An experiment can be created from the
page, run on real containers by the worker, and read back with the evidence
behind each score. Real agents (Codex, Claude Code) are not wired in yet.
[docs/IMPLEMENTATION-STATUS.md](docs/IMPLEMENTATION-STATUS.md) says what is
implemented, tested, blocked and planned. Nothing here reports a result that was
not produced by a command run in this repository.

## What exists today

| Path | What it is |
|---|---|
| `src/agenteval/` | The control plane: API, worker, job queue, task store, experiments. |
| `web/` | The results page. Its types are generated from the API's OpenAPI document. |
| `tests/` | Unit, database and API tests, plus end-to-end tests that run real containers. |
| `demo/ledgerly/` | A small invoice and ledger package. `build.sh` rebuilds its git history with identical commit ids every time. |
| `demo/tasks/` | One evaluation task built from a historical fix, accepted by the upstream checkers and by Harbor. |
| `harbor_ext/` | A deterministic fixture agent (every run labelled simulated) and Compose overlays that harden trial containers. |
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
uv run aes dataset import demo/tasks --name demo
uv run aes dataset freeze demo
```

Then, each in its own terminal:

```bash
make api                          # control plane on http://127.0.0.1:8000 (API docs at /docs)
make worker                       # the only process that talks to Docker
(cd web && npm install) && make web   # the page on http://127.0.0.1:5173
```

The agents available today are Harbor's `oracle` and `nop` and a fixture agent
that applies a prepared patch. None of them calls a model, and the page labels
them as reference or simulated.

## Check it

```bash
make test     # unit, database and API tests
make e2e      # the whole pipeline, a killed worker and a cancellation, on real containers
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
