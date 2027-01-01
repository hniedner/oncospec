import { defineConfig, devices } from '@playwright/test';

const port = process.env.ONCOSPEC_WEB_PORT ?? '8123';

// The built pages as the service answers them, with its headers, over two small releases of the tests' own
// (tests/web_service.py), in the three engines.
export default defineConfig({
	testDir: 'browser',
	forbidOnly: true,
	retries: 0, // a flaky test is a defect to find
	workers: 1,
	use: { baseURL: `http://127.0.0.1:${port}`, trace: 'retain-on-failure' },
	projects: [
		{ name: 'chromium', use: devices['Desktop Chrome'] },
		{
			name: 'firefox',
			// At its start Firefox asks a helper what the graphics can do. On GitHub's machine that sometimes goes wrong, and
			// the whole browser then refuses WebGL2, so no graph is drawn. This skips that question, not the drawing.
			use: { ...devices['Desktop Firefox'], launchOptions: { firefoxUserPrefs: { 'webgl.force-enabled': true } } }
		},
		{ name: 'webkit', use: devices['Desktop Safari'] }
	],
	webServer: {
		command: `uv run --frozen python -m tests.web_service web/build ${port}`,
		cwd: '..',
		url: `http://127.0.0.1:${port}/platform/limits`,
		reuseExistingServer: false, // never whatever else holds the port
		gracefulShutdown: { signal: 'SIGTERM', timeout: 15_000 } // it drops its database
	}
});
