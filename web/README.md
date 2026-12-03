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
| `features/experiments/` | Experiments page, detail, form, typed API client |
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
A validation verdict is unavailable until its checker has run on that content.
