import { gzipSync } from 'node:zlib';
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

/** What the page breaks: errors, console errors and refusals of the policy, from its first byte on. */
async function complaints(page: Page): Promise<string[]> {
	const found: string[] = [];
	page.on('pageerror', (error) => found.push(error.message));
	page.on('console', (message) => {
		if (message.type() === 'error') found.push(message.text());
	});
	await page.exposeFunction('refused', (directive: string) => found.push(`refused: ${directive}`));
	await page.addInitScript(() => {
		addEventListener('securitypolicyviolation', (event) => {
			(window as unknown as { refused: (directive: string) => void }).refused(event.violatedDirective);
		});
	});
	return found;
}

test('the start page opens under the policy without a complaint', async ({ page }) => {
	const found = await complaints(page);

	await page.goto('/');

	await expect(page.getByRole('heading', { level: 1 })).toHaveText('OncoSpec');
	await expect(page).toHaveTitle('OncoSpec');
	await page.reload({ waitUntil: 'load' }); // a refusal of the first load has arrived by now
	expect(found).toEqual([]);
});

test('the policy is the one of the design sheet, and the shell names one script by its hash', async ({ request }) => {
	const answer = await request.get('/ncit@26.09d/concepts/C4817');

	const policy = (answer.headers()['content-security-policy'] ?? '').split(';').map((part) => part.trim());
	expect(policy.map((part) => part.replace(/'sha256-[A-Za-z0-9+/=]+'/, "'sha256-…'")).sort()).toEqual([
		"base-uri 'none'",
		"default-src 'self'",
		"frame-ancestors 'none'",
		"object-src 'none'",
		"script-src 'self' 'sha256-…'",
		"style-src 'self'",
		"style-src-attr 'unsafe-hashes' 'sha256-…'"
	]);
	expect(answer.headers()['x-content-type-options']).toBe('nosniff');
});

test('an inline script planted in the shell does not run', async ({ page }) => {
	const found = await complaints(page);
	await page.route('/', async (route) => {
		const answer = await route.fetch();
		const planted = '<script>document.documentElement.dataset.planted = "ran";</script></body>';
		await route.fulfill({ response: answer, body: (await answer.text()).replace('</body>', planted) });
	});

	await page.goto('/');

	await expect(page.getByRole('heading', { level: 1 })).toHaveText('OncoSpec');
	await expect(page.locator('html')).not.toHaveAttribute('data-planted');
	await expect.poll(() => found.some((complaint) => complaint.startsWith('refused: script-src'))).toBe(true);
});

test('the start page breaks no rule of the automatic accessibility check', async ({ page }) => {
	await page.goto('/');
	await expect(page.getByRole('heading', { level: 1 })).toBeVisible();

	const report = await new AxeBuilder({ page })
		.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
		.analyze();

	expect(report.violations).toEqual([]);
});

test('scripts and styles stay within the design sheet: 100 kB and 20 kB, compressed', async ({ page }) => {
	const loaded: Promise<{ kind: string; size: number }>[] = [];
	page.on('response', (response) => {
		const kind = response.request().resourceType();
		loaded.push(response.body().then((body) => ({ kind, size: gzipSync(body).length })));
	});
	const total = async (kind: string) =>
		(await Promise.all(loaded)).filter((file) => file.kind === kind).reduce((sum, file) => sum + file.size, 0);

	await page.goto('/', { waitUntil: 'networkidle' });

	await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
	const scripts = await total('script');
	expect(scripts).toBeGreaterThan(20_000); // the scripts were seen at all
	expect(scripts).toBeLessThanOrEqual(100_000);
	expect(await total('stylesheet')).toBeLessThanOrEqual(20_000);
});
