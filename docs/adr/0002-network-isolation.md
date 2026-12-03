# ADR 0002: Two network modes, and the one we actually enforced is recorded

Date: 2026-12-03. Status: accepted.

## Context

A task's fix must not be reachable from inside a trial. Harbor offers a
`no-network` policy through an egress-control sidecar. Spike S1 measured it on
this machine: HTTPS is blocked, but DNS still resolves. Real agents cannot be
cut off completely, because Claude Code and Codex must reach their model API.

## Decision

- **Agents that need no network** (`oracle`, `nop`, fixture) run with our
  Compose overlay `harbor_ext/no-network.compose.yaml` (`network_mode: none`).
  The container has only a loopback interface. S1e shows DNS and HTTPS blocked
  and S1f shows grading still works.
- **Agents that need their model API** run under Harbor's policy with only that
  host allowed. That mode carries the DNS gap.
- **Every attempt records `network_enforcement`**: `none-overlay`,
  `harbor-policy` or `open`. Reports show it, and nothing claims stricter
  isolation than was applied.

## Consequences

- Zero-cost runs get strict isolation on any kernel, with no dependence on
  nftables support.
- Real-agent runs on Docker Desktop can leak through DNS. For the demo
  repository this is harmless, because its fixes are not published anywhere.
  For public repositories it is a stated limitation.
- `spikes/run_all.sh` reports the gap on every run and says so when it
  disappears, so this record gets revisited.

## Alternatives

- **Trust Harbor's policy for everything.** Rejected: measured as leaking.
- **Run real agents on an open network.** Rejected as the default: it gives up
  the HTTPS block that does work.
