import { gzipSync } from 'node:zlib';
import { expect, test, type Page } from '@playwright/test';

const start = 'Look up a concept of the NCI Thesaurus';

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

	await expect(page.getByRole('heading', { level: 1 })).toHaveText(start);
	await expect(page).toHaveTitle(/OncoSpec/);
	await page.reload({ waitUntil: 'load' }); // a refusal of the first load has arrived by now
	expect(found).toEqual([]);
});

test('a table that is paged and ordered breaks nothing of the policy', async ({ page }) => {
	const found = await complaints(page);
	await page.goto('/ncit@99.02b/concepts/C400');

	await page.getByRole('button', { name: 'Next page' }).click();
	await page.getByRole('columnheader', { name: 'Concept' }).getByRole('button', { name: 'Concept' }).click();

	await expect(page.getByRole('columnheader', { name: 'Concept' })).toHaveAttribute('aria-sort', 'ascending');
	expect(found).toEqual([]);
});

test("a concept's graph that is drawn, chosen and opened breaks nothing of the policy", async ({ page }) => {
	const found = await complaints(page);
	await page.goto('/ncit@99.02b/concepts/C15');
	const graph = page.getByRole('region', { name: 'Graph', exact: true });

	await page.getByRole('checkbox', { name: 'Mark Sarcoma in the graph', exact: true }).check();
	await graph.getByRole('button', { name: 'Open its parents and children' }).click();

	await expect(graph.getByText(/^Graph as text: /)).toHaveText('Graph as text: 7 nodes, 6 edges');
	await graph.getByText(/^Graph as text: /).click();
	await expect(graph.getByRole('button', { name: 'Malignant Neoplasm, Has children' })).toBeVisible();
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

	await expect(page.getByRole('heading', { level: 1 })).toHaveText(start);
	await expect(page.locator('html')).not.toHaveAttribute('data-planted');
	await expect.poll(() => found.some((complaint) => complaint.startsWith('refused: script-src'))).toBe(true);
});

/** The compressed sizes of the scripts and styles the page loads from now on, summed by kind. */
function weighed(page: Page): (kind: 'script' | 'stylesheet') => Promise<number> {
	const loaded: Promise<{ kind: string; size: number }>[] = [];
	page.on('response', (response) => {
		const kind = response.request().resourceType();
		if (kind !== 'script' && kind !== 'stylesheet') return; // an answer of the API may come as the test ends
		loaded.push(response.body().then((body) => ({ kind, size: gzipSync(body).length })));
	});
	return async (kind) =>
		(await Promise.all(loaded)).filter((file) => file.kind === kind).reduce((sum, file) => sum + file.size, 0);
}

test('scripts and styles stay within the design sheet: 100 kB and 20 kB, compressed', async ({ page }) => {
	const total = weighed(page);

	await page.goto('/ncit@99.02b/concepts/C15?view=table', { waitUntil: 'networkidle' });

	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Ewing Sarcoma');
	await expect(page.getByRole('table')).toBeVisible(); // the weight is that of the page with its table
	const scripts = await total('script');
	expect(scripts).toBeGreaterThan(20_000); // the scripts were seen at all
	expect(scripts).toBeLessThanOrEqual(100_000);
	expect(await total('stylesheet')).toBeLessThanOrEqual(20_000);
});

test('the graph adds at most 200 kB of script, and the styles stay within 20 kB', async ({ page }) => {
	const total = weighed(page);
	await page.goto('/ncit@99.02b/concepts/C15?view=table', { waitUntil: 'networkidle' });
	await expect(page.getByRole('table')).toBeVisible();
	const before = await total('script');

	await page.getByRole('button', { name: 'Side by side', exact: true }).click();

	// Its place is there at once; the script that draws comes after it.
	await expect(page.getByRole('img', { name: /5 nodes, 4 edges$/ })).toHaveAttribute('aria-busy', 'false');
	const added = (await total('script')) - before;
	expect(added).toBeGreaterThan(20_000); // the graph's scripts were seen at all
	expect(added).toBeLessThanOrEqual(200_000);
	expect(await total('stylesheet')).toBeLessThanOrEqual(20_000);
});
