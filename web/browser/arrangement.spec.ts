import { expect, test, type Locator, type Page } from '@playwright/test';
import {
	at,
	bodyRows,
	codeField,
	fakeClipboard,
	filterField,
	heading,
	openCode,
	region,
	table,
	tabTo,
	twoFrames
} from './support';

// The five arrangements of the table and the graph's pane, and the divider between them (#117), over the concepts of
// tests/web_service.py. C400 "Large Family" has 107 rows: more than its pane is high, and three pages.

const arrangements = [
	{ name: 'Side by side', view: 'side', table: true, graph: true },
	{ name: 'Graph above table', view: 'graph-table', table: true, graph: true },
	{ name: 'Table above graph', view: 'table-graph', table: true, graph: true },
	{ name: 'Table only', view: 'table', table: true, graph: false },
	{ name: 'Graph only', view: 'graph', table: false, graph: true }
] as const;

type Name = (typeof arrangements)[number]['name'];

const addressOf = (view: string, code = 'C400', release?: string) =>
	view === 'side' ? at(code, release) : `${at(code, release)}?view=${view}`;

const group = (page: Page) => page.getByRole('group', { name: 'Arrangement' });

const button = (page: Page, name: Name) => group(page).getByRole('button', { name, exact: true });

const choose = (page: Page, name: Name) => button(page, name).click();

const chosen = (page: Page, name: Name) => expect(button(page, name)).toHaveAttribute('aria-pressed', 'true');

const graph = (page: Page) => page.getByRole('region', { name: 'Graph', exact: true });

/** The table's scrolling box. The package names it by its public class `sdt-region`; it has no other sure handle. */
const scroller = (page: Page) => page.locator('.sdt-region');

const pager = (page: Page) => page.getByRole('navigation', { name: 'Pages of parents and children' });

const divider = (page: Page) => page.getByRole('separator', { name: 'Divide table and graph' });

/** The divider's attribute for a value. */
const valued = (now: number) => ['aria-valuenow', String(now)] as const;

const valueNow = (page: Page) => async () => Number(await divider(page).getAttribute('aria-valuenow'));

async function open(page: Page, address: string): Promise<void> {
	await page.goto(address);
	await expect(bodyRows(page).first()).toBeAttached();
}

/** How two boxes on the screen stand to each other. */
async function stand(first: Locator, second: Locator): Promise<string> {
	if (!(await first.isVisible()) || !(await second.isVisible())) return 'not both shown';
	const a = await first.boundingBox();
	const b = await second.boundingBox();
	if (!a || !b) return 'not both shown';
	const level = a.y < b.y + b.height && b.y < a.y + a.height;
	if (a.x + a.width <= b.x + 1 && level) return 'first left of second';
	if (a.y + a.height <= b.y + 1) return 'first above second';
	if (b.y + b.height <= a.y + 1) return 'second above first';
	return 'other';
}

const tableAndGraph = (page: Page) => () => stand(scroller(page), graph(page));

async function size(locator: Locator): Promise<{ width: number; height: number }> {
	const box = await locator.boundingBox();
	return { width: box?.width ?? 0, height: box?.height ?? 0 };
}

const place = (locator: Locator) => locator.evaluate((box) => ({ top: box.scrollTop, left: box.scrollLeft }));

const scrollTo = (locator: Locator, top: number, left: number) =>
	locator.evaluate(
		(box, to) => {
			box.scrollTo(to.left, to.top);
		},
		{ top, left }
	);

/** By how much the box's content is higher and wider than the box. */
const overflow = (locator: Locator) =>
	locator.evaluate((box) => ({ down: box.scrollHeight - box.clientHeight, across: box.scrollWidth - box.clientWidth }));

const overflowDown = (page: Page) => async () => (await overflow(scroller(page))).down;

// The buttons and the panes

test('beside the heading five buttons name the arrangements, with a picture and a tooltip each', async ({ page }) => {
	await open(page, at('C400'));
	const buttons = group(page).getByRole('button');

	await expect(buttons).toHaveCount(5);
	for (const [index, { name }] of arrangements.entries()) {
		const one = buttons.nth(index);
		await expect(one).toHaveAccessibleName(name);
		await expect(one).toHaveAttribute('title', name);
		// The picture: a drawing or an image inside the button.
		await expect(one.locator('svg, img')).toHaveCount(1);
		await expect.poll(async () => Math.min(...Object.values(await size(one)))).toBeGreaterThanOrEqual(24);
	}
	const title = page.getByRole('heading', { name: 'Parents and children', exact: true });
	await expect.poll(() => stand(title, group(page))).toBe('first left of second');
});

test('the chosen arrangement is told by a line under its picture, not by colour alone', async ({ page }) => {
	await open(page, at('C400'));
	await choose(page, 'Table only');

	for (const { name } of arrangements) {
		const line = () =>
			button(page, name)
				.locator('svg')
				.evaluate((picture) => {
					const { borderBottomColor, borderBottomWidth } = getComputedStyle(picture);
					return borderBottomColor === 'rgba(0, 0, 0, 0)' ? 0 : Number.parseFloat(borderBottomWidth);
				});
		await expect.poll(line).toBe(name === 'Table only' ? 3 : 0);
	}
});

test("the graph's pane holds the drawing under its heading", async ({ page }) => {
	await open(page, at('C400'));

	await expect(graph(page).getByRole('heading', { level: 3, name: 'Graph', exact: true })).toBeVisible();
	await expect(graph(page).getByRole('img', { name: /\d+ nodes, \d+ edges$/ })).toBeVisible();
});

test('a page opens side by side, the table left of the graph', async ({ page }) => {
	await open(page, at('C400'));

	await chosen(page, 'Side by side');
	await expect.poll(tableAndGraph(page)).toBe('first left of second');
});

for (const { name, view, table: withTable, graph: withGraph } of arrangements) {
	test(`"${name}" is the one pressed, shows its panes, and writes the address for it`, async ({ page }) => {
		await open(page, at('C400'));
		await choose(page, name === 'Side by side' ? 'Graph only' : 'Side by side');

		await choose(page, name);

		for (const other of arrangements) {
			await expect(button(page, other.name)).toHaveAttribute('aria-pressed', String(other.name === name));
		}
		await expect(table(page)).toBeVisible({ visible: withTable });
		await expect(filterField(page)).toBeVisible({ visible: withTable });
		await expect(pager(page)).toBeVisible({ visible: withTable });
		await expect(graph(page)).toBeVisible({ visible: withGraph });
		await expect(page).toHaveURL(addressOf(view));
	});
}

for (const [name, stands] of [
	['Side by side', 'first left of second'],
	['Graph above table', 'second above first'],
	['Table above graph', 'first above second']
] as const) {
	test(`in "${name}" the panes stand so, and the table stays first in the page`, async ({ page }) => {
		await open(page, at('C400'));

		await choose(page, name);

		await expect.poll(tableAndGraph(page)).toBe(stands);
		const pane = await graph(page).elementHandle();
		await expect
			.poll(() => table(page).evaluate((first, next) => first.compareDocumentPosition(next) & 4, pane))
			.toBe(4);
	});
}

test('the arrangement buttons keep the focus when pressed by keyboard', async ({ page }) => {
	await open(page, at('C400'));

	for (const { name } of arrangements) {
		await button(page, name).focus();
		await page.keyboard.press('Enter');

		await chosen(page, name);
		await expect(button(page, name)).toBeFocused();
	}
});

test('a concept without parents and children has neither panes nor buttons', async ({ page }) => {
	await page.goto(at('C9'));

	await expect(page.getByRole('main')).toContainText('no parents, no children');
	await expect(group(page)).toHaveCount(0);
	await expect(page.getByRole('region', { name: 'Graph', exact: true, includeHidden: true })).toHaveCount(0);
});

// The address

test('the arrangement stands first in the address, adds no step to the history, and is copied', async ({ page }) => {
	const copied = await fakeClipboard(page);
	await page.goto('/');
	await openCode(page, 'C400');
	await filterField(page).fill('Member');

	await choose(page, 'Table only');
	await table(page).getByRole('columnheader', { name: 'Concept' }).getByRole('button').click();
	await page.getByRole('button', { name: 'Next page' }).click();

	await expect(page).toHaveURL(`${at('C400')}?view=table&filter=Member&order=name&page=2`);
	await page.getByRole('button', { name: 'Copy link' }).click();
	await expect.poll(copied).toEqual([page.url()]);
	await page.goBack();
	await expect(page).toHaveURL('/');
});

for (const { name, view } of arrangements.slice(1)) {
	test(`after a reload the page opens in "${name}" again`, async ({ page }) => {
		await open(page, at('C400'));
		await choose(page, name);
		await expect(page).toHaveURL(addressOf(view));

		await page.reload();

		await chosen(page, name);
		await expect(page).toHaveURL(addressOf(view));
		await expect(page.getByRole('main')).not.toContainText('does not know');
	});
}

test('"view=side" is known and is taken out of the address', async ({ page }) => {
	await open(page, `${at('C400')}?view=side`);

	await expect(page).toHaveURL(at('C400'));
	await expect(page.getByRole('main')).not.toContainText('does not know');
});

test('an unknown arrangement is named, and the page opens side by side', async ({ page }) => {
	await open(page, `${at('C400')}?view=grid`);

	await expect(page.getByRole('main')).toContainText('The address holds a part this page does not know: view.');
	await chosen(page, 'Side by side');
});

// The arrangement goes along

test('every link to a concept leads there in the present arrangement', async ({ page }) => {
	await open(page, at('C15'));
	const paths = region(page, /^Hierarchy/);
	// The role "treeitem" hides the role "link", so the tree's link is found as the element it is.
	const path = paths.getByRole('tree').locator('a').filter({ hasText: 'Small Cell Tumor' }).first();
	const row = table(page).getByRole('link', { name: 'Small Cell Tumor' });

	await choose(page, 'Graph above table');

	await expect(row).toHaveAttribute('href', addressOf('graph-table', 'C17'));
	await expect(path).toHaveAttribute('href', addressOf('graph-table', 'C17'));
	await choose(page, 'Side by side');
	await expect(row).toHaveAttribute('href', at('C17'));
	await expect(path).toHaveAttribute('href', at('C17'));
});

test('the links of a retired code to what took its place keep the arrangement', async ({ page }) => {
	await open(page, `${at('C21')}?view=table`);

	await expect(page.getByRole('note').getByRole('link')).toHaveAttribute('href', addressOf('table', 'C14'));
	const history = region(page, 'History');
	await history.getByText(/^History \(\d+\)$/).click();
	await expect(history.getByRole('link', { name: 'Sarcoma' })).toHaveAttribute('href', addressOf('table', 'C14'));
});

test('a link takes the arrangement to the next concept, without filter, order or page', async ({ page }) => {
	await open(page, `${at('C300')}?filter=recurrent&order=name`);
	await choose(page, 'Graph above table');

	await table(page).getByRole('link', { name: 'Recurrent Listed Sarcoma' }).click();

	await expect(heading(page)).toHaveText('Recurrent Listed Sarcoma');
	await expect(page).toHaveURL(addressOf('graph-table', 'C301'));
	await chosen(page, 'Graph above table');
});

test('"Find a name or a code" takes the arrangement to the next concept', async ({ page }) => {
	await open(page, at('C400'));
	await choose(page, 'Graph only');

	await openCode(page, 'C15');

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await expect(page).toHaveURL(addressOf('graph', 'C15'));
	await chosen(page, 'Graph only');
});

test('a code that is typed while the page writes its address stays in the field', async ({ page }) => {
	await open(page, at('C400'));

	// In one step, before the page has written the address.
	await button(page, 'Graph only').evaluate((element: HTMLElement) => {
		element.click();
		const field = document.querySelector<HTMLInputElement>('#code');
		if (!field) throw new Error('no field for a code');
		field.value = 'C15';
		field.dispatchEvent(new Event('input', { bubbles: true }));
	});

	await expect(page).toHaveURL(addressOf('graph'));
	await twoFrames(page);
	await expect(codeField(page)).toHaveValue('C15');
});

test('the choice of the release takes the arrangement to the other release', async ({ page }) => {
	await open(page, at('C15'));
	await choose(page, 'Table above graph');
	await expect(page).toHaveURL(addressOf('table-graph', 'C15'));

	await page.getByRole('combobox', { name: 'Release' }).selectOption({ label: 'NCIt 99.01a' });
	await page.getByRole('button', { name: 'Change' }).click();

	await expect(page.getByRole('contentinfo')).toContainText('NCI Thesaurus 99.01a');
	await expect(page).toHaveURL(addressOf('table-graph', 'C15', '99.01a'));
	await chosen(page, 'Table above graph');
});

test('Back shows each address as it was left, with its arrangement', async ({ page }) => {
	await open(page, at('C300'));
	await choose(page, 'Graph above table');
	await table(page).getByRole('link', { name: 'Recurrent Listed Sarcoma' }).click();
	await expect(heading(page)).toHaveText('Recurrent Listed Sarcoma');
	await choose(page, 'Table only');
	await expect(page).toHaveURL(addressOf('table', 'C301'));

	await page.goBack();

	await expect(heading(page)).toHaveText('Listed Sarcoma');
	await expect(page).toHaveURL(addressOf('graph-table', 'C300'));
	await chosen(page, 'Graph above table');
	await page.goForward();
	await expect(heading(page)).toHaveText('Recurrent Listed Sarcoma');
	await expect(page).toHaveURL(addressOf('table', 'C301'));
	await chosen(page, 'Table only');
});

// Pages without panes

for (const [called, code, name] of [
	['a code the release does not hold', 'C999', 'No concept C999'],
	['a code only the history knows', 'C22', 'C22'],
	['a concept without parents and children', 'C9', 'Anatomy']
] as const) {
	test(`on the page of ${called} a known "view" stays, unnamed, and is carried on`, async ({ page }) => {
		await page.goto(addressOf('graph', code));

		await expect(heading(page)).toHaveText(name);
		await expect(page.getByRole('main')).not.toContainText('does not know');
		await expect(page).toHaveURL(addressOf('graph', code));
		await openCode(page, 'C15');
		await expect(heading(page)).toHaveText('Ewing Sarcoma');
		await expect(page).toHaveURL(addressOf('graph', 'C15'));
	});

	test(`on the page of ${called} an unknown "view" is named`, async ({ page }) => {
		await page.goto(addressOf('grid', code));

		await expect(heading(page)).toHaveText(name);
		await expect(page.getByRole('main')).toContainText(/does not know[^.]*: view\./);
	});
}

test('the links on the page of a code only the history knows carry the arrangement', async ({ page }) => {
	await page.goto(addressOf('table', 'C22'));

	const link = page.getByRole('main').getByRole('link', { name: /^Ewing Sarcoma/ });
	await expect(link.first()).toHaveAttribute('href', addressOf('table', 'C15'));
});

test('the choice of the release carries the arrangement from a page without panes', async ({ page }) => {
	await page.goto(addressOf('table', 'C999'));
	await expect(heading(page)).toHaveText('No concept C999');

	await page.getByRole('combobox', { name: 'Release' }).selectOption({ label: 'NCIt 99.01a' });
	await page.getByRole('button', { name: 'Change' }).click();

	await expect(page).toHaveURL(addressOf('table', 'C999', '99.01a'));
});

test('the start page knows no "view", and the way there from a concept holds none', async ({ page }) => {
	await page.goto('/?view=table');
	await expect(page.getByRole('main')).toContainText(/does not know[^.]*: view\./);

	await open(page, addressOf('table'));

	await expect(page.getByRole('link', { name: 'OncoSpec', exact: true })).toHaveAttribute('href', '/');
});

// The code of the concept that is open

test('the code of the open concept goes nowhere: all stays, the field is emptied, the heading has the focus', async ({
	page
}) => {
	await page.goto('/');
	await openCode(page, 'C400');
	await filterField(page).fill('Member');
	await table(page).getByRole('columnheader', { name: 'Concept' }).getByRole('button').click();
	await page.getByRole('button', { name: 'Next page' }).click();
	const left = `${at('C400')}?filter=Member&order=name&page=2`;
	await expect(page).toHaveURL(left);

	await openCode(page, 'c400 ');

	await expect(codeField(page)).toHaveValue('');
	await expect(heading(page)).toBeFocused();
	await twoFrames(page);
	await expect(page).toHaveURL(left);
	await expect(filterField(page)).toHaveValue('Member');
	await expect(bodyRows(page).first()).toContainText('Member 055');
	await page.goBack();
	await expect(page).toHaveURL('/');
});

test('the code of the open concept leaves the arrangement as it is', async ({ page }) => {
	await open(page, at('C400'));
	await choose(page, 'Table above graph');
	await expect(page).toHaveURL(addressOf('table-graph'));

	await openCode(page, 'C400');

	await expect(codeField(page)).toHaveValue('');
	await expect(heading(page)).toBeFocused();
	await twoFrames(page);
	await expect(page).toHaveURL(addressOf('table-graph'));
	await chosen(page, 'Table above graph');
});

// Nothing is removed

test('both panes are the same elements after every change of arrangement', async ({ page }) => {
	await open(page, at('C400'));
	const kept = [
		page.getByRole('table', { includeHidden: true }),
		page.getByRole('searchbox', { name: 'Filter by name or code', includeHidden: true }),
		page.getByRole('region', { name: 'Graph', exact: true, includeHidden: true })
	];
	for (const element of kept) {
		await element.evaluate((found) => {
			found.setAttribute('data-marked', 'yes');
		});
	}

	for (const { name } of arrangements.toReversed()) {
		await choose(page, name);
		await chosen(page, name);
		for (const element of kept) await expect(element).toHaveAttribute('data-marked', 'yes');
	}
});

test("the table's filter, order and page stay through every arrangement", async ({ page }) => {
	await open(page, at('C400'));
	await filterField(page).fill('Member');
	const concept = table(page).getByRole('columnheader', { name: 'Concept' });
	await concept.getByRole('button').click();
	await page.getByRole('button', { name: 'Next page' }).click();
	await expect(bodyRows(page).first()).toContainText('Member 055');

	await choose(page, 'Graph only');
	await choose(page, 'Graph above table');
	await choose(page, 'Table only');

	await expect(filterField(page)).toHaveValue('Member');
	await expect(concept).toHaveAttribute('aria-sort', 'ascending');
	await expect(bodyRows(page).first()).toContainText('Member 055');
});

test('the place the table is scrolled to, down and sideways, is kept while it is hidden', async ({ page }) => {
	await page.setViewportSize({ width: 900, height: 700 });
	await open(page, at('C400'));
	await chosen(page, 'Side by side');
	await divider(page).focus();
	await page.keyboard.press('Home'); // the table's pane at its narrowest, so that the table is wider than it
	await expect.poll(overflowDown(page)).toBeGreaterThan(200);
	await expect.poll(async () => (await overflow(scroller(page))).across).toBeGreaterThan(40);
	await scrollTo(scroller(page), 200, 40);
	await expect.poll(() => place(scroller(page))).toEqual({ top: 200, left: 40 });

	await choose(page, 'Graph only');
	await expect(table(page)).toBeHidden();
	await choose(page, 'Side by side');

	await expect(table(page)).toBeVisible();
	await twoFrames(page);
	await expect.poll(() => place(scroller(page))).toEqual({ top: 200, left: 40 });
});

test('"Skip the table" leads past its rows to the graph, and shows itself while it has the focus', async ({
	page,
	browserName
}) => {
	await open(page, at('C400'));
	const skip = page.getByRole('button', { name: 'Skip the table' });
	await expect.poll(async () => (await size(skip)).width).toBeLessThanOrEqual(1);

	await tabTo(page, browserName, skip);

	await expect.poll(async () => (await size(skip)).width).toBeGreaterThan(24);
	await page.keyboard.press('Enter');
	await expect(graph(page).getByRole('heading', { name: 'Graph' })).toBeFocused();
});

for (const name of ['Table only', 'Graph only'] as const) {
	test(`in "${name}" nothing is offered to skip the table`, async ({ page }) => {
		await open(page, at('C400'));

		await choose(page, name);

		await expect(page.getByRole('button', { name: 'Skip the table', includeHidden: true })).toHaveCount(0);
	});
}

test('Tab does not reach the table where it is hidden', async ({ page, browserName }) => {
	await open(page, at('C400'));
	await page.evaluate(() => {
		const reached: string[] = [];
		document.addEventListener('focusin', ({ target }) => {
			const inTable = (target as Element).closest('.sdt, [aria-label="Pages of parents and children"]');
			if (inTable) reached.push((target as Element).tagName);
		});
		Object.assign(window, { reached });
	});
	const reached = () => page.evaluate(() => (window as unknown as { reached: string[] }).reached);
	await choose(page, 'Graph only');
	await button(page, 'Graph only').focus();

	await tabTo(page, browserName, page.getByText('Show the API requests'));

	await expect.poll(reached).toEqual([]);
	await expect(table(page)).toHaveCount(0); // nor is it there for a screen reader
});

test('the hidden graph is not there for a screen reader', async ({ page }) => {
	await open(page, at('C400'));

	await choose(page, 'Table only');

	await expect(page.getByRole('region', { name: 'Graph', exact: true, includeHidden: true })).toBeHidden();
	await expect(graph(page)).toHaveCount(0);
});

// Wide windows: the block, and the table within it

for (const name of ['Side by side', 'Graph above table', 'Table above graph', 'Table only'] as const) {
	test(`in "${name}" the table scrolls in its pane, between its filter and its pager`, async ({ page }) => {
		await page.setViewportSize({ width: 1280, height: 900 });
		await open(page, at('C400'));
		await choose(page, name);
		await expect.poll(overflowDown(page)).toBeGreaterThan(200);
		await filterField(page).evaluate((field) => {
			field.scrollIntoView({ block: 'start' });
		});
		const before = await page.evaluate(() => window.scrollY);

		await scrollTo(scroller(page), 100_000, 0);

		await expect(bodyRows(page).last()).toBeInViewport();
		await expect(filterField(page)).toBeInViewport({ ratio: 1 });
		await expect(pager(page)).toBeInViewport({ ratio: 1 });
		await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(before);
	});
}

/** From the top of the filter to the bottom of the lower box: what a part of the block takes of the page's height. */
async function fromFilterTo(page: Page, lower: Locator): Promise<number> {
	const top = await filterField(page).boundingBox();
	const bottom = await lower.boundingBox();
	return top && bottom ? bottom.y + bottom.height - top.y : Number.NaN;
}

test('the block of the panes is at most 35rem high side by side, and a single pane has all of it', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	await open(page, at('C400'));
	await chosen(page, 'Side by side');
	await expect.poll(() => fromFilterTo(page, pager(page))).toBeLessThanOrEqual(561);
	await expect.poll(async () => (await size(graph(page))).height).toBeLessThanOrEqual(561);

	await choose(page, 'Graph only');
	await expect.poll(async () => Math.round((await size(graph(page))).height)).toBe(560);

	await choose(page, 'Table only');
	await expect.poll(() => fromFilterTo(page, pager(page))).toBeGreaterThan(500);
	await expect.poll(() => fromFilterTo(page, pager(page))).toBeLessThanOrEqual(561);
});

test('one above the other the block of the panes is at most 47.5rem high', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 1200 });
	await open(page, at('C400'));

	await choose(page, 'Table above graph');

	await expect.poll(tableAndGraph(page)).toBe('first above second');
	await expect.poll(() => fromFilterTo(page, graph(page))).toBeLessThanOrEqual(761);
});

// The divider

/** Across a divider of each orientation: the side it is pressed by, and how the panes stand to it. */
const DIRECTIONS = {
	vertical: { across: 'width', apart: 'first left of second' },
	horizontal: { across: 'height', apart: 'first above second' }
} as const;

for (const [name, orientation, now, [first, second]] of [
	['Side by side', 'vertical', 50, [scroller, graph]],
	['Graph above table', 'horizontal', 55, [graph, scroller]],
	['Table above graph', 'horizontal', 55, [scroller, graph]]
] as const) {
	test(`in "${name}" a divider of at least 24 px stands between the panes, at ${String(now)}`, async ({ page }) => {
		await open(page, at('C400'));

		await choose(page, name);

		await expect(divider(page)).toHaveAttribute('aria-orientation', orientation);
		await expect(divider(page)).toHaveAttribute(...valued(now));
		await expect(divider(page)).toHaveAttribute('aria-valuemin', '30');
		await expect(divider(page)).toHaveAttribute('aria-valuemax', '70');
		await divider(page).focus();
		await expect(divider(page)).toBeFocused();
		const { across: acrossIt, apart } = DIRECTIONS[orientation];
		await expect.poll(async () => (await size(divider(page)))[acrossIt]).toBeGreaterThanOrEqual(24);

		await expect.poll(() => stand(first(page), divider(page))).toBe(apart);
		await expect.poll(() => stand(divider(page), second(page))).toBe(apart);
	});
}

/** Which of the two panes' contents the element the divider controls holds. */
const controlled = (page: Page) => () =>
	divider(page).evaluate((bar) => {
		const pane = document.getElementById(bar.getAttribute('aria-controls') ?? '');
		const titles = [...(pane?.querySelectorAll('h3') ?? [])].map((title) => title.textContent.trim());
		return { table: Boolean(pane?.querySelector('table')), graph: titles.includes('Graph') };
	});

for (const [name, first] of [
	['Side by side', { table: true, graph: false }],
	['Table above graph', { table: true, graph: false }],
	['Graph above table', { table: false, graph: true }]
] as const) {
	test(`in "${name}" the divider names the left or upper pane as the one it controls`, async ({ page }) => {
		await open(page, at('C400'));

		await choose(page, name);

		await expect.poll(controlled(page)).toEqual(first);
	});
}

test('the divider says in its tooltip and its description how it is moved', async ({ page }) => {
	await open(page, at('C400'));

	const words = 'Drag it, press it, or use the arrow keys.';
	await expect(divider(page)).toHaveAttribute('title', words);
	await expect(divider(page)).toHaveAccessibleDescription(words);
});

for (const { name, smaller, larger, others, start } of [
	{ name: 'Side by side', smaller: 'ArrowLeft', larger: 'ArrowRight', others: ['ArrowUp', 'ArrowDown'], start: 50 },
	{ name: 'Table above graph', smaller: 'ArrowUp', larger: 'ArrowDown', others: ['ArrowLeft', 'ArrowRight'], start: 55 }
] as const) {
	test(`in "${name}" ${larger} and ${smaller} move the divider by 2, Home and End to its limits`, async ({ page }) => {
		await open(page, at('C400'));
		await choose(page, name);
		await expect(page).toHaveURL(addressOf(name === 'Side by side' ? 'side' : 'table-graph'));
		const address = page.url();
		await divider(page).focus();

		for (const key of others) await page.keyboard.press(key);
		await page.keyboard.press(larger);
		await expect(divider(page)).toHaveAttribute(...valued(start + 2));
		await page.keyboard.press(smaller);
		await page.keyboard.press(smaller);
		await expect(divider(page)).toHaveAttribute(...valued(start - 2));
		await page.keyboard.press('Home');
		await expect(divider(page)).toHaveAttribute(...valued(30));
		await page.keyboard.press(smaller);
		await expect(divider(page)).toHaveAttribute(...valued(30));
		await page.keyboard.press('End');
		await expect(divider(page)).toHaveAttribute(...valued(70));
		await page.keyboard.press(larger);
		await expect(divider(page)).toHaveAttribute(...valued(70));
		await expect(page).toHaveURL(address);
	});

	test(`in "${name}" the divider's keys do not scroll the page`, async ({ page }) => {
		await open(page, at('C400'));
		await choose(page, name);
		await divider(page).evaluate((bar: HTMLElement) => {
			bar.scrollIntoView({ block: 'center' });
			bar.focus({ preventScroll: true });
		});
		const before = await page.evaluate(() => window.scrollY);

		for (const key of [larger, smaller, 'Home', 'End']) await page.keyboard.press(key);

		await expect(divider(page)).toHaveAttribute(...valued(70));
		await twoFrames(page);
		await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(before);
	});
}

// The graph is the second pane, or in "Graph above table" the first: its share is the value or what the value leaves.
for (const { name, dimension, small, large } of [
	{ name: 'Side by side', dimension: 'width', small: 'End', large: 'Home' },
	{ name: 'Table above graph', dimension: 'height', small: 'End', large: 'Home' },
	{ name: 'Graph above table', dimension: 'height', small: 'Home', large: 'End' }
] as const) {
	test(`in "${name}" the divider's value is the left or upper pane's share`, async ({ page }) => {
		await open(page, at('C400'));
		await choose(page, name);
		await divider(page).focus();
		const measured = async () => (await size(graph(page)))[dimension];

		await page.keyboard.press(small);
		await expect(divider(page)).toHaveAttribute(...valued(small === 'End' ? 70 : 30));
		await twoFrames(page);
		const narrow = await measured();
		await page.keyboard.press(large);
		await expect(divider(page)).toHaveAttribute(...valued(large === 'End' ? 70 : 30));

		// The graph's pane has 70 per cent at one limit and 30 at the other.
		await expect.poll(async () => (await measured()) / narrow).toBeGreaterThan(2.2);
		await expect.poll(async () => (await measured()) / narrow).toBeLessThan(2.45);
	});
}

test('in the narrowest wide window no pane beside the other is narrower than 250 px', async ({ page }) => {
	await page.setViewportSize({ width: 900, height: 600 });
	await open(page, at('C400'));
	await divider(page).focus();

	await page.keyboard.press('End');
	await expect(divider(page)).toHaveAttribute(...valued(70));
	await expect.poll(async () => (await size(graph(page))).width).toBeGreaterThanOrEqual(249);
	await page.keyboard.press('Home');
	await expect(divider(page)).toHaveAttribute(...valued(30));
	await expect.poll(async () => (await size(scroller(page))).width).toBeGreaterThanOrEqual(240);
});

/** The point at a share of the block's width, level with the divider's middle. */
async function across(page: Page, share: number): Promise<{ x: number; y: number }> {
	const first = await scroller(page).boundingBox();
	const second = await graph(page).boundingBox();
	const bar = await divider(page).boundingBox();
	if (!first || !second || !bar) throw new Error('the two panes and the divider are not all shown');
	return { x: first.x + (second.x + second.width - first.x) * share, y: bar.y + bar.height / 2 };
}

/** Presses the mouse's button down on the divider's middle, and says where that is. */
async function grab(page: Page): Promise<{ x: number; y: number }> {
	await divider(page).scrollIntoViewIfNeeded();
	await divider(page).hover();
	const box = await divider(page).boundingBox();
	if (!box) throw new Error('the divider is not shown');
	await page.mouse.down();
	return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

test('a drag by mouse moves the divider to the pointer, selects no text, and ends with the release', async ({
	page
}) => {
	await open(page, at('C400'));
	await grab(page);
	const to = await across(page, 0.4);

	await page.mouse.move(to.x, to.y, { steps: 8 });
	await page.mouse.up();

	await expect.poll(valueNow(page)).toBeGreaterThanOrEqual(38);
	await expect.poll(valueNow(page)).toBeLessThanOrEqual(42);
	const left = await valueNow(page)();
	await page.mouse.move(to.x + 200, to.y, { steps: 4 });
	await twoFrames(page);
	await expect(divider(page)).toHaveAttribute(...valued(left));
	await expect.poll(() => page.evaluate(() => String(window.getSelection()))).toBe('');
});

test('a drag goes on when the pointer leaves the divider and the panes, up to the limits', async ({ page }) => {
	await open(page, at('C400'));
	await grab(page);

	// Far to either side of the limits, and above the block.
	await page.mouse.move(1270, 2, { steps: 8 });
	await expect(divider(page)).toHaveAttribute(...valued(70));
	await page.mouse.move(2, 2, { steps: 8 });
	await expect(divider(page)).toHaveAttribute(...valued(30));
	await page.mouse.up();

	await twoFrames(page);
	await expect(divider(page)).toHaveAttribute(...valued(30));
});

test('a press without a move takes the divider on to 70, then 30, then 50', async ({ page }) => {
	await open(page, at('C400'));

	for (const now of [70, 30, 50, 70]) {
		await divider(page).click();
		await expect(divider(page)).toHaveAttribute(...valued(now));
	}
	await choose(page, 'Graph above table');
	await divider(page).click();
	await expect(divider(page)).toHaveAttribute(...valued(70));
});

test('a press puts the focus on the divider, so that its keys go on from there', async ({ page }) => {
	await open(page, at('C400'));

	await divider(page).click();

	await expect(divider(page)).toBeFocused();
	await page.keyboard.press('ArrowLeft');
	await expect(divider(page)).toHaveAttribute(...valued(68));
});

test('a finger on the divider moves it and does not scroll the page', async ({ page }) => {
	await open(page, at('C400'));

	await expect(divider(page)).toHaveCSS('touch-action', 'none');
});

test('a drag that ends 3 px from where it began counts as a press', async ({ page }) => {
	await open(page, at('C400'));
	const from = await grab(page);

	await page.mouse.move(from.x + 3, from.y, { steps: 3 });
	await page.mouse.up();

	await expect(divider(page)).toHaveAttribute(...valued(70));
});

for (const [called, way] of [
	['ends 8 px away', [8]],
	['comes back to where it began', [100, 0]]
] as const) {
	test(`a drag that ${called} is no press`, async ({ page }) => {
		await open(page, at('C400'));
		const from = await grab(page);

		for (const by of way) await page.mouse.move(from.x + by, from.y, { steps: 8 });
		await page.mouse.up();

		await twoFrames(page);
		await expect.poll(valueNow(page)).toBeGreaterThanOrEqual(49);
		await expect.poll(valueNow(page)).toBeLessThanOrEqual(52);
	});
}

test('moving the divider keeps the place the table is scrolled to', async ({ page }) => {
	await open(page, at('C400'));
	await expect.poll(overflowDown(page)).toBeGreaterThan(200);
	await scrollTo(scroller(page), 200, 0);
	await divider(page).focus();

	await page.keyboard.press('ArrowRight');
	await page.keyboard.press('ArrowRight');

	await expect(divider(page)).toHaveAttribute(...valued(54));
	await twoFrames(page);
	await expect.poll(() => place(scroller(page))).toEqual({ top: 200, left: 0 });
});

// What the browser remembers

const stored = (page: Page) =>
	page.evaluate(() =>
		Object.fromEntries(Object.entries(localStorage).map(([key, text]) => [key, JSON.parse(String(text)) as unknown]))
	);

test('the divider is remembered for each arrangement, under one key, and nothing else is stored', async ({
	page,
	context
}) => {
	await open(page, at('C400'));
	await divider(page).focus();
	for (let press = 0; press < 5; press += 1) await page.keyboard.press('ArrowRight');
	await choose(page, 'Graph above table');
	await divider(page).focus();
	await page.keyboard.press('Home');
	for (let press = 0; press < 5; press += 1) await page.keyboard.press('ArrowDown');
	await expect(divider(page)).toHaveAttribute(...valued(40));
	await expect.poll(() => stored(page)).toEqual({ 'oncospec.divider': { side: 60, 'graph-table': 40 } });
	await expect.poll(() => context.cookies()).toEqual([]);

	await open(page, at('C400'));

	await expect(divider(page)).toHaveAttribute(...valued(60));
	await choose(page, 'Graph above table');
	await expect(divider(page)).toHaveAttribute(...valued(40));
	await choose(page, 'Table above graph');
	await expect(divider(page)).toHaveAttribute(...valued(55));
});

for (const [held, now] of [
	['{"side":30}', 30],
	['{"side":70}', 70],
	['{"side":29}', 50],
	['{"side":71}', 50],
	['{"side":"60"}', 50],
	['{"side":null}', 50],
	['null', 50],
	['60', 50],
	['not JSON', 50]
] as const) {
	test(`stored ${held} opens the divider at ${String(now)}`, async ({ page }) => {
		await page.addInitScript((text) => {
			localStorage.setItem('oncospec.divider', text);
		}, held);

		await open(page, at('C400'));

		await expect(divider(page)).toHaveAttribute(...valued(now));
	});
}

for (const [called, refused] of [
	['the storage itself', 'all'],
	['writing to the storage', 'write']
] as const) {
	test(`where the browser refuses ${called}, the arrangements and the divider work`, async ({ page }) => {
		const failures: Error[] = [];
		page.on('pageerror', (failure) => failures.push(failure));
		await page.addInitScript((what) => {
			const refuse = () => {
				throw new DOMException('refused', 'SecurityError');
			};
			if (what === 'all') Object.defineProperty(window, 'localStorage', { configurable: true, get: refuse });
			else Storage.prototype.setItem = refuse;
		}, refused);
		await open(page, at('C400'));
		await expect(divider(page)).toHaveAttribute(...valued(50));
		await divider(page).focus();

		await page.keyboard.press('ArrowRight');

		await expect(divider(page)).toHaveAttribute(...valued(52));
		await choose(page, 'Table above graph');
		await expect(divider(page)).toHaveAttribute(...valued(55));
		await choose(page, 'Side by side');
		await expect(divider(page)).toHaveAttribute(...valued(52));
		await twoFrames(page);
		expect(failures).toEqual([]);
	});
}

// Where there is no divider, and small windows

for (const name of ['Table only', 'Graph only'] as const) {
	test(`"${name}" has no divider`, async ({ page }) => {
		await open(page, at('C400'));
		await expect(divider(page)).toBeVisible();

		await choose(page, name);

		await expect(divider(page)).toBeHidden();
	});
}

for (const [width, height, shown] of [
	[900, 600, true],
	[899, 600, false],
	[900, 599, false]
] as const) {
	test(`a window of ${String(width)} by ${String(height)} px ${shown ? 'has a' : 'has no'} divider`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height });

		await open(page, at('C400'));

		await expect(button(page, 'Side by side')).toBeVisible();
		await expect(divider(page)).toBeVisible({ visible: shown });
	});
}

for (const [called, window_] of [
	['narrow', { width: 800, height: 800 }],
	['low', { width: 1280, height: 500 }]
] as const) {
	for (const [name, stands] of [
		['Side by side', 'first above second'],
		['Table above graph', 'first above second'],
		['Graph above table', 'second above first']
	] as const) {
		test(`in a ${called} window "${name}" stacks the panes at their own height`, async ({ page }) => {
			await page.setViewportSize(window_);
			await open(page, at('C400'));

			await choose(page, name);

			await expect.poll(tableAndGraph(page)).toBe(stands);
			await expect(bodyRows(page)).toHaveCount(50);
			// The table is as high as its rows: the page scrolls, not the table's box.
			await expect.poll(overflowDown(page)).toBeLessThanOrEqual(1);
			await expect(divider(page)).toBeHidden();
		});
	}
}

test('at 320 by 256 px each arrangement shows its panes, and a reload keeps it', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 256 });
	await open(page, at('C400'));

	for (const { name, view, table: withTable, graph: withGraph } of arrangements.toReversed()) {
		await choose(page, name);
		await expect(page).toHaveURL(addressOf(view));
		await page.reload();

		await chosen(page, name);
		await expect(table(page)).toBeVisible({ visible: withTable });
		await expect(graph(page)).toBeVisible({ visible: withGraph });
		await expect(divider(page)).toBeHidden();
		await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
	}
});

test('in forced colours one arrangement alone has the line under its picture, and a chosen row its frame', async ({
	page
}) => {
	await page.emulateMedia({ forcedColors: 'active' });
	await page.goto(at('C15'));

	const pictures = page.getByRole('group', { name: 'Arrangement' }).getByRole('button').locator('svg');
	await expect(pictures).toHaveCount(5);
	const lined = await pictures.evaluateAll((all) =>
		all.map((svg) => {
			const { borderBottomWidth, borderBottomColor } = getComputedStyle(svg);
			return parseFloat(borderBottomWidth) > 0 && borderBottomColor !== 'rgba(0, 0, 0, 0)';
		})
	);
	expect(lined).toEqual([true, false, false, false, false]);
	await page.getByRole('checkbox', { name: 'Mark Bone Ewing Sarcoma in the graph' }).check();
	await page.getByRole('checkbox', { name: 'Mark Sarcoma in the graph' }).check();
	const row = page.getByRole('treeitem', { name: /^Sarcoma\b.*chosen/ }).first();
	await expect(row).toBeVisible();
	expect(await row.evaluate((element) => getComputedStyle(element).outlineStyle)).not.toBe('none');
});
