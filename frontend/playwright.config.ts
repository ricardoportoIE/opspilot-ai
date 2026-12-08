import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  retries: 0,
  expect: { timeout: 15_000 },
  use: {
    ...devices['Desktop Chrome'],
    baseURL: process.env.OPSPILOT_BASE_URL ?? 'http://127.0.0.1:5177',
    trace: 'retain-on-failure',
  },
})
