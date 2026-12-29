import { expect, test, type Locator, type Page, type Request, type Route } from '@playwright/test';
import {
	at,
	bodyRows,
	fakeClipboard,
	filterField,
	heading,
	holding,
	openCode,
	region,
	table,
	twoFrames
} from './support';

// The one table of a concept's parents and children (#116), over the concepts of tests/web_service.py.
// C400 "Large Family" has 2 parents and 105 children: 107 rows, in the API's order by code number.

const batch = /concepts(:|%3A)batchGet/;
const nextChildren = /\/children\?cursor=/;

/** The section around the table. The table's own scrolling region may have the same name: the section comes first. */
const section = (page: Page) => page.getByRole('region', { name: 'Parents and children', exact: true }).first();

/** A row's five cells beside its box. A cell has no name of its own: its place among them is its column. */
const cells = (page: Page, code: string) =>
	bodyRows(page)
		.filter({ has: page.getByText(code, { exact: true }) })
		.locator('th, td')
		.filter({ hasNot: page.getByRole('checkbox') });

const head = (page: Page, name: string) => table(page).getByRole('columnheader', { name, exact: true });

const press = (page: Page, name: string) => head(page, name).getByRole('button', { name, exact: true }).click();

const loading = (page: Page) =>
	section(page)
		.getByRole('status')
		.filter({ hasText: /loading/i });

/** Holds back every request the pattern names, until `release`. */
async function hold(page: Page, pattern: RegExp) {
	const waiting: Route[] = [];
	let open = false;
	await page.route(pattern, (route) => (open ? route.continue() : void waiting.push(route)));
	const release = async () => {
		open = true;
		await Promise.all(waiting.map((route) => route.continue()));
	};
	return { waiting, release };
}

/** The codes of each batch the page asks for, from now on. */
function batches(page: Page): string[][] {
	const asked: string[][] = [];
	page.on('request', (request: Request) => {
		if (batch.test(request.url())) asked.push((request.postDataJSON() as { codes: string[] }).codes);
	});
	return asked;
}

const range = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, at) => `C${String(from + at)}`);

test('parents and then children stand in one captioned table, with their numbers beside the heading', async ({
	page
}) => {
	await page.goto(at('C15'));

	await expect(section(page).getByRole('heading', { name: /Parents and children/ })).toBeVisible();
	await expect(section(page)).toContainText('2 parents, 2 children');
	await expect(table(page)).toHaveCount(1);
	await expect(table(page)).toHaveAccessibleName(/\S/);
	await expect(
		table(page)
			.getByRole('columnheader')
			.filter({ hasNot: page.getByRole('checkbox') })
	).toHaveText(['Relation', 'Concept', 'Status', 'Semantic type', 'Children']);
	await expect(bodyRows(page)).toHaveText([
		holding('Parent', 'Sarcoma', 'C14'),
		holding('Parent', 'Small Cell Tumor', 'C17'),
		holding('Child', 'Bone Ewing Sarcoma', 'C18'),
		holding('Child', 'Skin Ewing Sarcoma', 'C19')
	]);
	await expect(cells(page, 'C14')).toHaveText([
		'Parent',
		holding('Sarcoma', 'C14'),
		'In use',
		'Neoplastic Process',
		'1 child'
	]);
	await expect(cells(page, 'C18').nth(4)).toHaveText('no children');
	await expect(table(page).getByRole('link', { name: 'Small Cell Tumor' })).toHaveAttribute('href', at('C17'));
});

test('each row says its status, all its semantic types and what is lacking, in words', async ({ page }) => {
	await page.goto(at('C400'));

	await expect(cells(page, 'C4003').nth(2)).toHaveText('Obsolete');
	await expect(cells(page, 'C4004').nth(2)).toHaveText('Retired');
	await expect(cells(page, 'C4005').nth(2)).toHaveText('In use');
	await expect(cells(page, 'C4005').nth(3)).toHaveText('Finding, Neoplastic Process');
	await expect(cells(page, 'C4002').nth(3)).toHaveText('none');
	await expect(table(page).getByRole('link', { name: 'C4001', exact: true })).toHaveAttribute('href', at('C4001'));
});

test("a release's text in a row is shown as text", async ({ page }) => {
	const hostile = '<img src=x onerror="document.documentElement.dataset.ran=1"> & <b>bold</b>';

	await page.goto(at('C11'));

	await expect(table(page).getByRole('link', { name: hostile })).toHaveText(hostile);
	// Elements made of the text have no role a reader could ask for, so they are looked for by their tag.
	await expect(page.locator('img[src="x"]')).toHaveCount(0);
	await expect(page.locator('html')).not.toHaveAttribute('data-ran');
});

test('a concept without parents or children says both in words', async ({ page }) => {
	await page.goto(at('C9'));

	await expect(section(page)).toContainText('no parents, no children');
});

test('a page of the table holds 50 rows, and the pager leads to the others', async ({ page }) => {
	await page.goto(at('C400'));
	await expect(section(page)).toContainText('2 parents, 105 children');
	await expect(bodyRows(page)).toHaveCount(50);

	await page.getByRole('button', { name: 'Next page' }).click();

	await expect(bodyRows(page).first()).toContainText('C4049');
	await expect(page).toHaveURL(`${at('C400')}?page=2`);
	await page.getByRole('button', { name: 'Page 3' }).click();
	await expect(bodyRows(page)).toHaveCount(7);
});

test('a column head orders all rows both ways, and a third press returns to the order of the API', async ({ page }) => {
	await page.goto(at('C400'));
	const first = bodyRows(page).first();
	await expect(first).toContainText('C11');

	await press(page, 'Concept');
	await press(page, 'Concept');

	await expect(head(page, 'Concept')).toHaveAttribute('aria-sort', 'descending');
	// By name from the end: Typeless, Soft, Retired, Obsolete, Neoplasm, then the last child by name, of the third page.
	await expect(first).toContainText('Typeless Case');
	await expect(bodyRows(page).nth(5)).toContainText('Member 105');
	await expect(page).toHaveURL(`${at('C400')}?order=-name`);
	await press(page, 'Concept');
	await expect(head(page, 'Concept')).not.toHaveAttribute('aria-sort');
	await expect(first).toContainText('C11');
	await expect(page).toHaveURL(at('C400'));

	await press(page, 'Children');
	await press(page, 'Children');
	await expect(first).toContainText('C4104');
	await press(page, 'Relation');
	await expect(head(page, 'Relation')).toHaveAttribute('aria-sort', 'ascending');
	await expect(first).toContainText('Child');
	await expect(head(page, 'Status').getByRole('button')).toHaveCount(0);
});

test('an order by semantic type says that it is loading, then orders rows from every page', async ({ page }) => {
	await page.goto(at('C400'));
	await expect(cells(page, 'C4005').nth(3)).toHaveText('Finding, Neoplastic Process');
	const types = await hold(page, batch);

	await press(page, 'Semantic type');

	await expect(loading(page)).toBeVisible();
	await types.release();
	await expect(head(page, 'Semantic type')).toHaveAttribute('aria-sort', 'ascending');
	await expect(cells(page, 'C4101').nth(3)).toHaveText('Anatomical Abnormality');
	await press(page, 'Semantic type');
	await expect(bodyRows(page).first()).toContainText('C4102');
	await expect(loading(page)).toHaveCount(0);
});

test('only the types of the rows in sight are read, and no type twice', async ({ page }) => {
	const asked = batches(page);
	const codes = () => asked.flat().sort();
	const firstPage = ['C11', 'C16', ...range(4001, 4048)].sort();
	await page.goto(at('C400'));
	await expect(cells(page, 'C4048').nth(3)).toHaveText('Neoplastic Process');
	await expect.poll(codes).toEqual(firstPage);

	await page.getByRole('button', { name: 'Next page' }).click();
	await expect(cells(page, 'C4098').nth(3)).toHaveText('Neoplastic Process');
	await page.getByRole('button', { name: 'Previous page' }).click();
	await expect(cells(page, 'C4048').nth(3)).toHaveText('Neoplastic Process');
	await twoFrames(page);

	await expect.poll(codes).toEqual([...firstPage, ...range(4049, 4098)].sort());
});

test('a type that is being read is said so to a screen reader', async ({ page }) => {
	const types = await hold(page, batch);

	await page.goto(at('C400'));

	await expect(cells(page, 'C4005').nth(3)).toContainText('…');
	await expect(cells(page, 'C4005').nth(3)).toContainText(/loading|being read/i);
	await types.release();
	await expect(cells(page, 'C4005').nth(3)).toHaveText('Finding, Neoplastic Process');
});

test('types that did not come are said to be not loaded, and "Try again" reads them', async ({ page }) => {
	await page.route(batch, (route) => route.abort());
	await page.goto(at('C400'));
	await expect(cells(page, 'C4005').nth(3)).toHaveText('not loaded');

	await page.unroute(batch);
	await section(page).getByRole('button', { name: 'Try again' }).click();

	await expect(cells(page, 'C4005').nth(3)).toHaveText('Finding, Neoplastic Process');
});

test('when the types for an order do not come, the order stays and the page stays usable', async ({ page }) => {
	await page.goto(at('C400'));
	await expect(cells(page, 'C4005').nth(3)).toHaveText('Finding, Neoplastic Process');
	await page.route(batch, (route) => route.abort());

	await press(page, 'Semantic type');

	await expect(section(page).getByRole('button', { name: 'Try again' })).toBeVisible();
	await expect(head(page, 'Semantic type')).not.toHaveAttribute('aria-sort');
	await expect(bodyRows(page).first()).toContainText('C11');
	await page.getByRole('button', { name: 'Next page' }).click();
	await expect(cells(page, 'C4049').nth(3)).toHaveText('not loaded');
});

test('the filter finds rows by words of the name in any order and by code, and says how many are left', async ({
	page
}) => {
	await page.goto(at('C400'));

	await filterField(page).fill('case retired');
	await expect(bodyRows(page)).toHaveText([holding('Retired Case', 'C4004')]);
	await expect(section(page)).toContainText(/(?<![\d,])1 (?:of \d+ )?row\b/);
	await filterField(page).fill('C4105');
	await expect(bodyRows(page)).toHaveText([holding('Member 105', 'C4105')]);
	await filterField(page).fill('no such thing');

	await expect(table(page)).toContainText(/no matching/i);
});

test('a filter of more than 200 characters is refused, and the rows stay', async ({ page }) => {
	await page.goto(at('C400'));
	await filterField(page).fill('Member 105');
	await expect(bodyRows(page)).toHaveCount(1);

	await filterField(page).fill('a'.repeat(201));

	await expect(filterField(page)).toHaveAttribute('aria-invalid', 'true');
	await expect(section(page).getByRole('alert')).toContainText('200');
	await expect(bodyRows(page)).toHaveCount(1);
});

test('the filter, the order and the page of an address are followed when the page opens', async ({ page }) => {
	await page.goto(`${at('C400')}?filter=Member&order=-name&page=2`);

	await expect(filterField(page)).toHaveValue('Member');
	await expect(head(page, 'Concept')).toHaveAttribute('aria-sort', 'descending');
	await expect(bodyRows(page).first()).toContainText('Member 055');
	await expect(page.getByRole('button', { name: 'Page 2' })).toHaveAttribute('aria-current', 'page');
	await expect(page.getByRole('main')).not.toContainText('does not know');
});

test('an address ordered by type reads every type once, in batches of at most 100', async ({ page }) => {
	const asked = batches(page);

	await page.goto(`${at('C400')}?order=-type`);

	await expect(head(page, 'Semantic type')).toHaveAttribute('aria-sort', 'descending');
	await expect(bodyRows(page).first()).toContainText('C4102');
	await expect.poll(() => asked.flat().sort()).toEqual(['C11', 'C16', ...range(4001, 4105)].sort());
	await expect.poll(() => Math.max(...asked.map((codes) => codes.length))).toBeLessThanOrEqual(100);
});

test('the address follows the table without new history entries, and "Copy link" copies it', async ({ page }) => {
	const copied = await fakeClipboard(page);
	await page.goto('/');
	await openCode(page, 'C400');
	await expect(heading(page)).toHaveText('Large Family');

	await filterField(page).fill('Member');
	await press(page, 'Concept');
	await page.getByRole('button', { name: 'Next page' }).click();

	await expect(page).toHaveURL((url) => {
		const { filter, order, page: shown } = Object.fromEntries(url.searchParams);
		return url.pathname === at('C400') && filter === 'Member' && order === 'name' && shown === '2';
	});
	await page.getByRole('button', { name: 'Copy link' }).click();
	await expect.poll(copied).toEqual([page.url()]);
	await page.goBack();
	await expect(page).toHaveURL('/');
});

test('values of the address that are not known are named, and the table is shown without them', async ({ page }) => {
	await page.goto(`${at('C400')}?filter=${'a'.repeat(201)}&order=size&page=0&view=grid`);

	const main = page.getByRole('main');
	await expect(main).toContainText('The address holds a part this page does not know:');
	await expect(main).toContainText(holding('filter', 'order', 'page', 'view'));
	await expect(filterField(page)).toHaveValue('');
	await expect(bodyRows(page)).toHaveCount(50);
	await expect(bodyRows(page).first()).toContainText('C11');
});

test('until all children are read the table says that it is loading', async ({ page }) => {
	const more = await hold(page, nextChildren);
	await page.goto(at('C400'));
	await expect.poll(() => more.waiting.length).toBeGreaterThan(0);

	await expect(loading(page)).toBeVisible();
	await more.release();

	await expect(section(page)).toContainText('of 107 rows');
	await expect(loading(page)).toHaveCount(0);
});

test('when a further page of children fails, the rows held are shown, and "Try again" reads the rest', async ({
	page
}) => {
	await page.route(nextChildren, (route) => route.abort());
	await page.goto(at('C400'));
	await expect(section(page)).toContainText('100 of 105 children loaded');
	await expect(section(page)).toContainText('of 102 rows');

	await page.unroute(nextChildren);
	await section(page).getByRole('button', { name: 'Try again' }).click();

	await expect(section(page)).toContainText('of 107 rows');
	await expect(section(page)).not.toContainText('children loaded');
});

test('all of more than 1,000 children are held: a filter misses none, and nothing is told to be left out', async ({
	page
}) => {
	await page.goto(at('C500'));

	await expect(section(page)).toContainText('1 parent, 1,005 children');
	await expect(section(page)).toContainText('of 1,006 rows');
	await expect(section(page)).not.toContainText('children loaded');
	await filterField(page).fill('C6004');
	await expect(bodyRows(page)).toHaveText([holding('Kin 6004', 'C6004')]);
});

for (const width of [1440, 900, 390]) {
	test(`the button for the whole window covers no word of the table's notes, ${String(width)} px wide`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height: 800 });
		await page.route(nextChildren, (route) => route.abort());
		await page.goto(at('C400'));
		const placeOf = (of: Locator) => of.evaluate((element) => element.getBoundingClientRect().toJSON() as DOMRect);
		const button = page.getByRole('button', { name: 'Table in the whole window' });

		for (const note of [
			section(page).getByText('100 of 105 children loaded'),
			section(page).getByRole('button', { name: 'Try again' }),
			filterField(page)
		]) {
			await expect(note).toBeVisible();
			const [covered, by] = [await placeOf(note), await placeOf(button)];
			const beside = covered.right <= by.left || covered.left >= by.right;
			expect(beside || covered.bottom <= by.top || covered.top >= by.bottom, await note.innerText()).toBe(true);
		}
	});
}

test('a key held in the filter writes the address now and then, not at each letter: links stay usable', async ({
	page
}) => {
	// WebKit refuses more than 100 writes in 10 seconds, and with them the next page.
	await page.addInitScript(() => {
		const counted = window as unknown as { writes: number };
		const replace = history.replaceState.bind(history);
		counted.writes = 0;
		history.replaceState = (...given) => {
			counted.writes += 1;
			replace(...given);
		};
	});
	const writes = () => page.evaluate(() => (window as unknown as { writes: number }).writes);
	await page.goto(at('C300'));
	await expect(bodyRows(page).first()).toBeVisible();
	await filterField(page).focus();
	const before = await writes();
	const start = Date.now();

	await page.keyboard.type('x'.repeat(130), { delay: 15 });

	const seconds = (Date.now() - start) / 1000;
	expect((await writes()) - before).toBeLessThan(8 * seconds);
	await expect(page).toHaveURL(`${at('C300')}?filter=${'x'.repeat(130)}`);
	await filterField(page).fill('recurrent');
	await table(page).getByRole('link', { name: 'Recurrent Listed Sarcoma' }).click();
	await expect(page).toHaveURL(at('C301'));
});

test('a filter typed just before a link is followed is there again after Back', async ({ page }) => {
	await page.goto(at('C300'));
	await expect(bodyRows(page).first()).toBeVisible();
	await filterField(page).focus();

	await page.keyboard.type('recurrent');
	await table(page).getByRole('link', { name: 'Recurrent Listed Sarcoma' }).press('Enter');
	await expect(page).toHaveURL(at('C301'));
	await page.goBack();

	await expect(page).toHaveURL(`${at('C300')}?filter=recurrent`);
	await expect(filterField(page)).toHaveValue('recurrent');
});

for (const [way, leave] of [
	['a link', (page: Page) => page.getByRole('link', { name: 'OncoSpec', exact: true }).press('Enter')],
	['Back', (page: Page) => page.evaluate('history.back()')]
] as const) {
	test(`what was typed just before ${way} to the start page does not come over the start page's address`, async ({
		page
	}) => {
		await page.goto('/');
		await openCode(page, 'C300');
		await expect(bodyRows(page).first()).toBeVisible();
		await filterField(page).focus();

		await page.keyboard.type('recurrent');
		await leave(page);
		await expect(page.getByRole('main').getByRole('link', { name: /Disorder/ })).toBeVisible();

		// Longer than the pause between two writes
		await page.evaluate(() => new Promise((done) => setTimeout(done, 400)));
		await expect(page).toHaveURL('/');
	});
}

test('parents are read to the end, past the first page of the API', async ({ page }) => {
	await page.goto(at('C700'));

	await expect(section(page)).toContainText('101 parents, no children');
	await filterField(page).fill('C5101');

	await expect(bodyRows(page)).toHaveText([holding('Parent', 'Kin 5101', 'C5101')]);
});

test('the batch reads are among the API requests, with their codes shortened and no link', async ({ page }) => {
	await page.goto(at('C400'));
	await expect(cells(page, 'C4005').nth(3)).toHaveText('Finding, Neoplastic Process');

	await page.getByText('Show the API requests').click();

	const asked = page.getByRole('listitem').filter({ hasText: 'POST /terminology/ncit@99.02b/concepts:batchGet' });
	await expect(asked).toContainText('C11');
	await expect(asked).not.toContainText('C4025');
	await expect(asked.getByRole('link')).toHaveCount(0);
});

test('Back to a concept shows the table as its address was left', async ({ page }) => {
	await page.goto(at('C300'));
	await filterField(page).pressSequentially('recurrent');
	await expect(page).toHaveURL(`${at('C300')}?filter=recurrent`);
	await table(page).getByRole('link', { name: 'Recurrent Listed Sarcoma' }).click();
	await expect(heading(page)).toHaveText('Recurrent Listed Sarcoma');
	await expect(filterField(page)).toHaveValue('');

	await page.goBack();

	await expect(filterField(page)).toHaveValue('recurrent');
	await expect(bodyRows(page)).toHaveCount(1);
});

test('a page number past the end shows the first page and leaves the address', async ({ page }) => {
	await page.goto(`${at('C300')}?page=3`);

	await expect(bodyRows(page)).toHaveCount(4);
	await expect(page).toHaveURL(at('C300'));
});

test('a move that is under way is not undone when the table is ready and writes its address', async ({ page }) => {
	const children = await hold(page, nextChildren);
	const next = await hold(page, /\/concepts\/C11(\/|\?)/);
	await page.goto(`${at('C400')}?page=9`); // past the end: the table will write the address anew
	await expect.poll(() => children.waiting.length).toBeGreaterThan(0);

	// The role "treeitem" hides the role "link", so the tree's link is found as the element it is.
	const name = page.getByText('Neoplasm', { exact: true });
	await region(page, 'Hierarchy').getByRole('tree').locator('a').filter({ has: name }).first().click();
	await expect.poll(() => next.waiting.length).toBeGreaterThan(0);
	await children.release();
	await expect(section(page)).toContainText('of 107 rows');
	await twoFrames(page);
	await next.release();

	await expect(heading(page)).toHaveText('Neoplasm');
	await expect(page).toHaveURL(at('C11'));
});

test('a filter typed while Back is under way stays with neither the address nor the table of the other concept', async ({
	page
}) => {
	await page.goto(at('C300'));
	await table(page).getByRole('link', { name: 'Recurrent Listed Sarcoma' }).click();
	await expect(heading(page)).toHaveText('Recurrent Listed Sarcoma');
	const back = await hold(page, /\/concepts\/C300(\/|\?)/);

	await page.goBack();
	await expect.poll(() => back.waiting.length).toBeGreaterThan(0);
	await filterField(page).fill('bone');
	await expect(bodyRows(page)).toHaveCount(1);
	await twoFrames(page);
	await back.release();

	await expect(heading(page)).toHaveText('Listed Sarcoma');
	await expect(page).toHaveURL(at('C300'));
	await expect(filterField(page)).toHaveValue('');
	await expect(bodyRows(page)).toHaveCount(4);
});
