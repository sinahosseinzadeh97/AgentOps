# AgentEval Studio

A local-first control plane that evaluates, compares and improves AI coding
agents. It runs every trial through Harbor in Docker, grades with the upstream
RELAI verifier, and keeps the evidence behind every score. The engineering
operating model in `~/.claude/CLAUDE.md` applies; this file holds only what is
specific to this repository.

## Read first

| Document | What it tells you |
|---|---|
| `docs/IMPLEMENTATION-STATUS.md` | What is implemented, tested, blocked and planned. Update it at the end of every milestone. |
| `docs/ARCHITECTURE.md` | The pieces, how one experiment travels, where each guarantee is enforced. |
| `docs/adr/` | Decisions and why. Add one when a decision has long-term consequences. |
| `docs/THREAT-MODEL.md` | Trust zones, threats, and what is not claimed. |
| `docs/LEARNING-LOG.md` | What Sina has been taught and what is still open. |
| `docs/FINAL-REPORT.md` | What was built in each milestone, what each review found, what is tested and what is not. |
| `docs/PILOT-GATE.md` | The cost estimate, the gates in front of a real agent, and the record of the one real trial. |
| `~/.claude/plans/pasted-content-id-dd76-master-valiant-unicorn-of-2de3533c-9a69-4172-8e7c-6be8ee8c9143.md` | The approved milestone plan (M0 to M7). |

## Stack

Python 3.12 with uv, FastAPI, SQLAlchemy 2, Alembic, Postgres 16 (Compose, port
54329), Harbor 0.27.0 in `.tools/harbor`, Vite with React and TypeScript in `web/`.

## Commands

```bash
make up        # Postgres and migrations
make test      # unit, database and API tests
make e2e       # real Harbor trials in Docker
make browser   # the critical flows in Chromium (Playwright), against stand-in results
make spikes    # isolation, cancellation and tamper checks
make api       # control plane on :8000
make worker    # the only process that talks to Docker
make web       # results page on :5173
make api-types # regenerate web types after changing the API
```

## Rules for this repository

- **Never fabricate a result.** Report only what a command run here produced.
  A value that was not recorded is unavailable, never zero.
- **The Docker daemon is shared with other projects.** Clean up by this
  project's own names only. Never prune globally.
- **`third_party/relai/` is vendored unmodified.** Do not edit it; its hashes are
  recorded in `PROVENANCE.md`.
- **Paid model calls need Sina's approval first**, with a measured estimate.
  Until then real-agent adapters are labelled unverified.
- **Simulated and reference agents are always labelled as such** and are never
  compared against real agents.
- A change to the API is followed by `make api-types`.
- Commit only when Sina asks.
