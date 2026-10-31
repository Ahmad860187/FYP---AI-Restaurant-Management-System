import { defineConfig, devices } from '@playwright/test'

// Browser end-to-end tests (SCRUM-138). They need a migrated and seeded backend;
// see README "Verify changes". Without E2E_BASE_URL, Playwright starts the Vite
// dev server, which proxies /api to API_PROXY_TARGET (default 127.0.0.1:8000).
const baseURL = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173'
// The guest speed check (SCRUM-54) needs the production build. Without E2E_BASE_URL,
// Playwright also builds one and serves it with `vite preview`, which proxies /api
// the same way. E2E_BUILD_URL points the guest test at another production build.
const buildURL =
  process.env.E2E_BUILD_URL ||
  (process.env.E2E_BASE_URL ? baseURL : 'http://127.0.0.1:4173')
// E2E_BROWSER_CHANNEL=msedge (or chrome) uses an installed browser instead of
// downloading Playwright's Chromium.
const channel = process.env.E2E_BROWSER_CHANNEL || undefined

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
      testIgnore: '**/guest-qr.e2e.ts',
      use: { ...devices['Desktop Chrome'], channel },
    },
    {
      // A guest's phone set to Arabic, scanning a table code.
      name: 'guest-phone',
      testMatch: '**/guest-qr.e2e.ts',
      use: {
        ...devices['Pixel 7'],
        channel,
        locale: 'ar-LB',
        baseURL: buildURL,
      },
    },
  ],
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : [
        {
          command: 'npm run dev -- --host 127.0.0.1',
          url: baseURL,
          reuseExistingServer: !process.env.CI,
          timeout: 60_000,
        },
        {
          command:
            'npm run build && npx vite preview --host 127.0.0.1 --port 4173 --strictPort',
          url: buildURL,
          reuseExistingServer: !process.env.CI,
          timeout: 180_000,
        },
      ],
})
