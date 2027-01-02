import { expect, test, type Locator, type Page } from '@playwright/test';
import {
	at,
	bodyRows,
	codeField,
	deep,
	fakeClipboard,
	filterField,
	heading,
	invent,
	manySiblings,
	openCode,
	region,
	table,
	tabTo,
	treeRows,
	twoFrames,
	writtenNames
} from './support';

// The four panes of a concept's page (#206, D48) and the three separators between them, over the concepts of
// tests/web_service.py. C400 "Large Family" has 107 rows: more than its pane is high, and three pages.

const pane = (page: Page, name: string) => page.getByRole('region', { name, exact: true });
const details = (page: Page) => pane(page, 'Details');
const relations = (page: Page) => pane(page, 'Relations');
const graph = (page: Page) => pane(page, 'Graph');
const hierarchy = (page: Page) => region(page, /^Hierarchy/);
const drawing = (page: Page) => page.getByRole('img', { name: /\d+ nodes?, \d+ edges?$/ });
/** The block of the four panes; it has no role of its own. */
const block = (page: Page) => page.locator('.panes');
/** The table's scrolling box. The package names it by its public class `sdt-region`; it has no other sure handle. */
const scroller = (page: Page) => page.locator('.sdt-region');
const reset = (page: Page) => page.getByRole('button', { name: 'Reset the panes', exact: true });
const bar = (page: Page, name: string) => page.getByRole('separator', { name, exact: true });
const allBars = (page: Page) => page.getByRole('separator', { name: /^Divide / });

const ABOVE = 'Divide above and below';
const UPPER = 'Divide details and hierarchy';
const LOWER = 'Divide table and graph';

const valued = (now: number) => ['aria-valuenow', String(now)] as const;

async function open(page: Page, code = 'C400', search = ''): Promise<void> {
	await page.goto(`${at(code)}${search}`);
	await expect(heading(page)).toBeVisible();
	if (code === 'C400') await expect(bodyRows(page).first()).toBeAttached();
}

const boxOf = async (locator: Locator) => (await locator.boundingBox()) ?? { x: 0, y: 0, width: 0, height: 0 };
const widthOf = (locator: Locator) => async () => (await boxOf(locator)).width;
const heightOf = (locator: Locator) => async () => (await boxOf(locator)).height;

/** How two boxes on the screen stand to each other. */
async function stand(first: Locator, second: Locator): Promise<string> {
	if (!(await first.isVisible()) || !(await second.isVisible())) return 'not both shown';
	const a = await boxOf(first);
	const b = await boxOf(second);
	if (a.x + a.width <= b.x + 1 && a.y < b.y + b.height && b.y < a.y + a.height) return 'left of';
	if (a.y + a.height <= b.y + 1) return 'above';
	return 'other';
}

const place = (locator: Locator) => locator.evaluate((box) => ({ top: box.scrollTop, left: box.scrollLeft }));

const scrollTo = (locator: Locator, top: number) =>
	locator.evaluate((box, to) => {
		box.scrollTo(0, to);
	}, top);

const overflowDown = (locator: Locator) => () => locator.evaluate((box) => box.scrollHeight - box.clientHeight);

const scrolled = (page: Page) => () => page.evaluate(() => window.scrollY);

// Where the four panes stand

for (const [width, height] of [
	[900, 600],
	[1440, 900]
] as const) {
	test(`at ${String(width)} by ${String(height)} px the four panes stand in two rows, with three separators`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height });

		await open(page);

		await expect.poll(() => stand(details(page), hierarchy(page))).toBe('left of');
		await expect.poll(() => stand(relations(page), graph(page))).toBe('left of');
		await expect.poll(() => stand(details(page), relations(page))).toBe('above');
		await expect.poll(() => stand(hierarchy(page), graph(page))).toBe('above');
		await expect(allBars(page)).toHaveCount(3);
		for (const name of [ABOVE, UPPER, LOWER]) await expect(bar(page, name)).toBeVisible();
		await expect(reset(page)).toBeVisible();
		await expect(relations(page).getByRole('heading', { name: 'Relations', exact: true })).toBeVisible();
		await expect(relations(page).getByRole('group', { name: 'Relations shown' })).toBeVisible();
		await expect(relations(page).getByRole('table')).toBeVisible();
		await expect(details(page).getByRole('heading', { name: 'Definition', exact: true })).toBeVisible();
		await expect(page.getByRole('group', { name: 'Arrangement' })).toHaveCount(0);
	});
}

for (const [width, height] of [
	[899, 600],
	[900, 599],
	[320, 256]
] as const) {
	test(`at ${String(width)} by ${String(height)} px the parts stand below each other, without a separator or a reset`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height });

		await open(page);

		await expect.poll(() => stand(details(page), hierarchy(page))).toBe('above');
		await expect.poll(() => stand(hierarchy(page), relations(page))).toBe('above');
		await expect.poll(() => stand(relations(page), graph(page))).toBe('above');
		await expect(allBars(page)).toHaveCount(0);
		await expect(reset(page)).toBeHidden();
		await expect(bodyRows(page)).toHaveCount(50);
		// The table is as high as its rows: the page scrolls, not the table's box.
		await expect.poll(overflowDown(scroller(page))).toBeLessThanOrEqual(1);
		await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
	});
}

test("the block fills the window's height below the title, with the requests after it", async ({ page }) => {
	await page.setViewportSize({ width: 1440, height: 900 });
	await open(page);
	const bottom = async () => {
		const box = await boxOf(block(page));
		return box.y + box.height;
	};

	await expect.poll(bottom).toBeGreaterThan(840);
	await expect.poll(bottom).toBeLessThanOrEqual(901);
	await expect.poll(() => stand(heading(page), block(page))).toBe('above');
	await expect.poll(() => stand(block(page), page.getByText('Show the API requests'))).toBe('above');
	const before = await heightOf(block(page))();

	await page.setViewportSize({ width: 1440, height: 1000 });

	await expect.poll(async () => Math.round((await heightOf(block(page))()) - before)).toBe(100);
});

test('in the lowest window with four panes the block is no lower than 34rem, and the page scrolls', async ({
	page
}) => {
	await page.setViewportSize({ width: 900, height: 600 });

	await open(page);

	await expect.poll(heightOf(block(page))).toBeGreaterThanOrEqual(543);
	await expect
		.poll(() => page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight))
		.toBeGreaterThan(0);
});

/** The table's rows that stand whole within its scrolling box. */
const rowsInSight = (page: Page) => () =>
	scroller(page).evaluate((box) => {
		const own = box.getBoundingClientRect();
		const head = box.querySelector('thead')?.getBoundingClientRect().bottom ?? own.top;
		return [...box.querySelectorAll('tbody tr')].filter((row) => {
			const { top, bottom } = row.getBoundingClientRect();
			return top >= head - 1 && bottom <= own.bottom + 1;
		}).length;
	});

for (const [width, height, floor] of [
	[900, 700, 1],
	[1366, 650, 1],
	[1280, 720, 1],
	[1440, 900, 3]
] as const) {
	test(`at ${String(width)} by ${String(height)} px the table shows ${String(floor)} or more rows, and the drawing has 140 px`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height });

		await open(page);

		await expect.poll(rowsInSight(page)).toBeGreaterThanOrEqual(floor);
		await expect.poll(heightOf(drawing(page))).toBeGreaterThanOrEqual(140);
	});
}

for (const width of [900, 1100, 1280, 1366, 1440]) {
	test(`at ${String(width)} px the filter lies over none of the words beside it`, async ({ page }) => {
		await page.setViewportSize({ width, height: 800 });

		await open(page);

		const count = page.getByText(/^\d+ parents?, \d+ child/);
		const label = page.getByText('Filter by name or code', { exact: true });
		await expect
			.poll(async () => {
				const [one, other] = [await boxOf(count.first()), await boxOf(label)];
				return one.x + one.width <= other.x || one.y + one.height <= other.y;
			})
			.toBe(true);
	});
}

test('printed, the four parts stand one below the other and nothing is cut', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 720 });
	await open(page);

	await page.emulateMedia({ media: 'print' });

	await expect
		.poll(() =>
			page.evaluate(() => {
				const box = (element: Element | null | undefined) => element?.getBoundingClientRect() ?? new DOMRect();
				const panes = [...document.querySelectorAll('.pane')].map(box);
				const table = document.querySelector('.pane.table');
				return {
					panes: panes.length,
					apart: panes.every((pane, at) => at === 0 || pane.top >= (panes[at - 1]?.bottom ?? 0)),
					whole: box(table?.querySelector('tbody tr:last-child')).bottom <= box(table).bottom
				};
			})
		)
		.toEqual({ panes: 4, apart: true, whole: true });
});

test('the details scroll in their pane, by keyboard too, and the page stays', async ({ page }) => {
	await page.setViewportSize({ width: 900, height: 700 });
	await open(page, 'C15');
	await bar(page, ABOVE).press('Home'); // the upper panes at their lowest
	await expect(details(page)).toHaveAttribute('tabindex', '0');
	await expect.poll(overflowDown(details(page))).toBeGreaterThan(0);
	// Long details: a key is pressed until the pane has moved, and past the pane's end a key moves the page, as it should.
	await details(page).evaluate((pane) => {
		pane.appendChild(document.createElement('div')).style.height = '3000px';
	});
	await expect.poll(overflowDown(details(page))).toBeGreaterThan(3000);
	const before = await scrolled(page)();

	await details(page).focus();

	await expect
		.poll(async () => {
			await page.keyboard.press('ArrowDown');
			return (await place(details(page))).top;
		})
		.toBeGreaterThan(0);
	await expect.poll(scrolled(page)).toBe(before);
});

for (const [called, world] of [
	['24 levels deep', deep],
	['the 150th of 1,235 siblings', manySiblings]
] as const) {
	for (const [width, height] of [
		[1440, 900],
		[1280, 720]
	] as const) {
		test(`at ${String(width)} by ${String(height)} px a concept ${called} is in sight in the hierarchy as the page opens`, async ({
			page,
			request
		}) => {
			const invented = world();
			await invent(page, request, invented);
			await page.setViewportSize({ width, height });

			await page.goto(at(invented.code));

			const own = treeRows(page).filter({ hasText: 'this concept' }).first();
			await expect(own).toBeInViewport({ ratio: 0.99 });
			await twoFrames(page);
			await expect.poll(scrolled(page)).toBe(0);
		});
	}
}

test('the table scrolls in its pane, between its filter and its pager', async ({ page }) => {
	await page.setViewportSize({ width: 1440, height: 900 });
	await open(page);
	await expect.poll(overflowDown(scroller(page))).toBeGreaterThan(200);
	const before = await scrolled(page)();

	await scrollTo(scroller(page), 100_000);

	await expect(bodyRows(page).last()).toBeInViewport();
	await expect(filterField(page)).toBeInViewport({ ratio: 1 });
	await expect(page.getByRole('navigation', { name: 'Pages of parents and children' })).toBeInViewport({ ratio: 1 });
	await expect.poll(scrolled(page)).toBe(before);
});

for (const [called, box] of [
	['the details', details],
	["the table's box", scroller]
] as const) {
	test(`the wheel at the start of ${called} goes on to the page`, async ({ page }) => {
		await page.setViewportSize({ width: 1280, height: 600 });
		await open(page);
		await page.evaluate(() => {
			window.scrollTo(0, 100);
		});
		await scrollTo(box(page), 0);
		await box(page).hover();
		const before = await scrolled(page)();
		expect(before).toBeGreaterThan(0);

		await expect
			.poll(async () => {
				await page.mouse.wheel(0, -100);
				return scrolled(page)();
			})
			.toBeLessThan(before);
	});
}

test('"Skip the table" leads past its rows to the graph', async ({ page, browserName }) => {
	await open(page);
	const skip = page.getByRole('button', { name: 'Skip the table' });
	await expect.poll(widthOf(skip)).toBeLessThanOrEqual(1);

	await tabTo(page, browserName, skip);

	await expect.poll(widthOf(skip)).toBeGreaterThan(24);
	await page.keyboard.press('Enter');
	await expect(graph(page).getByRole('heading', { name: 'Graph' })).toBeFocused();
});

test('each of the three panes that fill the window has the parents over it, and the details have no button', async ({
	page
}) => {
	await open(page, 'C15');
	await expect(details(page).getByRole('button', { name: /in the whole window$/ })).toHaveCount(0);

	for (const name of ['Table', 'Graph', 'Hierarchy']) {
		await page.getByRole('button', { name: `${name} in the whole window`, exact: true }).click();

		await expect(
			page.getByRole('dialog', { name, exact: true }).getByRole('navigation', { name: 'Parents', exact: true })
		).toBeVisible();
		await page.keyboard.press('Escape');
		await expect(page.getByRole('dialog')).toHaveCount(0);
	}
});

// The three separators

const SEPARATORS = [
	{
		name: ABOVE,
		orientation: 'horizontal',
		start: 40,
		stops: [50, 75, 25],
		keys: ['ArrowUp', 'ArrowDown'],
		others: ['ArrowLeft', 'ArrowRight'],
		first: details,
		size: heightOf,
		thin: 'height',
		controls: { definition: true, hierarchy: true, relations: false }
	},
	{
		name: UPPER,
		orientation: 'vertical',
		start: 50,
		stops: [75, 25, 50],
		keys: ['ArrowLeft', 'ArrowRight'],
		others: ['ArrowUp', 'ArrowDown'],
		first: details,
		size: widthOf,
		thin: 'width',
		controls: { definition: true, hierarchy: false, relations: false }
	},
	{
		name: LOWER,
		orientation: 'vertical',
		start: 50,
		stops: [75, 25, 50],
		keys: ['ArrowLeft', 'ArrowRight'],
		others: ['ArrowUp', 'ArrowDown'],
		first: relations,
		size: widthOf,
		thin: 'width',
		controls: { definition: false, hierarchy: false, relations: true }
	}
] as const;

for (const { name, orientation, start, stops, keys, others, first, size, thin, controls } of SEPARATORS) {
	const [less, more] = keys;

	test(`"${name}" is a separator that says where it stands, what it controls and how it is moved`, async ({ page }) => {
		await open(page);
		const separator = bar(page, name);

		await expect(separator).toHaveAttribute('aria-orientation', orientation);
		await expect(separator).toHaveAttribute(...valued(start));
		await expect(separator).toHaveAttribute('aria-valuemin', '25');
		await expect(separator).toHaveAttribute('aria-valuemax', '75');
		const words = 'Drag it, press it, or use the arrow keys.';
		await expect(separator).toHaveAttribute('title', words);
		await expect(separator).toHaveAccessibleDescription(words);
		await expect(separator).toHaveCSS('touch-action', 'none'); // a finger moves it, and does not scroll
		await expect.poll(async () => (await boxOf(separator))[thin]).toBeGreaterThanOrEqual(24);
		await expect
			.poll(() =>
				separator.evaluate((element) => {
					const held = document.getElementById(element.getAttribute('aria-controls') ?? '');
					const titles = [...(held?.querySelectorAll('h2, h3') ?? [])].map((title) => title.textContent.trim());
					return {
						definition: titles.includes('Definition'),
						hierarchy: titles.some((title) => title.startsWith('Hierarchy')),
						relations: titles.includes('Relations')
					};
				})
			)
			.toEqual(controls);
	});

	test(`"${name}" moves by 2 with the arrows and to its limits with Home and End, and the page stays`, async ({
		page
	}) => {
		await open(page);
		const separator = bar(page, name);
		await separator.focus();
		await expect(separator).toBeFocused();
		const before = await scrolled(page)();

		await page.keyboard.press(more);
		await expect(separator).toHaveAttribute(...valued(start + 2));
		await page.keyboard.press(less);
		await page.keyboard.press(less);
		await expect(separator).toHaveAttribute(...valued(start - 2));
		await page.keyboard.press('Home');
		await page.keyboard.press(less);
		await expect(separator).toHaveAttribute(...valued(25));
		await page.keyboard.press('End');
		await page.keyboard.press(more);
		await expect(separator).toHaveAttribute(...valued(75));
		await twoFrames(page);
		await expect.poll(scrolled(page)).toBe(before);

		// The other keys are the page's, which they may scroll.
		for (const key of [...others, `Alt+${more}`, `Control+${more}`, `Meta+${more}`]) await page.keyboard.press(key);
		await expect(separator).toHaveAttribute(...valued(75));
	});

	test(`the value of "${name}" is the share of the left or upper pane`, async ({ page }) => {
		await page.setViewportSize({ width: 1440, height: 900 });
		await open(page);
		const separator = bar(page, name);
		await separator.press('Home');
		await expect(separator).toHaveAttribute(...valued(25));
		await twoFrames(page);
		const small = await size(first(page))();

		await separator.press('End');

		// 75 per cent at one limit, 25 at the other
		await expect.poll(async () => (await size(first(page))()) / small).toBeGreaterThan(2.6);
		await expect.poll(async () => (await size(first(page))()) / small).toBeLessThan(3.4);
	});

	test(`a press on "${name}" steps on through 25, 50 and 75, and puts the focus there`, async ({ page }) => {
		await open(page);
		const separator = bar(page, name);

		for (const now of [...stops, stops[0]]) {
			await separator.click();
			await expect(separator).toHaveAttribute(...valued(now));
		}
		await expect(separator).toBeFocused();
	});

	test(`a drag moves "${name}" with the pointer, beyond the panes up to its limits, and ends with the release`, async ({
		page
	}) => {
		await open(page);
		const separator = bar(page, name);
		const value = async () => Number(await separator.getAttribute('aria-valuenow'));
		await separator.hover();
		const all = await boxOf(block(page));
		const own = await boxOf(separator);
		const [x, y] = [own.x + own.width / 2, own.y + own.height / 2];
		const to = (share: number) => {
			const along = { vertical: [all.x + all.width * share, y], horizontal: [x, all.y + all.height * share] };
			return along[orientation] as [number, number];
		};
		await page.mouse.down();

		await page.mouse.move(...to(0.35), { steps: 8 });

		await expect.poll(value).toBeGreaterThanOrEqual(31);
		await expect.poll(value).toBeLessThanOrEqual(39);
		// Beyond the panes, but in the window: Firefox under test gives no place outside it.
		const [right, low] = to(1.2);
		await page.mouse.move(Math.min(right, 1275), Math.min(low, 715), { steps: 8 });
		await expect(separator).toHaveAttribute(...valued(75));
		await page.mouse.move(2, 2, { steps: 8 });
		await expect(separator).toHaveAttribute(...valued(25));
		await page.mouse.up();
		await page.mouse.move(...to(0.6), { steps: 4 });
		await twoFrames(page);
		await expect(separator).toHaveAttribute(...valued(25));
		await expect.poll(() => page.evaluate(() => String(window.getSelection()))).toBe('');
	});

	test(`in forced colours the grip of "${name}" is seen`, async ({ page }) => {
		await page.emulateMedia({ forcedColors: 'active' });
		await open(page);
		await expect(bar(page, name)).toBeVisible();
		const colours = async () => {
			const shot = (await bar(page, name).screenshot()).toString('base64');
			return page.evaluate(async (data) => {
				const bytes = Uint8Array.from(atob(data), (letter) => letter.charCodeAt(0));
				const image = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
				const canvas = Object.assign(document.createElement('canvas'), { width: image.width, height: image.height });
				const context = canvas.getContext('2d');
				context?.drawImage(image, 0, 0);
				const pixels = context?.getImageData(0, 0, image.width, image.height).data.buffer;
				return new Set(new Uint32Array(pixels ?? new ArrayBuffer(0))).size;
			}, shot);
		};

		await expect.poll(colours).toBeGreaterThan(1);
	});
}

for (const [called, way, now] of [
	['ends 3 px from where it began counts as a press', [3], 75],
	['ends 8 px away is no press', [8], 50],
	['comes back to where it began is no press', [100, 0], 50]
] as const) {
	test(`a drag that ${called}`, async ({ page }) => {
		await open(page);
		await bar(page, LOWER).hover();
		const own = await boxOf(bar(page, LOWER));
		const [x, y] = [own.x + own.width / 2, own.y + own.height / 2];
		await page.mouse.down();

		for (const by of way) await page.mouse.move(x + by, y, { steps: 8 });
		await page.mouse.up();

		await twoFrames(page);
		const value = async () => Number(await bar(page, LOWER).getAttribute('aria-valuenow'));
		await expect.poll(value).toBeGreaterThanOrEqual(now);
		await expect.poll(value).toBeLessThanOrEqual(now === 50 ? 52 : now);
	});
}

test('where a vertical grip meets the line, a press hits the one or the other', async ({ page }) => {
	await open(page);
	/** The name of the separator that a press at the point would reach. */
	const hit = (x: number, y: number) => () =>
		page.evaluate(
			([px, py]) => document.elementFromPoint(px, py)?.closest('[role="separator"]')?.getAttribute('aria-label'),
			[x, y] as const
		);
	await expect(bar(page, LOWER)).toBeVisible();
	const line = await boxOf(bar(page, ABOVE));

	for (const [name, edge, into] of [
		[UPPER, line.y, -1],
		[LOWER, line.y + line.height, 1]
	] as const) {
		const grip = await boxOf(bar(page, name));
		const x = grip.x + grip.width / 2;
		await expect.poll(hit(x, edge + 3 * into)).toBe(name);
		await expect.poll(hit(x, edge - 3 * into)).toBe(ABOVE);
	}
});

test('the upper and the lower pair of panes divide on their own, and one line lies across the window', async ({
	page
}) => {
	await open(page);
	await expect
		.poll(async () => (await widthOf(bar(page, ABOVE))()) / (await widthOf(block(page))()))
		.toBeGreaterThan(0.98);
	const lower = await widthOf(relations(page))();

	await bar(page, UPPER).press('End');

	await expect(bar(page, UPPER)).toHaveAttribute(...valued(75));
	await expect(bar(page, LOWER)).toHaveAttribute(...valued(50));
	await twoFrames(page);
	await expect.poll(widthOf(relations(page))).toBe(lower);
	const upper = await widthOf(details(page))();
	await bar(page, LOWER).press('Home');
	await expect(bar(page, UPPER)).toHaveAttribute(...valued(75));
	await twoFrames(page);
	await expect.poll(widthOf(details(page))).toBe(upper);
});

test("moving the separators keeps the table's filter, order, page, chosen row and scroll place", async ({ page }) => {
	await page.setViewportSize({ width: 1440, height: 900 });
	await open(page);
	await filterField(page).fill('Member');
	const concept = table(page).getByRole('columnheader', { name: 'Concept' });
	await concept.getByRole('button').click();
	await page.getByRole('button', { name: 'Next page' }).click();
	await expect(bodyRows(page).first()).toContainText('Member 055');
	const chosen = page.getByRole('checkbox', { name: 'Mark Member 055 in the graph', exact: true });
	await chosen.check();
	await scrollTo(scroller(page), 200);

	await bar(page, LOWER).press('ArrowRight');
	await bar(page, ABOVE).press('ArrowDown');

	await expect(bar(page, ABOVE)).toHaveAttribute(...valued(42));
	await twoFrames(page);
	await expect.poll(() => place(scroller(page))).toEqual({ top: 200, left: 0 });
	await expect(filterField(page)).toHaveValue('Member');
	await expect(concept).toHaveAttribute('aria-sort', 'ascending');
	await expect(bodyRows(page).first()).toContainText('Member 055');
	await expect(chosen).toBeChecked();
});

// Where there is no second pane

test('with the hierarchy folded the details have the whole width, and their separator comes back with it', async ({
	page
}) => {
	await open(page);
	await bar(page, UPPER).press('End');
	const fold = hierarchy(page).getByRole('heading', { level: 2 }).getByRole('button');
	const share = async () => (await widthOf(details(page))()) / (await widthOf(block(page))());

	await fold.click();

	await expect(bar(page, UPPER)).toHaveCount(0);
	await expect(allBars(page)).toHaveCount(2);
	await expect.poll(share).toBeGreaterThan(0.98);
	await expect.poll(() => stand(details(page), hierarchy(page))).toBe('above');
	await fold.click();
	await expect(bar(page, UPPER)).toHaveAttribute(...valued(75));
	await expect.poll(share).toBeLessThan(0.8);
});

for (const [called, code, search] of [
	['another group of relations', 'C620', '?group=roles'],
	['a concept without parents and children', 'C9', '']
] as const) {
	test(`with ${called} the relations have the whole width, without a graph or its separator`, async ({ page }) => {
		await open(page, code, search);

		await expect(graph(page)).toHaveCount(0);
		await expect(bar(page, LOWER)).toHaveCount(0);
		await expect(allBars(page)).toHaveCount(2);
		await expect
			.poll(async () => (await widthOf(relations(page))()) / (await widthOf(block(page))()))
			.toBeGreaterThan(0.98);
	});
}

test('the table of another group takes the whole window too', async ({ page }) => {
	await open(page, 'C620');
	await page.getByRole('button', { name: /^Roles \(/ }).click();
	await expect(bodyRows(page)).toHaveCount(8);

	await page.getByRole('button', { name: 'Table in the whole window', exact: true }).click();

	await expect(page.getByRole('dialog', { name: 'Table', exact: true }).getByRole('table')).toBeVisible();
});

// Reset and what the browser remembers

/** What the browser holds, by key. An empty record is as good as none. */
const stored = (page: Page) =>
	page.evaluate(() =>
		Object.fromEntries(
			Object.entries(localStorage)
				.filter(([, text]) => text !== '{}')
				.map(([key, text]) => [key, JSON.parse(String(text)) as unknown])
		)
	);

test('only what was moved is remembered, under one key, for every concept', async ({ page, context }) => {
	await open(page);
	await bar(page, LOWER).press('End');
	await expect.poll(() => stored(page)).toEqual({ 'oncospec.divider': { lower: 75 } });
	await bar(page, ABOVE).press('ArrowDown');
	await expect.poll(() => stored(page)).toEqual({ 'oncospec.divider': { lower: 75, above: 42 } });
	await expect.poll(() => context.cookies()).toEqual([]);

	await open(page, 'C15');

	await expect(bar(page, ABOVE)).toHaveAttribute(...valued(42));
	await expect(bar(page, UPPER)).toHaveAttribute(...valued(50));
	await expect(bar(page, LOWER)).toHaveAttribute(...valued(75));
});

for (const lower of [25, 75]) {
	test(`a stored {"lower":${String(lower)}} is there before the graph's first picture, which has its names`, async ({
		page
	}) => {
		const names = await writtenNames(page);
		// Where the line between table and graph stands when the first name is written.
		await page.addInitScript(() => {
			const act = Object.getOwnPropertyDescriptor(CanvasRenderingContext2D.prototype, 'fillText')?.value as (
				this: unknown,
				...given: unknown[]
			) => void;
			Object.defineProperty(CanvasRenderingContext2D.prototype, 'fillText', {
				value(this: unknown, ...given: unknown[]) {
					const line = document.querySelector('[role="separator"][aria-label="Divide table and graph"]');
					document.documentElement.dataset.first ??= line?.getAttribute('aria-valuenow') ?? 'none';
					act.apply(this, given);
				}
			});
		});
		await page.goto('/');
		await page.evaluate((share) => {
			localStorage.setItem('oncospec.divider', JSON.stringify({ lower: share }));
		}, lower);

		await page.goto(at('C15'));

		await expect(page.locator('html')).toHaveAttribute('data-first', String(lower));
		await expect.poll(async () => (await names()).join(' ')).toMatch(/Sarcoma/);
		await expect.poll(async () => (await names()).join(' ')).toMatch(/Small\s+Cell/);
	});
}

test('"Reset the panes", beside "Copy link", puts all three back and stores nothing', async ({ page }) => {
	await open(page);
	for (const name of [ABOVE, UPPER, LOWER]) await bar(page, name).press('End');
	await expect(bar(page, LOWER)).toHaveAttribute(...valued(75));
	await expect.poll(() => stand(page.getByRole('button', { name: 'Copy link' }), reset(page))).toBe('left of');

	await reset(page).click();

	await expect(bar(page, ABOVE)).toHaveAttribute(...valued(40));
	await expect(bar(page, UPPER)).toHaveAttribute(...valued(50));
	await expect(bar(page, LOWER)).toHaveAttribute(...valued(50));
	await expect.poll(() => stored(page)).toEqual({});
	await page.reload();
	await expect(bar(page, ABOVE)).toHaveAttribute(...valued(40));
});

for (const [held, above] of [
	['{"above":25}', 25],
	['{"above":75}', 75],
	['{"above":24}', 40],
	['{"above":76}', 40],
	['{"above":"60"}', 40],
	['{"above":null}', 40],
	['{"side":60}', 40],
	['null', 40],
	['60', 40],
	['not JSON', 40]
] as const) {
	test(`stored ${held} opens the upper panes at ${String(above)}`, async ({ page }) => {
		await page.addInitScript((text) => {
			localStorage.setItem('oncospec.divider', text);
		}, held);

		await open(page);

		await expect(bar(page, ABOVE)).toHaveAttribute(...valued(above));
		await expect(bar(page, LOWER)).toHaveAttribute(...valued(50));
	});
}

test('what an earlier page stored under its old names goes with the next move', async ({ page }) => {
	await page.goto('/');
	await page.evaluate(() => {
		localStorage.setItem('oncospec.divider', '{"side":60,"graph-table":40}');
	});
	await open(page);

	await bar(page, UPPER).press('ArrowRight');

	await expect.poll(() => stored(page)).toEqual({ 'oncospec.divider': { upper: 52 } });
});

for (const [called, refused] of [
	['the storage itself', 'all'],
	['writing to the storage', 'write']
] as const) {
	test(`where the browser refuses ${called}, the separators and the reset work`, async ({ page }) => {
		const failures: Error[] = [];
		page.on('pageerror', (failure) => failures.push(failure));
		await page.addInitScript((what) => {
			const refuse = () => {
				throw new DOMException('refused', 'SecurityError');
			};
			if (what === 'all') Object.defineProperty(window, 'localStorage', { configurable: true, get: refuse });
			else Storage.prototype.setItem = refuse;
		}, refused);
		await open(page);

		await bar(page, LOWER).press('ArrowRight');

		await expect(bar(page, LOWER)).toHaveAttribute(...valued(52));
		await reset(page).click();
		await expect(bar(page, LOWER)).toHaveAttribute(...valued(50));
		await twoFrames(page);
		expect(failures).toEqual([]);
	});
}

test('in forced colours a chosen row of the tree has its frame', async ({ page }) => {
	await page.emulateMedia({ forcedColors: 'active' });
	await open(page, 'C15');

	await page.getByRole('checkbox', { name: 'Mark Sarcoma in the graph', exact: true }).check();

	const row = page.getByRole('treeitem', { name: /^Sarcoma\b.*chosen/ }).first();
	await expect(row).not.toHaveCSS('outline-style', 'none');
});

// The address: arrangements are gone

for (const view of ['side', 'graph-table', 'table-graph', 'table', 'graph']) {
	test(`an old address with view=${view} opens the four panes; that part goes, the filter and Back stay`, async ({
		page
	}) => {
		await page.goto('/');

		await open(page, 'C400', `?view=${view}&filter=Member`);

		await expect(page).toHaveURL(`${at('C400')}?filter=Member`);
		await expect(filterField(page)).toHaveValue('Member');
		await expect(graph(page)).toBeVisible();
		await expect(allBars(page)).toHaveCount(3);
		await expect(page.getByRole('main')).not.toContainText('does not know');
		await page.goBack(); // the address was replaced, not added to
		await expect(page).toHaveURL('/');
	});
}

test('another "view" is named as unknown', async ({ page }) => {
	await open(page, 'C400', '?view=grid');

	await expect(page.getByRole('main')).toContainText('The address holds a part this page does not know: view.');
	await expect(allBars(page)).toHaveCount(3);
});

test('from an old address no link, search or choice of release carries "view" on', async ({ page }) => {
	await open(page, 'C15', '?view=table');
	await expect(table(page).getByRole('link', { name: 'Small Cell Tumor' })).toHaveAttribute('href', at('C17'));
	await expect(
		page.getByRole('navigation', { name: 'Parents', exact: true }).getByRole('link').first()
	).toHaveAttribute('href', at('C14'));

	await openCode(page, 'shelf');
	await expect(heading(page)).toHaveText('Search for “shelf”');
	await expect(page).toHaveURL('/ncit@99.02b/search?q=shelf');

	await page.goto(`${at('C15')}?view=table`);
	await page.getByRole('combobox', { name: 'Release' }).selectOption({ label: 'NCIt 99.01a' });
	await page.getByRole('button', { name: 'Change' }).click();
	await expect(page).toHaveURL(at('C15', '99.01a'));
});

for (const [called, code, name] of [
	['a code the release does not hold', 'C999', 'No concept C999'],
	['a code only the history knows', 'C22', 'C22'],
	['a concept without parents and children', 'C9', 'Anatomy']
] as const) {
	test(`on the page of ${called} an old "view" is not named and not carried on`, async ({ page }) => {
		await page.goto(`${at(code)}?view=graph`);

		await expect(heading(page)).toHaveText(name);
		await expect(page.getByRole('main')).not.toContainText('does not know');
		await openCode(page, 'C15');
		await expect(heading(page)).toHaveText('Ewing Sarcoma');
		await expect(page).toHaveURL(at('C15'));
	});
}

test('the links on the page of a code only the history knows carry no "view"', async ({ page }) => {
	await page.goto(`${at('C22')}?view=table`);

	const link = page.getByRole('main').getByRole('link', { name: /^Ewing Sarcoma/ });
	await expect(link.first()).toHaveAttribute('href', at('C15'));
});

test('filter, order and page are written into the address without a step in the history, and copied', async ({
	page
}) => {
	const copied = await fakeClipboard(page);
	await page.goto('/');
	await openCode(page, 'C400');
	await filterField(page).fill('Member');
	await table(page).getByRole('columnheader', { name: 'Concept' }).getByRole('button').click();
	await page.getByRole('button', { name: 'Next page' }).click();

	await expect(page).toHaveURL(`${at('C400')}?filter=Member&order=name&page=2`);
	await page.getByRole('button', { name: 'Copy link' }).click();
	await expect.poll(copied).toEqual([page.url()]);
	await page.goBack();
	await expect(page).toHaveURL('/');
});

test('a code that is typed while the page writes its address stays in the field', async ({ page }) => {
	await open(page, 'C620');
	const roles = page.getByRole('button', { name: /^Roles \(/ });

	// In one step, before the page has written the address.
	await roles.evaluate((element: HTMLElement) => {
		element.click();
		const field = document.querySelector<HTMLInputElement>('#find');
		if (!field) throw new Error('no field for a code');
		field.value = 'C15';
		field.dispatchEvent(new Event('input', { bubbles: true }));
	});

	await expect(page).toHaveURL(`${at('C620')}?group=roles`);
	await twoFrames(page);
	await expect(codeField(page)).toHaveValue('C15');
});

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
