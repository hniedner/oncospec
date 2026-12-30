import { readdirSync, readFileSync } from 'node:fs';
import { expect, test, type Page } from '@playwright/test';
import {
	at,
	bodyRows,
	filterField,
	heading,
	hold,
	invent,
	type World,
	table,
	tabTo,
	twoFrames,
	writtenNames
} from './support';

// The graph of a concept's parents and children, linked with the table (#118), over the concepts of
// tests/web_service.py. C15 "Ewing Sarcoma" has the parents C14 and C17 and the children C18 and C19; C400 "Large
// Family" has 2 parents and 105 children; C500 has 1,005. The drawing is a canvas: what it holds is read from its graph
// as text, and where a node stands from the button the package lays over the current one.

const graph = (page: Page) => page.getByRole('region', { name: 'Graph', exact: true });

const summary = (page: Page) => graph(page).getByText(/^Graph as text: /);

const counts = (page: Page, nodes: number, edges: number) =>
	expect(summary(page)).toHaveText(`Graph as text: ${String(nodes)} nodes, ${String(edges)} edges`);

/** The graph as text. The package names its parts by its public classes `skg-*`; they have no other sure handle. */
const text = (page: Page) => graph(page).locator('.skg-text');

/** A node's own entry in the graph as text: its name and its look. */
const entry = (page: Page, name: string | RegExp) => text(page).getByRole('button', { name, exact: true });

/** The button the package lays over the node the keys act on: it is named for the node and stands where it is. */
const nodeButton = (page: Page) => graph(page).getByRole('application').getByRole('button');

const drawing = (page: Page) => graph(page).getByRole('img', { name: /\d+ nodes?, \d+ edges?$/ });

const box = (page: Page, name: string) =>
	page.getByRole('checkbox', { name: `Mark ${name} in the graph`, exact: true });

const headBox = (page: Page) =>
	page.getByRole('checkbox', { name: 'Mark all rows of this page in the graph', exact: true });

const openButton = (page: Page) => graph(page).getByRole('button', { name: 'Open its parents and children' });

const showInTable = (page: Page) => graph(page).getByRole('button', { name: 'Show in the table' });

const press = (page: Page, name: string) => graph(page).getByRole('button', { name, exact: true }).click();

const arrange = (page: Page, name: string) =>
	page.getByRole('group', { name: 'Arrangement' }).getByRole('button', { name, exact: true }).click();

/** The table's row of a code. The package marks the row the application says is pointed at by `sdt-pointed`. */
const row = (page: Page, code: string) => bodyRows(page).filter({ has: page.getByText(code, { exact: true }) });

const pointedRows = (page: Page) => table(page).locator('tr.sdt-pointed');

async function drawn(page: Page, address: string, nodes: number, edges: number): Promise<void> {
	await page.goto(address);
	await counts(page, nodes, edges);
}

/** The page of C15 with its first picture: C15, its two parents and its two children. */
const ewing = (page: Page) => drawn(page, at('C15'), 5, 4);

async function asText(page: Page): Promise<void> {
	await summary(page).click();
	await expect(text(page).getByRole('listitem').first()).toBeVisible();
}

const divider = (page: Page) => page.getByRole('separator', { name: 'Divide table and graph' });

/** Chooses the concept in the table and opens it by the button under the graph. */
async function openConcept(page: Page, name: string): Promise<void> {
	await box(page, name).check();
	await openButton(page).click();
}

/**
 * Where a node stands in the window, asked anew at each call since the page scrolls. The keys arrive at a chosen node
 * first: it is chosen, its button focused, and let go again. Ask for one node only in a test, and before any other.
 */
async function placeOf(page: Page, name: string, look: string) {
	await page.emulateMedia({ reducedMotion: 'reduce' }); // the view jumps: nothing is on its way
	await box(page, name).check();
	await expect(drawing(page)).toHaveAttribute('aria-busy', 'false');
	await nodeButton(page).focus();
	await expect(nodeButton(page)).toHaveAccessibleName(`${name}, ${look}`);
	await box(page, name).uncheck();
	return async () => {
		await nodeButton(page).scrollIntoViewIfNeeded();
		const found = await nodeButton(page).boundingBox();
		if (!found) throw new Error(`the button over ${name} has no place`);
		return [found.x + found.width / 2, found.y + found.height / 2] as const;
	};
}

/** Points at a node as a hand does, by more than one move: the drawing finds nothing while it is being drawn anew. */
async function pointAt(page: Page, place: () => Promise<readonly [number, number]>): Promise<void> {
	for (const off of [2, 1, 0]) {
		const [x, y] = await place();
		await page.mouse.move(x + off, y);
		await twoFrames(page);
	}
}

/** A place on the drawing where no node stands: its upper left corner. */
async function beside(page: Page) {
	await drawing(page).scrollIntoViewIfNeeded();
	const found = await drawing(page).boundingBox();
	if (!found) throw new Error('the drawing has no place');
	return [found.x + 4, found.y + 4] as const;
}

// Drawn at first

test('the concept, its parents and its children are drawn, each edge from child to parent', async ({ page }) => {
	await ewing(page);
	await asText(page);

	const own = text(page)
		.getByRole('listitem')
		.filter({ has: page.getByRole('button', { name: 'Ewing Sarcoma, This concept', exact: true }) });
	const above = own.getByRole('group', { name: 'child of:', exact: true });
	await expect(above.getByRole('button', { name: 'Sarcoma', exact: true })).toBeVisible();
	await expect(above.getByRole('button', { name: 'Small Cell Tumor', exact: true })).toBeVisible();
	await expect(above.getByRole('button')).toHaveCount(2);
});

test('of more than 40 children the first 40 in the order of the API are drawn, and the pane says so', async ({
	page
}) => {
	await drawn(page, at('C400'), 43, 42);
	await expect(graph(page)).toContainText('40 of 105 children drawn; choose others in the table');
	await asText(page);

	await expect(entry(page, 'C4001, No children')).toBeVisible();
	await expect(entry(page, 'Member 040, No children')).toBeVisible();
	await expect(entry(page, 'Member 041, No children')).toHaveCount(0);
});

for (const [name, view] of [
	['Side by side', 'side'],
	['Graph only', 'graph']
] as const) {
	test(`in "${name}" the name of each of 40 children is written on the first picture`, async ({ page }) => {
		const names = await writtenNames(page);
		await page.setViewportSize({ width: 1280, height: 900 });
		await drawn(page, `${at('C400')}?view=${view}`, 43, 42);
		const members = Array.from({ length: 36 }, (_, index) => `Member ${String(index + 5).padStart(3, '0')}`);
		const children = ['C4001', 'Typeless Case', 'Obsolete Case', 'Retired Case (Retired)', ...members];
		const missing = async () => {
			const held = (await names()).join('\n');
			return children.filter((child) => !held.includes(child));
		};

		await expect.poll(missing).toEqual([]);
	});
}

test('where no child is left out, the pane says nothing of it', async ({ page }) => {
	await ewing(page);

	await expect(graph(page)).not.toContainText('children drawn');
});

test('all parents are drawn, also past the first page of the API', async ({ page }) => {
	await page.goto(at('C700'));

	await expect(summary(page)).toHaveText('Graph as text: 102 nodes, 101 edges');
});

test('each of the four looks is told in words, in the legend and in the graph as text', async ({ page }) => {
	await drawn(page, at('C11'), 11, 10);

	const legend = graph(page).getByRole('group', { name: 'Legend', exact: true });
	for (const look of ['This concept', 'Parent', 'Has children', 'No children']) {
		await expect(legend.getByText(look, { exact: true })).toBeVisible();
	}
	await asText(page);
	await expect(entry(page, 'Neoplasm, This concept')).toBeVisible();
	await expect(entry(page, 'Disorder, Parent')).toBeVisible();
	await expect(entry(page, 'Large Family, Has children')).toBeVisible();
	await expect(entry(page, 'Obsolete Tumor, No children')).toBeVisible();
});

test("a concept without a name has its code, and a release's text is a name and no page code", async ({ page }) => {
	const hostile = '<img src=x onerror="document.documentElement.dataset.ran=1"> & <b>bold</b>';
	await drawn(page, at('C11'), 11, 10);
	await asText(page);

	await expect(entry(page, 'C26, Has children')).toBeVisible();
	await expect(entry(page, `${hostile}, No children`)).toBeVisible();
	await expect(page.locator('img[src="x"]')).toHaveCount(0);
	await expect(page.locator('html')).not.toHaveAttribute('data-ran');
});

test('a retired concept has the word "Retired" after its name', async ({ page }) => {
	await drawn(page, at('C20'), 3, 2);
	await asText(page);

	await expect(entry(page, /^Old Sarcoma\W+Retired\W*, No children$/)).toBeVisible();
	await expect(entry(page, /^Unmarked Old Tumor\W+Retired\W*, No children$/)).toBeVisible();
});

test('over the drawing the wheel scrolls the page', async ({ page }) => {
	await ewing(page);
	await expect(drawing(page)).toHaveAttribute('aria-busy', 'false');
	await drawing(page).hover();
	const before = await page.evaluate(() => window.scrollY);

	await page.mouse.wheel(0, 200);

	await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(before);
});

// The script

/** The built scripts that hold the graph's drawing, as paths of the service. */
function graphScripts(): Set<string> {
	const build = new URL('../build/', import.meta.url);
	const scripts = readdirSync(build, { recursive: true, encoding: 'utf8' }).filter(
		(file) => file.endsWith('.js') && readFileSync(new URL(file, build), 'utf8').includes('skg-drawing')
	);
	return new Set(scripts.map((file) => `/${file}`));
}

/** The graph's scripts the page has asked for, from now on. */
function askedGraphScripts(page: Page): () => string[] {
	const scripts = graphScripts();
	const asked: string[] = [];
	page.on('request', (request) => {
		const { pathname } = new URL(request.url());
		if (scripts.has(pathname)) asked.push(pathname);
	});
	return () => asked;
}

test('"view=table" loads no graph script, and a change to an arrangement with a graph does', async ({ page }) => {
	const asked = askedGraphScripts(page);
	await page.goto(`${at('C15')}?view=table`, { waitUntil: 'networkidle' });
	await expect(bodyRows(page)).toHaveCount(4);
	await expect.poll(asked).toEqual([]);

	await arrange(page, 'Side by side');

	await counts(page, 5, 4);
	await expect.poll(() => asked().length).toBeGreaterThan(0);
});

test('the graph script is not loaded before the lists of the table are read', async ({ page }) => {
	const asked = askedGraphScripts(page);
	const more = await hold(page, /\/children\?cursor=/);
	await page.goto(at('C400'));
	await expect.poll(() => more.waiting.length).toBeGreaterThan(0);
	await expect(graph(page)).toBeVisible();
	await twoFrames(page);
	await expect.poll(asked).toEqual([]);

	await more.release();

	await counts(page, 43, 42);
	await expect.poll(() => asked().length).toBeGreaterThan(0);
});

test('when the graph script does not come, the pane says so, the table works on, and "Try again" draws', async ({
	page
}) => {
	const scripts = graphScripts();
	const wanted = (url: URL) => scripts.has(url.pathname);
	await page.route(wanted, (route) => route.abort());
	await page.goto(at('C15'));
	await expect(graph(page)).toContainText('The graph did not load');
	await filterField(page).fill('Bone');
	await expect(bodyRows(page)).toHaveCount(1);
	await page.unroute(wanted);

	await press(page, 'Try again');

	await counts(page, 5, 4);
});

// Pointing

test('a node pointed at with the mouse marks its row, and only while it is pointed at', async ({ page }) => {
	await ewing(page);
	const place = await placeOf(page, 'Sarcoma', 'Parent');

	await pointAt(page, place);

	await expect(row(page, 'C14')).toHaveClass(/sdt-pointed/);
	await expect(pointedRows(page)).toHaveCount(1);
	await page.mouse.move(...(await beside(page)));
	await expect(pointedRows(page)).toHaveCount(0);
});

test('a node that has the keyboard focus marks its row', async ({ page, browserName }) => {
	await ewing(page);
	await box(page, 'Sarcoma').check(); // the keys arrive at a chosen node

	await tabTo(page, browserName, nodeButton(page));

	await expect(nodeButton(page)).toHaveAccessibleName('Sarcoma, Parent');
	await expect(row(page, 'C14')).toHaveClass(/sdt-pointed/);
	await expect(pointedRows(page)).toHaveCount(1);
});

test("a node whose row is on another page of the table marks no row and does not turn the table's page", async ({
	page
}) => {
	await drawn(page, at('C400'), 43, 42);
	const place = await placeOf(page, 'C4001', 'No children');
	await pointAt(page, place);
	await expect(row(page, 'C4001')).toHaveClass(/sdt-pointed/);
	await page.getByRole('button', { name: 'Next page' }).click();
	await expect(bodyRows(page).first()).toContainText('C4049');

	await page.mouse.move(...(await beside(page)));
	await pointAt(page, place);
	await twoFrames(page);

	await expect(pointedRows(page)).toHaveCount(0);
	await expect(page).toHaveURL(`${at('C400')}?page=2`);
});

// Choosing

test('a box of the table chooses its node, and the address stays as it was', async ({ page }) => {
	await ewing(page);
	await asText(page);

	await box(page, 'Sarcoma').check();

	await expect(entry(page, 'Sarcoma, Parent')).toHaveAttribute('aria-pressed', 'true');
	await expect(entry(page, 'Small Cell Tumor, Parent')).toHaveAttribute('aria-pressed', 'false');
	await expect(page).toHaveURL(at('C15'));
	await box(page, 'Sarcoma').uncheck();
	await expect(entry(page, 'Sarcoma, Parent')).toHaveAttribute('aria-pressed', 'false');
});

test('one chosen concept is told under the graph: link, code, children, and for a parent whose it is', async ({
	page
}) => {
	await ewing(page);

	await box(page, 'Sarcoma').check();

	await expect(graph(page).getByRole('link', { name: 'Sarcoma', exact: true })).toHaveAttribute('href', at('C14'));
	await expect(graph(page)).toContainText('C14');
	await expect(graph(page)).toContainText('1 child');
	await expect(graph(page)).toContainText('parent of Ewing Sarcoma');
	await expect(openButton(page)).toBeVisible();
});

test('a chosen child is not called a parent', async ({ page }) => {
	await ewing(page);

	await box(page, 'Bone Ewing Sarcoma').check();

	await expect(graph(page)).toContainText('no children');
	await expect(graph(page)).not.toContainText('parent of');
});

test('several chosen are told by their number, and "Choose none" lets all go', async ({ page }) => {
	await ewing(page);
	await asText(page);
	await box(page, 'Sarcoma').check();
	await box(page, 'Small Cell Tumor').check();
	await box(page, 'Bone Ewing Sarcoma').check();
	await expect(graph(page)).toContainText('3 concepts chosen');
	await expect(openButton(page)).toHaveCount(0);

	await press(page, 'Choose none');

	await expect(graph(page)).not.toContainText('concepts chosen');
	await expect(table(page).getByRole('checkbox', { checked: true })).toHaveCount(0);
	await expect(text(page).getByRole('button', { pressed: true })).toHaveCount(0);
});

test("the head's box chooses the rows of the page, brings in those not drawn, and lets them go", async ({ page }) => {
	await drawn(page, `${at('C400')}?page=2`, 43, 42);

	await headBox(page).check();

	await counts(page, 93, 92);
	await expect(graph(page)).toContainText('50 concepts chosen');
	await headBox(page).uncheck();
	await expect(graph(page)).not.toContainText('concepts chosen');
});

test('a click on a node chooses that concept alone', async ({ page }) => {
	await ewing(page);
	const place = await placeOf(page, 'Bone Ewing Sarcoma', 'No children');
	await box(page, 'Sarcoma').check();
	await box(page, 'Small Cell Tumor').check();

	await page.mouse.click(...(await place()));

	await expect(box(page, 'Bone Ewing Sarcoma')).toBeChecked();
	await expect(table(page).getByRole('checkbox', { checked: true })).toHaveCount(1);
});

for (const modifier of ['Shift', 'ControlOrMeta'] as const) {
	test(`a click with ${modifier} adds a node to the chosen ones, and takes it away again`, async ({ page }) => {
		await ewing(page);
		const place = await placeOf(page, 'Bone Ewing Sarcoma', 'No children');
		await box(page, 'Sarcoma').check();
		const click = async () => {
			const point = await place();
			await page.keyboard.down(modifier);
			await page.mouse.click(...point);
			await page.keyboard.up(modifier);
		};

		await click();

		await expect(box(page, 'Bone Ewing Sarcoma')).toBeChecked();
		await expect(box(page, 'Sarcoma')).toBeChecked();
		await click();
		await expect(box(page, 'Bone Ewing Sarcoma')).not.toBeChecked();
		await expect(box(page, 'Sarcoma')).toBeChecked();
	});
}

test('a click beside the nodes chooses nothing', async ({ page }) => {
	await ewing(page);
	await expect(drawing(page)).toHaveAttribute('aria-busy', 'false');
	await box(page, 'Sarcoma').check();
	await box(page, 'Small Cell Tumor').check();

	await page.mouse.click(...(await beside(page)));

	await expect(table(page).getByRole('checkbox', { checked: true })).toHaveCount(0);
});

test('Space on a node chooses it alone, and Shift with Space adds it or takes it away', async ({ page }) => {
	await ewing(page);
	await box(page, 'Sarcoma').check();
	await nodeButton(page).focus();
	await expect(nodeButton(page)).toHaveAccessibleName('Sarcoma, Parent');
	await box(page, 'Small Cell Tumor').check();
	await nodeButton(page).focus();

	await page.keyboard.press('Space');

	await expect(box(page, 'Small Cell Tumor')).not.toBeChecked();
	await expect(box(page, 'Sarcoma')).toBeChecked();
	await page.keyboard.press('Shift+Space');
	await expect(box(page, 'Sarcoma')).not.toBeChecked();
	await page.keyboard.press('Shift+Space');
	await expect(box(page, 'Sarcoma')).toBeChecked();
});

test('a choice in the graph as text is the choice of the table', async ({ page }) => {
	await ewing(page);
	await asText(page);

	await entry(page, 'Small Cell Tumor, Parent').click();

	await expect(box(page, 'Small Cell Tumor')).toBeChecked();
	await expect(table(page).getByRole('checkbox', { checked: true })).toHaveCount(1);
});

test('the choice stays through every change of arrangement', async ({ page }) => {
	await ewing(page);
	await box(page, 'Sarcoma').check();

	for (const name of ['Graph above table', 'Table above graph', 'Table only', 'Graph only', 'Side by side']) {
		await arrange(page, name);
	}

	await expect(box(page, 'Sarcoma')).toBeChecked();
	await expect(graph(page).getByRole('link', { name: 'Sarcoma', exact: true })).toBeVisible();
});

test('checking a box of a concept that is not drawn brings it into the graph', async ({ page }) => {
	await drawn(page, at('C400'), 43, 42);
	await filterField(page).fill('C4105');

	await box(page, 'Member 105').check();

	await counts(page, 44, 43);
	await asText(page);
	await expect(entry(page, 'Member 105, No children')).toHaveAttribute('aria-pressed', 'true');
});

test('the boxes of the table keep the usual size of a check box', async ({ page }) => {
	await ewing(page);

	for (const one of [box(page, 'Sarcoma'), headBox(page)]) {
		await expect(one).toBeVisible();
		await expect.poll(async () => (await one.boundingBox())?.width).toBeLessThanOrEqual(24);
		await expect.poll(async () => (await one.boundingBox())?.height).toBeLessThanOrEqual(24);
	}
});

// Show in the table

test('"Show in the table" writes the code into the filter in place of what was typed, and into the address', async ({
	page
}) => {
	await drawn(page, at('C400'), 43, 42);
	await filterField(page).fill('Member 00');
	await box(page, 'Member 007').check();

	await showInTable(page).click();

	await expect(filterField(page)).toHaveValue('C4007');
	await expect(bodyRows(page)).toHaveCount(1);
	await expect(page).toHaveURL(`${at('C400')}?filter=C4007`);
});

test('"Show in the table" is not offered for a concept the table does not hold', async ({ page }) => {
	await ewing(page);
	await openConcept(page, 'Sarcoma');
	await counts(page, 7, 6);
	await asText(page);

	await entry(page, 'Malignant Neoplasm, Has children').click();

	await expect(openButton(page)).toBeVisible();
	await expect(showInTable(page)).toHaveCount(0);
});

test('"Show in the table" is not offered where the table is not in sight', async ({ page }) => {
	await ewing(page);
	await asText(page);
	await entry(page, 'Sarcoma, Parent').click();
	await expect(showInTable(page)).toBeVisible();

	await arrange(page, 'Graph only');

	await expect(openButton(page)).toBeVisible();
	await expect(showInTable(page)).toHaveCount(0);
});

// Opening

test('the button opens a concept: its parents and children join, none twice, and are read from the API', async ({
	page
}) => {
	await ewing(page);
	await expect(graph(page)).not.toContainText('What is opened here is not part of the address');

	await openConcept(page, 'Sarcoma');

	await counts(page, 7, 6);
	await expect(graph(page)).toContainText('What is opened here is not part of the address');
	await expect(page).toHaveURL(at('C15'));
	await page.getByText('Show the API requests').click();
	for (const list of ['parents', 'children']) {
		await expect(page.getByRole('link', { name: `GET /terminology/ncit@99.02b/concepts/C14/${list}` })).toBeVisible();
	}
});

test("after an opening the page's concept is still the one, its parent a parent, and the new ones neither", async ({
	page
}) => {
	await ewing(page);
	await openConcept(page, 'Sarcoma');
	await counts(page, 7, 6);

	await asText(page);

	await expect(entry(page, 'Ewing Sarcoma, This concept')).toBeVisible();
	await expect(entry(page, 'Sarcoma, Parent')).toBeVisible();
	await expect(entry(page, 'Malignant Neoplasm, Has children')).toBeVisible();
	await expect(entry(page, 'Soft Tissue Neoplasm, Has children')).toBeVisible();
});

test('opening the same concept again adds nothing', async ({ page }) => {
	await ewing(page);
	await openConcept(page, 'Sarcoma');
	await counts(page, 7, 6);

	await openButton(page).click();

	await expect(openButton(page)).toBeEnabled();
	await twoFrames(page);
	await counts(page, 7, 6);
});

test('Enter on a node opens it, twice without doubling, and the focus stays on the node', async ({ page }) => {
	await ewing(page);
	await box(page, 'Sarcoma').check();
	await nodeButton(page).focus();
	await expect(nodeButton(page)).toHaveAccessibleName('Sarcoma, Parent');

	await page.keyboard.press('Enter');

	await counts(page, 7, 6);
	await expect(nodeButton(page)).toBeFocused();
	await expect(nodeButton(page)).toHaveAccessibleName('Sarcoma, Parent');
	await page.keyboard.press('Enter');
	await twoFrames(page);
	await counts(page, 7, 6);
	await expect(nodeButton(page)).toBeFocused();
});

test('a double click on a node opens it', async ({ page }) => {
	await ewing(page);
	const place = await placeOf(page, 'Sarcoma', 'Parent');

	await page.mouse.dblclick(...(await place()));

	await expect(summary(page)).toHaveText('Graph as text: 7 nodes, 6 edges');
});

test('an opened concept with more than 40 children says how many are drawn and offers its page', async ({ page }) => {
	await drawn(page, at('C11'), 11, 10);

	await openConcept(page, 'Large Family');

	await counts(page, 51, 51); // its other parent was drawn already
	await expect(graph(page)).toContainText('40 of 105 children drawn');
	await expect(graph(page).getByRole('link', { name: 'Open the page of Large Family' })).toHaveAttribute(
		'href',
		at('C400')
	);
});

test('while an opening is read, the button says so and cannot be pressed again', async ({ page }) => {
	const lists = /\/concepts\/C14\/(parents|children)/;
	await ewing(page);
	const held = await hold(page, lists);

	await openConcept(page, 'Sarcoma');

	const reading = graph(page).getByRole('button', { name: 'Reading its parents and children…' });
	await expect(reading).toBeDisabled();
	await expect(openButton(page)).toHaveCount(0);
	await expect.poll(() => held.waiting.length).toBe(2);
	await held.release();
	await counts(page, 7, 6);
	await expect(openButton(page)).toBeEnabled();
});

test('a read that fails adds nothing and is said so, and "Try again" opens', async ({ page }) => {
	const children = /\/concepts\/C14\/children/;
	await ewing(page);
	await page.route(children, (route) => route.abort());

	await openConcept(page, 'Sarcoma');

	await expect(graph(page)).toContainText('The parents and children of Sarcoma did not come');
	await counts(page, 5, 4);
	await page.unroute(children);
	await press(page, 'Try again');
	await counts(page, 7, 6);
	await expect(graph(page)).not.toContainText('did not come');
});

test('an answer that comes after the page was left is dropped', async ({ page }) => {
	const errors: string[] = [];
	page.on('pageerror', (error) => errors.push(error.message));
	await ewing(page);
	const held = await hold(page, /\/concepts\/C14\/(parents|children)/);
	await openConcept(page, 'Sarcoma');
	await expect.poll(() => held.waiting.length).toBe(2);
	await table(page).getByRole('link', { name: 'Small Cell Tumor' }).click();
	await expect(heading(page)).toHaveText('Small Cell Tumor');
	await counts(page, 3, 2);
	const answered = ['parents', 'children'].map((list) =>
		page.waitForResponse((response) => response.url().includes(`/concepts/C14/${list}`))
	);

	await held.release();

	await Promise.all(answered);
	await twoFrames(page);
	await counts(page, 3, 2);
	await expect(graph(page)).not.toContainText('What is opened here');
	await expect.poll(() => errors).toEqual([]);
});

test('"Start again" goes back to the first picture', async ({ page }) => {
	await ewing(page);
	await openConcept(page, 'Sarcoma');
	await counts(page, 7, 6);

	await press(page, 'Start again');

	await counts(page, 5, 4);
	await expect(graph(page)).not.toContainText('What is opened here');
});

// The limit of 500

/**
 * C500's graph with 491 concepts: its first picture has 42, the boxes of nine pages of the table bring in the children
 * to C5449, and those of four filtered lists of ten the children to C5489.
 */
async function nearlyFull(page: Page): Promise<void> {
	test.slow(); // each step lays nearly 500 concepts out anew; on a busy machine nine of them pass 30 s
	await drawn(page, at('C500'), 42, 41);
	for (let shown = 1; shown <= 9; shown += 1) {
		if (shown > 1) await page.getByRole('button', { name: 'Next page' }).click();
		await headBox(page).check();
		await counts(page, 1 + 50 * shown, 50 * shown);
	}
	for (const [index, filter] of ['C545', 'C546', 'C547', 'C548'].entries()) {
		await filterField(page).fill(filter);
		await expect(bodyRows(page)).toHaveCount(10);
		await headBox(page).check();
		await counts(page, 461 + 10 * index, 460 + 10 * index);
	}
}

const full = 'The graph is full (500 concepts)';

test("the head's box adds none of its rows where not all have room in the 500", async ({ page }) => {
	await nearlyFull(page);
	await expect(graph(page)).not.toContainText(full);
	await filterField(page).fill('C549');
	await expect(bodyRows(page)).toHaveCount(10);

	await headBox(page).click();

	await expect(graph(page)).toContainText(full);
	await counts(page, 491, 490);
});

test('the graph takes 500 concepts and not one more', async ({ page }) => {
	await nearlyFull(page);
	await filterField(page).fill('C549');
	for (let last = 0; last < 9; last += 1) await box(page, `Kin 549${String(last)}`).check();
	await counts(page, 500, 499);
	await expect(graph(page)).not.toContainText(full);

	await box(page, 'Kin 5499').click();

	await expect(graph(page)).toContainText(full);
	await counts(page, 500, 499);
});

test('an opening that would pass 500 adds none, says so and offers the page of the concept', async ({ page }) => {
	await nearlyFull(page);
	await filterField(page).fill('C549');
	await box(page, 'Kin 5490').check();
	await counts(page, 492, 491);
	await press(page, 'Choose none');
	await filterField(page).fill('C11');

	await openConcept(page, 'Neoplasm'); // 9 more than are drawn: 501

	await expect(graph(page)).toContainText(full);
	await counts(page, 492, 491);
	await expect(graph(page).getByRole('link', { name: 'Open the page of Neoplasm' })).toHaveAttribute('href', at('C11'));
});

// Another concept, another release

test('another concept starts anew, and so does the way back: nothing chosen, nothing opened', async ({ page }) => {
	await ewing(page);
	await openConcept(page, 'Sarcoma');
	await counts(page, 7, 6);

	await graph(page).getByRole('link', { name: 'Sarcoma', exact: true }).click();

	await expect(heading(page)).toHaveText('Sarcoma');
	await counts(page, 4, 3);
	await expect(table(page).getByRole('checkbox', { checked: true })).toHaveCount(0);
	await expect(graph(page)).not.toContainText('What is opened here');
	await page.goBack();
	await counts(page, 5, 4);
	await expect(table(page).getByRole('checkbox', { checked: true })).toHaveCount(0);
});

test('another release starts anew: nothing chosen, nothing opened', async ({ page }) => {
	await ewing(page);
	await openConcept(page, 'Sarcoma');
	await counts(page, 7, 6);

	await page.getByRole('combobox', { name: 'Release' }).selectOption({ label: 'NCIt 99.01a' });
	await page.getByRole('button', { name: 'Change' }).click();

	await expect(page).toHaveURL(at('C15', '99.01a'));
	await counts(page, 5, 4);
	await expect(table(page).getByRole('checkbox', { checked: true })).toHaveCount(0);
	await expect(graph(page)).not.toContainText('What is opened here');
});

// The filter and the arrangements

test('while a filter is set the pane says that the graph is not narrowed, and it is not', async ({ page }) => {
	const said = 'The filter narrows the table, not the graph.';
	await ewing(page);
	await expect(graph(page)).not.toContainText(said);

	await filterField(page).fill('Bone');

	await expect(bodyRows(page)).toHaveCount(1);
	await expect(graph(page)).toContainText(said);
	await counts(page, 5, 4);
	await filterField(page).fill('');
	await expect(graph(page)).not.toContainText(said);
});

test('hiding and showing the graph keeps the choice and what was opened', async ({ page }) => {
	await ewing(page);
	await openConcept(page, 'Sarcoma');
	await counts(page, 7, 6);
	await asText(page);

	await arrange(page, 'Table only');
	await expect(graph(page)).toHaveCount(0);
	await arrange(page, 'Side by side');

	await counts(page, 7, 6);
	await expect(entry(page, 'Sarcoma, Parent')).toHaveAttribute('aria-pressed', 'true');
});

test('the drawing fills its pane: it grows as the divider gives the pane more', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	await ewing(page);
	await arrange(page, 'Graph above table');
	const height = async () => (await drawing(page).boundingBox())?.height ?? 0;
	await divider(page).press('Home'); // the graph's pane at its smallest
	await expect(divider(page)).toHaveAttribute('aria-valuenow', '30');
	await twoFrames(page);
	const small = await height();

	await divider(page).press('End');

	await expect.poll(height).toBeGreaterThan(small + 100);
});

/** A concept with a long-named parent, as NCIt's Ewing Sarcoma has one: in a low drawing its name finds no room. */
function longNamed(): World {
	const parents = ['Sarcoma', 'Ewing Sarcoma/Peripheral Primitive Neuroectodermal Tumor'].map((name, at) => ({
		code: `C${String(90001 + at)}`,
		name,
		parents: ['C90000']
	}));
	const sites = ['Bone', 'Extraskeletal', 'Localized', 'Metastatic', 'Recurrent', 'Unresectable', 'Refractory'];
	const children = [...sites, 'Atypical', 'Childhood', 'Head and Neck'].map((site, at) => ({
		code: `C${String(90011 + at)}`,
		name: `${site} Ewing Sarcoma`,
		parents: ['C90010']
	}));
	return {
		code: 'C90010',
		concepts: [
			{ code: 'C90000', name: 'Neoplasm', parents: [] },
			...parents,
			{ code: 'C90010', name: 'Ewing Sarcoma', parents: ['C90001', 'C90002'] },
			...children
		],
		paths: [
			['C90010', 'C90001', 'C90000'],
			['C90010', 'C90002', 'C90000']
		]
	};
}

for (const [what, smaller, larger] of [
	['the graph as text was open', (page: Page) => summary(page).click(), (page: Page) => summary(page).click()],
	[
		'the divider gave it less room',
		(page: Page) => divider(page).press('End'),
		async (page: Page) => {
			for (let press = 0; press < 10; press += 1) await divider(page).press('ArrowLeft');
			await expect(divider(page)).toHaveAttribute('aria-valuenow', '50');
		}
	]
] as const) {
	test(`after ${what}, every name is written again that was written before`, async ({ page, request }) => {
		const names = await writtenNames(page);
		await invent(page, request, longNamed());
		await page.setViewportSize({ width: 1280, height: 720 });
		await drawn(page, at('C90010'), 13, 12);
		// Its words, since a name can stand on one line or on two
		const written = async () => (await names()).join(' ').split(/\s+/).toSorted().join(' ');
		await expect.poll(written).toContain('Neuroectodermal');
		const before = await written();
		const rest = () => page.evaluate(() => new Promise((done) => setTimeout(done, 500)));
		// SvelteKG 0.4.0 loses names for good where the size changes within 0.15 s of the first picture. No reader is as
		// quick, and the page itself does not change it then.
		await rest();

		await smaller(page);
		await rest();
		await larger(page);
		await rest();

		await expect.poll(written).toBe(before);
	});
}

test('what a reader zoomed by a double click stays when the drawing was smaller for a while', async ({
	page,
	request
}) => {
	const names = await writtenNames(page);
	await invent(page, request, longNamed());
	await page.setViewportSize({ width: 1280, height: 720 });
	await drawn(page, at('C90010'), 13, 12);
	const written = async () => (await names()).toSorted().join('\n');
	await expect.poll(written).toContain('Neuroectodermal');
	const whole = await written();
	await drawing(page).scrollIntoViewIfNeeded();
	const place = await drawing(page).evaluate((element) => element.getBoundingClientRect().toJSON() as DOMRect);

	await page.mouse.dblclick(place.x + place.width * 0.3, place.y + place.height * 0.12);
	await expect.poll(written).not.toBe(whole);
	await divider(page).press('End');
	await page.evaluate(() => new Promise((done) => setTimeout(done, 500)));
	for (let press = 0; press < 10; press += 1) await divider(page).press('ArrowLeft');
	await page.evaluate(() => new Promise((done) => setTimeout(done, 500)));

	expect((await names()).length).toBeLessThan(whole.split('\n').length);
});

// Without WebGL2

test('where the browser has no WebGL2, the graph is shown as text, and choosing and opening work there', async ({
	page
}) => {
	await page.addInitScript(() => {
		const given = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, 'getContext')?.value as (
			this: HTMLCanvasElement,
			kind: string,
			options?: unknown
		) => unknown;
		Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', {
			value(this: HTMLCanvasElement, kind: string, options?: unknown) {
				return kind.startsWith('webgl') ? null : given.call(this, kind, options);
			}
		});
	});
	await ewing(page);
	await expect(graph(page)).toContainText('This browser cannot draw the graph, which is shown as text below.');

	await entry(page, 'Sarcoma, Parent').click();

	await expect(box(page, 'Sarcoma')).toBeChecked();
	await openButton(page).click();
	await counts(page, 7, 6);
	await expect(entry(page, 'Malignant Neoplasm, Has children')).toBeVisible();
});
