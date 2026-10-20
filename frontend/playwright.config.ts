import { defineConfig, devices } from '@playwright/test'

// Browser end-to-end tests (SCRUM-138). They need a migrated and seeded backend;
// see README "Verify changes". Without E2E_BASE_URL, Playwright starts the Vite
// dev server, which proxies /api to API_PROXY_TARGET (default 127.0.0.1:8000).
const baseURL = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173'

export default defineConfig({
  testDir: './e2e',
  testMatch: '**/*.e2e.ts',
  // Each run places real orders in the development database; keep them serial.
  workers: 1,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        // E2E_BROWSER_CHANNEL=msedge (or chrome) uses an installed browser
        // instead of downloading Playwright's Chromium.
        channel: process.env.E2E_BROWSER_CHANNEL || undefined,
      },
    },
  ],
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : {
        command: 'npm run dev -- --host 127.0.0.1',
        url: baseURL,
        reuseExistingServer: !process.env.CI,
        timeout: 60_000,
      },
})
