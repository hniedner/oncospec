import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test';
import { at, findings, heading, holding, invent, kid, region, tabKey, twoFrames, type World } from './support';

// The tree of the start page: the section "Browse all concepts". In tests/web_service.py the top concepts are C9
// "Anatomy" (no children), C10 "Disorder" (3) and the set-apart C20 "Retired Concept" (2); many children are invented.

const section = (page: Page) => region(page, 'Browse all concepts');

const tree = (page: Page) => section(page).getByRole('tree', { name: 'Browse all concepts', exact: true });

const rows = (page: Page) => tree(page).getByRole('treeitem');

/** A row's own words: name, code and, while it is closed, the number of its children. */
const called = (name: string, code: string, children = '') =>
	new RegExp(`^${name}\\W+${code}${children && `\\W+${children}`}\\W*$`);

const row = (page: Page, name: string) => tree(page).getByRole('treeitem', { name: new RegExp(`^${name}\\W+C\\d`) });

const link = (page: Page, name: string) =>
	tree(page)
		.locator('a')
		.filter({ hasText: new RegExp(`^\\s*${name}`) });

async function opened(page: Page, address = '/'): Promise<void> {
	await page.goto(address);
	await expect(tree(page)).toBeVisible();
}

/** The number, among the tree's arrows, of the one on the row's line; -1 where the line has none. */
async function arrowAt(page: Page, line: Locator): Promise<number> {
	const box = await line.boundingBox();
	for (const [index, arrow] of (await tree(page).getByTestId('arrow').all()).entries()) {
		const own = await arrow.boundingBox();
		if (!box || !own) continue;
		const middle = own.y + own.height / 2;
		if (middle > box.y && middle < box.y + box.height) return index;
	}
	return -1;
}

async function pressArrow(page: Page, name: string): Promise<void> {
	await expect(row(page, name)).toBeVisible();
	await expect.poll(() => arrowAt(page, row(page, name))).toBeGreaterThanOrEqual(0);
	await tree(page)
		.getByTestId('arrow')
		.nth(await arrowAt(page, row(page, name)))
		.click();
}

const focusInTree = (page: Page) => () => tree(page).evaluate((element) => element.contains(document.activeElement));

async function tabIntoTree(page: Page, browserName: string): Promise<void> {
	await expect(tree(page)).toBeVisible();
	for (let press = 0; press < 100 && !(await focusInTree(page)()); press += 1) {
		await page.keyboard.press(tabKey(browserName));
	}
	await expect.poll(focusInTree(page)).toBe(true);
}

/** Every read of children from now on. */
function childReads(page: Page): string[] {
	const made: string[] = [];
	page.on('request', (asked) => {
		const { pathname } = new URL(asked.url());
		if (pathname.endsWith('/children')) made.push(pathname);
	});
	return made;
}

const code = (at: number) => `C${String(91000 + at)}`;

/** One top concept, "Group", with 339 children: "Kid 0001" to "Kid 0339". */
async function large(page: Page, request: APIRequestContext): Promise<void> {
	const kids = Array.from({ length: 339 }, (_, at) => at + 1);
	const world: World = {
		code: 'C90000',
		concepts: [
			{ code: 'C90000', name: 'Group', parents: [] },
			...kids.map((at) => ({ code: code(at), name: kid(at), parents: ['C90000'] }))
		],
		paths: [['C90000']]
	};
	await invent(page, request, world);
	const real = await request.get('/terminology/ncit@99.02b/top-concepts');
	const { state, license } = (await real.json()) as { state: object; license: object };
	const group = { code: 'C90000', name: 'Group', stage: 'active', childCount: 339 };
	const answer = { state, license, topConcepts: [group], total: 1, next: null, nextCursor: null };
	await page.route(/\/terminology\/ncit@99\.02b\/top-concepts/, (route) => route.fulfill({ json: answer }));
}

test('the start page counts the top concepts and shows them closed in one tree, in the order of the API', async ({
	page
}) => {
	await opened(page);

	await expect(page.getByRole('main')).toContainText('Type a name or a code above, or open the tree below.');
	await expect(section(page).getByRole('heading', { level: 2, name: 'Browse all concepts' })).toBeVisible();
	await expect(section(page).getByText('2 top concepts', { exact: true })).toBeVisible();
	await expect(page.getByRole('tree')).toHaveCount(1);
	await expect(rows(page)).toHaveCount(2);
	await expect(rows(page).nth(0)).toHaveAccessibleName(called('Anatomy', 'C9', 'no children'));
	await expect(rows(page).nth(1)).toHaveAccessibleName(called('Disorder', 'C10', '3 children'));
	await expect(rows(page).nth(1)).toHaveAttribute('aria-expanded', 'false');
	await expect(link(page, 'Anatomy')).toHaveAttribute('href', at('C9'));
	await expect(link(page, 'Disorder')).toHaveAttribute('href', at('C10'));
	await expect(tree(page).getByTestId('arrow')).toHaveCount(1); // Disorder's: a concept without children has none
});

test('"Retired Concept" is set apart below the tree, with its children and a link to its page', async ({ page }) => {
	await opened(page);

	const apart = section(page).getByText(/Set apart:/);
	await expect(apart).toHaveText(/^\s*Set apart: Retired Concept\W*C20\W*2 children, by year of retirement\W*$/);
	await expect(apart.getByRole('link', { name: /Retired Concept/ })).toHaveAttribute('href', at('C20'));
	await expect(rows(page).filter({ hasText: 'Retired Concept' })).toHaveCount(0);
	const below = async () => ((await apart.boundingBox())?.y ?? 0) - ((await tree(page).boundingBox())?.y ?? 0);
	await expect.poll(below).toBeGreaterThan(0);
});

test('an arrow opens the children in place, without the count in the open row, and closes them again', async ({
	page
}) => {
	await opened(page);

	await pressArrow(page, 'Disorder');

	await expect(rows(page)).toHaveCount(5);
	await expect(rows(page)).toHaveText([/Anatomy/, /Disorder/, /Neoplasm/, /Way 101/, /Way 102/]);
	await expect(row(page, 'Disorder')).toHaveAccessibleName(called('Disorder', 'C10'));
	await expect(row(page, 'Disorder')).toHaveAttribute('aria-expanded', 'true');
	await expect(row(page, 'Neoplasm')).toHaveAttribute('aria-level', '2');
	await expect(row(page, 'Neoplasm')).toHaveAccessibleName(called('Neoplasm', 'C11', '\\d+ children'));
	await expect(page).toHaveURL('/');

	await pressArrow(page, 'Disorder');

	await expect(rows(page)).toHaveCount(2);
	await expect(row(page, 'Disorder')).toHaveAccessibleName(called('Disorder', 'C10', '3 children'));
});

test('the tree is one Tab stop, at its first row, and its keys move, open and close', async ({ page, browserName }) => {
	await opened(page);
	await tabIntoTree(page, browserName);
	await expect(row(page, 'Anatomy')).toBeFocused();
	await page.keyboard.press(tabKey(browserName));
	await expect.poll(focusInTree(page)).toBe(false);
	await page.keyboard.press(`Shift+${tabKey(browserName)}`);
	await expect(row(page, 'Anatomy')).toBeFocused();

	await page.keyboard.press('ArrowDown');
	await expect(row(page, 'Disorder')).toBeFocused();
	await page.keyboard.press('ArrowRight');
	await expect(row(page, 'Neoplasm')).toBeVisible();
	await page.keyboard.press('ArrowRight');
	await expect(row(page, 'Neoplasm')).toBeFocused();
	await page.keyboard.press('End');
	await expect(row(page, 'Way 102')).toBeFocused();
	await page.keyboard.press('ArrowLeft');
	await expect(row(page, 'Disorder')).toBeFocused();
	await page.keyboard.press('ArrowLeft');
	await expect(rows(page)).toHaveCount(2);
	await page.keyboard.press('Home');
	await expect(row(page, 'Anatomy')).toBeFocused();
	await page.keyboard.press('Enter');

	await expect(page).toHaveURL(at('C9'));
	await expect(heading(page)).toHaveText('Anatomy');
});

test('a click on a name leads to the page of the concept', async ({ page }) => {
	await opened(page);

	await tree(page).getByText('Disorder', { exact: true }).click();

	await expect(page).toHaveURL(at('C10'));
	await expect(heading(page)).toHaveText('Disorder');
});

test('339 children come 30 at a time to the last, without gap or double, and the focus goes on', async ({
	page,
	request
}) => {
	test.slow();
	await large(page, request);
	await opened(page);
	await expect(row(page, 'Group')).toHaveAccessibleName(called('Group', 'C90000', '339 children'));
	await pressArrow(page, 'Group');
	const names = (count: number) => Array.from({ length: count }, (_, at) => holding(kid(at + 1), code(at + 1)));
	const more = (left: number) =>
		tree(page).getByRole('treeitem', { name: `${String(left)} more under Group`, exact: true });

	await expect(rows(page)).toHaveText([/Group/, ...names(30), /309 more/]);
	for (let shown = 30; shown < 330; shown += 30) {
		await more(339 - shown).click();
		await expect(rows(page)).toHaveText([/Group/, ...names(shown + 30), new RegExp(`${String(309 - shown)} more`)]);
		await expect(row(page, kid(shown + 1))).toBeFocused();
	}
	await more(9).click();

	await expect(rows(page)).toHaveText([/Group/, ...names(339)]);
	await expect(row(page, kid(331))).toBeFocused();
	await expect(tree(page).getByRole('treeitem', { name: /more under/ })).toHaveCount(0);
});

test('Back and Forward find the tree as it was left: open, loaded, in its place and not read again, and it reads on', async ({
	page,
	request,
	browserName
}) => {
	await large(page, request);
	await opened(page);
	await pressArrow(page, 'Group');
	await tree(page).getByRole('treeitem', { name: '309 more under Group', exact: true }).click();
	await expect(rows(page)).toHaveCount(62);
	const left = row(page, kid(55));
	const top = async () => Math.round((await left.boundingBox())?.y ?? -1);
	await left.scrollIntoViewIfNeeded();
	await twoFrames(page);
	const before = await top();
	await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(0);
	await tree(page).getByText(kid(55), { exact: true }).click();
	await expect(heading(page)).toHaveText(kid(55));
	const reads = childReads(page);

	await page.goBack();

	await expect(page).toHaveURL('/');
	await expect(rows(page)).toHaveCount(62);
	await expect(row(page, 'Group')).toHaveAttribute('aria-expanded', 'true');
	await expect.poll(top).toBe(before);
	await tabIntoTree(page, browserName);
	await expect(left).toBeFocused();
	expect(reads.filter((path) => path.endsWith('/C90000/children'))).toEqual([]);

	await page.goForward();
	await expect(heading(page)).toHaveText(kid(55));
	await page.goBack();

	await expect(rows(page)).toHaveCount(62);
	await expect.poll(top).toBe(before);
	expect(reads.filter((path) => path.endsWith('/C90000/children'))).toEqual([]);

	await tree(page).getByRole('treeitem', { name: '279 more under Group', exact: true }).click();
	await expect(rows(page)).toHaveCount(92);
	await expect(row(page, kid(61))).toBeFocused();
});

test('another release has a tree of its own, closed', async ({ page }) => {
	await opened(page);
	await pressArrow(page, 'Disorder');
	await expect(rows(page)).toHaveCount(5);

	await page.getByRole('combobox', { name: 'Release' }).selectOption({ label: 'NCIt 99.01a' });
	await page.getByRole('button', { name: 'Change' }).click();

	await expect(page).toHaveURL('/ncit@99.01a');
	await expect(rows(page)).toHaveCount(2);
	await expect(row(page, 'Disorder')).toHaveAccessibleName(called('Disorder', 'C10', '1 child'));
	await expect(row(page, 'Disorder')).toHaveAttribute('aria-expanded', 'false');
	await expect(link(page, 'Disorder')).toHaveAttribute('href', at('C10', '99.01a'));
});

test('a read of children that fails is said in the row, and "Try again" reads them', async ({ page }) => {
	const problem = { type: '/problems/unavailable', title: 'Unavailable', status: 503 };
	await page.route(
		/\/concepts\/C10\/children/,
		(route) => route.fulfill({ status: 503, contentType: 'application/problem+json', json: problem }),
		{ times: 1 }
	);
	await opened(page);

	await pressArrow(page, 'Disorder');
	await expect(tree(page).getByText('The children of Disorder did not come.')).toBeVisible();
	await tree(page).getByText('Try again').click();

	await expect(row(page, 'Neoplasm')).toBeVisible();
	await expect(tree(page)).not.toContainText('did not come');
});

test('"Show the API requests" lists the reads of children too', async ({ page }) => {
	await opened(page);
	await pressArrow(page, 'Disorder');
	await expect(row(page, 'Neoplasm')).toBeVisible();

	await page.getByText('Show the API requests').click();

	const listed = page.getByRole('link', { name: /^GET \/terminology\/ncit@99\.02b\/concepts\/C10\/children/ });
	await expect(listed).toHaveCount(1);
});

test('with a part of the tree open, axe finds nothing and 320 px need no sideways scrolling', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 700 });
	await opened(page);
	await pressArrow(page, 'Disorder');
	await expect(row(page, 'Neoplasm')).toBeVisible();

	expect(await findings(page)).toEqual([]);
	const sideways = () => page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
	await expect.poll(sideways).toBeLessThanOrEqual(0);
});
