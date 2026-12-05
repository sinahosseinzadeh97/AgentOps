# AgentEval Studio web app

The web app shows imported repositories and datasets, builds tasks from their specs, and runs experiments.
It uses Vite, React, TypeScript, Tailwind, and TanStack Query.

| Location in `src/` | Responsibility |
| --- | --- |
| `main.tsx` | Entry point and query client |
| `App.tsx` | Header, view navigation, current view |
| `index.css` | Colour tokens, typography, focus styles |
| `api-types.ts` | Generated API schemas |
| `shared/api.ts` | Requests, errors, pagination, readiness |
| `shared/ui.tsx`, `shared/layout.tsx`, `shared/forms.tsx` | Shared presentation |
| `shared/navigation.ts` | URL view and selection parameters, browser history |
| `shared/agents.tsx`, `shared/agent-groups.ts` | Agent kind labels and separate model / reference tables |
| `shared/metrics.tsx`, `shared/metric-definitions.ts` | Outcome and rate values, metric names and unavailable reasons |
| `shared/evidence.tsx` | Plain-text evidence blocks, checks, artifacts and redaction counts |
| `shared/intervals.tsx` | A value on a fixed scale with its interval, or marked as having none |
| `features/overview/` | State and evidence counts, recent experiments, rate explanations |
| `features/attempts/` | Attempt summary, trace, diff, verifier and typed evidence client |
| `features/failures/` | Failure labels, per-agent counts and recorded evidence |
| `features/guardian/` | Policy versions, rules and recorded evaluations |
| `features/experiments/` | Experiments page, comparison, attempts, form, typed API client and lifecycle stream |
| `features/compare/` | Compare page: run picker, rates with intervals, pair-by-pair tests, cost fronts, refusals, exports |
| `features/optimization/` | Optimization Lab: sessions, limits, candidates with their decisions, sealed held-out results, the ledger |
| `features/attempts/JudgesTab.tsx` | One attempt's judged checks: each judge's answer, the combined result with who judged, and a person's override |
| `features/agents/` | The registry: agents and judges with what ran here, their configuration hash and the name of their credential; rubrics |
| `features/settings/` | The theme, the spend switch, consents to data flows (grant and revoke), credentials by name |
| `features/audit/` | The audit log: overrides, consents, registered agents |
| `features/onboarding/` | What a fresh installation still needs, read from what is recorded |
| `e2e/`, `playwright.config.ts` | Browser tests of the critical flows (`npm run browser`), against `tests/browser_backend.py` |
| `features/repositories/` | Repositories page, import form, intelligence, typed API client |
| `features/datasets/` | Datasets page, detail, form, typed API client |
| `features/builder/` | Builder page, spec detail, typed API client |

Run these commands in `web/`:

```sh
npm install
npm run dev
npm run lint
npm run build
```

After an API change, run `make api-types` from the repository root.
API types are generated from OpenAPI and are never written by hand.
Do not edit `src/api-types.ts`.

The app talks only to the API. Set `VITE_API_URL` to change its address;
the default is `http://127.0.0.1:8000`.

An unrecorded value is shown as unavailable, never as zero.
A comparison the API refuses is shown as refused, with the rule; a number the data cannot support is shown as missing, with the reason.
A validation verdict is unavailable until its checker has run on that content.
Evidence shown in the app is redacted by the backend before storage; the app renders it as plain text.
