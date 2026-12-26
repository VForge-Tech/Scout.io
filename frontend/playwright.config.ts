import { defineConfig } from '@playwright/test';

/** Tests in a real browser against the built site (`npm run build` first). */
export default defineConfig({
  testDir: 'e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  workers: process.env.CI ? 2 : 6,
  reporter: 'line',
  use: {
    baseURL: 'http://127.0.0.1:4173',
    // An installed browser, so that nothing has to be downloaded.
    channel: process.env.BROWSER_CHANNEL || 'chrome',
    viewport: { width: 1280, height: 900 },
    reducedMotion: 'reduce',
  },
  webServer: { command: 'node e2e/serve.mjs', port: 4173, reuseExistingServer: !process.env.CI },
});
