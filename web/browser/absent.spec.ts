import { expect, test } from '@playwright/test';
import { at, fakeClipboard, heading, holding, openCode, region } from './support';

test('a code the release does not hold is named', async ({ page }) => {
	await page.goto(at('C999'));

	await expect(heading(page)).toHaveText('No concept C999');
	await expect(page.getByRole('contentinfo')).toContainText('not a service of the National Cancer Institute');
});

test('a code that only the history knows says where it went, with its history', async ({ page }) => {
	await page.goto(at('C22'));

	await expect(heading(page)).toHaveText('C22');
	const main = page.getByRole('main');
	await expect(main).toContainText(/holds no (such )?concept/i);
	await expect(main).toContainText('On 2006-06-29 it was merged into');
	for (const [name, code] of [
		['Ewing Sarcoma', 'C15'],
		['Sarcoma', 'C14']
	] as const) {
		const link = main.getByRole('link', { name: new RegExp(`^${name}`) });
		await expect(link).toHaveAttribute('href', at(code));
	}
	await expect(page.getByRole('contentinfo')).toContainText('history from subset_cumulative_history_99.02b.zip');
	await region(page, /^History/)
		.getByText('History (3)')
		.click();
	await expect(region(page, /^History/).getByRole('listitem')).toHaveText([
		holding('2005-01-10', 'Created'),
		holding('2006-06-29', 'Merged into', 'Ewing Sarcoma'),
		holding('2006-06-29', 'Merged into', 'Sarcoma')
	]);
});

test('a concept names what it took the place of, each code once, and leads there', async ({ page }) => {
	await page.goto(at('C14'));

	const line = page.getByRole('main').getByRole('paragraph').filter({ hasText: 'Took the place of:' });
	await expect(line).toContainText(holding('C22', 'not in this release', 'C28', 'C21'));
	await expect(line.getByRole('link')).toHaveCount(3);
	await line.getByRole('link', { name: 'C22' }).click();
	await expect(heading(page)).toHaveText('C22');
});

test('the code that only the history knows, and a link to what it says, can be taken along', async ({
	page,
	baseURL
}) => {
	const copied = await fakeClipboard(page);
	await page.goto(at('C22'));

	await page.getByRole('button', { name: 'Copy code', exact: true }).click();
	await page.getByRole('button', { name: 'Copy link' }).click();

	await expect.poll(copied).toEqual(['C22', `${String(baseURL)}${at('C22')}`]);
});

test('a release that is not loaded offers those that are', async ({ page }) => {
	await page.goto(at('C15', '98.01a'));

	await expect(heading(page)).toContainText('98.01a');
	for (const release of ['99.02b', '99.01a']) {
		await expect(
			page.getByRole('main').getByRole('link', { name: new RegExp(release.replace('.', '\\.')) })
		).toHaveAttribute('href', new RegExp(`^/ncit@${release.replace('.', '\\.')}/concepts/C15$`));
	}
});

test('a release without its history says that it cannot tell about a code it does not hold', async ({ page }) => {
	await page.goto(at('C22', '99.01a'));

	await expect(heading(page)).toHaveText('No concept C22');
	await expect(page.getByRole('main')).toContainText('The history of this release is not published');
});

test('a page that is none keeps the release of its address in the header', async ({ page }) => {
	await page.goto('/ncit@99.01a/concepts/x1');
	await expect(page.getByRole('option', { name: 'NCIt 99.01a', selected: true })).toHaveCount(1);

	await openCode(page, 'C14');

	await expect(page).toHaveURL(at('C14', '99.01a'));
});

test('an address with an encoded "@" leads to the plain one', async ({ page }) => {
	await page.goto('/ncit%40current/concepts/C15?filter=Bone');

	await expect(page).toHaveURL(`${at('C15')}?filter=Bone`);
	await expect(heading(page)).toHaveText('Ewing Sarcoma');
});

test('a fault of the page is not told as a service that is away', async ({ page }) => {
	await page.route(/\/concepts\/C15\?/, (route) => route.fulfill({ json: {} }));

	await page.goto(at('C15'));

	await expect(heading(page)).toHaveText('This page failed');
});

test('once the service is back, the way to the start page works again', async ({ page }) => {
	await page.route('/platform/states', (route) => route.abort());
	await page.goto('/');
	await expect(heading(page)).toHaveText(/not answer/i);
	await page.unroute('/platform/states');

	await page.getByRole('link', { name: 'OncoSpec', exact: true }).click();

	await expect(page.getByRole('heading', { name: 'Browse all concepts' })).toBeVisible();
});

for (const address of ['/ncit@99.02b/nothing', '/ncit@99.02b/concepts/x1']) {
	test(`${address} is said to be no page`, async ({ page }) => {
		await page.goto(address);

		await expect(heading(page)).toHaveText(/no (such )?page|not a page|page not found/i);
		await expect(page.getByRole('link', { name: 'OncoSpec', exact: true })).toHaveAttribute('href', '/');
	});
}

test('a store that does not answer is said so, and "Try again" shows the concept once it does', async ({ page }) => {
	const api = /\/terminology(\/|$)/;
	await page.route(api, (route) =>
		route.fulfill({
			status: 503,
			contentType: 'application/problem+json',
			body: JSON.stringify({ type: '/problems/store-unavailable', title: 'Store unavailable', status: 503 })
		})
	);
	await page.goto(at('C15'));
	await expect(heading(page)).toHaveText(/not answer|no answer/i);
	const again = page.getByRole('button', { name: 'Try again' });
	await expect(again).toBeVisible();

	await page.unroute(api);
	await again.click();

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await expect(again).toHaveCount(0);
});
