import { expect, test, type Page } from '@playwright/test';
import { at, bodyRows, codeField, complaints, findings, heading, hold } from './support';

// The switch "By meaning" of the search page (#42), over tests/web_service.py: 99.01a is searched by meaning, with a
// model that knows "tumour" and "neoplasm" as the same; the current release 99.02b is searched by words alone.

const address = (text: string, more = '', release = '99.01a') =>
	`/ncit@${release}/search?q=${encodeURIComponent(text)}${more}`;
const turn = (page: Page) => page.getByRole('switch', { name: 'By meaning' });
const nearby = (page: Page) => page.getByRole('switch', { name: 'Nearby concepts' });
const main = (page: Page) => page.getByRole('main');

interface Answer {
	offered: number;
	hits: { code: string; name?: string; found: string; matched: string; text: string }[];
}
const answer = async (page: Page, text: string) => {
	const path = `/semantic/search?q=${text}&types=concept&mode=hybrid&terminology=ncit@99.01a&stage=active`;
	return (await (await page.request.get(path)).json()) as Answer;
};

test('by meaning a concept is found whose names do not hold the word, in the order of the answer', async ({ page }) => {
	const told = await complaints(page);
	const { hits, offered } = await answer(page, 'tumour');

	await page.goto(address('tumour'));

	await expect(turn(page)).toBeChecked();
	await expect(bodyRows(page).getByRole('link')).toHaveText(hits.map(({ name, code }) => name ?? code));
	const best = bodyRows(page).first();
	await expect(best).toContainText('found by meaning: the name “Neoplasm”');
	await expect(main(page)).toContainText(`${String(hits.length)} of the ${String(offered)} best`);
	await expect(main(page)).toContainText(
		"Best match first, by words and meaning together, in OncoSpec's order, not NCIt's."
	);
	// This release has no index by words, so the browser notes that the later stages cannot be counted.
	expect(told.filter((line) => !line.includes('404'))).toEqual([]);
});

test('a text typed and not yet sent stays when either switch is turned', async ({ page }) => {
	await page.goto(address('tumour'));
	await codeField(page).fill('sarcoma');

	await turn(page).click();
	await expect(turn(page)).not.toBeChecked();
	await expect(codeField(page)).toHaveValue('sarcoma');
	const nearby = page.getByRole('switch', { name: /^Nearby concepts/ });
	const before = await nearby.isChecked();
	await nearby.click();

	await expect(nearby).toBeChecked({ checked: !before });
	await expect(codeField(page)).toHaveValue('sarcoma');
});

test('switched off, the same text is searched by words, in the place of the search before; the reader stays there', async ({
	page
}) => {
	await page.goto(at('C15', '99.01a'));
	await codeField(page).fill('tumour');
	await codeField(page).press('Enter');
	await expect(heading(page)).toHaveText('Search for “tumour”');

	await turn(page).press('Space');

	await expect(page).toHaveURL(address('tumour', '&meaning=off'));
	await expect(turn(page)).not.toBeChecked();
	await expect(main(page)).toContainText('The names of this release cannot be searched');
	await expect(turn(page)).toBeFocused();
	await page.goBack();
	await expect(heading(page)).toHaveText('Ewing Sarcoma');
});

test('both switches stand together, and go along to the next search', async ({ page }) => {
	await page.goto(address('tumour', '&nearby=on'));
	// Every concept of this small release is a result, so the section only counts them.
	await expect(page.getByRole('region', { name: 'Nearby concepts' })).toContainText('more among the results');

	await codeField(page).fill('bone');
	await codeField(page).press('Enter');

	await expect(page).toHaveURL(address('bone', '&nearby=on'));
	await expect(turn(page)).toBeChecked();
	await expect(nearby(page)).toBeChecked();
});

test('a release without an index by meaning says so and is searched by words', async ({ page }) => {
	const told = await complaints(page);
	await page.goto(address('sarcoma', '', '99.02b'));

	await expect(turn(page)).toBeDisabled();
	await expect(turn(page)).not.toBeChecked();
	await expect(turn(page)).toHaveAccessibleDescription(/this release has no index for it. Words are searched/);
	await expect(main(page)).toContainText('Concepts with any of these words in one of their names');
	expect(told).toEqual([]);
});

test('a search that takes longer than most says that it runs, and then shows its results', async ({ page }) => {
	await page.goto(address('bone'));
	await expect(bodyRows(page).first()).toBeVisible();
	const held = await hold(page, /semantic\/search\?q=tumour/);

	await codeField(page).fill('tumour');
	await codeField(page).press('Enter');

	const sign = page.getByRole('status').filter({ hasText: 'Searching by words and meaning' });
	await expect(sign).toContainText('Search for “tumour”');
	await expect(bodyRows(page).first()).toBeHidden();
	await held.release();
	await expect(heading(page)).toHaveText('Search for “tumour”');
	await expect(bodyRows(page).first()).toBeVisible();
	await expect(sign).toHaveCount(0);
	await expect(heading(page)).toBeFocused();
});

test('on the way back no sign hides the page, so the reader comes to the place that was left', async ({ page }) => {
	await page.goto(address('sarcoma', '', '99.02b'));
	await bodyRows(page).getByRole('link').first().click();
	await expect(heading(page)).toBeFocused();
	await page.evaluate(() => {
		const main = document.querySelector('main');
		if (!main) throw new Error('no main');
		new MutationObserver(() => (document.documentElement.dataset.hid = 'yes')).observe(main, {
			attributeFilter: ['hidden']
		});
		// Every timer runs at once: a slow machine, as far as the sign is concerned.
		const later = window.setTimeout.bind(window);
		window.setTimeout = ((run: () => void) => later(run, 0)) as typeof window.setTimeout;
	});

	await page.goBack();

	await expect(heading(page)).toHaveText('Search for “sarcoma”');
	await expect(page.locator('html')).not.toHaveAttribute('data-hid');
});

for (const width of [1280, 390])
	test(`the search by meaning fits a window of ${String(width)} px without a fault of accessibility`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height: 900 });
		await page.goto(address('tumour', '&nearby=on'));
		await expect(bodyRows(page).first()).toBeVisible();

		expect(await findings(page)).toEqual([]);
		expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
	});
