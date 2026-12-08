import { defineConfig } from '@playwright/test'

/**
 * End-to-end tests against a real backend with its own throwaway data dir
 * (never touches backend/data). Uses the installed Google Chrome.
 * Needs network (arXiv / Semantic Scholar) and the DeepSeek key for AI steps.
 *
 *   npm run e2e
 */
const DATA = process.env.PM_E2E_DATA ?? `/tmp/pm-e2e-${Date.now()}`

export default defineConfig({
  testDir: './e2e',
  timeout: 240_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: 'http://localhost:5174',
    channel: 'chrome',
    headless: true,
    actionTimeout: 15_000,
    viewport: { width: 1400, height: 1000 },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: `cd ../backend && PM_DATA_DIR=${DATA} PM_DEV_AUTO_LOGIN= PM_DEV_MODE=1 uv run --no-sync alembic upgrade head && PM_DATA_DIR=${DATA} PM_DEV_AUTO_LOGIN= PM_DEV_MODE=1 uv run --no-sync uvicorn app.main:app --port 8010`,
      url: 'http://127.0.0.1:8010/api/health',
      timeout: 120_000,
      reuseExistingServer: false,
    },
    {
      command: 'PM_API_URL=http://127.0.0.1:8010 node node_modules/vite/bin/vite.js --port 5174 --strictPort',
      url: 'http://localhost:5174',
      timeout: 60_000,
      reuseExistingServer: false,
    },
  ],
})
