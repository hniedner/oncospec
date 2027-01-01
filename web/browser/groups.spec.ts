import { expect, test, type Page } from '@playwright/test';
import { complaints, findings, heading, hold, region, tabTo } from './support';

// The groups of a data element's related ones (#173), over the fixture of data-element.spec.ts: of the three related
// elements of 2006895@1 two have its object class and one has its property; its value domain is a free entry.

const ADDRESS = '/ncit@99.02b/data-elements/2006895@1';
const CODED = 'Medical Dictionary for Regulatory Activities Terminology Identifier MedDRA Code';
const CONTACT = 'Patient Contact Outcome';

const table = (page: Page) =>
	page.getByRole('table').filter({ has: page.getByRole('columnheader', { name: /^Data element/ }) });
const names = (page: Page) => table(page).getByRole('link');
const by = (page: Page, name: string) =>
	page.getByRole('group', { name: 'Related data elements by' }).getByRole('button', { name, exact: true });
const same = (page: Page) => page.getByRole('listitem').getByRole('button', { name: /^Same concepts/ });
/** The groups as a list, closed beside the picture of a wide window. */
const openList = (page: Page) => page.getByText('The groups as a list').click();
/** The button that the package lays over the node of the picture that the keys act on. */
const drawn = (page: Page) => region(page, /grouped by/).locator('.skg-current');
const said = (page: Page, words: string) => page.getByRole('status').filter({ hasText: words });

test('the related elements are grouped by a component, and a group shows its own in the table', async ({ page }) => {
	const broken = await complaints(page);
	const asked: string[] = [];
	page.on('request', (request) => {
		if (request.url().includes('/related-groups')) asked.push(request.url());
	});
	await page.goto(ADDRESS);
	await expect(names(page)).toHaveCount(3);
	await expect(by(page, 'All')).toHaveAttribute('aria-pressed', 'true');
	expect(asked, 'before a picture is opened').toEqual([]);

	await by(page, 'Object class').click();

	const groups = region(page, '3 related data elements, grouped by object class');
	await openList(page);
	await expect(groups).toContainText('Patient');
	await expect(groups).toContainText(
		'2 of the 3 related data elements are in the groups shown here; 1 has an unrelated object class.'
	);
	await expect(names(page)).toHaveCount(3);
	await same(page).click();
	await expect(said(page, '2 of 3 shown: object class same concepts')).toHaveCount(1);
	await expect(names(page)).toHaveCount(2);
	await expect(names(page).filter({ hasText: CODED })).toHaveCount(0);

	await by(page, 'Property').click();

	await expect(names(page)).toHaveCount(3);
	await same(page).click();
	await expect(names(page)).toHaveText([CODED]);
	await page.getByRole('button', { name: 'Show all' }).click();
	await expect(names(page)).toHaveCount(3);
	await expect(by(page, 'Property')).toHaveAttribute('aria-pressed', 'true');

	await by(page, 'Value domain').click();

	await expect(region(page, /grouped by value domain/)).toContainText('The value domain is a free entry');
	expect(asked, 'one read for all three').toHaveLength(1);
	expect(broken).toEqual([]);
});

test('a group stands in the address, comes back with Back, and opens from a link', async ({ page }) => {
	const chosen = `${ADDRESS}?by=object-class&side=same`;
	await page.goto(ADDRESS);
	await by(page, 'Object class').click();
	await openList(page);
	await same(page).click();
	await expect(page).toHaveURL(chosen);
	await expect(names(page)).toHaveCount(2);
	await names(page).filter({ hasText: CONTACT }).click();
	await expect(heading(page)).toHaveText(CONTACT);

	await page.goBack();

	await expect(page).toHaveURL(chosen);
	await openList(page);
	await expect(same(page)).toHaveAttribute('aria-pressed', 'true');
	await expect(names(page)).toHaveCount(2);

	await page.goto(`${ADDRESS}?by=property&side=same`);
	await expect(by(page, 'Property')).toHaveAttribute('aria-pressed', 'true');
	await expect(names(page)).toHaveText([CODED]);
});

test('the switch and the groups are worked with the keyboard', async ({ page, browserName }) => {
	await page.goto(ADDRESS);
	await expect(names(page)).toHaveCount(3);

	await tabTo(page, browserName, by(page, 'Object class'));
	await page.keyboard.press('Enter');
	await expect(by(page, 'Object class')).toBeFocused();
	await tabTo(page, browserName, page.getByText('The groups as a list'));
	await page.keyboard.press('Enter');
	await tabTo(page, browserName, same(page));
	await page.keyboard.press('Space');

	await expect(same(page)).toBeFocused();
	await expect(same(page)).toHaveAttribute('aria-pressed', 'true');
	await expect(names(page)).toHaveCount(2);
	await page.keyboard.press('Space');
	await expect(same(page)).toHaveAttribute('aria-pressed', 'false');
	await expect(names(page)).toHaveCount(3);
});

test('a group of the picture is reached with the arrows and pressed, and the list says so too', async ({
	page,
	browserName
}) => {
	await page.goto(`${ADDRESS}?by=object-class`);
	await tabTo(page, browserName, drawn(page));
	await expect(drawn(page)).toHaveAccessibleName('Same concepts, 2');
	await page.keyboard.press('ArrowRight');
	await expect(drawn(page)).toHaveAccessibleName('Patient');
	await page.keyboard.press('ArrowLeft');
	await expect(drawn(page)).toHaveAccessibleName('Same concepts, 2');
	await page.keyboard.press('Enter');

	await expect(names(page)).toHaveCount(2);
	await openList(page);
	await expect(same(page)).toHaveAttribute('aria-pressed', 'true');
});

test('the script that draws comes with the first picture only, and not on a phone', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 800 });
	const scripts: string[] = [];
	page.on('request', (request) => {
		if (request.resourceType() === 'script') scripts.push(request.url());
	});
	await page.goto(`${ADDRESS}?by=object-class`);
	await expect(same(page)).toBeVisible();
	const narrow = scripts.length;
	await expect(drawn(page)).toHaveCount(0);

	await page.setViewportSize({ width: 1280, height: 800 });

	await expect(drawn(page)).toBeVisible();
	expect(scripts.length).toBeGreaterThan(narrow);
});

test('groups that did not come are read again, and the table stays', async ({ page }) => {
	let down = true;
	await page.route(/\/related-groups/, (route) => (down ? route.abort() : route.continue()));
	await page.goto(ADDRESS);
	await by(page, 'Object class').click();
	const failed = page.getByRole('alert').filter({ hasText: 'The groups did not come.' });
	await expect(failed).toBeVisible();
	await expect(names(page)).toHaveCount(3);

	down = false;
	await page.getByRole('button', { name: 'Try again' }).click();

	await openList(page);
	await expect(same(page)).toBeVisible();
	await expect(failed).toHaveCount(0);
});

test('whichever script of the picture does not come, the page says so and has the groups as a list', async ({
	page,
	browser,
	baseURL
}) => {
	const scripts = new Set<string>();
	page.on('request', (request) => {
		if (request.resourceType() === 'script') scripts.add(new URL(request.url()).pathname);
	});
	await page.goto(ADDRESS);
	await expect(names(page)).toHaveCount(3);
	const before = new Set(scripts);
	await by(page, 'Object class').click();
	await expect(drawn(page)).toBeVisible();
	const picture = [...scripts].filter((path) => !before.has(path));
	expect(picture.length).toBeGreaterThan(1);

	for (const path of picture)
		await test.step(path, async () => {
			const context = await browser.newContext(baseURL ? { baseURL } : {}); // one that has none of the scripts yet
			const fresh = await context.newPage();
			await fresh.route(
				(url) => url.pathname === path,
				(route) => route.abort()
			);
			await fresh.goto(`${ADDRESS}?by=object-class`);

			await expect(region(fresh, /grouped by/)).toContainText('The picture did not load.');
			await openList(fresh);
			await expect(same(fresh)).toBeVisible();
			await context.close();
		});
});

test('axe finds nothing on the groups with one chosen, light and dark', async ({ page }) => {
	await page.goto(`${ADDRESS}?by=object-class&side=same`);
	await openList(page);
	await expect(same(page)).toHaveAttribute('aria-pressed', 'true');
	await expect(names(page)).toHaveCount(2);
	await expect(drawn(page)).toBeVisible();

	expect(await findings(page), 'light').toEqual([]);
	await page.emulateMedia({ colorScheme: 'dark' });
	expect(await findings(page), 'dark').toEqual([]);
});

test('at 320 px the groups do not make the page scroll sideways', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 640 });
	await page.goto(`${ADDRESS}?by=object-class`);

	await same(page).scrollIntoViewIfNeeded();

	await expect(same(page)).toBeInViewport({ ratio: 1 });
	await expect
		.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth))
		.toBe(0);
});

test('the list stays under the pointer when the picture comes late', async ({ page }) => {
	// A click whose press and release meet different things opens nothing: on a slow computer the list stayed closed.
	await page.goto(ADDRESS);
	await expect(names(page)).toHaveCount(3);
	const scripts = await hold(page, /\.js$/);
	await by(page, 'Object class').click();
	await expect(region(page, /grouped by/)).toContainText('Loading the picture');

	await page.getByText('The groups as a list').hover();
	await page.mouse.down();
	await scripts.release();
	await expect(drawn(page)).toBeVisible();
	await page.mouse.up();

	await expect(same(page)).toBeVisible();
});
