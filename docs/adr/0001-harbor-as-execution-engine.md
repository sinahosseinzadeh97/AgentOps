# ADR 0001: Harbor executes every trial

Date: 2026-12-03. Status: accepted (Sina chose it over an in-house sandbox).

## Context

Every attempt must run in an isolated, resource-limited, ephemeral environment,
and the platform must drive Claude Code and Codex. Harbor 0.27.0 (Apache-2.0)
already does container lifecycle, CPU and memory limits, per-phase network
policy, and ships `claude-code`, `codex`, `oracle` and `nop` agents. It is also
the harness the upstream repository and MergeReady-Bench use, so their tasks are
in its format.

## Decision

Harbor runs every trial, behind our own `Runner` interface. The worker starts
one pinned `harbor run` process per attempt and treats the trial directory
(`result.json`, `agent/trajectory.json`, `verifier/`) as the contract. We do not
import Harbor's Python API: its changelog carries breaking changes per release,
while `result.json` is versioned.

## Consequences

- We inherit Harbor's isolation and its gaps. What Harbor does not do by default
  is ours to add and test: non-root agent user, process limit,
  `no-new-privileges`, strict no-network (ADR 0002).
- The pinned version is part of every result's provenance.
- Original engineering goes where upstream has none: task building, statistics,
  acceptance gates, budgets, failure analysis, policy enforcement.

## Alternatives

- **Own Docker sandbox.** Weeks of work to re-create a weaker Harbor, a larger
  attack surface to defend, and no compatibility with public benchmark tasks.
- **Harbor's Python API.** Tighter integration, but couples us to internals that
  change between releases and makes cancellation and version pinning harder.
