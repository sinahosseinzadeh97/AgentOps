import { defineConfig } from '@playwright/test'

const API = 'http://127.0.0.1:8010'
const WEB = 'http://127.0.0.1:5183'

// The critical flows, driven in Chromium against the real API and the real page.
// The backend is tests/browser_backend.py: a database of its own, stand-in results, no container and
// no model. Run with `npm run browser` (or `make browser`): that points Playwright at the Chromium
// installed inside node_modules. A plain `npx playwright test` needs PLAYWRIGHT_BROWSERS_PATH=0.
export default defineConfig({
  testDir: './e2e',
  workers: 1, // one backend and one database: the flows share them and run in file order
  fullyParallel: false,
  forbidOnly: true,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: 'list',
  use: { baseURL: WEB, browserName: 'chromium', trace: 'retain-on-failure' },
  webServer: [
    {
      command: 'uv run python tests/browser_backend.py',
      cwd: '..',
      url: `${API}/health`,
      timeout: 180_000,
      reuseExistingServer: false,
    },
    {
      command: 'npx vite --port 5183 --strictPort',
      url: WEB,
      env: { VITE_API_URL: API },
      timeout: 60_000,
      reuseExistingServer: false,
    },
  ],
})
