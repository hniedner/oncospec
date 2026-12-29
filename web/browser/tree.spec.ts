import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Locator, type Page } from '@playwright/test';
import {
	at,
	deep,
	deepName,
	heading,
	hold,
	invent,
	kid,
	manyPaths,
	manySiblings,
	region,
	rowName,
	treeRow,
	treeRows,
	twoFrames
} from './support';

// The hierarchy that unfolds (#138): the tree in the section "Hierarchy" of a concept's page. C15 "Ewing Sarcoma" of
// tests/web_service.py has three paths, C100 "Crossroads" has 128; what the service does not hold is invented
// (support.ts). Rows are read by their role, their accessible name (their own words, not those of the rows below them)
// and their ARIA states. The arrow that opens a row is hidden from a screen reader, so it is found by the test id
// "arrow" on the line of its row.

const section = (page: Page) => region(page, /^Hierarchy/);

const tree = (page: Page) => section(page).getByRole('tree');

const rows = treeRows;

const row = treeRow;

const called = rowName;

const marked = (page: Page) => tree(page).getByRole('treeitem', { name: /this concept/ });

const more = (page: Page, count: string, under: string) =>
	tree(page).getByRole('treeitem', { name: `${count} more under ${under}`, exact: true });

const anyMore = (page: Page) => tree(page).getByRole('treeitem', { name: /more under/ });

/** The link of a name: the role "treeitem" hides the role "link", so it is found as the element it is. */
const link = (page: Page, name: string) =>
	tree(page)
		.locator('a')
		.filter({ has: page.getByText(name, { exact: true }) })
		.first();

const button = (page: Page, name: string) => section(page).getByRole('button', { name, exact: true });

const told = (page: Page, text: string) => section(page).getByText(text, { exact: true });

async function opened(page: Page, address: string): Promise<void> {
	await page.goto(address);
	await expect(tree(page)).toBeVisible();
}

/** The rows in sight, in their order, each with its level. */
async function shows(page: Page, expected: readonly (readonly [string | RegExp, number])[]): Promise<void> {
	await expect(rows(page)).toHaveCount(expected.length);
	for (const [index, [name, level]] of expected.entries()) {
		const one = rows(page).nth(index);
		await expect(one).toHaveAccessibleName(typeof name === 'string' ? called(name) : name);
		await expect(one).toHaveAttribute('aria-level', String(level));
	}
}

const FIRST_VIEW = [
	['Disorder', 1],
	['Neoplasm', 2],
	['Neoplasm by Category', 3],
	['Malignant Neoplasm', 4],
	['Sarcoma', 5],
	['Ewing Sarcoma', 6],
	['Small Cell Tumor', 4],
	['Ewing Sarcoma', 5],
	['Soft Tissue Neoplasm', 3],
	['Sarcoma', 4],
	['Ewing Sarcoma', 5],
	[/^1 more under Soft Tissue Neoplasm$/, 4],
	[/^7 more under Neoplasm$/, 3],
	[/^2 more under Disorder$/, 2]
] as const;

/** The arrows that stand on the line of a row, by their numbers among all of the tree's arrows. */
async function arrowsOn(page: Page, line: Locator): Promise<number[]> {
	const box = await line.boundingBox();
	const found: { index: number; top: number }[] = [];
	for (const [index, arrow] of (await tree(page).getByTestId('arrow').all()).entries()) {
		const own = await arrow.boundingBox();
		if (!box || !own) continue;
		const middle = own.y + own.height / 2;
		if (middle > box.y && middle < box.y + box.height) found.push({ index, top: own.y });
	}
	return found.sort((a, b) => a.top - b.top).map(({ index }) => index);
}

async function arrowOf(page: Page, line: Locator): Promise<Locator> {
	await expect(line).toBeVisible();
	await expect.poll(async () => (await arrowsOn(page, line)).length).toBeGreaterThan(0);
	const [first = 0] = await arrowsOn(page, line);
	return tree(page).getByTestId('arrow').nth(first);
}

const focusInTree = (page: Page) => () => tree(page).evaluate((element) => element.contains(document.activeElement));

/** On a Mac, WebKit's Tab passes over links, as Safari's does; Option+Tab reaches every control. */
const tabModifier = (browserName: string) => (browserName === 'webkit' && process.platform === 'darwin' ? 'Alt+' : '');

/** Tabs forward until the focus is in the tree. */
async function tabIntoTree(page: Page, browserName: string): Promise<void> {
	await expect(tree(page)).toBeVisible();
	const key = `${tabModifier(browserName)}Tab`;
	for (let press = 0; press < 100 && !(await focusInTree(page)()); press += 1) await page.keyboard.press(key);
	await expect.poll(focusInTree(page)).toBe(true);
}

/** Every request of the page for a part of a concept, from now on. */
function reads(page: Page, pattern: RegExp): () => string[] {
	const made: string[] = [];
	page.on('request', (asked) => {
		const { pathname, search } = new URL(asked.url());
		if (pattern.test(pathname + search)) made.push(pathname + search);
	});
	return () => made;
}

const neoplasmsChildren = /\/concepts\/C11\/children/;

// The first view

test('under the heading "Hierarchy" one tree of that name shows the paths from the top, shared beginnings once', async ({
	page
}) => {
	await opened(page, at('C15'));

	await expect(page.getByRole('tree')).toHaveCount(1);
	await expect(page.getByRole('tree', { name: 'Hierarchy', exact: true })).toBeVisible();
	await expect(told(page, '3 paths')).toBeVisible();
	await shows(page, FIRST_VIEW);
});

test('the concept is marked in each of its places, in bold, with the words "this concept" and its children', async ({
	page
}) => {
	await opened(page, at('C15'));

	await expect(marked(page)).toHaveCount(3);
	for (const place of [0, 1, 2]) {
		const one = marked(page).nth(place);
		await expect(one).toContainText('this concept');
		await expect(one).toContainText('2 children');
		await expect(one).toHaveAttribute('aria-expanded', 'false');
		await expect(one.getByText('Ewing Sarcoma', { exact: true })).toHaveCSS('font-weight', /^(bold|[6-9]00)$/);
	}
	await expect(marked(page).nth(0)).toHaveAttribute('aria-current', 'true');
	// An ARIA state has no role query of its own.
	await expect(tree(page).locator('[aria-current]')).toHaveCount(1);
});

test('a row says how many children its concept has only while it is not open', async ({ page }) => {
	await opened(page, at('C15'));
	await expect(row(page, 'Malignant Neoplasm')).not.toContainText(/child/);

	await (await arrowOf(page, row(page, 'Malignant Neoplasm'))).click();

	await expect(row(page, 'Malignant Neoplasm')).toContainText('1 child');
});

test('rows tell level, position and size, and say "expanded" only where there are children', async ({ page }) => {
	await opened(page, at('C15'));

	for (const only of ['Disorder', 'Neoplasm']) {
		await expect(row(page, only)).toHaveAttribute('aria-posinset', '1');
		await expect(row(page, only)).toHaveAttribute('aria-expanded', 'true');
	}
	// Among the rows that are there: beside Neoplasm stands the row for the rest of Disorder's children.
	await expect(row(page, 'Disorder')).toHaveAttribute('aria-setsize', '1');
	await expect(row(page, 'Neoplasm')).toHaveAttribute('aria-setsize', '2');
	await expect(more(page, '2', 'Disorder')).toHaveAttribute('aria-posinset', '2');
	for (const one of await rows(page).all()) {
		await expect(one).toHaveAttribute('aria-posinset', /^[1-9]\d*$/);
		await expect(one).toHaveAttribute('aria-setsize', /^[1-9]\d*$/);
	}
	await more(page, '7', 'Neoplasm').click();
	await expect(row(page, 'C26')).toHaveAttribute('aria-expanded', 'false');
	await expect(row(page, 'Obsolete Tumor')).not.toHaveAttribute('aria-expanded');
	await expect.poll(async () => (await arrowsOn(page, row(page, 'Obsolete Tumor'))).length).toBe(0);
});

test('a concept without parents is one marked row with its children\'s number and the words "a top concept"', async ({
	page
}) => {
	await opened(page, at('C10'));

	await shows(page, [['Disorder', 1]]);
	await expect(told(page, '1 path')).toBeVisible();
	await expect(marked(page)).toContainText('a top concept');
	await expect(marked(page)).toContainText('3 children');
	await expect(marked(page)).toHaveAttribute('aria-current', 'true');
});

test('a top concept without children says "no children", and the other top concepts are not offered', async ({
	page
}) => {
	await opened(page, at('C9'));

	await shows(page, [['Anatomy', 1]]);
	await expect(marked(page)).toContainText('a top concept');
	await expect(marked(page)).toContainText('no children');
	await expect(marked(page)).not.toHaveAttribute('aria-expanded');
});

test('a retired concept without a parent is one marked row, "Retired", and not called a top concept', async ({
	page,
	request
}) => {
	const concepts = [{ code: 'C90000', name: 'Gone', parents: [], retired: true }];
	await invent(page, request, { code: 'C90000', concepts, paths: [['C90000']] });

	await opened(page, `${at('C90000')}?view=table`);

	await shows(page, [['Gone', 1]]);
	await expect(marked(page)).toContainText(/Gone[\s\S]*Retired/);
	await expect(tree(page)).not.toContainText('a top concept');
});

test('"Retired" stands after the name of a retired concept in the tree', async ({ page }) => {
	await opened(page, at('C21'));

	await shows(page, [
		['Retired Concept', 1],
		['Old Sarcoma', 2],
		[/^1 more under Retired Concept$/, 2]
	]);
	await expect(marked(page)).toContainText(/Old Sarcoma[\s\S]*Retired/);
	await expect(row(page, 'Retired Concept')).not.toContainText(/Retired Concept[\s\S]*Retired/);
});

test('a concept without a name has its code in the tree', async ({ page }) => {
	await opened(page, at('C26'));

	await shows(page, [
		['Disorder', 1],
		['Neoplasm', 2],
		['C26', 3],
		[/^8 more under Neoplasm$/, 3],
		[/^2 more under Disorder$/, 2]
	]);
	await expect(marked(page)).toContainText('C26');
});

// The rows for the others

test('"+N more" stands under an open row only where children are left out, and names the concept', async ({ page }) => {
	await opened(page, at('C15'));

	await expect(anyMore(page)).toHaveCount(3);
	await expect(more(page, '2', 'Disorder')).toContainText('+2 more');
	await expect(more(page, '7', 'Neoplasm')).toContainText('+7 more');
	await expect(more(page, '1', 'Soft Tissue Neoplasm')).toContainText('+1 more');
});

test('a press on "+N more" puts all children in the API\'s order, and keeps what was open', async ({ page }) => {
	await opened(page, at('C15'));

	await more(page, '7', 'Neoplasm').click();

	const family = [
		'Neoplasm by Category',
		'Soft Tissue Neoplasm',
		'Obsolete Tumor',
		'<img src=x onerror="document.documentElement.dataset.ran=1"> & <b>bold</b>',
		'C26',
		'Two Marks',
		'Listed Sarcoma',
		'Large Family',
		'Very Large Family'
	];
	await shows(page, [
		...FIRST_VIEW.slice(0, 11),
		[/^1 more under Soft Tissue Neoplasm$/, 4],
		...family.slice(2).map((name) => [name, 3] as const),
		[/^2 more under Disorder$/, 2]
	]);
	for (const [index, name] of family.entries()) {
		await expect(row(page, name)).toHaveAttribute('aria-posinset', String(index + 1));
		await expect(row(page, name)).toHaveAttribute('aria-setsize', '9');
	}
});

test("with more than 100 children each press reads 100, keeps the path's row in its place and counts the rest", async ({
	page,
	request
}) => {
	await invent(page, request, manySiblings());
	const asked = reads(page, /\/concepts\/C90001\/children/);
	await opened(page, `${at('C91150')}?view=table`);
	await expect(rows(page)).toHaveCount(4);

	await more(page, '1,234', 'Group').click();

	// 100 read, and the 150th, which was there.
	await expect(more(page, '1,134', 'Group')).toContainText('+1,134 more');
	await expect(rows(page)).toHaveCount(2 + 101 + 1);
	await expect(rows(page).nth(2)).toHaveAccessibleName(called(kid(1)));
	await expect(rows(page).nth(101)).toHaveAccessibleName(called(kid(100)));
	await expect(rows(page).nth(102)).toHaveAccessibleName(called(kid(150)));
	await expect.poll(() => asked().length).toBe(1);

	await more(page, '1,134', 'Group').click();

	await expect(more(page, '1,035', 'Group')).toBeVisible();
	await expect(rows(page)).toHaveCount(2 + 200 + 1);
	await expect(rows(page).nth(2 + 149)).toHaveAccessibleName(called(kid(150)));
	await expect(marked(page)).toHaveCount(1);
	await expect.poll(() => asked().length).toBe(2);
});

// Opening and closing

test('opening the concept itself reads its children', async ({ page }) => {
	await opened(page, at('C15'));
	const first = marked(page).first();

	await (await arrowOf(page, first)).click();

	await expect(first).toHaveAttribute('aria-expanded', 'true');
	await expect(row(page, 'Bone Ewing Sarcoma').first()).toHaveAttribute('aria-level', '7');
	await expect(row(page, 'Skin Ewing Sarcoma').first()).toHaveAttribute('aria-level', '7');
});

test('closing a row keeps what is open below it', async ({ page }) => {
	await opened(page, at('C15'));

	await (await arrowOf(page, row(page, 'Neoplasm'))).click();

	await expect(row(page, 'Neoplasm')).toHaveAttribute('aria-expanded', 'false');
	await expect(row(page, 'Neoplasm')).toContainText('9 children');
	await expect(rows(page)).toHaveCount(3);
	await (await arrowOf(page, row(page, 'Neoplasm'))).click();
	await shows(page, FIRST_VIEW);
});

test('each arrow is a target of at least 24 by 24 px, and a leaf has none', async ({ page }) => {
	await opened(page, at('C15'));

	const arrows = tree(page).getByTestId('arrow');
	await expect(arrows).toHaveCount(11);
	for (const arrow of await arrows.all()) {
		await expect.poll(async () => (await arrow.boundingBox())?.width).toBeGreaterThanOrEqual(24);
		await expect.poll(async () => (await arrow.boundingBox())?.height).toBeGreaterThanOrEqual(24);
	}
});

test('a name in the tree is a link to its page and takes the arrangement along', async ({ page }) => {
	await opened(page, `${at('C15')}?view=graph-table`);

	await expect(link(page, 'Small Cell Tumor')).toHaveAttribute('href', `${at('C17')}?view=graph-table`);
	await row(page, 'Neoplasm').getByText('Neoplasm', { exact: true }).click();

	await expect(page).toHaveURL(`${at('C11')}?view=graph-table`);
	await expect(heading(page)).toHaveText('Neoplasm');
});

test('what was opened is not in the address, and Back and another concept start anew', async ({ page }) => {
	await opened(page, at('C15'));
	await more(page, '7', 'Neoplasm').click();
	await expect(row(page, 'Obsolete Tumor')).toBeVisible();
	await (await arrowOf(page, row(page, 'Neoplasm by Category'))).click();
	await expect(page).toHaveURL(at('C15'));

	await link(page, 'Soft Tissue Neoplasm').click();

	await expect(heading(page)).toHaveText('Soft Tissue Neoplasm');
	await expect(more(page, '8', 'Neoplasm')).toBeVisible();
	await expect(row(page, 'Obsolete Tumor')).toHaveCount(0);
	await page.goBack();
	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await shows(page, FIRST_VIEW);
});

// More paths

test('the number of paths told agrees with the marked places, at first and after each step of more', async ({
	page,
	request
}) => {
	test.slow(); // hundreds of rows, read by role
	await invent(page, request, manyPaths());
	await opened(page, `${at('C90003')}?view=table`);
	await expect(told(page, '2,061 paths, 3 shown')).toBeVisible();
	await expect(marked(page)).toHaveCount(3);
	await expect(rows(page)).toHaveCount(2 + 3 * 3 + 1);
	await expect(more(page, '2,058', 'Group')).toBeVisible();

	await button(page, 'Show 3 more paths').click();

	await expect(told(page, '2,061 paths, 6 shown')).toBeVisible();
	await expect(marked(page)).toHaveCount(6);
	await expect(more(page, '2,055', 'Group')).toBeVisible();
	await button(page, 'Show the first 100').click();
	await expect(told(page, '2,061 paths, 100 shown')).toBeVisible();
	await expect(marked(page)).toHaveCount(100);
	await expect(button(page, 'Show 3 more paths')).toHaveCount(0);
	await expect(button(page, 'Show the first 100')).toHaveCount(0);
	await button(page, 'Show 100 more paths').click();
	await expect(told(page, '2,061 paths, 200 shown')).toBeVisible();
	await expect(marked(page)).toHaveCount(200);
});

test('new paths join the tree in their place, sharing their beginnings, and nothing closes', async ({ page }) => {
	await opened(page, at('C100'));
	await expect(told(page, '128 paths, 3 shown')).toBeVisible();
	await expect(marked(page)).toHaveCount(3);
	// Disorder, then 8 rows for the first path, 8 more for the second and 7 more for the third.
	await expect(rows(page).and(tree(page).getByRole('treeitem', { name: /^(?!\d+ more)/ }))).toHaveCount(24);
	await expect(row(page, 'Disorder')).toHaveCount(1);
	await expect(row(page, 'Way 101')).toHaveCount(1);
	// A row the reader opened herself, off the first paths; the fourth path runs through it.
	await more(page, '1', 'Way 102').click();
	const own = row(page, 'Way 104').last();
	await (await arrowOf(page, own)).click();
	await expect(own).toHaveAttribute('aria-expanded', 'true');

	await button(page, 'Show 3 more paths').click();

	await expect(told(page, '128 paths, 6 shown')).toBeVisible();
	await expect(marked(page)).toHaveCount(6);
	await expect(row(page, 'Disorder')).toHaveCount(1);
	await expect(row(page, 'Way 101')).toHaveCount(1);
	await expect(row(page, 'Way 102')).toHaveCount(1);
	await expect(own).toHaveAttribute('aria-expanded', 'true');
});

test('the focus stays on the button for more paths, and goes to the tree when the button goes', async ({ page }) => {
	await opened(page, at('C100'));

	await button(page, 'Show 3 more paths').press('Enter');

	await expect(marked(page)).toHaveCount(6);
	await expect(button(page, 'Show 3 more paths')).toBeFocused();
	await button(page, 'Show the first 100').press('Enter');
	await expect(marked(page)).toHaveCount(100);
	await button(page, 'Show 28 more paths').press('Enter');
	await expect(told(page, '128 paths')).toBeVisible();
	await expect(marked(page)).toHaveCount(128);
	await expect(section(page).getByRole('button', { name: /^Show / })).toHaveCount(0);
	await expect.poll(focusInTree(page)).toBe(true);
});

test('a second press while the next paths are read asks once and adds nothing twice', async ({ page }) => {
	await opened(page, at('C100'));
	await button(page, 'Show the first 100').click();
	await expect(marked(page)).toHaveCount(100);
	const next = await hold(page, /\/paths\?cursor=/);

	await button(page, 'Show 28 more paths').dblclick();
	await expect.poll(() => next.waiting.length).toBeGreaterThan(0);
	await twoFrames(page);
	await expect.poll(() => next.waiting.length).toBe(1);
	await next.release();

	await expect(marked(page)).toHaveCount(128);
	await twoFrames(page);
	await expect(marked(page)).toHaveCount(128);
});

// Reads

test('while children are read the row says "Reading…", and a second press asks once', async ({ page }) => {
	await opened(page, at('C15'));
	const held = await hold(page, neoplasmsChildren);

	await more(page, '7', 'Neoplasm').dblclick();

	await expect(tree(page).getByRole('treeitem', { name: /Reading…/ })).toHaveCount(1);
	await twoFrames(page);
	await expect.poll(() => held.waiting.length).toBe(1);
	await held.release();
	await expect(row(page, 'Obsolete Tumor')).toHaveCount(1);
	await expect(tree(page)).not.toContainText('Reading…');
});

test('two reads under way at once each bring their rows to their own place', async ({ page }) => {
	await opened(page, at('C15'));
	const family = await hold(page, neoplasmsChildren);
	const soft = await hold(page, /\/concepts\/C16\/children/);
	await more(page, '7', 'Neoplasm').click();
	await more(page, '1', 'Soft Tissue Neoplasm').click();
	await expect.poll(() => family.waiting.length + soft.waiting.length).toBe(2);

	await soft.release();
	await expect(row(page, 'Large Family')).toHaveAttribute('aria-level', '4');
	await family.release();

	await expect(row(page, 'Very Large Family')).toHaveAttribute('aria-level', '3');
	await expect(row(page, 'Large Family')).toHaveCount(2);
	await expect(anyMore(page)).toHaveCount(1); // Disorder's
});

test('a read that fails is said in its place with "Try again", and nothing else changes', async ({ page }) => {
	await opened(page, at('C15'));
	await page.route(neoplasmsChildren, (route) => route.abort());

	await more(page, '7', 'Neoplasm').click();

	await expect(tree(page).getByText('The children of Neoplasm did not come')).toBeVisible();
	await expect(marked(page)).toHaveCount(3);
	for (const [name, count] of [
		['Neoplasm by Category', 1],
		['Small Cell Tumor', 1],
		['Sarcoma', 2],
		['Obsolete Tumor', 0]
	] as const) {
		await expect(row(page, name)).toHaveCount(count);
	}
	await expect(more(page, '1', 'Soft Tissue Neoplasm')).toBeVisible();
	await page.unroute(neoplasmsChildren);
	const again = section(page)
		.getByRole('button', { name: 'Try again' })
		.or(tree(page).getByRole('treeitem', { name: /Try again/ }));
	await again.first().click();
	await expect(row(page, 'Obsolete Tumor')).toHaveCount(1);
	await expect(tree(page)).not.toContainText('did not come');
});

test('an answer that comes after the page was left is dropped', async ({ page }) => {
	await opened(page, at('C15'));
	const held = await hold(page, neoplasmsChildren);
	await more(page, '7', 'Neoplasm').click();
	await expect.poll(() => held.waiting.length).toBe(1);
	await link(page, 'Soft Tissue Neoplasm').click();
	await expect(heading(page)).toHaveText('Soft Tissue Neoplasm');
	await expect(more(page, '8', 'Neoplasm')).toBeVisible();

	await held.release();
	await twoFrames(page);

	await expect(more(page, '8', 'Neoplasm')).toBeVisible();
	await expect(row(page, 'Obsolete Tumor')).toHaveCount(0);
	await expect(tree(page)).not.toContainText('did not come');
});

test('the children read by the tree stand under "Show the API requests"', async ({ page }) => {
	await opened(page, at('C15'));
	await more(page, '7', 'Neoplasm').click();
	await expect(row(page, 'Obsolete Tumor')).toBeVisible();

	await page.getByText('Show the API requests').click();

	await expect(page.getByRole('link', { name: /\/concepts\/C11\/children$/ })).toBeVisible();
});

test('a further page of paths stands under "Show the API requests"', async ({ page }) => {
	await opened(page, at('C100'));
	await button(page, 'Show the first 100').click();
	await button(page, 'Show 28 more paths').click();
	await expect(marked(page)).toHaveCount(128);

	await page.getByText('Show the API requests').click();

	await expect(page.getByRole('link', { name: /\/concepts\/C100\/paths\?cursor=/ })).toBeVisible();
});

// The same mark as in the table and the graph

/** Where each row stands in the tree. */
const places = (page: Page) => () =>
	rows(page).evaluateAll((found) =>
		found.map((one) => {
			const box = one.closest('[role="tree"]')?.getBoundingClientRect();
			const own = one.getBoundingClientRect();
			return [Math.round(own.x - (box?.x ?? 0)), Math.round(own.y - (box?.y ?? 0))];
		})
	);

test('what is chosen in the table is marked "chosen" in the tree where it is in sight, and nothing moves', async ({
	page
}) => {
	await opened(page, at('C15'));
	await expect(rows(page)).toHaveCount(14);
	const box = (name: string) => page.getByRole('checkbox', { name: `Mark ${name} in the graph`, exact: true });
	await expect(box('Sarcoma')).toBeVisible();
	const before = await places(page)();
	const chosen = tree(page).getByRole('treeitem', { name: /chosen/ });

	await box('Sarcoma').check();

	await expect(chosen).toHaveCount(2);
	for (const one of await chosen.all()) await expect(one).toHaveAccessibleName(called('Sarcoma'));
	await expect.poll(places(page)).toEqual(before);
	await box('Sarcoma').uncheck();
	await expect(chosen).toHaveCount(0);
	await box('Bone Ewing Sarcoma').check();
	await twoFrames(page);
	await expect(chosen).toHaveCount(0);
	await expect(rows(page)).toHaveCount(14);
});

test('what is chosen in the graph has the same mark in the tree', async ({ page }) => {
	await opened(page, at('C15'));
	const graph = page.getByRole('region', { name: 'Graph', exact: true });
	await graph.getByText(/^Graph as text: /).click();

	await graph.getByRole('button', { name: 'Small Cell Tumor, Parent', exact: true }).click();

	await expect(tree(page).getByRole('treeitem', { name: /chosen/ })).toHaveAccessibleName(called('Small Cell Tumor'));
	await expect(rows(page)).toHaveCount(14);
});

// The keyboard

test('the tree is one Tab stop, at first on the first place of the concept', async ({ page, browserName }) => {
	await opened(page, at('C15'));

	await tabIntoTree(page, browserName);

	await expect(marked(page).first()).toBeFocused();
	const option = tabModifier(browserName);
	await page.keyboard.press(`${option}Tab`);
	await expect.poll(focusInTree(page)).toBe(false);
	await page.keyboard.press(`${option}Shift+Tab`);
	await expect(marked(page).first()).toBeFocused();
});

test('Up, Down, Home, End and a letter move the focus over the rows, and read nothing', async ({
	page,
	browserName
}) => {
	await opened(page, at('C15'));
	await tabIntoTree(page, browserName);
	await expect(rows(page).nth(5)).toBeFocused();
	const asked = reads(page, /\/concepts\//);

	for (const [key, index] of [
		['ArrowUp', 4],
		['ArrowDown', 5],
		['ArrowDown', 6],
		['Home', 0],
		['s', 4],
		['End', 13],
		['ArrowUp', 12]
	] as const) {
		await page.keyboard.press(key);
		await expect(rows(page).nth(index), key).toBeFocused();
	}
	await page.keyboard.press('*');
	await twoFrames(page);
	await expect(rows(page)).toHaveCount(14);
	await expect.poll(asked).toEqual([]);
});

test('Right goes to the first child or opens, Left closes or goes to the parent', async ({ page, browserName }) => {
	await opened(page, at('C15'));
	await tabIntoTree(page, browserName);
	const place = rows(page).nth(5);
	await expect(place).toBeFocused();

	await page.keyboard.press('ArrowLeft');
	const sarcoma = rows(page).nth(4);
	await expect(sarcoma).toBeFocused();
	await page.keyboard.press('ArrowRight');
	await expect(place).toBeFocused();
	await page.keyboard.press('ArrowUp');
	await page.keyboard.press('ArrowLeft');
	await expect(sarcoma).toHaveAttribute('aria-expanded', 'false');
	await expect(sarcoma).toBeFocused();
	await expect(rows(page)).toHaveCount(13);
	await page.keyboard.press('ArrowRight');
	await expect(sarcoma).toHaveAttribute('aria-expanded', 'true');
	await expect(sarcoma).toBeFocused();
	await expect(rows(page)).toHaveCount(14);
});

test('Right on a row that must be read first opens it and keeps the focus there', async ({ page, browserName }) => {
	await opened(page, at('C15'));
	await tabIntoTree(page, browserName);
	const place = marked(page).first();
	await expect(place).toBeFocused();

	await page.keyboard.press('ArrowRight');

	await expect(row(page, 'Bone Ewing Sarcoma').first()).toBeVisible();
	await expect(place).toHaveAttribute('aria-expanded', 'true');
	await expect(place).toBeFocused();
});

for (const key of ['Enter', 'Space'] as const) {
	test(`${key} on a row follows its link`, async ({ page, browserName }) => {
		await opened(page, at('C15'));
		await tabIntoTree(page, browserName);
		await page.keyboard.press('ArrowUp');
		await expect(rows(page).nth(4)).toBeFocused();

		await page.keyboard.press(key);

		await expect(page).toHaveURL(at('C14'));
		await expect(heading(page)).toHaveText('Sarcoma');
	});

	test(`${key} on a "more" row reads the children`, async ({ page, browserName }) => {
		await opened(page, at('C15'));
		await tabIntoTree(page, browserName);
		await page.keyboard.press('End');
		await page.keyboard.press('ArrowUp');
		await expect(more(page, '7', 'Neoplasm')).toBeFocused();

		await page.keyboard.press(key);

		await expect(row(page, 'Obsolete Tumor')).toBeFocused(); // the first it brought
		await expect(page).toHaveURL(at('C15'));
	});
}

test('who waits at "Reading…" stands at the first child when it comes', async ({ page, browserName }) => {
	await opened(page, at('C15'));
	const held = await hold(page, /\/concepts\/C15\/children/);
	await tabIntoTree(page, browserName);

	await page.keyboard.press('ArrowRight');
	await page.keyboard.press('ArrowRight');
	await expect(tree(page).getByRole('treeitem', { name: /Reading…/ })).toBeFocused();
	await held.release();

	await expect(row(page, 'Bone Ewing Sarcoma').first()).toBeFocused();
});

test('children that come leave the focus where the reader has gone', async ({ page, browserName }) => {
	await opened(page, at('C15'));
	const held = await hold(page, neoplasmsChildren);
	await tabIntoTree(page, browserName);
	await more(page, '7', 'Neoplasm').press('Enter');
	await page.keyboard.press('Home');
	await expect(row(page, 'Disorder')).toBeFocused();

	await held.release();

	await expect(row(page, 'Obsolete Tumor')).toBeVisible();
	await twoFrames(page);
	await expect(row(page, 'Disorder')).toBeFocused();
});

test('paths that come leave the focus where the reader has gone', async ({ page }) => {
	await opened(page, at('C100'));
	await button(page, 'Show the first 100').click();
	await expect(marked(page)).toHaveCount(100);
	const next = await hold(page, /\/paths\?cursor=/);
	await button(page, 'Show 28 more paths').click();
	const filter = page.getByRole('searchbox');
	await filter.click();

	await next.release();

	await expect(marked(page)).toHaveCount(128);
	await twoFrames(page);
	await expect(filter).toBeFocused();
});

test('a press on "+N more" adds rows also where the first children read are all there', async ({ page, request }) => {
	test.slow(); // hundreds of rows, read by role
	await invent(page, request, manyPaths());
	await opened(page, `${at('C90003')}?view=table`);
	await button(page, 'Show the first 100').click();
	await expect(marked(page)).toHaveCount(100);

	await more(page, '1,961', 'Group').click();

	await expect(more(page, '1,861', 'Group')).toBeVisible();
});

// Room

test('the tree is at most 36rem high, scrolls in itself, and at its end the page scrolls on', async ({
	page,
	browserName
}) => {
	await page.setViewportSize({ width: 1280, height: 700 });
	await opened(page, at('C100'));
	await button(page, 'Show the first 100').click();
	await expect(marked(page)).toHaveCount(100);
	await expect.poll(async () => (await tree(page).boundingBox())?.height).toBeLessThanOrEqual(576);
	await expect(rows(page).last()).not.toBeInViewport();
	await tabIntoTree(page, browserName);
	await page.keyboard.press('End');
	await expect(rows(page).last()).toBeInViewport({ ratio: 0.9 });
	await tree(page).hover();
	const before = await page.evaluate(() => scrollY);

	await expect
		.poll(async () => {
			await page.mouse.wheel(0, 300);
			return page.evaluate(() => scrollY);
		})
		.toBeGreaterThan(before);
});

test('a row that gets the focus is in sight, in the box and on the page', async ({ page, browserName }) => {
	await page.setViewportSize({ width: 1000, height: 400 });
	await opened(page, at('C100'));
	await button(page, 'Show the first 100').click();
	await expect(marked(page)).toHaveCount(100);
	await tabIntoTree(page, browserName);

	for (const [key, end] of [
		['End', 'last'],
		['Home', 'first'],
		['End', 'last']
	] as const) {
		await page.keyboard.press(key);
		await expect(rows(page)[end]()).toBeFocused();
		await expect(rows(page)[end]()).toBeInViewport({ ratio: 0.9 });
	}
});

/** Where the name of each of the 24 levels begins and ends, and where the tree ends. */
async function names(page: Page) {
	const box = await tree(page).boundingBox();
	const found: { left: number; right: number }[] = [];
	for (let level = 1; level <= 24; level += 1) {
		const own = await tree(page).getByText(deepName(level), { exact: true }).boundingBox();
		found.push({ left: own?.x ?? 0, right: own ? own.x + own.width : 0 });
	}
	return { found, end: box ? box.x + box.width : 0 };
}

test('the indent gets smaller from the eighth level on', async ({ page, request }) => {
	await invent(page, request, deep());
	await opened(page, `${at('C90024')}?view=table`);
	await expect(rows(page)).toHaveCount(24);
	const step = async (level: number) => {
		const { found } = await names(page);
		return (found[level]?.left ?? 0) - (found[level - 1]?.left ?? 0);
	};

	await expect.poll(() => step(2)).toBeGreaterThan(0);
	await expect.poll(async () => (await step(12)) - (await step(2))).toBeLessThan(0);
});

test('at 320 px a concept 24 levels deep has no sideways scrolling and every name is readable', async ({
	page,
	request
}) => {
	await page.setViewportSize({ width: 320, height: 640 });
	await invent(page, request, deep());

	await opened(page, `${at('C90024')}?view=table`);

	await expect(rows(page)).toHaveCount(24);
	await expect(rows(page).last()).toHaveAttribute('aria-level', '24');
	await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
	await expect.poll(() => tree(page).evaluate((box) => box.scrollWidth - box.clientWidth)).toBeLessThanOrEqual(0);
	// Room for a name of at least 10rem, and no name past the tree's edge.
	await expect
		.poll(async () => {
			const { found, end } = await names(page);
			return found.filter(({ left, right }) => end - left < 159 || right > end + 1 || right <= left);
		})
		.toEqual([]);
});

// Accessibility

const findings = async (page: Page) => {
	const report = await new AxeBuilder({ page })
		.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
		.analyze();
	return report.violations;
};

async function broken(page: Page): Promise<void> {
	await opened(page, at('C15'));
	await more(page, '1', 'Soft Tissue Neoplasm').click();
	await expect(row(page, 'Large Family')).toBeVisible();
	await page.route(neoplasmsChildren, (route) => route.abort());
	await more(page, '7', 'Neoplasm').click();
	await expect(tree(page).getByText('The children of Neoplasm did not come')).toBeVisible();
}

for (const { called: state, open } of [
	{ called: 'the tree at first view', open: (page: Page) => opened(page, at('C15')) },
	{ called: 'the tree with rows read and a read that failed', open: broken }
]) {
	test(`${state} breaks no rule of the automatic accessibility check, light or dark`, async ({ page }) => {
		await page.emulateMedia({ colorScheme: 'light' });
		await open(page);
		await expect(tree(page)).toBeVisible();

		expect(await findings(page), 'light').toEqual([]);
		await page.emulateMedia({ colorScheme: 'dark' });
		expect(await findings(page), 'dark').toEqual([]);
	});
}
