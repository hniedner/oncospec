import { expect, test, type Locator, type Page } from '@playwright/test';
import {
	at,
	bodyRows,
	codeField,
	complaints,
	filterField,
	findings,
	heading,
	rowName,
	tabKey,
	table,
	tabTo,
	twoFrames,
	writtenNames
} from './support';

// A tile of a concept's page takes the whole window and comes back (#140), over the concepts of tests/web_service.py.
// C15 "Ewing Sarcoma" has the parents C14 "Sarcoma" and C17 and two children; its hierarchy opens with three paths.
// C400 "Large Family" has 2 parents and 105 children: 107 rows in the table, 40 children in the graph, two places in the
// hierarchy. A large tile is a dialog of its own name; its button is a toggle of one name in both states.

const TILES = [
	{ tile: 'table', name: 'Table', button: 'Table in the whole window' },
	{ tile: 'graph', name: 'Graph', button: 'Graph in the whole window' },
	{ tile: 'hierarchy', name: 'Hierarchy', button: 'Hierarchy in the whole window' }
] as const;

type Tile = (typeof TILES)[number];

const toggle = (page: Page, { button }: Tile) => page.getByRole('button', { name: button, exact: true });

const large = (page: Page, { name }: Tile) => page.getByRole('dialog', { name, exact: true });

const anyToggle = (page: Page) => page.getByRole('button', { name: /in the whole window$/ });

const drawing = (page: Page) => page.getByRole('img', { name: /\d+ nodes?, \d+ edges?$/ });

const summary = (page: Page) => page.getByText(/^Graph as text: /);

const tree = (page: Page) => page.getByRole('tree');

const rows = (page: Page) => tree(page).getByRole('treeitem');

/** A button of the graph as text. The package names its list by its public class `skg-text`. */
const entry = (page: Page, name: string) => page.locator('.skg-text').getByRole('button', { name, exact: true });

/** The table's scrolling box. The package names it by its public class `sdt-region`; it has no other sure handle. */
const scroller = (page: Page) => page.locator('.sdt-region');

const divider = (page: Page) => page.getByRole('separator', { name: 'Divide table and graph' });

const box = (page: Page, name: string) =>
	page.getByRole('checkbox', { name: `Mark ${name} in the graph`, exact: true });

/** The concept's page with all three tiles filled. */
async function ready(page: Page, code: string, search = ''): Promise<void> {
	await page.goto(`${at(code)}${search}`);
	await expect(rows(page).first()).toBeVisible();
	await expect(bodyRows(page).first()).toBeAttached();
	if (!search.includes('view=table')) await expect(summary(page)).toBeAttached();
}

async function enlarge(page: Page, tile: Tile): Promise<void> {
	await toggle(page, tile).click();
	await expect(large(page, tile)).toBeVisible();
}

/** No tile is large, every button is up, and nothing of the page is shut off. */
async function usual(page: Page): Promise<void> {
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await expect(page.getByRole('button', { name: /in the whole window$/, pressed: true })).toHaveCount(0);
	await expect(page.locator('[inert]')).toHaveCount(0);
}

/** The page takes a click and a Tab. */
async function live(page: Page, browserName: string): Promise<void> {
	await codeField(page).click();
	await expect(codeField(page)).toBeFocused();
	await page.keyboard.press(tabKey(browserName));
	await expect(page.getByRole('button', { name: 'Find', exact: true })).toBeFocused();
}

// In and out

for (const tile of TILES) {
	test(`the ${tile.tile}'s button makes it large and takes it back, and keeps the focus`, async ({ page }) => {
		await ready(page, 'C15');
		const button = toggle(page, tile);
		await expect(button).toHaveAttribute('aria-pressed', 'false');
		await expect(button).toHaveAttribute('title', 'Fill the window');

		await button.click();

		await expect(large(page, tile)).toHaveAttribute('aria-modal', 'true');
		await expect(button).toHaveAttribute('aria-pressed', 'true');
		await expect(button).toHaveAttribute('title', 'Back to the page (Escape)');
		await expect(button).toBeFocused();
		await button.click();
		await expect(button).toHaveAttribute('aria-pressed', 'false');
		await expect(button).toBeFocused();
		await usual(page);
	});

	test(`the large ${tile.tile} is reached and left by keyboard alone`, async ({ page, browserName }) => {
		await ready(page, 'C15');
		const button = toggle(page, tile);
		await tabTo(page, browserName, button);

		await page.keyboard.press('Enter');

		await expect(large(page, tile)).toBeVisible();
		await expect(button).toBeFocused();
		await page.keyboard.press('Space');
		await usual(page);
		await expect(button).toBeFocused();
		await page.keyboard.press('Space');
		await expect(large(page, tile)).toBeVisible();
		await page.keyboard.press('Escape');
		await usual(page);
		await expect(button).toBeFocused();
	});
}

/** Where a reader has the focus inside a large tile. */
const INSIDE: Record<Tile['tile'], Record<string, (page: Page) => Locator>> = {
	table: { 'its empty filter': filterField, 'a box of a row': (page) => box(page, 'Sarcoma') },
	graph: { 'a button under the drawing': (page) => page.getByRole('button', { name: 'Zoom in', exact: true }) },
	hierarchy: { 'a row of the tree': (page) => rows(page).first() }
};

for (const tile of TILES) {
	for (const [from, control] of Object.entries(INSIDE[tile.tile])) {
		test(`Escape on ${from} leaves the large ${tile.tile}, to the button`, async ({ page }) => {
			await ready(page, 'C15');
			await enlarge(page, tile);
			await control(page).focus();

			await page.keyboard.press('Escape');

			await usual(page);
			await expect(toggle(page, tile)).toBeFocused();
		});
	}

	test(`Escape leaves the large ${tile.tile} after a click on a place of it that takes no focus`, async ({ page }) => {
		await ready(page, 'C15');
		await enlarge(page, tile);
		await large(page, tile).click({ position: { x: 3, y: 3 } });

		await page.keyboard.press('Escape');

		await expect(large(page, tile)).toHaveCount(0);
		await usual(page);
	});
}

test("the graph's current node uses no Escape: the first one leaves the large graph", async ({ page }) => {
	const graph = TILES[1];
	await ready(page, 'C15');
	await enlarge(page, graph);
	await summary(page).click();
	await entry(page, 'Sarcoma, Parent').click();
	await large(page, graph).getByRole('application').getByRole('button').focus();

	await page.keyboard.press('Escape');

	await expect(large(page, graph)).toHaveCount(0);
	await usual(page);
});

test('in the large table a first Escape empties the filter, and the second leaves', async ({ page }) => {
	const tile = TILES[0];
	await ready(page, 'C400');
	await enlarge(page, tile);
	await filterField(page).fill('Member 00'); // Member 005 to 009, and Member 100, which holds both words
	await expect(bodyRows(page)).toHaveCount(6);

	await filterField(page).press('Escape');

	await expect(filterField(page)).toHaveValue('');
	await expect(bodyRows(page)).toHaveCount(50);
	await twoFrames(page);
	await expect(large(page, tile)).toBeVisible();
	await page.keyboard.press('Escape');
	await usual(page);
});

// Tab stays in

/** Who holds the focus, seen from the tile: nothing, as between two rounds of Tab, is no other part of the page. */
const holder = (tile: Locator) => () =>
	tile.evaluate((element) => {
		const active = document.activeElement;
		if (!active || active === document.body) return 'nothing';
		return element.contains(active) ? 'the tile' : 'outside';
	});

/**
 * Presses the key until it has passed the end of what it can reach: the button again, or nothing, where a browser has its
 * own controls. After each press no other part of the page has the focus, and from nothing one press leads back.
 */
async function pastTheEnd(page: Page, tile: Tile, key: string): Promise<void> {
	const held = holder(large(page, tile));
	const button = toggle(page, tile);
	for (let press = 0; press < 200; press += 1) {
		await page.keyboard.press(key);
		await expect.poll(held).not.toBe('outside');
		if ((await held()) === 'nothing') {
			await page.keyboard.press(key);
			break;
		}
		if (await button.evaluate((element) => element === document.activeElement)) break;
	}
	await expect.poll(held).toBe('the tile');
}

for (const tile of TILES) {
	test(`Tab and Shift+Tab never leave the large ${tile.tile}, and the rest takes no focus`, async ({
		page,
		browserName
	}) => {
		const key = tabKey(browserName);
		await ready(page, 'C15');
		await enlarge(page, tile);

		await pastTheEnd(page, tile, key);
		await toggle(page, tile).focus();
		await pastTheEnd(page, tile, `Shift+${key}`);
		await toggle(page, tile).focus();

		const outside = page.getByRole('textbox', { name: 'Find a name or a code', includeHidden: true });
		await outside.evaluate((field) => {
			field.focus();
		});
		await expect(outside).not.toBeFocused();
		await expect(toggle(page, tile)).toBeFocused();
	});
}

// Large means the window

/** How far the tile's box is from the window's, and at which of five points of the window something else is hit. */
const gaps = (tile: Locator) => () =>
	tile.evaluate((element) => {
		const { innerWidth: width, innerHeight: height } = window;
		const own = element.getBoundingClientRect();
		const off = [own.x, own.y, own.width - width, own.height - height].map((gap) => Math.round(gap));
		const points = [
			[1, 1],
			[width - 2, 1],
			[1, height - 2],
			[width - 2, height - 2],
			[width / 2, height / 2]
		] as const;
		const missed = points.filter(([x, y]) => !element.contains(document.elementFromPoint(x, y)));
		return { off, missed };
	});

const FILLS = { off: [0, 0, 0, 0], missed: [] };

for (const tile of TILES) {
	for (const view of ['', '?view=graph-table']) {
		test(`the large ${tile.tile} is the window, also after it is resized and turned${view}`, async ({ page }) => {
			await page.setViewportSize({ width: 1280, height: 900 });
			await ready(page, 'C400', view);
			await page.evaluate(() => {
				window.scrollTo(0, 80);
			});

			await enlarge(page, tile);

			await expect.poll(gaps(large(page, tile))).toEqual(FILLS);
			for (const [width, height] of [
				[700, 500],
				[500, 900],
				[1400, 800]
			] as const) {
				await page.setViewportSize({ width, height });
				await expect.poll(gaps(large(page, tile))).toEqual(FILLS);
			}
		});
	}
}

/**
 * Where two pictures of the window differ, by squares of 16 px: the mean colour of a square is another one. A letter
 * whose edge is smoothed in another way, as Firefox on Linux draws it now and then, is no difference.
 */
async function differences(page: Page, pictures: Buffer[]): Promise<string[]> {
	const blank = await page.context().newPage(); // without the page's policy, which lets no picture in from here
	const found = await blank.evaluate(
		async (sources) => {
			const [one, other] = await Promise.all(
				sources.map(async (source) => {
					const picture = new Image();
					picture.src = `data:image/png;base64,${source}`;
					await picture.decode();
					const canvas = document.createElement('canvas');
					[canvas.width, canvas.height] = [picture.width, picture.height];
					const drawn = canvas.getContext('2d');
					drawn?.drawImage(picture, 0, 0);
					return drawn?.getImageData(0, 0, picture.width, picture.height);
				})
			);
			if (!one || !other) throw new Error('no picture');
			const sums = new Map<string, [number, number, number]>();
			for (let at = 0; at < one.data.length; at += 1) {
				const pixel = Math.floor(at / 4);
				const square = `${String(16 * Math.floor((pixel % one.width) / 16))},${String(16 * Math.floor(pixel / one.width / 16))}`;
				const sum = sums.get(square) ?? [0, 0, 0];
				if (at % 4 < 3) sum[at % 4] = (sum[at % 4] ?? 0) + ((one.data[at] ?? 0) - (other.data[at] ?? 0)) / 256;
				sums.set(square, sum);
			}
			return [...sums]
				.filter(([, sum]) => sum.some((mean) => Math.abs(mean) > 8))
				.map(([square, sum]) => `${square}: ${sum.map(Math.round).join(' ')}`);
		},
		pictures.map((picture) => picture.toString('base64'))
	);
	await blank.close();
	return found;
}

for (const tile of TILES) {
	test(`the large ${tile.tile} lies over the page: nothing that is shut off is seen`, async ({ page }) => {
		await page.setViewportSize({ width: 1280, height: 900 });
		await ready(page, 'C400');
		await expect(bodyRows(page).first()).toBeVisible();
		await page.evaluate(() => {
			window.scrollTo(0, 500); // the other tiles are then behind this one
		});
		await enlarge(page, tile);
		await expect(drawing(page)).toHaveAttribute('aria-busy', 'false');
		await page.mouse.move(0, 0);
		await twoFrames(page);
		// A hit test does not see it: what is inert is not hit, though it may be painted over the tile.
		const seen = await page.screenshot({ animations: 'disabled', caret: 'hide' });

		await page.locator('[inert]').evaluateAll((others) => {
			for (const other of others) (other as HTMLElement).style.setProperty('visibility', 'hidden', 'important');
		});
		await twoFrames(page);

		const alone = await page.screenshot({ animations: 'disabled', caret: 'hide' });
		expect(await differences(page, [seen, alone])).toEqual([]);
	});
}

test('"Skip the table" is offered in the page, and not in the large table, which has nothing after it', async ({
	page
}) => {
	const skip = page.getByRole('button', { name: 'Skip the table' });
	await ready(page, 'C15');
	await expect(skip).toHaveCount(1);

	await enlarge(page, TILES[0]);

	await expect(skip).toHaveCount(0);
	await page.keyboard.press('Escape');
	await expect(skip).toHaveCount(1);
});

// Every way out leaves a live page

/** The link to the parent in the tile's own content, not in the line of the parents above it. */
const inside = (page: Page, tile: Locator) =>
	tile.getByRole('link', { name: 'Sarcoma', exact: true }).and(page.locator(':not(nav *)'));

/** Follows a link that is inside the large tile; gives the heading of the page it leads to. */
const FOLLOW: Record<Tile['tile'], (page: Page, tile: Locator) => Promise<string>> = {
	table: async (page, tile) => {
		await inside(page, tile).click();
		return 'Sarcoma';
	},
	graph: async (page, tile) => {
		await summary(page).click();
		await entry(page, 'Sarcoma, Parent').click();
		await inside(page, tile).click();
		return 'Sarcoma';
	},
	hierarchy: async (_page, tile) => {
		await tile
			.getByRole('treeitem', { name: rowName('Neoplasm') })
			.getByText('Neoplasm', { exact: true })
			.click();
		return 'Neoplasm';
	}
};

/** From C15 to C14 "Sarcoma" by a link, so that the history holds both without a new load of the page. */
async function twoSteps(page: Page): Promise<void> {
	await ready(page, 'C15');
	await table(page).getByRole('link', { name: 'Sarcoma', exact: true }).click();
	await expect(heading(page)).toHaveText('Sarcoma');
	await expect(summary(page)).toBeAttached();
}

interface Way {
	way: string;
	/** Opens the page that has the tile. */
	start: (page: Page) => Promise<void>;
	/** Leaves the large tile, and gives the heading of the page that is then shown. */
	leave: (page: Page, tile: Tile) => Promise<string>;
}

const ewing = async (page: Page) => ready(page, 'C15');

const WAYS: Way[] = [
	{
		way: 'its button',
		start: ewing,
		leave: async (page, tile) => {
			await toggle(page, tile).click();
			return 'Ewing Sarcoma';
		}
	},
	{
		way: 'Escape',
		start: ewing,
		leave: async (page) => {
			await page.keyboard.press('Escape');
			return 'Ewing Sarcoma';
		}
	},
	{
		way: 'a link followed in it',
		start: ewing,
		leave: async (page, tile) => FOLLOW[tile.tile](page, large(page, tile))
	},
	{
		// The form lies behind the large tile, where no press reaches it: it is sent by script, as a move to another
		// concept on the same route that happens while a tile is large.
		way: '"Find a name or a code" with another concept',
		start: ewing,
		leave: async (page) => {
			await page
				.getByRole('textbox', { name: 'Find a name or a code', includeHidden: true })
				.evaluate((field: HTMLInputElement) => {
					field.value = 'C400';
					field.dispatchEvent(new Event('input', { bubbles: true }));
					field.form?.requestSubmit();
				});
			return 'Large Family';
		}
	},
	{
		way: 'Back',
		start: twoSteps,
		leave: async (page) => {
			await page.goBack();
			return 'Ewing Sarcoma';
		}
	},
	{
		way: 'Forward',
		start: async (page) => {
			await twoSteps(page);
			await page.goBack();
			await expect(heading(page)).toHaveText('Ewing Sarcoma');
			await expect(summary(page)).toBeAttached();
		},
		leave: async (page) => {
			await page.goForward();
			return 'Sarcoma';
		}
	}
];

for (const tile of TILES) {
	for (const { way, start, leave } of WAYS) {
		test(`out of the large ${tile.tile} by ${way}: no tile is large, and the page takes a click and a Tab`, async ({
			page,
			browserName
		}) => {
			await start(page);
			await page.evaluate(() => Object.assign(window, { kept: true }));
			await enlarge(page, tile);

			const shown = await leave(page, tile);

			await expect(heading(page)).toHaveText(shown);
			await expect(anyToggle(page)).toHaveCount(3);
			await usual(page);
			await expect.poll(() => page.evaluate(() => 'kept' in window)).toBe(true); // no new load made it so
			await live(page, browserName);
		});
	}
}

// Nothing is lost

const placeOf = (locator: Locator) => () =>
	locator.evaluate((element) => ({ top: element.scrollTop, left: element.scrollLeft }));

const scrollTo = (locator: Locator, top: number, left = 0) =>
	locator.evaluate(
		(element, to) => {
			element.scrollTo(to.left, to.top);
		},
		{ top, left }
	);

/** Before, while the tile is large, and after it. */
async function throughLarge(page: Page, tile: Tile, holds: () => Promise<void>): Promise<void> {
	await holds();
	await enlarge(page, tile);
	await holds();
	await toggle(page, tile).click();
	await usual(page);
	await twoFrames(page);
	await holds();
}

test("the table's filter, order, page, scroll place and chosen rows are the same large and after", async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	await ready(page, 'C400');
	await filterField(page).fill('Member');
	const concept = table(page).getByRole('columnheader', { name: 'Concept' });
	await concept.getByRole('button').click();
	await page.getByRole('button', { name: 'Next page' }).click();
	await expect(bodyRows(page).first()).toContainText('Member 055');
	await box(page, 'Member 055').check();
	await box(page, 'Member 071').check();
	await scrollTo(scroller(page), 200);

	await throughLarge(page, TILES[0], async () => {
		await expect(filterField(page)).toHaveValue('Member');
		await expect(concept).toHaveAttribute('aria-sort', 'ascending');
		await expect(bodyRows(page)).toHaveCount(50);
		await expect(bodyRows(page).first()).toContainText('Member 055');
		await expect(box(page, 'Member 055')).toBeChecked();
		await expect(box(page, 'Member 071')).toBeChecked();
		await expect(table(page).getByRole('checkbox', { checked: true })).toHaveCount(2);
		await expect.poll(placeOf(scroller(page))).toEqual({ top: 200, left: 0 });
		await expect(page).toHaveURL(`${at('C400')}?filter=Member&order=name&page=2`);
	});
});

test("the graph's chosen and opened concepts and its nodes are the same large and after", async ({ page }) => {
	await ready(page, 'C15');
	await box(page, 'Sarcoma').check();
	await page.getByRole('button', { name: 'Open its parents and children' }).click();
	await expect(summary(page)).toHaveText('Graph as text: 7 nodes, 6 edges');
	await summary(page).click();

	await throughLarge(page, TILES[1], async () => {
		await expect(summary(page)).toHaveText('Graph as text: 7 nodes, 6 edges');
		await expect(entry(page, 'Sarcoma, Parent')).toHaveAttribute('aria-pressed', 'true');
		await expect(entry(page, 'Malignant Neoplasm, Has children')).toBeVisible();
		await expect(page.getByText('What is opened here is not part of the address')).toBeVisible();
	});

	await expect(box(page, 'Sarcoma')).toBeChecked();
});

/** C400's page with the children of its first place opened: 100 of the 105, and a row for the rest. */
async function opened(page: Page): Promise<void> {
	await ready(page, 'C400');
	const own = tree(page)
		.getByRole('treeitem', { name: rowName('Large Family') })
		.first();
	await own.focus();
	await page.keyboard.press('ArrowRight');
	await expect(tree(page).getByRole('treeitem', { name: '5 more under Large Family', exact: true })).toBeVisible();
}

test("the tree's open rows and its scroll place are the same large and after", async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	await opened(page);
	await scrollTo(tree(page), 300);
	const places = tree(page).getByRole('treeitem', { name: rowName('Large Family') });
	const member = tree(page).getByRole('treeitem', { name: rowName('Member 100') });

	await throughLarge(page, TILES[2], async () => {
		await expect(places).toHaveCount(2);
		await expect(places.first()).toHaveAttribute('aria-expanded', 'true');
		await expect(places.last()).toHaveAttribute('aria-expanded', 'false');
		await expect(member).toHaveCount(1);
		await expect.poll(placeOf(tree(page))).toEqual({ top: 300, left: 0 });
	});
});

// A larger box can scroll less far: the browser moves a box that stands at its end, and does not move it back.

test('a table that is scrolled to its end and sideways stands there again after the large tile', async ({ page }) => {
	await page.setViewportSize({ width: 900, height: 700 });
	await ready(page, 'C400');
	await divider(page).press('Home'); // the table's pane at its narrowest, so that the table is wider than it
	await scrollTo(scroller(page), 100_000, 40);
	await expect.poll(async () => (await placeOf(scroller(page))()).top).toBeGreaterThan(200);
	await expect.poll(async () => (await placeOf(scroller(page))()).left).toBe(40);
	const before = await placeOf(scroller(page))();
	await enlarge(page, TILES[0]);

	await page.keyboard.press('Escape');

	await usual(page);
	await twoFrames(page);
	await expect.poll(placeOf(scroller(page))).toEqual(before);
	await expect(divider(page)).toHaveAttribute('aria-valuenow', '30');
});

test('a tree that is scrolled to its end stands there again after the large tile', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 700 });
	await opened(page);
	await scrollTo(tree(page), 100_000);
	await expect.poll(async () => (await placeOf(tree(page))()).top).toBeGreaterThan(1000);
	const before = await placeOf(tree(page))();
	await enlarge(page, TILES[2]);

	await page.keyboard.press('Escape');

	await usual(page);
	await twoFrames(page);
	await expect.poll(placeOf(tree(page))).toEqual(before);
});

const scrolled = (page: Page) => () => page.evaluate(() => Math.round(window.scrollY));

/** Scrolls the page until the button stands 100 px under the window's top. */
async function bringUp(button: Locator): Promise<void> {
	await button.evaluate((element) => {
		window.scrollBy(0, element.getBoundingClientRect().top - 100);
	});
}

for (const tile of TILES) {
	test(`the page's scroll place and the divider's place are the same after the large ${tile.tile}`, async ({
		page
	}) => {
		await page.setViewportSize({ width: 1280, height: 600 });
		await ready(page, 'C400');
		await divider(page).focus();
		for (let step = 0; step < 3; step += 1) await page.keyboard.press('ArrowRight');
		await expect(divider(page)).toHaveAttribute('aria-valuenow', '56');
		await bringUp(toggle(page, tile));
		await expect.poll(scrolled(page)).toBeGreaterThan(0);
		const before = await scrolled(page)();
		await enlarge(page, tile);

		await toggle(page, tile).click();

		await usual(page);
		await twoFrames(page);
		await expect.poll(scrolled(page)).toBe(before);
		await expect(divider(page)).toHaveAttribute('aria-valuenow', '56');
	});
}

// What a tile tells is in it

test('the large table tells what was not loaded, and "Try again" reads it there', async ({ page }) => {
	const tile = TILES[0];
	const rest = /\/children\?cursor=/;
	await page.route(rest, (route) => route.abort());
	await ready(page, 'C400');
	await enlarge(page, tile);
	const told = large(page, tile).getByText('100 of 105 children loaded');
	await expect(told).toBeVisible();
	await page.unroute(rest);

	await large(page, tile).getByRole('button', { name: 'Try again' }).click();

	await expect(told).toHaveCount(0);
	await expect(large(page, tile)).toBeVisible();
	await expect.poll(holder(large(page, tile))).toBe('the tile');
	await page.keyboard.press('Escape');
	await usual(page);
});

test('the large graph tells what did not come, and "Try again" reads it there', async ({ page }) => {
	const tile = TILES[1];
	const children = /\/concepts\/C14\/children/;
	await page.route(children, (route) => route.abort());
	await ready(page, 'C15');
	await enlarge(page, tile);
	await summary(page).click();
	await entry(page, 'Sarcoma, Parent').click();
	await large(page, tile).getByRole('button', { name: 'Open its parents and children' }).click();
	const told = large(page, tile).getByText('The parents and children of Sarcoma did not come');
	await expect(told).toBeVisible();
	await page.unroute(children);

	await large(page, tile).getByRole('button', { name: 'Try again' }).click();

	await expect(large(page, tile).getByText(/^Graph as text: /)).toHaveText('Graph as text: 7 nodes, 6 edges');
	await expect(told).toHaveCount(0);
});

test('the large graph tells how many children are drawn', async ({ page }) => {
	await ready(page, 'C400');

	await enlarge(page, TILES[1]);

	await expect(large(page, TILES[1]).getByText(/^40 of 105 children drawn/)).toBeVisible();
});

test('the large hierarchy tells what did not come, and reads it there on a new try', async ({ page }) => {
	const tile = TILES[2];
	const children = /\/concepts\/C11\/children/;
	await ready(page, 'C15');
	await page.route(children, (route) => route.abort());
	await enlarge(page, tile);
	await large(page, tile).getByRole('treeitem', { name: '7 more under Neoplasm', exact: true }).click();
	const told = large(page, tile).getByRole('tree').getByText('The children of Neoplasm did not come');
	await expect(told).toBeVisible();
	await page.unroute(children);

	await large(page, tile)
		.getByRole('treeitem', { name: /Try again/ })
		.click();

	await expect(large(page, tile).getByRole('treeitem', { name: rowName('Obsolete Tumor') })).toBeVisible();
	await expect(told).toHaveCount(0);
});

/** The boxes of the table and the tree, each filled so that it has room to scroll. */
const SCROLLS = [
	{ tile: TILES[0], within: scroller },
	{ tile: TILES[2], within: tree }
];

for (const { tile, within } of SCROLLS) {
	test(`where the reader has scrolled the large ${tile.tile} to is in sight after it`, async ({ page }) => {
		await page.setViewportSize({ width: 1280, height: 900 });
		await opened(page);
		await enlarge(page, tile);
		await scrollTo(within(page), 700);
		await expect.poll(placeOf(within(page))).toEqual({ top: 700, left: 0 });

		await page.keyboard.press('Escape');

		await usual(page);
		await twoFrames(page);
		await expect.poll(placeOf(within(page))).toEqual({ top: 700, left: 0 });
	});
}

test("the page's own concept, followed in the large hierarchy, leads to its page as any link does", async ({
	page,
	browserName
}) => {
	const tile = TILES[2];
	await ready(page, 'C15');
	await enlarge(page, tile);

	await rows(page).filter({ hasText: 'this concept' }).first().getByText('Ewing Sarcoma', { exact: true }).click();

	await usual(page);
	await expect(heading(page)).toBeFocused();
	await live(page, browserName);
});

test('on a phone a choice in the large graph leaves the drawing as high as it was', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 800 });
	await ready(page, 'C15');
	await enlarge(page, TILES[1]);
	await expect(drawing(page)).toHaveAttribute('aria-busy', 'false');
	const canvas = await sizes(drawing(page))();
	const middle = await middleOf(drawing(page));

	await page.getByRole('button', { name: 'Show the whole graph', exact: true }).click();
	await summary(page).click();
	await entry(page, 'Sarcoma, Parent').click();
	await summary(page).click();

	await expect(page.getByRole('button', { name: 'Open its parents and children' })).toBeVisible();
	await twoFrames(page);
	await expect.poll(sizes(drawing(page))).toEqual(canvas);
	await expect.poll(() => middleOf(drawing(page))).toEqual(middle);
});

// The page behind stays

/** How far the page moves from where it was in the next twenty frames. */
const moved = (page: Page, from: number) =>
	page.evaluate(
		(start) =>
			new Promise<number>((done) => {
				let most = 0;
				let frames = 0;
				const look = () => {
					most = Math.max(most, Math.abs(Math.round(window.scrollY) - start));
					frames += 1;
					if (frames < 20) requestAnimationFrame(look);
					else done(most);
				};
				requestAnimationFrame(look);
			}),
		from
	);

/** A turn of the wheel there, once the page has had it. */
async function wheel(page: Page, x: number, y: number): Promise<void> {
	await page.evaluate(() => {
		document.documentElement.dataset.wheels = '';
		window.addEventListener(
			'wheel',
			() => {
				document.documentElement.dataset.wheels = 'heard';
			},
			{ capture: true, once: true, passive: true }
		);
	});
	await page.mouse.move(x, y);
	await page.mouse.wheel(0, 400);
	await expect(page.locator('html')).toHaveAttribute('data-wheels', 'heard');
}

/** What scrolls within each tile; the drawing does not. */
const WITHIN = { table: scroller, graph: drawing, hierarchy: tree } as const;

const middleOf = async (locator: Locator) => {
	const found = await locator.boundingBox();
	if (!found) throw new Error('not shown');
	return [found.x + found.width / 2, found.y + found.height / 2] as const;
};

const WHERE = {
	'its content, at the end': middleOf,
	'its first line': () => Promise.resolve([8, 8] as const)
};

for (const tile of TILES) {
	for (const [where, point] of Object.entries(WHERE)) {
		test(`the wheel over the large ${tile.tile}, on ${where}, leaves the page where it was`, async ({ page }) => {
			await page.setViewportSize({ width: 1280, height: 700 });
			await opened(page);
			await bringUp(toggle(page, tile));
			const before = await scrolled(page)();
			// The page has room to move on, or nothing is shown by its standing still.
			await expect
				.poll(() => page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight - window.scrollY))
				.toBeGreaterThan(100);
			await enlarge(page, tile);
			const standing = await scrolled(page)();
			const within = WITHIN[tile.tile](page);
			await within.evaluate((element) => {
				element.scrollTop = element.scrollHeight;
			});
			const [x, y] = await point(within);

			await wheel(page, x, y);

			await expect.poll(() => moved(page, standing)).toBe(0);
			await page.keyboard.press('Escape');
			await usual(page);
			await expect.poll(scrolled(page)).toBe(before);
		});
	}
}

// Policy, errors and axe

for (const tile of TILES) {
	test(`the large ${tile.tile} raises no report of the policy and no error`, async ({ page }) => {
		const found = await complaints(page);
		await ready(page, 'C15');
		await enlarge(page, tile);
		await page.setViewportSize({ width: 600, height: 800 });
		await twoFrames(page);

		await page.keyboard.press('Escape');

		await usual(page);
		await twoFrames(page);
		expect(found).toEqual([]);
	});

	for (const colorScheme of ['light', 'dark'] as const) {
		test(`axe finds nothing on the large ${tile.tile}, ${colorScheme}`, async ({ page }) => {
			await page.emulateMedia({ colorScheme });
			await ready(page, 'C15');

			await enlarge(page, tile);

			await expect.poll(() => findings(page)).toEqual([]);
		});
	}
}

// The button

const sizeOf = (locator: Locator) => async () => {
	const found = await locator.boundingBox();
	return Math.min(found?.width ?? 0, found?.height ?? 0);
};

for (const tile of TILES) {
	test(`at 320 px the ${tile.tile}'s button is one of 24 px, and large nothing scrolls sideways`, async ({ page }) => {
		await page.setViewportSize({ width: 320, height: 700 });
		await ready(page, 'C400');
		const button = toggle(page, tile);
		await expect(button).toHaveCount(1);
		await expect.poll(sizeOf(button)).toBeGreaterThanOrEqual(24);

		await enlarge(page, tile);

		await expect(button).toHaveCount(1);
		await expect.poll(sizeOf(button)).toBeGreaterThanOrEqual(24);
		await expect(button).toBeInViewport({ ratio: 1 });
		await expect.poll(() => large(page, tile).evaluate((element) => element.scrollWidth - element.clientWidth)).toBe(0);
	});
}

/** What stands in the first line of each tile, and of the large one where that is another, and what comes after it. */
const FIRST_LINE: Record<
	Tile['tile'],
	Record<'beside' | 'content', (page: Page) => Locator> & { large?: (page: Page) => Locator }
> = {
	table: {
		beside: filterField,
		large: (page) => page.getByRole('dialog').getByRole('navigation', { name: 'Parents', exact: true }),
		content: table
	},
	graph: { beside: (page: Page) => page.getByRole('heading', { name: 'Graph', exact: true }), content: drawing },
	hierarchy: {
		beside: (page: Page) => page.getByRole('heading', { name: 'Hierarchy', exact: true }),
		content: tree
	}
};

/** Whether the button stands to the right of the other, on its line. */
const besideOf = (button: Locator, other: Locator) => async () => {
	const [own, its] = [await button.boundingBox(), await other.boundingBox()];
	if (!own || !its) return 'not both shown';
	const level = own.y < its.y + its.height && its.y < own.y + own.height;
	return level && own.x >= its.x + its.width - 1 ? 'beside' : 'elsewhere';
};

for (const tile of TILES) {
	test(`the ${tile.tile}'s button ends the tile's first line, before its content, small and large`, async ({
		page
	}) => {
		await page.setViewportSize({ width: 1280, height: 900 });
		await ready(page, 'C15');
		const button = toggle(page, tile);
		const { beside, content, large = beside } = FIRST_LINE[tile.tile];
		const next = await content(page).elementHandle();
		const before = () => button.evaluate((own, other) => own.compareDocumentPosition(other) & 4, next);
		await expect(button).toBeVisible();
		await expect.poll(besideOf(button, beside(page))).toBe('beside');
		await expect.poll(before).toBe(4);

		await enlarge(page, tile);

		await expect.poll(besideOf(button, large(page))).toBe('beside');
	});
}

for (const [arrangement, hidden] of [
	['Table only', TILES[1]],
	['Graph only', TILES[0]]
] as const) {
	test(`in "${arrangement}" the hidden ${hidden.tile} has no button, and the other two tiles have theirs`, async ({
		page
	}) => {
		await ready(page, 'C15');

		await page.getByRole('button', { name: arrangement, exact: true }).click();

		for (const tile of TILES) await expect(toggle(page, tile)).toHaveCount(tile === hidden ? 0 : 1);
		await page.getByRole('button', { name: 'Side by side', exact: true }).click();
		for (const tile of TILES) await expect(toggle(page, tile)).toHaveCount(1);
	});
}

test("the graph's button lies over none of the words beside it, small and large", async ({ page }) => {
	const graph = TILES[1];
	const covered = () =>
		toggle(page, graph).evaluate((button) => {
			const own = button.getBoundingClientRect();
			const words = document.createTreeWalker(button.parentElement ?? button, NodeFilter.SHOW_TEXT);
			const over: string[] = [];
			while (words.nextNode()) {
				const range = document.createRange();
				range.selectNodeContents(words.currentNode);
				const hits = [...range.getClientRects()].some(
					(rect) => rect.right > own.left && rect.left < own.right && rect.bottom > own.top && rect.top < own.bottom
				);
				if (hits && words.currentNode.textContent?.trim()) over.push(words.currentNode.textContent);
			}
			return over;
		});
	for (const width of [1280, 1000, 390]) {
		await page.setViewportSize({ width, height: 900 });
		await ready(page, 'C400');
		await expect(page.getByText('No children', { exact: true }).first()).toBeVisible();
		await expect.poll(covered).toEqual([]);
		await enlarge(page, graph);
		await expect.poll(covered).toEqual([]);
	}
});

// What the room is for

const sizes = (locator: Locator) => async () => {
	const found = await locator.boundingBox();
	return { width: found?.width ?? 0, height: found?.height ?? 0 };
};

test('the large graph is drawn larger and writes every name the small one wrote', async ({ page }) => {
	const written = await writtenNames(page);
	await page.setViewportSize({ width: 1280, height: 900 });
	await ready(page, 'C400');
	const members = Array.from({ length: 36 }, (_, index) => `Member ${String(index + 5).padStart(3, '0')}`);
	const children = ['C4001', 'Typeless Case', 'Obsolete Case', 'Retired Case (Retired)', ...members];
	const missing = async () => {
		const held = (await written()).join('\n');
		return children.filter((child) => !held.includes(child));
	};
	await expect.poll(missing).toEqual([]);
	const small = await sizes(drawing(page))();

	await enlarge(page, TILES[1]);

	await expect.poll(async () => (await sizes(drawing(page))()).width).toBeGreaterThan(small.width + 300);
	await expect.poll(async () => (await sizes(drawing(page))()).height).toBeGreaterThan(small.height + 100);
	await expect(drawing(page)).toHaveAttribute('aria-busy', 'false');
	await twoFrames(page);
	await expect.poll(missing).toEqual([]);
	await page.keyboard.press('Escape');
	await expect.poll(sizes(drawing(page))).toEqual(small);
	await expect.poll(missing).toEqual([]);
});

/** The table's rows that stand whole within its scrolling box and the window. */
const inSight = (page: Page) => () =>
	scroller(page).evaluate((region) => {
		const { top, bottom } = region.getBoundingClientRect();
		const end = Math.min(bottom, window.innerHeight);
		return [...region.querySelectorAll('tbody tr')].filter((row) => {
			const own = row.getBoundingClientRect();
			return own.top >= top && own.bottom <= end;
		}).length;
	});

test('the large table shows more rows', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	await ready(page, 'C400');
	await expect.poll(inSight(page)).toBeGreaterThan(1);
	const small = await inSight(page)();

	await enlarge(page, TILES[0]);

	await expect.poll(inSight(page)).toBeGreaterThan(small + 3);
});

test('the large hierarchy is higher than the 36rem the small one stops at', async ({ page }) => {
	const limit = 36 * 16;
	await page.setViewportSize({ width: 1280, height: 900 });
	await opened(page);
	await expect.poll(async () => (await sizes(tree(page))()).height).toBeLessThanOrEqual(limit);

	await enlarge(page, TILES[2]);

	await expect.poll(async () => (await sizes(tree(page))()).height).toBeGreaterThan(limit + 50);
	await page.keyboard.press('Escape');
	await expect.poll(async () => (await sizes(tree(page))()).height).toBeLessThanOrEqual(limit);
});

test('at 400 % zoom on a small screen the large table is all within reach: its filter, rows and pages', async ({
	page
}) => {
	await page.setViewportSize({ width: 320, height: 256 });
	await ready(page, 'C400', '?view=table');
	const [tile] = TILES;
	await toggle(page, tile).click();
	const dialog = large(page, tile);
	await expect(dialog).toBeVisible();

	const top = () => dialog.getByText('Filter by name or code').evaluate((label) => label.getBoundingClientRect().top);
	await dialog.evaluate((element) => {
		element.scrollTop = 0;
	});
	expect(await top()).toBeGreaterThanOrEqual(0);
	expect(await scroller(page).evaluate((element) => element.clientHeight)).toBeGreaterThanOrEqual(90);
	const pages = dialog.getByRole('navigation').getByRole('button').last();
	await pages.scrollIntoViewIfNeeded();
	await expect(pages).toBeInViewport({ ratio: 1 });
});
