import { expect, test, type Page } from '@playwright/test';
import { at, complaints, findings, heading, region, tabTo, word } from './support';

// The page of a data element (#172), over the caDSR fixture of 1 July 2026 that tests/web_service.py loads. 2006895@1 is
// the fixture's element with related ones: 5035838@1 and 6041432@1 have its object class and another property, and
// 3292830@1 its property and another object class. Its value domain is a free entry. Its concepts are NCIt's, which the
// releases of the service do not hold, so nothing is narrower or broader and no concept is a link.

const address = (element = '2006895@1') => `/ncit@99.02b/data-elements/${element}`;
const NAME = 'Patient Other Identifier Number';
const CONTACT = 'Patient Contact Outcome';
const DATED = 'Patient Randomization Date/Time';
const CODED = 'Medical Dictionary for Regulatory Activities Terminology Identifier MedDRA Code';

const list = (page: Page) =>
	page.getByRole('table').filter({ has: page.getByRole('columnheader', { name: /^Data element/ }) });
const rows = (page: Page) => list(page).getByRole('rowgroup').nth(1).getByRole('row');
const names = (page: Page) => list(page).getByRole('link');
/** The grid's field of the two that have this object class, and that of the one that has this property. */
const sameClass = (page: Page) =>
	page.getByRole('button', { name: /^2 data elements: object class same, property not related(;|$)/ });
const sameProperty = (page: Page) =>
	page.getByRole('button', { name: /^1 data elements?: object class not related, property same(;|$)/ });
const notRelated = (page: Page) => page.getByRole('button', { name: /^not related/ });

const chosen =
	(query: Record<string, string>) =>
	(url: URL): boolean =>
		url.pathname === address() &&
		url.searchParams.size === Object.keys(query).length &&
		Object.entries(query).every(([name, value]) => url.searchParams.get(name) === value);

test('a data element is shown with its components and related elements, and leads to them', async ({ page }) => {
	const broken = await complaints(page);
	await page.goto(address());

	await expect(heading(page)).toHaveText(NAME);
	await expect(page.getByRole('main')).toContainText('Other Patient Number');
	await expect(region(page, 'Object class')).toContainText('Patient');
	await expect(region(page, 'Property')).toContainText('Identifier');
	await expect(region(page, 'Value domain')).toContainText('free entry');
	await expect(region(page, 'Object class').getByRole('link')).toHaveCount(0);
	await expect(page.getByRole('contentinfo')).toContainText('caDSR public export of 2026-07-01');
	await expect(page.getByRole('main')).toContainText('3 related data elements');
	await expect(rows(page)).toHaveCount(3);
	await expect(rows(page).filter({ hasText: DATED })).toContainText('free entry, DATE/TIME');
	await expect(rows(page).filter({ hasText: CONTACT })).toContainText('list of 3 values');

	await names(page).filter({ hasText: CONTACT }).click();

	await expect(page).toHaveURL(address('5035838@1'));
	await expect(heading(page)).toHaveText(CONTACT);
	// Its own related element, not the three of the element before it.
	await expect(names(page)).toHaveText([DATED]);
	expect(broken).toEqual([]);
});

test('a retired workflow status is marked as a retired concept is', async ({ page }) => {
	const retired = 'rgb(163, 38, 28)';
	await page.goto(at('C21'));
	await expect(word(page, 'Retired').first()).toHaveCSS('color', retired);

	await page.goto(address());

	await expect(word(page, 'RETIRED ARCHIVED')).toHaveCSS('color', retired);
	await expect(word(page, 'Superceded')).not.toHaveCSS('color', retired);
});

test('a choice stands in the address, comes back with Back, and opens from a link', async ({ page }) => {
	await page.goto(at('C15'));
	await page.goto(address());
	await sameClass(page).click();

	const query = { class: 'same', property: 'not-related' };
	await expect(page).toHaveURL(chosen(query));
	await expect(rows(page)).toHaveCount(2);
	await names(page).filter({ hasText: CONTACT }).click();
	await expect(heading(page)).toHaveText(CONTACT);

	await page.goBack();

	await expect(page).toHaveURL(chosen(query));
	await expect(sameClass(page)).toHaveAttribute('aria-pressed', 'true');
	await expect(rows(page)).toHaveCount(2);
	// The choice was no step of its own: one more Back leaves the element.
	await page.goBack();
	await expect(page).toHaveURL(at('C15'));

	await page.goto(`${address()}?class=not-related&property=same&domain=not-related`);
	await expect(sameProperty(page)).toHaveAttribute('aria-pressed', 'true');
	await expect(notRelated(page)).toHaveAttribute('aria-pressed', 'true');
	await expect(names(page)).toHaveText([CODED]);
});

test('the grid and its legend are worked with the keyboard', async ({ page, browserName }) => {
	await page.goto(address());
	await expect(rows(page)).toHaveCount(3);

	await tabTo(page, browserName, sameProperty(page));
	await page.keyboard.press('Enter');

	await expect(sameProperty(page)).toHaveAttribute('aria-pressed', 'true');
	await expect(sameProperty(page)).toBeFocused();
	await expect(page.getByRole('status').filter({ hasText: '1 of 3 shown' })).toHaveCount(1);
	await expect(names(page)).toHaveText([CODED]);
	await page.keyboard.press('Space');
	await expect(sameProperty(page)).toHaveAttribute('aria-pressed', 'false');
	await expect(rows(page)).toHaveCount(3);

	await page.goto(address());
	await tabTo(page, browserName, notRelated(page));
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(chosen({ domain: 'not-related' }));
});

test('axe finds nothing on the page of a data element, with a choice, light and dark', async ({ page }) => {
	await page.goto(address());
	await sameClass(page).click();
	await expect(rows(page)).toHaveCount(2);

	expect(await findings(page), 'light').toEqual([]);
	await page.emulateMedia({ colorScheme: 'dark' });
	expect(await findings(page), 'dark').toEqual([]);
});

/** Answers the values of a domain as the service does, with its first value's concept retired or obsolete. */
async function withPast(page: Page, stage: 'retired' | 'obsolete') {
	await page.route(/\/permissible-values/, async (route) => {
		const answer = await route.fetch();
		const body = (await answer.json()) as { values: { meaning: { concepts?: object[] } }[] };
		const replacements = [{ code: 'C15', name: 'Ewing Sarcoma', action: 'merge', date: '2020-01-31' }];
		const check = { stage, name: 'Former Contact', ...(stage === 'retired' && { replacements }) };
		const concept = { system: 'NCI Thesaurus', code: 'C21', role: 'value meaning', check };
		const [first] = body.values;
		if (first) first.meaning.concepts = [concept];
		await route.fulfill({ response: answer, json: body });
	});
}
const values = (page: Page) => region(page, 'Permissible values');

test('the values of a data element lead to their concepts, and a retired one to what took its place', async ({
	page
}) => {
	await withPast(page, 'retired');
	await page.goto(address('5035838@1'));

	await expect(values(page).getByRole('row')).toHaveCount(4);
	await expect(values(page).getByRole('link', { name: 'Former Contact' })).toHaveAttribute('href', at('C21'));
	await values(page).getByRole('link', { name: 'Ewing Sarcoma' }).click();

	await expect(page).toHaveURL(at('C15'));
	await expect(heading(page)).toHaveText('Ewing Sarcoma');
});

for (const stage of ['retired', 'obsolete'] as const) {
	test(`axe finds nothing where a value's concept is ${stage}, light and dark, and at 320 px nothing scrolls sideways`, async ({
		page
	}) => {
		await withPast(page, stage);
		await page.goto(address('5035838@1'));
		await expect(values(page)).toContainText(stage === 'retired' ? 'Replaced by' : 'names no concept in its place');

		expect(await findings(page), 'light').toEqual([]);
		await page.emulateMedia({ colorScheme: 'dark' });
		expect(await findings(page), 'dark').toEqual([]);
		await page.setViewportSize({ width: 320, height: 640 });
		await expect
			.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth))
			.toBe(0);
	});
}

test('at 320 px the page does not scroll sideways, and the grid can be reached', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 640 });
	await page.goto(address());
	await expect(rows(page)).toHaveCount(3);

	await expect
		.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth))
		.toBe(0);
	for (const field of [sameClass(page), sameProperty(page)]) {
		await field.scrollIntoViewIfNeeded();
		await expect(field).toBeInViewport({ ratio: 1 });
	}
});

test('no column of the table is cut off beside or above the grid', async ({ page }) => {
	// The longest words the table can say, and names of one long word, which the fixture's few elements do not call for.
	const unbroken = 'Pseudopseudohypoparathyroidismelectroencephalographically';
	await page.route(/\/related\?/, async (route) => {
		const response = await route.fetch();
		const body = (await response.json()) as {
			related: { longName?: string; objectClass: object; property: object; valueDomain: object }[];
		};
		for (const row of body.related.slice(0, 1)) {
			row.longName = unbroken;
			Object.assign(row.objectClass, { longName: unbroken });
		}
		for (const row of body.related) {
			Object.assign(row.objectClass, { word: 'same-primary-concept' });
			Object.assign(row.property, { word: 'same-primary-concept' });
			Object.assign(row.valueDomain, { word: 'all-meanings-and-more' });
		}
		await route.fulfill({ response, json: body });
	});
	const box = page.getByRole('region', { name: 'Table of related data elements' });

	for (const width of [700, 900, 1100, 1280, 1440]) {
		await page.setViewportSize({ width, height: 900 });
		await page.goto(address());
		await expect(rows(page).first()).toContainText('all these meanings and more');

		await expect(rows(page).first()).toContainText(unbroken);

		expect(
			await box.evaluate((held) => held.scrollWidth - held.clientWidth),
			`at ${String(width)} px`
		).toBeLessThanOrEqual(0);
		// Nor does a word run out of its cell into the next, which would not widen the table.
		await expect
			.poll(
				() =>
					box.evaluate((held) =>
						Math.max(...Array.from(held.querySelectorAll('th, td'), (one) => one.scrollWidth - one.clientWidth))
					),
				{ message: `a cell at ${String(width)} px` }
			)
			.toBeLessThanOrEqual(0);
	}
});

test('a value domain that does not come costs its own box alone, and is read again there', async ({ page }) => {
	const read = /\/registry\/value-domains\/[^/]+\?/;
	await page.route(read, (route) => route.abort());
	await page.goto(address('5035838@1'));

	const box = region(page, 'Value domain');
	await expect(box).toContainText('The value domain did not come.');
	await expect(region(page, 'Object class')).not.toContainText('did not come');
	await expect(values(page)).toHaveCount(0);
	expect(await findings(page)).toEqual([]);
	await page.unroute(read);
	await box.getByRole('button', { name: 'Try again' }).click();

	await expect(values(page).getByRole('row')).toHaveCount(4);
	await expect(box).not.toContainText('did not come');
	await expect(box.getByRole('heading')).toBeFocused();
});

const hideRetired = (page: Page) => page.getByRole('checkbox', { name: /^Hide what caDSR has retired and archived/ });

test('related elements that are retired and archived are counted, shown on demand, and kept with Back', async ({
	page
}) => {
	await page.goto(address());
	await expect(rows(page)).toHaveCount(3);
	await expect(page.getByText('Hide what caDSR has retired and archived (1)')).toBeVisible();

	await hideRetired(page).focus();
	await page.keyboard.press('Space');

	await expect(rows(page)).toHaveCount(4);
	await expect(hideRetired(page)).toBeFocused();
	await expect(page.getByRole('main')).toContainText('4 related data elements');
	await expect(rows(page).filter({ hasText: 'RETIRED ARCHIVED' })).toHaveCount(1);
	expect(await findings(page), 'light').toEqual([]);

	await names(page).filter({ hasText: CONTACT }).click();
	await expect(heading(page)).toHaveText(CONTACT);
	await page.goBack();

	await expect(rows(page)).toHaveCount(4);
	await expect(hideRetired(page)).not.toBeChecked();
});
