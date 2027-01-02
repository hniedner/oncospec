import { expect, test, type Page } from '@playwright/test';
import { at, bodyRows, codeField, complaints, findings, heading, hold, openCode } from './support';

// The switch "Nearby concepts" of the search page (#197), over the current release of tests/web_service.py.
// "ewing sarcoma" finds C15 "Ewing Sarcoma" first; C18 and C19 are its children, C14 "Sarcoma" its parent.

const read = /concepts(:|%3A)nearby\?/;
const address = (text: string, more = '') => `/ncit@99.02b/search?q=${encodeURIComponent(text)}${more}`;
const turn = (page: Page) => page.getByRole('switch', { name: 'Nearby concepts' });
const nearby = (page: Page) => page.getByRole('region', { name: 'Nearby concepts' });
const group = (page: Page, name: string) => nearby(page).getByRole('list', { name });
const links = (page: Page) => bodyRows(page).getByRole('link');

interface Group {
	total: number;
	concepts: { code: string; name?: string; of: string }[];
}

/** The three best results of a search, as the API gives them, and what stands around them. */
async function around(page: Page, text: string) {
	const best = await page.request.get(`/terminology/ncit@99.02b/concepts:search?match=any&stage=active&q=${text}`);
	const { hits } = (await best.json()) as { hits: { code: string; name: string }[] };
	const codes = hits.slice(0, 3).map(({ code }) => code);
	const answer = await page.request.get(`/terminology/ncit@99.02b/concepts:nearby?codes=${codes.join(',')}`);
	return { hits, near: (await answer.json()) as Record<'parents' | 'children' | 'siblings', Group> };
}

test('the switch is off at first, and nothing nearby is read or shown', async ({ page }) => {
	const asked: string[] = [];
	page.on('request', (sent) => asked.push(sent.url()));

	await page.goto(address('ewing'));

	await expect(turn(page)).not.toBeChecked();
	await expect(links(page).first()).toBeVisible();
	await expect(nearby(page)).toHaveCount(0);
	expect(asked.filter((url) => read.test(url))).toEqual([]);
});

test('no page but that of a search has the switch', async ({ page }) => {
	await page.goto(at('C15'));

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await expect(turn(page)).toHaveCount(0);
});

test('switched on, the parents, children and siblings stand in a section of their own; the results stay', async ({
	page
}) => {
	const { hits, near } = await around(page, 'sarcoma');
	const shown = new Set(hits.map(({ code }) => code));
	await page.goto(address('sarcoma'));

	await turn(page).click();

	await expect(turn(page)).toBeChecked();
	await expect(page).toHaveURL(address('sarcoma', '&nearby=on'));
	for (const [name, step, relation] of [
		['Parents', 'parents', 'parent of'],
		['Children', 'children', 'child of'],
		['Siblings', 'siblings', 'sibling of']
	] as const) {
		await expect(nearby(page).getByRole('heading', { name })).toHaveText(`${name} ${String(near[step].total)}`);
		const wanted = near[step].concepts.filter(({ code }) => !shown.has(code)).slice(0, 3);
		await expect(group(page, name).getByRole('listitem')).toHaveText(
			wanted.map(({ code, name: called, of }) => {
				const from = hits.find((hit) => hit.code === of)?.name ?? of;
				return new RegExp(`^\\s*${called ?? code}[\\s\\S]*${relation} ${from}\\s*$`);
			})
		);
	}
	await expect(links(page)).toHaveText(hits.map(({ name }) => name));
});

test('an address with the switch on shows the section, and Back from a nearby concept returns to it', async ({
	page
}) => {
	await page.goto(address('sarcoma', '&nearby=on'));
	const first = nearby(page).getByRole('link').first();
	const name = (await first.textContent()) ?? '';

	await first.click();

	await expect(heading(page)).toHaveText(name);
	await page.goBack();
	await expect(turn(page)).toBeChecked();
	await expect(nearby(page).getByRole('link').first()).toHaveText(name);
});

test('switched off again, the section is gone and the address is the plain one', async ({ page }) => {
	await page.goto(address('sarcoma', '&nearby=on'));
	await expect(nearby(page)).toBeVisible();

	await turn(page).press('Space');

	await expect(nearby(page)).toHaveCount(0);
	await expect(page).toHaveURL(address('sarcoma'));
});

test('the switch stays as it is in the next search, and the text being typed stays when it is turned', async ({
	page
}) => {
	await page.goto(address('sarcoma'));
	await codeField(page).fill('shelf');
	await turn(page).click();
	await expect(codeField(page)).toHaveValue('shelf');

	await openCode(page, 'shelf');

	await expect(page).toHaveURL(address('shelf', '&nearby=on'));
	await expect(turn(page)).toBeChecked();
	await expect(nearby(page).getByRole('link').first()).toBeVisible();
});

test('another value of the switch in the address is not followed, and the page says so', async ({ page }) => {
	await page.goto(address('sarcoma', '&nearby=yes'));

	await expect(turn(page)).not.toBeChecked();
	await expect(page.getByRole('main')).toContainText('shows itself without them: nearby.');
});

test('a group shows three concepts and the rest on request, with the reader at the first that came', async ({
	page
}) => {
	const { hits, near } = await around(page, 'listed');
	const shown = new Set(hits.map(({ code }) => code));
	const left = near.siblings.concepts.filter(({ code }) => !shown.has(code)).length;
	expect(left).toBeGreaterThan(3);
	await page.goto(address('listed', '&nearby=on'));
	await expect(group(page, 'Siblings').getByRole('listitem')).toHaveCount(3);

	await nearby(page)
		.getByRole('button', { name: `Show ${String(left - 3)} more` })
		.last()
		.press('Enter');

	await expect(group(page, 'Siblings').getByRole('listitem')).toHaveCount(left);
	await expect(group(page, 'Siblings').getByRole('link').nth(3)).toBeFocused();
});

test('nearby concepts that do not come are said to have failed, the results stay, and a new try shows them', async ({
	page
}) => {
	await page.route(read, (route) => route.abort());
	await page.goto(address('sarcoma', '&nearby=on'));

	await expect(nearby(page).getByRole('alert')).toHaveText('The nearby concepts did not come.');
	await expect(links(page).first()).toBeVisible();
	await page.unroute(read);
	await nearby(page).getByRole('button', { name: 'Try again' }).click();
	await expect(nearby(page).getByRole('link').first()).toBeVisible();
});

test('the results stand while the nearby concepts are still awaited', async ({ page }) => {
	const late = await hold(page, read);
	await page.goto(address('sarcoma', '&nearby=on'));

	await expect(links(page).first()).toBeVisible();
	await expect(nearby(page)).toContainText('Loading…');

	await late.release();
	await expect(nearby(page).getByRole('link').first()).toBeVisible();
});

for (const width of [1280, 390])
	test(`the section fits a window of ${String(width)} px without a fault of accessibility`, async ({ page }) => {
		const told = await complaints(page);
		await page.setViewportSize({ width, height: 900 });
		await page.goto(address('sarcoma', '&nearby=on'));
		await expect(nearby(page).getByRole('link').first()).toBeVisible();

		expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
		expect(await findings(page)).toEqual([]);
		expect(told).toEqual([]);
	});

test('in a wide window the section stands beside the results, and no button leads to it', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	await page.goto(address('sarcoma', '&nearby=on'));
	await expect(nearby(page).getByRole('link').first()).toBeVisible();

	const [section, row] = await Promise.all([nearby(page).boundingBox(), bodyRows(page).last().boundingBox()]);

	expect(section?.x).toBeGreaterThan((row?.x ?? NaN) + (row?.width ?? NaN));
	await expect(page.getByRole('button', { name: 'Nearby concepts, below the results' })).toBeHidden();
});

test('on a phone the section stands below the results, and a button leads to it', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 900 });
	await page.goto(address('sarcoma', '&nearby=on'));
	await expect(nearby(page).getByRole('link').first()).toBeVisible();
	const [section, row] = await Promise.all([nearby(page).boundingBox(), bodyRows(page).last().boundingBox()]);
	expect(section?.y).toBeGreaterThan((row?.y ?? NaN) + (row?.height ?? NaN));

	await page.getByRole('button', { name: 'Nearby concepts, below the results' }).click();

	await expect(nearby(page).getByRole('heading', { name: 'Nearby concepts' })).toBeInViewport();
});
