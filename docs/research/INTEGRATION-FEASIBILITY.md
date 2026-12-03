# Integration feasibility: agent-eval-loop, Harbor, MergeReady-Bench

Written 2026-12-03, before any integration code. It records what the upstream
projects actually do, as opposed to what their READMEs say.

**How this was established.** The upstream repository was read file by file at
commit `fc589ea`, and Harbor's source at tag `v0.27.0`, by research passes whose
findings I reviewed. I then ran the parts we depend on myself: `check_task.py`,
`controls.py`, `coding_checks.py protect`, and Harbor with `oracle`, `nop` and a
custom agent (see [SPIKES.md](SPIKES.md)). Claims marked *read, not run* rest on
source reading only.

## What upstream is

`relai-ai/agent-eval-loop` (Apache-2.0) is **not a library**. Its
`pyproject.toml` sets `package = false`; there is no SDK, HTTP API or backend.
It is seven natural-language skills for a coding agent, plus standalone
Python scripts that use only the standard library.

Harbor (Apache-2.0, 0.27.0) is the harness that runs tasks in containers. The
MergeReady-Bench paper (arXiv 2612.02506) defines the metrics; its public
dataset holds 10 of 50 tasks, in Harbor's format.

## Classification

| Capability | Verdict | Notes |
|---|---|---|
| Task validation and leak guards (`check_task.py`) | Usable as is | Run here. Needs `--relai-dir`; the task folder's name must equal its id. |
| Pre-freeze controls (`controls.py`) | Usable behind an adapter | Run here. No JSON on stdout; the adapter reads its record file. It never removes its image and uses fixed timeouts. |
| In-container verifier (`coding_checks.py`, `test.sh`) | Usable as is | Run here. One finding: it trusts exit status (ADR 0003). |
| Digest and freezing (`freeze.py`) | Reuse the digest only | Its state lives in a JSON file; ours lives in the database. *Read, not run.* |
| Instruction-file setups (`apply_setup.py`) | Usable behind an adapter | Planned for the optimization loop. *Read, not run.* |
| Run summaries (`summarize.py`) | Not used at run time | Reports the sign of a difference only. Kept as a cross-check for our metrics. *Read, not run.* |
| Example judge (`examples/judge.py`) | Not used | Sends provider request fields that could not be verified. |
| Container execution, Claude Code and Codex runners | Harbor | Behind our `Runner` interface (ADR 0001). |
| Building tasks from PRs or history | Independent implementation | Upstream: prose only. |
| Optimization loop, accept or reject, regression gate | Independent implementation | Upstream: prose only; "no default confidence gate". |
| Statistical significance | Independent implementation | Absent upstream. |
| Budget enforcement | Independent implementation | Absent upstream, apart from one pilot prompt. |
| Shared judge rubrics | Independent implementation | Upstream describes them; the files are not shipped. |
| Trace review, discovery, scenario design | Not adopted | Prose for an agent to follow. |

## What needs paid model access

Real agent attempts, LLM judges and trace triage. Everything else runs offline:
every checker, the controls, the verifier, and Harbor's `oracle` and `nop`.
The paper measured about $0.04 to $0.51 per agent attempt and about $0.89 per
judged attempt.

## Limits found

- Scores for old runs are read against the task's *current* evaluator
  definitions, because Harbor does not record the definitions it used. Our
  dataset versions are immutable for that reason.
- The paper's judges are not validated against human reviewers and share a
  model with one evaluated agent. Our judges must allow another model family
  and human override.
- Only 10 benchmark tasks are public, about 360 MB, and the authors say scores
  on them are not comparable with the paper's.
- Harbor's defaults leave gaps that we close ourselves (ADR 0002 and the
  hardening overlay).

## Security boundaries we need

A non-root agent user, no Docker socket, no privileged mode, strict no-network
where possible, process, memory and CPU limits, and a grader that does not trust
the graded code. All of these were tested in the spikes. See
[THREAT-MODEL.md](../THREAT-MODEL.md).

## Licence and attribution

Both projects are Apache-2.0. Vendored files are unmodified, carry the licence,
and are listed with hashes in
[third_party/relai/PROVENANCE.md](../../third_party/relai/PROVENANCE.md). The
paper is cited wherever its metric definitions are used. Benchmark tasks keep
their upstream licences and are not redistributed here.

## Decision

Integrate at two seams: Harbor's command line and trial directory, and the
upstream task format with its checker scripts. Everything upstream leaves to an
agent's judgment becomes deterministic code of our own.
