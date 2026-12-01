import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  forbidOnly: true,
  timeout: 60_000,
  reporter: 'list',
  use: {
    ...devices['Desktop Chrome'],
    baseURL: process.env.TELEMETRY_ADMIN_ORIGIN || 'http://localhost:8080',
    viewport: { width: 1440, height: 950 },
    colorScheme: 'light',
    trace: 'off',
  },
})
