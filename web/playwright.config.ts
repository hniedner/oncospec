import { defineConfig, devices } from '@playwright/test';

const port = process.env.ONCOSPEC_WEB_PORT ?? '8123';

// The built pages as `oncospec serve` answers them, with its headers, in the three engines.
export default defineConfig({
	testDir: 'browser',
	forbidOnly: true,
	retries: 0, // a flaky test is a defect to find
	workers: 1,
	use: { baseURL: `http://127.0.0.1:${port}`, trace: 'retain-on-failure' },
	projects: [
		{ name: 'chromium', use: devices['Desktop Chrome'] },
		{ name: 'firefox', use: devices['Desktop Firefox'] },
		{ name: 'webkit', use: devices['Desktop Safari'] }
	],
	webServer: {
		command: `uv run --frozen oncospec serve --port ${port} --pages web/build`,
		cwd: '..',
		url: `http://127.0.0.1:${port}/platform/limits`,
		reuseExistingServer: false // never whatever else holds the port
	}
});
