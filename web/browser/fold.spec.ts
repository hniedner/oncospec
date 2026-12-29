import { expect, test, type Page } from '@playwright/test';
import { at, complaints, findings, heading, openCode, region, rowName, tabTo, treeRow, treeRows } from './support';

// The hierarchy folds and unfolds by its heading (#148), over the concepts of tests/web_service.py. C15 "Ewing Sarcoma"
// has three paths, C13 "Malignant Neoplasm" has one. What the browser remembers is set by the button alone.

const section = (page: Page) => region(page, /^Hierarchy/);

/** The button in the section's heading: what folds and unfolds. */
const fold = (page: Page) => section(page).getByRole('heading', { level: 2 }).getByRole('button');

const tree = (page: Page) => page.getByRole('tree');

const whole = (page: Page) => page.getByRole('button', { name: 'Hierarchy in the whole window', exact: true });

async function isOpen(page: Page): Promise<void> {
	await expect(fold(page)).toHaveAccessibleName('Hierarchy');
	await expect(fold(page)).toHaveAttribute('aria-expanded', 'true');
	await expect(tree(page)).toBeVisible();
}

async function isFolded(page: Page, paths = '3 paths'): Promise<void> {
	await expect(fold(page)).toHaveAccessibleName(`Hierarchy (${paths})`);
	await expect(fold(page)).toHaveAttribute('aria-expanded', 'false');
	await expect(tree(page)).toHaveCount(0);
}

async function opened(page: Page, code = 'C15'): Promise<void> {
	await page.goto(at(code));
	await isOpen(page);
}

async function folded(page: Page): Promise<void> {
	await opened(page);
	await fold(page).click();
	await isFolded(page);
}

// The control

test('a click on the heading folds the hierarchy, and another unfolds it', async ({ page }) => {
	await folded(page);

	await fold(page).click();

	await isOpen(page);
	await expect(whole(page)).toBeVisible();
});

test('by keyboard the heading folds and unfolds, and keeps the focus', async ({ page, browserName }) => {
	await opened(page);
	await tabTo(page, browserName, fold(page));

	await page.keyboard.press('Enter');

	await isFolded(page);
	await expect(fold(page)).toBeFocused();
	await page.keyboard.press('Space');
	await isOpen(page);
	await expect(fold(page)).toBeFocused();
});

// Folded

test('folded, the hierarchy is its one line: no tree, no paths and no button for the whole window', async ({
	page
}) => {
	await folded(page);

	await expect(section(page)).toHaveText('Hierarchy (3 paths)', { useInnerText: true });
	await expect(whole(page)).toHaveCount(0);
	await expect.poll(async () => (await section(page).boundingBox())?.height).toBeLessThanOrEqual(64);
});

/** How far a section of the page stays from the left and the right edge of the page's content, in px. */
const margins = (page: Page, name: string) => () =>
	page.getByRole('region', { name, exact: true }).evaluate((element) => {
		const main = element.closest('main');
		if (!main) throw new Error('outside the page');
		const { left, right } = main.getBoundingClientRect();
		const { paddingLeft, paddingRight } = getComputedStyle(main);
		const own = element.getBoundingClientRect();
		return [
			Math.round(own.left - left - parseFloat(paddingLeft)),
			Math.round(right - parseFloat(paddingRight) - own.right)
		];
	});

/** How far the hierarchy's line begins below the end of a section. */
const below = (page: Page, name: string) => async () => {
	const above = await page.getByRole('region', { name, exact: true }).boundingBox();
	const line = await section(page).boundingBox();
	return above && line ? Math.round(line.y - above.y - above.height) : undefined;
};

test('folded, definition, synonyms and history take the whole width, and the line stands below them', async ({
	page
}) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	await folded(page);

	for (const name of ['Definition', 'Synonyms', 'History']) {
		await expect.poll(margins(page, name)).toEqual([0, 0]);
		await expect.poll(below(page, name)).toBeGreaterThanOrEqual(0);
	}
	await fold(page).click();
	await isOpen(page);
	// Unfolded they are two halves again, as before.
	await expect.poll(async () => (await margins(page, 'Definition')())[1]).toBeGreaterThan(500);
});

test('the line of a concept with one path says "(1 path)"', async ({ page }) => {
	await opened(page, 'C13');

	await fold(page).click();

	await expect(fold(page)).toHaveAccessibleName('Hierarchy (1 path)');
	await expect(fold(page)).toHaveAttribute('aria-expanded', 'false');
});

/** How many colours the screen shows where the heading's mark stands: one alone is a mark nobody sees. */
async function colours(page: Page): Promise<number> {
	const box = await fold(page).boundingBox();
	if (!box) throw new Error('the heading has no box');
	const clip = { x: box.x, y: box.y, width: 10, height: box.height };
	const shot = (await page.screenshot({ clip })).toString('base64');
	return page.evaluate(async (data) => {
		const bytes = Uint8Array.from(atob(data), (letter) => letter.charCodeAt(0));
		const image = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
		const drawing = Object.assign(document.createElement('canvas'), { width: image.width, height: image.height });
		const context = drawing.getContext('2d');
		if (!context) throw new Error('no canvas');
		context.drawImage(image, 0, 0);
		return new Set(new Uint32Array(context.getImageData(0, 0, image.width, image.height).data.buffer)).size;
	}, shot);
}

const shape = (page: Page) => fold(page).evaluate((button) => getComputedStyle(button, '::before').clipPath);

for (const forcedColors of ['none', 'active'] as const) {
	test(`the heading's mark is seen and tells open from folded, forced colours: ${forcedColors}`, async ({ page }) => {
		await page.emulateMedia({ forcedColors });
		await opened(page);
		const open = await shape(page);
		expect(await colours(page)).toBeGreaterThan(1);

		await fold(page).click();

		await isFolded(page);
		expect(await colours(page)).toBeGreaterThan(1);
		expect(await shape(page)).not.toBe(open);
	});
}

// Remembered

test('a folded hierarchy is still folded after a reload', async ({ page }) => {
	await folded(page);

	await page.reload();

	await expect(fold(page)).toHaveAccessibleName('Hierarchy (3 paths)');
	await expect(fold(page)).toHaveAttribute('aria-expanded', 'false');
	await expect(tree(page)).toHaveCount(0);
});

test("folded is remembered for another concept's page, and at the next visit", async ({ page }) => {
	await folded(page);

	await openCode(page, 'C13');

	await expect(heading(page)).toHaveText('Malignant Neoplasm');
	await isFolded(page, '1 path');
	const next = await page.context().newPage(); // another tab: what only this one holds is not there
	await next.goto(at('C15'));
	await isFolded(next);
});

test('a hierarchy that was opened again is open at the next visit', async ({ page }) => {
	await folded(page);
	await fold(page).click();
	await isOpen(page);

	const next = await page.context().newPage();
	await next.goto(at('C15'));

	await expect(fold(next)).toHaveAttribute('aria-expanded', 'true');
	await expect(tree(next)).toBeVisible();
});

// Open where there is no choice to go by. Each of these needs the button's state, so none passes without the button.

test('where nothing is remembered the hierarchy is open', async ({ page }) => {
	await page.goto(at('C15'));

	await expect(fold(page)).toHaveAccessibleName('Hierarchy');
	await expect(fold(page)).toHaveAttribute('aria-expanded', 'true');
	await expect(tree(page)).toBeVisible();
});

test('where the browser refuses the storage the hierarchy is open, and folds and unfolds', async ({ page }) => {
	const found = await complaints(page);
	await page.addInitScript(() => {
		Object.defineProperty(window, 'localStorage', {
			get() {
				throw new DOMException('refused', 'SecurityError');
			}
		});
	});
	await opened(page);
	await expect
		.poll(() =>
			page.evaluate(() => {
				try {
					return typeof window.localStorage;
				} catch {
					return 'refused';
				}
			})
		)
		.toBe('refused');

	await fold(page).click();

	await isFolded(page);
	await fold(page).click();
	await isOpen(page);
	expect(found).toEqual([]);
});

const keys = (page: Page) => page.evaluate(() => Object.keys(localStorage));

test('where what is remembered cannot be read the hierarchy is open', async ({ page }) => {
	const found = await complaints(page);
	await opened(page);
	const before = await keys(page);
	await fold(page).click();
	await isFolded(page);
	const added = (await keys(page)).filter((key) => !before.includes(key));
	expect(added).not.toEqual([]); // or nothing is spoilt, and the reload shows nothing
	await page.evaluate((spoilt) => {
		for (const key of spoilt) localStorage.setItem(key, '{no choice');
	}, added);

	await page.reload();

	await isOpen(page);
	expect(found).toEqual([]);
});

// Nothing is lost

/** The tree's rows as they stand: their words, level and state. */
const shown = (page: Page) => () =>
	treeRows(page).evaluateAll((rows) =>
		rows.map((row) => [row.textContent.trim(), row.getAttribute('aria-level'), row.getAttribute('aria-expanded')])
	);

test('what the reader opened in the tree is open as before after folding and unfolding', async ({ page }) => {
	await opened(page);
	await page.getByRole('treeitem', { name: '7 more under Neoplasm', exact: true }).click();
	await expect(treeRow(page, 'Obsolete Tumor')).toBeVisible();
	const own = page.getByRole('treeitem', { name: /this concept/ }).first();
	await own.press('ArrowRight');
	await expect(own).toHaveAttribute('aria-expanded', 'true');
	await expect(page.getByRole('treeitem', { name: rowName('Bone Ewing Sarcoma') })).toBeVisible();
	const before = await shown(page)();

	await fold(page).click();
	await isFolded(page);
	await fold(page).click();

	await isOpen(page);
	await expect.poll(shown(page)).toEqual(before);
});

// The whole window

test('in the whole window the hierarchy cannot be folded: its heading is a plain heading', async ({ page }) => {
	await opened(page);

	await whole(page).click();

	const large = page.getByRole('dialog', { name: /^Hierarchy/ });
	const title = large.getByRole('heading', { name: 'Hierarchy', exact: true });
	await expect(title).toBeVisible();
	await expect(title.getByRole('button')).toHaveCount(0);
	await expect(large.getByRole('tree')).toBeVisible();
	await page.keyboard.press('Escape');
	await isOpen(page);
});

// Accessibility

for (const width of [1280, 390]) {
	test(`axe finds nothing on the page with the hierarchy folded, at ${String(width)} px`, async ({ page }) => {
		await page.setViewportSize({ width, height: 900 });

		await folded(page);

		await expect.poll(() => findings(page)).toEqual([]);
	});
}
