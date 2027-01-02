import {
	expect,
	test,
	type APIRequestContext,
	type Locator,
	type Page,
	type Request,
	type Route
} from '@playwright/test';
import {
	at,
	bodyRows,
	complaints,
	filterField,
	findings,
	heading,
	hold,
	holding,
	invent,
	manySiblings,
	openCode,
	region,
	tabTo,
	table,
	twoFrames
} from './support';

// The relations table of a concept's page (#154), over the concepts of tests/web_service.py. C620 "Linked Lesion" has
// one parent, eight roles, two associations and three relations that others state of it. C640 "Often Named" is named by
// 120 concepts, more than a page of the API. What is larger is answered in the browser.

const GROUPS = [
	{ group: 'roles', name: 'Roles' },
	{ group: 'associations', name: 'Associations' },
	{ group: 'others', name: 'Stated by other concepts' }
] as const;

type Name = 'Parents and children' | (typeof GROUPS)[number]['name'];

/** The reads of a concept's relations (A5), and of the kinds they can have (A6). */
const relationsOf = (code: string) => new RegExp(`/concepts/${code}/relationships(\\?|$)`);
const nextRelationsOf = (code: string) => new RegExp(`/concepts/${code}/relationships\\?(.*&)?cursor=`);
const kinds = /\/relationship-kinds(\?|$)/;

const groups = (page: Page) => page.getByRole('group', { name: 'Relations shown' });

/** A group's button, with or without its number. */
const button = (page: Page, name: Name) =>
	groups(page).getByRole('button', { name: new RegExp(`^${name}( \\([\\d,]+\\))?$`) });

const pressed = (page: Page, name: Name) => expect(button(page, name)).toHaveAttribute('aria-pressed', 'true');

/** A row's two cells. */
const cells = (row: Locator) => row.locator('th, td');

const rowOf = (page: Page, text: string | RegExp) => bodyRows(page).filter({ hasText: text });

/** The rows that hold a concept: not the line a table without any says so with. */
const conceptRows = (page: Page) => bodyRows(page).filter({ hasText: /C\d/ });

const head = (page: Page, name: string) => table(page).getByRole('columnheader', { name, exact: true });

const press = (page: Page, name: string) => head(page, name).getByRole('button', { name, exact: true }).click();

const retry = (page: Page) => page.getByRole('button', { name: 'Try again' });

const loading = (page: Page) => page.getByRole('status').filter({ hasText: /loading/i });

async function openGroup(page: Page, code: string, name: Name): Promise<void> {
	await page.goto(at(code));
	await button(page, name).click();
	await pressed(page, name);
}

interface Invented {
	total: number;
	/** The reads of the pages that were asked for. */
	asked: string[];
}

/** Answers a concept's relations in the browser: `total` associations that others state of it, 100 a page. */
async function manyRelations(page: Page, request: APIRequestContext, code: string, total: number): Promise<Invented> {
	const real = await request.get(`/terminology/ncit@99.02b/concepts/${code}`);
	const { state, license } = (await real.json()) as { state: object; license: object };
	const asked: string[] = [];
	const citer = (at: number) => ({
		direction: 'incoming',
		kind: { code: 'A8', type: 'association' },
		concept: {
			code: `C9${String(at).padStart(4, '0')}`,
			name: `Citer ${String(at).padStart(5, '0')}`,
			stage: 'active' as const
		}
	});
	await page.route(relationsOf(code), (route) => {
		const url = new URL(route.request().url());
		asked.push(url.search);
		const none = url.searchParams.get('direction') === 'outgoing' || (url.searchParams.get('kind') ?? 'A8') !== 'A8';
		const held = none ? 0 : total;
		const from = Number(url.searchParams.get('cursor') ?? 0);
		const nextCursor = from + 100 < held ? String(from + 100) : null;
		const relationships = Array.from({ length: Math.max(0, Math.min(100, held - from)) }, (_, at) =>
			citer(from + at + 1)
		);
		url.searchParams.set('cursor', nextCursor ?? '');
		const next = nextCursor === null ? null : url.pathname + url.search;
		return route.fulfill({
			json: { state, license, code, relationships, total: held, next, nextCursor }
		});
	});
	return { total, asked };
}

// The section and its buttons

test('the chosen group is seen to be chosen', async ({ page }) => {
	const look = (name: Name) =>
		button(page, name).evaluate((one) => {
			const { backgroundColor, color } = getComputedStyle(one);
			return `${color} on ${backgroundColor}`;
		});
	await openGroup(page, 'C620', 'Roles');
	const chosen = await look('Roles');

	expect(await look('Associations')).not.toBe(chosen);
	await button(page, 'Associations').click();
	await pressed(page, 'Associations');

	await expect.poll(() => look('Associations')).toBe(chosen);
	expect(await look('Roles')).not.toBe(chosen);
});

test('the section is headed "Relations" and its four buttons name the groups and their numbers', async ({ page }) => {
	await page.goto(at('C620'));

	await expect(page.getByRole('heading', { name: 'Relations', exact: true })).toBeVisible();
	await expect(groups(page).getByRole('button')).toHaveText([
		'Parents and children (1)',
		'Roles (8)',
		'Associations (2)',
		'Stated by other concepts (3)',
		'Data elements (0)'
	]);
	await pressed(page, 'Parents and children');
	for (const { name } of GROUPS) await expect(button(page, name)).toHaveAttribute('aria-pressed', 'false');
});

for (const name of ['Roles', 'Associations'] as const) {
	test(`the group "${name}" with nothing in it is there, can be reached, and cannot be pressed`, async ({
		page,
		browserName
	}) => {
		await page.goto(at('C627'));
		await expect(button(page, name)).toHaveAccessibleName(`${name} (0)`);
		await expect(button(page, name)).toHaveAttribute('aria-disabled', 'true');

		await tabTo(page, browserName, button(page, name));
		await page.keyboard.press('Enter');
		await twoFrames(page);

		await expect(button(page, name)).toHaveAttribute('aria-pressed', 'false');
		await pressed(page, 'Parents and children');
		await expect(page).toHaveURL(at('C627'));
	});
}

test('a number above a thousand of parents and children has a comma', async ({ page, request }) => {
	await invent(page, request, { ...manySiblings(), code: 'C90001' });

	await page.goto(at('C90001'));

	await expect(button(page, 'Parents and children')).toHaveAccessibleName('Parents and children (1,236)');
});

test('a number above a thousand of relations has a comma', async ({ page, request }) => {
	await manyRelations(page, request, 'C620', 1200);

	await page.goto(at('C620'));

	await expect(button(page, 'Stated by other concepts')).toHaveAccessibleName('Stated by other concepts (1,200)');
});

test('the page stands while the numbers are read, the buttons without them, and they come after', async ({ page }) => {
	const numbers = await hold(page, relationsOf('C620'));
	await page.goto(at('C620'));
	await expect.poll(() => numbers.waiting.length).toBeGreaterThan(0);

	await expect(heading(page)).toHaveText('Linked Lesion');
	await expect(region(page, 'Definition')).toBeVisible();
	await expect(rowOf(page, 'C6000')).toBeVisible();
	await expect(button(page, 'Parents and children')).toHaveAccessibleName('Parents and children (1)');
	for (const { name } of GROUPS) await expect(button(page, name)).toHaveAccessibleName(name);
	await numbers.release();

	await expect(button(page, 'Roles')).toHaveAccessibleName('Roles (8)');
});

test('a button without its number yet works: the group says it loads, then shows its rows', async ({ page }) => {
	const numbers = await hold(page, relationsOf('C620'));
	await page.goto(at('C620'));

	await button(page, 'Roles').click();
	await pressed(page, 'Roles');
	await expect(loading(page)).toBeVisible();
	await numbers.release();

	await expect(bodyRows(page)).toHaveCount(8);
	await expect(loading(page)).toHaveCount(0);
});

test('where the relations do not come, the page stands without numbers and "Try again" reads them', async ({
	page
}) => {
	await page.route(relationsOf('C620'), (route) => route.abort());
	await page.goto(at('C620'));

	await button(page, 'Roles').click();

	await expect(retry(page)).toBeVisible();
	await expect(heading(page)).toHaveText('Linked Lesion');
	for (const { name } of GROUPS) await expect(button(page, name)).toHaveAccessibleName(name);
	await page.unroute(relationsOf('C620'));
	await retry(page).click();
	await expect(bodyRows(page)).toHaveCount(8);
});

test('another group shows its table alone over the whole width, without a graph', async ({ page }) => {
	await openGroup(page, 'C620', 'Roles');

	await expect(bodyRows(page)).toHaveCount(8);
	await expect(table(page)).toHaveCount(1);
	await expect(region(page, 'Graph')).toHaveCount(0);
	await expect(page.getByRole('separator', { name: 'Divide table and graph' })).toHaveCount(0);
	await expect
		.poll(async () => {
			const all = await page.getByRole('main').boundingBox();
			const shown = await table(page).boundingBox();
			return (shown?.width ?? 0) / (all?.width ?? 1);
		})
		.toBeGreaterThan(0.9);
	await button(page, 'Parents and children').click();
	await expect(page.getByRole('separator', { name: 'Divide table and graph' })).toBeVisible();
});

// The address

for (const { group, name } of GROUPS) {
	test(`the group "${name}" is in the address without a step in the history; the first writes none`, async ({
		page
	}) => {
		await page.goto('/');
		await openCode(page, 'C620');

		await button(page, name).click();
		await expect(page).toHaveURL(`${at('C620')}?group=${group}`);
		await button(page, 'Parents and children').click();
		await expect(page).toHaveURL(at('C620'));
		await button(page, name).click();
		await expect(page).toHaveURL(`${at('C620')}?group=${group}`);

		await page.goBack();
		await expect(page).toHaveURL('/');
	});

	test(`an address with group=${group} opens "${name}"`, async ({ page }) => {
		await page.goto(`${at('C620')}?group=${group}`);

		await pressed(page, name);
		await expect(button(page, 'Parents and children')).toHaveAttribute('aria-pressed', 'false');
		await expect(rowOf(page, group === 'others' ? 'C631' : group === 'roles' ? 'C624' : 'C627')).toBeVisible();
	});
}

test('an unknown group in the address is named, and the parents and children are shown', async ({ page }) => {
	await page.goto(`${at('C620')}?group=genes`);

	await pressed(page, 'Parents and children');
	await expect(page.getByRole('main')).toContainText('The address holds a part this page does not know: group.');
	await expect(rowOf(page, 'C6000')).toBeVisible();
});

test('the next concept opens with its parents and children', async ({ page }) => {
	await page.goto(at('C620'));
	await button(page, 'Roles').click();
	const next = table(page).getByRole('link', { name: 'Unwanted Finding' });
	await expect(next).toHaveAttribute('href', at('C622'));

	await next.click();

	await expect(heading(page)).toHaveText('Unwanted Finding');
	await pressed(page, 'Parents and children');
	await expect(page).toHaveURL(at('C622'));
});

test('the group does not go along to another release', async ({ page }) => {
	await openGroup(page, 'C620', 'Stated by other concepts');
	await expect(page).toHaveURL(`${at('C620')}?group=others`);

	await page.getByLabel('Release').selectOption({ label: 'NCIt 99.01a' });
	await page.getByRole('button', { name: 'Change', exact: true }).click();

	await expect(page).toHaveURL(at('C620', '99.01a'));
});

test('going back to the parents and children finds their filter, order and page as they were', async ({
	page,
	request
}) => {
	await manyRelations(page, request, 'C400', 3);
	const address = `${at('C400')}?filter=Member&order=-name&page=2`;
	await page.goto(address);
	await expect(bodyRows(page).first()).toContainText('Member 055');
	await button(page, 'Stated by other concepts').click();
	await expect(rowOf(page, 'Citer 00001')).toBeVisible();
	await expect(filterField(page)).toHaveValue('');

	await button(page, 'Parents and children').click();

	await expect(filterField(page)).toHaveValue('Member');
	await expect(head(page, 'Concept')).toHaveAttribute('aria-sort', 'descending');
	await expect(bodyRows(page).first()).toContainText('Member 055');
	await expect(page).toHaveURL(address);
});

// The table of a group

for (const { name, columns } of [
	{ name: 'Roles', columns: ['Relation', 'Concept'] },
	{ name: 'Associations', columns: ['Relation', 'Concept'] },
	{ name: 'Stated by other concepts', columns: ['Concept', 'What it states of this concept'] }
] as const) {
	test(`the table of "${name}" has the columns ${columns.join(' and ')}`, async ({ page }) => {
		await openGroup(page, 'C620', name);

		await expect(table(page).getByRole('columnheader')).toHaveText([...columns]);
	});
}

test("the rows of the roles stand in the API's order", async ({ page }) => {
	await openGroup(page, 'C620', 'Roles');

	await expect(bodyRows(page)).toHaveText(
		['C621', 'C624', 'C625', 'C621', 'C699', 'C626', 'C622', 'C623'].map((code) => holding(code))
	);
});

test('what other concepts state stands with the concept first and then its words', async ({ page }) => {
	await openGroup(page, 'C620', 'Stated by other concepts');

	await expect(bodyRows(page)).toHaveCount(3);
	await expect(cells(bodyRows(page).nth(0))).toHaveText([holding('Pointing Disease', 'C631'), 'has finding']);
	await expect(cells(bodyRows(page).nth(1))).toHaveText([
		holding('Excluding Entity', 'C633'),
		/^Excludes\s*finding\s*$/
	]);
	await expect(cells(bodyRows(page).nth(2))).toHaveText([holding('Pointing Value', 'C632'), 'concept in subset']);
});

for (const { column, ascending } of [
	{ column: 'Relation', ascending: ['C627', 'C628'] },
	{ column: 'Concept', ascending: ['C628', 'C627'] }
]) {
	test(`the column "${column}" orders the rows both ways`, async ({ page }) => {
		await openGroup(page, 'C620', 'Associations');
		// Ordered by their words: "concept in subset", "has CDRH parent". By name: "Device Term", "Linked Subset".
		await press(page, column);
		await expect(head(page, column)).toHaveAttribute('aria-sort', 'ascending');
		await expect(bodyRows(page)).toHaveText(ascending.map((code) => holding(code)));

		await press(page, column);

		await expect(head(page, column)).toHaveAttribute('aria-sort', 'descending');
		await expect(bodyRows(page)).toHaveText(ascending.toReversed().map((code) => holding(code)));
	});
}

test('a page of the table holds 50 rows, and the pager leads to all the others', async ({ page }) => {
	await openGroup(page, 'C640', 'Stated by other concepts');
	await expect(bodyRows(page)).toHaveCount(50);
	await expect(bodyRows(page).first()).toContainText('C7001');

	await page.getByRole('button', { name: 'Page 3' }).click();

	await expect(bodyRows(page)).toHaveCount(20);
	await expect(bodyRows(page).last()).toContainText('C7120');
});

for (const { by, text, found } of [
	{ by: 'a name', text: 'Upper', found: ['C624'] },
	{ by: 'a code', text: 'C625', found: ['C625'] },
	{ by: 'words of the relation', text: 'may have', found: ['C626'] },
	{ by: 'words that two rows share', text: 'associated anatomic', found: ['C624', 'C625'] }
]) {
	test(`the filter finds rows by ${by}`, async ({ page }) => {
		await openGroup(page, 'C620', 'Roles');
		await expect(bodyRows(page)).toHaveCount(8);

		await filterField(page).fill(text);

		await expect(bodyRows(page)).toHaveText(found.map((code) => holding(code)));
	});
}

test("the page says a kind in words, with the release's label as their title", async ({ page }) => {
	await openGroup(page, 'C620', 'Roles');

	await expect(rowOf(page, 'C624').getByTitle('Disease_Has_Associated_Anatomic_Site', { exact: true })).toHaveText(
		'has associated anatomic site'
	);
	await expect(cells(bodyRows(page).nth(0)).nth(0)).toHaveText('has finding');
	await expect(cells(bodyRows(page).nth(3)).nth(0)).toHaveText('R102');
});

for (const { code, label, tag, words } of [
	{ code: 'C622', label: 'Disease_Excludes_Finding', tag: 'Excludes', words: /^Excludes\s*finding\s*$/ },
	{
		code: 'C623',
		label: 'Allele_Absent_From_Wild-type_Chromosomal_Location',
		tag: 'Absence',
		words: /^Absence\s*absent from .*chromosomal location\s*$/i
	}
]) {
	test(`a kind the release's marks exclude carries the red tag "${tag}" before its words`, async ({ page }) => {
		await openGroup(page, 'C620', 'Roles');
		const row = rowOf(page, code);

		await expect(cells(row).nth(0)).toHaveText(words);
		await expect(row.getByTitle(label, { exact: true })).toHaveCount(1);
		// Red in the text, the ground or the line round it: more red than green or blue by half.
		await expect
			.poll(() =>
				row.getByText(tag, { exact: true }).evaluate((element) => {
					const { color, backgroundColor, borderTopColor } = getComputedStyle(element);
					return [color, backgroundColor, borderTopColor].some((painted) => {
						const [red = 0, green = 0, blue = 0] = (painted.match(/[\d.]+/g) ?? []).map(Number);
						return red > 100 && red >= 1.5 * green && red >= 1.5 * blue;
					});
				})
			)
			.toBe(true);
	});
}

test('a role within a union says that it is one of several alternatives, and no other role does', async ({ page }) => {
	await openGroup(page, 'C620', 'Roles');

	await expect(rowOf(page, 'one of several alternatives')).toHaveText([holding('C624'), holding('C625')]);
});

test('a concept of a row is its name, a link in this release, and its code', async ({ page }) => {
	await openGroup(page, 'C620', 'Roles');
	const concept = cells(rowOf(page, 'C624')).nth(1);

	await expect(concept).toHaveText(holding('Upper Site', 'C624'));
	await expect(concept.getByRole('link', { name: 'Upper Site', exact: true })).toHaveAttribute('href', at('C624'));
});

test('a retired concept says "Retired" beside it, and no other does', async ({ page }) => {
	await openGroup(page, 'C620', 'Roles');

	await expect(rowOf(page, 'Retired')).toHaveText([holding('Former Finding', 'C626', 'Retired')]);
});

test('a concept the release does not hold is its code alone, with no link, and said to be absent', async ({ page }) => {
	await openGroup(page, 'C620', 'Roles');
	const concept = cells(rowOf(page, 'C699')).nth(1);

	await expect(concept).toHaveText(/^C699\W*not in this release$/);
	await expect(concept.getByRole('link')).toHaveCount(0);
});

test('a relation to the same concept stated twice stands once, another relation to it stays', async ({ page }) => {
	await openGroup(page, 'C650', 'Roles');

	await expect(bodyRows(page)).toHaveText([holding('has finding', 'C621'), holding('may have finding', 'C621')]);
});

for (const { name, told } of [
	{
		name: 'Roles',
		told: 'What NCIt states about this concept itself. What it states about the concepts above it is on their pages.'
	},
	{ name: 'Stated by other concepts', told: 'Relations of other concepts that name this one.' }
] as const) {
	test(`above the table of "${name}" stands what it holds`, async ({ page }) => {
		await openGroup(page, 'C620', name);

		await expect(page.getByText(told, { exact: true })).toBeVisible();
		await expect
			.poll(async () => {
				const above = await page.getByText(told, { exact: true }).boundingBox();
				const below = await table(page).boundingBox();
				return above && below ? above.y + above.height <= below.y + 1 : false;
			})
			.toBe(true);
	});
}

// Reading all rows

test('until all rows are read the table says that it loads, and then all are searched', async ({ page }) => {
	const second = await hold(page, nextRelationsOf('C640'));
	await openGroup(page, 'C640', 'Stated by other concepts');
	await expect.poll(() => second.waiting.length).toBeGreaterThan(0);

	await expect(loading(page)).toBeVisible();
	await second.release();

	await expect(loading(page)).toHaveCount(0);
	await filterField(page).fill('C7120');
	await expect(conceptRows(page)).toHaveText([holding('Citing 7120')]);
});

test('what came is told to a screen reader', async ({ page }) => {
	await openGroup(page, 'C620', 'Roles');

	// The table's own polite live region has no role a reader could ask for.
	await expect(page.locator('[aria-live="polite"]').filter({ hasText: /\b8 rows\b/ })).toHaveCount(1);
});

for (const { total, told } of [
	{ total: 5000, told: 0 },
	{ total: 33_183, told: 1 }
]) {
	test(`of ${String(total)} relations the first 5,000 are loaded and searched`, async ({ page, request }) => {
		await manyRelations(page, request, 'C620', total);
		await openGroup(page, 'C620', 'Stated by other concepts');

		// The last row of all that are read: there once 50 pages have come.
		await filterField(page).fill('Citer 05000');
		await expect(conceptRows(page)).toHaveText([holding('Citer 05000')], { timeout: 30_000 });

		await expect(loading(page)).toHaveCount(0);
		await expect(page.getByText('Only 5,000 of 33,183 relations are loaded and searched.')).toHaveCount(told);
		await filterField(page).fill('Citer 05001');
		await expect(conceptRows(page)).toHaveCount(0);
	});
}

test('where a page does not come, what came is shown and said, and "Try again" reads the rest, no row twice', async ({
	page
}) => {
	await page.route(nextRelationsOf('C640'), (route) => route.abort());
	await openGroup(page, 'C640', 'Stated by other concepts');

	await expect(retry(page)).toBeVisible();
	const said = page.getByRole('alert').or(page.getByRole('status'));
	await expect(said.filter({ hasText: /not|fail|only/i })).not.toHaveCount(0);
	await expect(bodyRows(page)).toHaveCount(50);
	await page.getByRole('button', { name: 'Page 2' }).click();
	await expect(bodyRows(page).last()).toContainText('C7100');

	await page.unroute(nextRelationsOf('C640'));
	await retry(page).click();

	await page.getByRole('button', { name: 'Page 3' }).click();
	await expect(bodyRows(page)).toHaveCount(20);
	await expect(bodyRows(page).first()).toContainText('C7101');
	await expect(retry(page)).toHaveCount(0);
});

test("the kinds' labels are read once for the page", async ({ page }) => {
	const asked: string[] = [];
	page.on('request', (sent: Request) => {
		if (kinds.test(sent.url())) asked.push(sent.url());
	});
	await openGroup(page, 'C620', 'Roles');

	await expect(rowOf(page, 'has associated anatomic site')).toHaveCount(2);
	await button(page, 'Associations').click();
	await expect(rowOf(page, 'concept in subset')).toHaveCount(1);
	await button(page, 'Stated by other concepts').click();
	await expect(rowOf(page, 'has finding')).toHaveCount(1);

	await expect.poll(() => asked.length).toBe(1);
});

test('where the labels do not come, the codes stand in their place, and "Try again" reads them', async ({ page }) => {
	await page.route(kinds, (route) => route.abort());
	await openGroup(page, 'C620', 'Roles');
	await expect(bodyRows(page)).toHaveCount(8);
	await expect(cells(bodyRows(page).nth(0)).nth(0)).toHaveText('R100');

	await page.unroute(kinds);
	await retry(page).click();

	await expect(cells(bodyRows(page).nth(0)).nth(0)).toHaveText('has finding');
	await expect(retry(page)).toHaveCount(0);
});

test('a move to another concept while pages are read stops the reading', async ({ page, request }) => {
	const { asked } = await manyRelations(page, request, 'C620', 33_183);
	const waiting: Route[] = [];
	let open = false;
	await page.route(nextRelationsOf('C620'), (route) => (open ? route.fallback() : void waiting.push(route)));
	await openGroup(page, 'C620', 'Stated by other concepts');
	await expect.poll(() => waiting.length).toBeGreaterThan(0);

	await openCode(page, 'C621');
	await expect(heading(page)).toHaveText('Linked Finding');
	const before = asked.length;
	open = true;
	await Promise.all(waiting.map((route) => route.fallback()));
	// A round trip and two frames: a page that read on would have asked for the next one.
	await page.evaluate(() => fetch('/platform/limits').then((answer) => answer.text()));
	await twoFrames(page);

	await expect.poll(() => asked.length).toBeLessThanOrEqual(before + waiting.length);
});

// Everywhere

test('the groups, the sorting, the filter and the concepts work with the keyboard alone', async ({
	page,
	browserName
}) => {
	await page.goto(at('C620'));

	await tabTo(page, browserName, button(page, 'Roles'));
	await page.keyboard.press('Enter');
	await expect(bodyRows(page)).toHaveCount(8);
	await tabTo(page, browserName, filterField(page));
	await page.keyboard.type('Upper');
	await expect(bodyRows(page)).toHaveCount(1);
	await tabTo(page, browserName, head(page, 'Concept').getByRole('button'));
	await page.keyboard.press('Enter');
	await expect(head(page, 'Concept')).toHaveAttribute('aria-sort', 'ascending');
	await tabTo(page, browserName, table(page).getByRole('link', { name: 'Upper Site' }));
	await page.keyboard.press('Enter');

	await expect(heading(page)).toHaveText('Upper Site');
});

for (const { group, name } of GROUPS) {
	for (const width of [1280, 390]) {
		test(`the table of "${name}", ${String(width)} px wide, passes the accessibility check, light and dark`, async ({
			page
		}) => {
			await page.setViewportSize({ width, height: 800 });
			await page.emulateMedia({ colorScheme: 'light' });
			await page.goto(`${at('C620')}?group=${group}`);
			await pressed(page, name);
			await expect(bodyRows(page)).toHaveCount(group === 'roles' ? 8 : group === 'associations' ? 2 : 3);

			await expect.poll(() => findings(page), 'light').toEqual([]);
			await page.emulateMedia({ colorScheme: 'dark' });
			await expect.poll(() => findings(page), 'dark').toEqual([]);
		});
	}

	test(`at 390 px the page does not scroll sideways with the table of "${name}"`, async ({ page }) => {
		await page.setViewportSize({ width: 390, height: 800 });

		await openGroup(page, 'C620', name);

		await expect(table(page)).toBeVisible();
		await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
	});
}

test('opening each group and ordering its table break nothing of the policy', async ({ page }) => {
	const found = await complaints(page);
	await page.goto(at('C620'));

	for (const { name } of GROUPS) {
		await button(page, name).click();
		await press(page, 'Concept');
		await expect(head(page, 'Concept')).toHaveAttribute('aria-sort', 'ascending');
	}

	expect(found).toEqual([]);
});

test('the script of the table of a group loads only when one is opened', async ({ page }) => {
	const scripts: string[] = [];
	page.on('request', (sent: Request) => {
		if (sent.resourceType() === 'script') scripts.push(sent.url());
	});
	await page.goto(at('C620'), { waitUntil: 'networkidle' });
	await expect(rowOf(page, 'C6000')).toBeVisible();
	const before = scripts.length;

	await button(page, 'Roles').click();
	await expect(bodyRows(page)).toHaveCount(8);

	await expect.poll(() => scripts.length).toBeGreaterThan(before);
});

test('"Show the API requests" lists what the table of a group asked for', async ({ page }) => {
	await openGroup(page, 'C620', 'Roles');
	await expect(bodyRows(page)).toHaveCount(8);

	await page.getByText('Show the API requests').click();

	await expect(page.getByRole('link', { name: /concepts\/C620\/relationships/ }).first()).toBeVisible();
	await expect(page.getByRole('link', { name: kinds })).toBeVisible();
});

test('from a concept the reader goes to a data element that uses it, and Back leads to the same list', async ({
	page
}) => {
	// The release of this service holds no concept that its caDSR export names, so the answer of B6 is invented.
	await page.route(/\/registry\/data-elements\?concept=/, (route) =>
		route.fulfill({
			json: {
				state: { registry: 'cadsr', version: '2026-07-01' },
				concept: { code: 'C15' },
				total: 2,
				byRole: { 'object class': 1, property: 0, representation: 0, 'value meaning': 1 },
				byWorkflowStatus: [
					{ value: 'RELEASED', count: 1 },
					{ value: 'RETIRED ARCHIVED', count: 1 }
				],
				dataElements: [
					{
						id: '2006895',
						version: '1',
						longName: 'Patient Other Identifier Number',
						workflowStatus: 'RELEASED',
						roles: ['object class']
					},
					{ id: '5035838', version: '1', workflowStatus: 'RETIRED ARCHIVED', roles: ['value meaning'] }
				],
				next: null,
				nextCursor: null
			}
		})
	);
	await page.goto(at('C15'));

	await page.getByRole('button', { name: 'Data elements (2)' }).click();

	await expect(page).toHaveURL(`${at('C15')}?group=data-elements`);
	const list = page.getByRole('table', { name: /^Data elements that use/ });
	await expect(list.getByRole('row')).toHaveCount(3);
	expect(await findings(page), 'light').toEqual([]);
	await page.emulateMedia({ colorScheme: 'dark' });
	expect(await findings(page), 'dark').toEqual([]);
	await list.getByRole('link', { name: 'Patient Other Identifier Number' }).click();
	await expect(heading(page)).toHaveText('Patient Other Identifier Number');

	await page.goBack();

	await expect(list.getByRole('row')).toHaveCount(3);
	await page.setViewportSize({ width: 320, height: 640 });
	await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

/** Answers B6 with 250 data elements that use C15, each a property of it, narrowed and paged as the service does. */
async function manyUses(page: Page) {
	const all = Array.from({ length: 250 }, (_, at) => ({
		id: at ? String(9000000 + at) : '2006895',
		version: '1',
		longName: `Widget ${String(at + 1)}`,
		workflowStatus: at % 50 === 49 ? 'RETIRED ARCHIVED' : 'RELEASED',
		roles: ['property']
	}));
	await page.route(/\/registry\/data-elements\?concept=/, (route) => {
		const asked = new URL(route.request().url()).searchParams;
		const kept =
			asked.get('workflowStatus') === 'RELEASED'
				? all.filter(({ workflowStatus }) => workflowStatus === 'RELEASED')
				: all;
		const from = Number(asked.get('from') ?? 0);
		asked.set('from', String(from + 100));
		const next = from + 100 < kept.length ? `/registry/data-elements?${asked.toString()}` : null;
		return route.fulfill({
			json: {
				state: { registry: 'cadsr', version: '2026-07-01' },
				concept: { code: 'C15' },
				total: kept.length,
				byWorkflowStatus: [
					{ value: 'RELEASED', count: 245 },
					{ value: 'RETIRED ARCHIVED', count: 5 }
				],
				byRole: { 'object class': 0, property: kept.length, representation: 0, 'value meaning': 0 },
				dataElements: kept.slice(from, from + 100),
				next,
				nextCursor: next && 'c'
			}
		});
	});
}
const usedBy = (page: Page) => page.getByRole('table', { name: /^Data elements that use/ });
const usedRows = (page: Page) => usedBy(page).getByRole('rowgroup').nth(1).getByRole('row');
const tablePane = (page: Page) => page.locator('.pane.table');
const hideRetired = (page: Page) => page.getByRole('checkbox', { name: /^Hide what caDSR has retired and archived/ });

test('a press on a role or on the switch leaves the focus on it', async ({ page }) => {
	await manyUses(page);
	await page.goto(`${at('C15')}?group=data-elements`);
	await expect(usedRows(page)).toHaveCount(100);

	const property = page.getByRole('button', { name: /^Property/ });
	await property.focus();
	await page.keyboard.press('Enter');
	await expect(property).toHaveAttribute('aria-pressed', 'true');
	await expect(usedRows(page)).toHaveCount(100);
	await expect(property).toBeFocused();

	await hideRetired(page).focus();
	await page.keyboard.press('Space');
	await expect(page.getByRole('main')).toContainText('100 of 245 data elements');
	await expect(hideRetired(page)).toBeFocused();
	await expect(hideRetired(page)).toBeChecked();
	await page.keyboard.press('Space');
	await expect(page.getByRole('main')).toContainText('100 of 250 data elements');
	await expect(hideRetired(page)).toBeFocused();
});

test('after Back the role, the switch, the added rows and the place in the list are as they were left', async ({
	page
}) => {
	await manyUses(page);
	await page.goto(`${at('C15')}?group=data-elements`);
	await page.getByRole('button', { name: /^Property/ }).click();
	await hideRetired(page).check();
	await expect(page.getByRole('main')).toContainText('100 of 245 data elements');
	await page.getByRole('button', { name: 'Show 100 more' }).click();
	await expect(usedRows(page)).toHaveCount(200);
	await tablePane(page).evaluate((pane) => {
		pane.scrollTop = pane.scrollHeight / 2;
	});
	const left = await tablePane(page).evaluate((pane) => pane.scrollTop);
	expect(left).toBeGreaterThan(500);

	// A link that is already in sight, so that following it moves nothing.
	const inSight = await usedBy(page)
		.getByRole('link')
		.evaluateAll((links) => {
			const room = links[0]?.closest('.pane')?.getBoundingClientRect();
			return links.findIndex((link) => {
				const { top, bottom } = link.getBoundingClientRect();
				return room !== undefined && top > room.top && bottom < room.bottom;
			});
		});
	await usedBy(page).getByRole('link').nth(inSight).click();
	await expect(page).toHaveURL(/data-elements\//);

	await page.goBack();

	await expect(usedRows(page)).toHaveCount(200);
	await expect(page.getByRole('button', { name: /^Property/ })).toHaveAttribute('aria-pressed', 'true');
	await expect(hideRetired(page)).toBeChecked();
	await expect.poll(() => tablePane(page).evaluate((pane) => pane.scrollTop)).toBe(left);
});

test('the switch for narrower concepts lists which concept matched, by keyboard and on a narrow screen', async ({
	page
}) => {
	await manyUses(page);

	await page.route(/\/semantic\/usage\?concept=C15/, (route) =>
		route.fulfill({
			json: {
				state: { registry: 'cadsr', version: '2026-07-01' },
				total: 1,
				dataElements: [
					{
						id: '2006895',
						version: '1',
						longName: 'Patient Other Identifier Number',
						workflowStatus: 'RELEASED',
						usesTotal: 12,
						uses: [
							{ concept: { code: 'C15', name: 'Anatomy' }, match: 'exact', role: 'property' },
							{
								concept: { code: 'C620', name: 'Linked Lesion' },
								match: 'narrower',
								role: 'value meaning',
								value: 'A'.repeat(255)
							}
						],
						allUses: '/semantic/usage/2006895@1?concept=C15'
					}
				],
				next: null,
				nextCursor: null
			}
		})
	);
	await page.goto(`${at('C15')}?group=data-elements`);
	const narrower = page.getByRole('checkbox', { name: 'Include narrower concepts (1)' });
	await narrower.focus();

	await page.keyboard.press('Space');

	await expect(usedRows(page)).toHaveCount(1);
	await expect(narrower).toBeFocused();
	await expect(usedRows(page)).toContainText('This concept: Property');
	await expect(usedRows(page)).toContainText('and 10 more uses');
	expect(await findings(page), 'light').toEqual([]);
	await page.setViewportSize({ width: 320, height: 640 });
	await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
	await usedBy(page).getByRole('link', { name: 'Linked Lesion' }).click();
	await expect(heading(page)).toContainText('Linked Lesion');

	await page.goBack();

	await expect(narrower).toBeChecked();
	await expect(usedRows(page)).toHaveCount(1);
});
