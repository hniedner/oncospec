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
	expect(found).toEqual([]);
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
	expect(found.some((complaint) => complaint.startsWith('refused: script-src'))).toBe(true);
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
	const sizes = { script: 0, stylesheet: 0 };
	page.on('response', async (response) => {
		const kind = response.request().resourceType();
		if (kind !== 'script' && kind !== 'stylesheet') return;
		const size = gzipSync(await response.body()).length; // before the sum is read: answers come side by side
		sizes[kind] += size;
	});

	await page.goto('/', { waitUntil: 'load' });
	await expect(page.getByRole('heading', { level: 1 })).toBeVisible();

	await expect.poll(() => sizes.script).toBeGreaterThan(20_000); // the scripts were seen at all
	expect(sizes.script).toBeLessThanOrEqual(100_000);
	expect(sizes.stylesheet).toBeLessThanOrEqual(20_000);
});
