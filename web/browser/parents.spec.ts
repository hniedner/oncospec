import { expect, test, type Locator, type Page, type TestInfo } from '@playwright/test';
import {
	at,
	bodyRows,
	heading,
	invent,
	openCode,
	region,
	table,
	tabTo,
	treeRow,
	treeRows,
	type Invented,
	type World
} from './support';

// The way back up the tree (#204), over the concepts of tests/web_service.py. The owner's rule: "I should not need to
// go to the history to go back up the tree." A concept's page names its direct parents under the title, as links.
// C15 "Ewing Sarcoma" has the parents C14 "Sarcoma" and C17; C700 "Many Parents" has 101, more than a page of the API;
// C10 "Disorder" is a top concept. What the service does not hold is invented (support.ts).

const parents = (scope: Page | Locator) => scope.getByRole('navigation', { name: 'Parents', exact: true });

const topsLink = (scope: Locator) => scope.getByRole('link', { name: 'All top concepts', exact: true });

const section = (page: Page) => region(page, /^Hierarchy/);

const top = async (locator: Locator) => (await locator.boundingBox())?.y ?? NaN;

const bottom = async (locator: Locator) => {
	const box = await locator.boundingBox();
	return box ? box.y + box.height : NaN;
};

/** A link named by a concept's name; its code may stand in the link or beside it. */
const named = (name: string) => new RegExp(`^${name}(?!\\w| [A-Z])`);

/** "Target" with the number of parents given, each below "Everything". */
function withParents(count: number): World {
	const above: Invented[] = Array.from({ length: count }, (_, place) => ({
		code: `C${String(90001 + place)}`,
		name: `Parent ${String(place + 1)}`,
		parents: ['C90000']
	}));
	const codes = above.map(({ code }) => code);
	return {
		code: 'C90100',
		concepts: [
			{ code: 'C90000', name: 'Everything', parents: [] },
			...above,
			{ code: 'C90100', name: 'Target', parents: codes }
		],
		paths: codes.map((code) => ['C90100', code, 'C90000'])
	};
}

// Under the title

test('under the title the page names its two parents as links that keep the arrangement', async ({ page }) => {
	await page.goto(`${at('C15')}?view=graph-table`);
	const nav = parents(page);

	await expect(nav).toHaveText(/^\s*Parents:\W*Sarcoma\W*C14\W*Small Cell Tumor\W*C17\W*$/);
	await expect(nav.getByRole('link')).toHaveCount(2);
	await expect(nav.getByRole('link', { name: named('Sarcoma') })).toHaveAttribute(
		'href',
		`${at('C14')}?view=graph-table`
	);
	await expect(nav.getByRole('link', { name: named('Small Cell Tumor') })).toHaveAttribute(
		'href',
		`${at('C17')}?view=graph-table`
	);
	const status = page.getByRole('main').getByText('In use', { exact: true }).first();
	await expect.poll(async () => (await top(nav)) - (await bottom(heading(page)))).toBeGreaterThanOrEqual(0);
	await expect.poll(async () => (await top(status)) - (await bottom(nav))).toBeGreaterThanOrEqual(0);
});

test('a concept with one parent says "Parent:"', async ({ page }) => {
	await page.goto(at('C13'));

	await expect(parents(page)).toHaveText(/^\s*Parent:\W*Neoplasm by Category\W*C12\W*$/);
	await expect(parents(page).getByRole('link')).toHaveCount(1);
});

test('six parents all stand under the title, without a button', async ({ page, request }) => {
	await invent(page, request, withParents(6));

	await page.goto(at('C90100'));

	await expect(parents(page).getByRole('link')).toHaveCount(6);
	await expect(parents(page).getByRole('button')).toHaveCount(0);
});

test('of seven parents five stand under the title, and "+2 more" shows all', async ({ page, request }) => {
	await invent(page, request, withParents(7));
	await page.goto(at('C90100'));
	const links = parents(page).getByRole('link');
	await expect(links).toHaveCount(5);

	await parents(page).getByRole('button', { name: '+2 more', exact: true }).click();

	await expect(links).toHaveCount(7);
	await expect(links.nth(5)).toBeFocused();
	await expect(links.nth(5)).toHaveAccessibleName(named('Parent 6'));
	await expect(parents(page).getByRole('button')).toHaveCount(0);
});

test('of 101 parents, more than one page of the API, "+96 more" shows every one', async ({ page }) => {
	await page.goto(at('C700'));
	const links = parents(page).getByRole('link');
	await expect(links).toHaveCount(5);

	await parents(page).getByRole('button', { name: '+96 more', exact: true }).press('Enter');

	await expect(links).toHaveCount(101);
	await expect(links.nth(5)).toBeFocused();
	await expect(links.nth(5)).toHaveAccessibleName(named('Kin 5006'));
	await expect(links.nth(100)).toHaveAccessibleName(named('Kin 5101'));
});

for (const release of [
	{ version: '99.02b', start: '/' },
	{ version: '99.01a', start: '/ncit@99.01a' }
]) {
	test(`a top concept says it has no parent and leads to the top concepts of ${release.version}`, async ({ page }) => {
		await page.goto(at('C10', release.version));

		await expect(parents(page)).toHaveText(/^\s*Parents: none, a top concept\W*All top concepts\W*$/);
		await expect(topsLink(parents(page))).toHaveAttribute('href', release.start);
	});

	test(`the hierarchy offers the top concepts of ${release.version} above its tree`, async ({ page }) => {
		await page.goto(at('C15', release.version));
		const link = topsLink(section(page));
		const tree = section(page).getByRole('tree');

		await expect(link).toHaveAttribute('href', release.start);
		await expect(tree.locator('a').filter({ hasText: 'All top concepts' })).toHaveCount(0);
		await expect.poll(async () => (await top(tree)) - (await bottom(link))).toBeGreaterThanOrEqual(0);
	});
}

test('a retired concept without a parent says "Parents: none" and is not called a top concept', async ({
	page,
	request
}) => {
	const concepts = [{ code: 'C90000', name: 'Gone', parents: [], retired: true }];
	await invent(page, request, { code: 'C90000', concepts, paths: [['C90000']] });

	await page.goto(at('C90000'));

	await expect(parents(page)).toHaveText(/^\s*Parents: none\W*All top concepts\W*$/);
	await expect(topsLink(parents(page))).toHaveAttribute('href', '/');
});

// Every parent in the tree at the start

test('with five parents, the first of which has nine paths, the tree starts with a path through each', async ({
	page,
	request
}) => {
	const groups = Array.from({ length: 9 }, (_, place) => `C${String(90001 + place)}`);
	const above = ['C90010', 'C90011', 'C90012', 'C90013', 'C90014'];
	const path = (parent: string, group: string) => ['C90020', parent, group, 'C90000'];
	await invent(page, request, {
		code: 'C90020',
		concepts: [
			{ code: 'C90000', name: 'Everything', parents: [] },
			...groups.map((code, place) => ({ code, name: `Group ${String(place + 1)}`, parents: ['C90000'] })),
			...above.map((code, place) => ({
				code,
				name: `Parent ${String(place + 1)}`,
				parents: place === 0 ? groups : ['C90001']
			})),
			{ code: 'C90020', name: 'Target', parents: above }
		],
		// In the API's order: one path through each parent, then the others.
		paths: [...above.map((parent) => path(parent, 'C90001')), ...groups.slice(1).map((group) => path('C90010', group))]
	});

	await page.goto(at('C90020'));

	await expect(section(page).getByText('13 paths, 5 shown', { exact: true })).toBeVisible();
	await expect(treeRows(page).filter({ hasText: 'this concept' })).toHaveCount(5);
	for (const place of [1, 2, 3, 4, 5]) await expect(treeRow(page, `Parent ${String(place)}`).first()).toBeVisible();
});

test('with 101 parents, more than one page of paths, the tree starts with all 101', async ({ page }) => {
	test.slow(); // hundreds of rows, read by role

	await page.goto(at('C700'));

	await expect(section(page).getByText('101 paths', { exact: true })).toBeVisible();
	await expect(treeRows(page).filter({ hasText: 'this concept' })).toHaveCount(101);
});

// In the whole window

const TILES = [
	{ tile: 'hierarchy', name: 'Hierarchy', content: (dialog: Locator) => dialog.getByRole('tree') },
	{ tile: 'graph', name: 'Graph', content: (dialog: Locator) => dialog.getByRole('img', { name: /\d+ edges?$/ }) },
	{ tile: 'table', name: 'Table', content: (dialog: Locator) => dialog.getByRole('table') }
];

for (const { tile, name, content } of TILES) {
	test(`the large ${tile} names the parents at its top, and a followed one opens at the usual size`, async ({
		page,
		browserName
	}) => {
		await page.goto(at('C15'));
		await page.getByRole('button', { name: `${name} in the whole window`, exact: true }).click();
		const dialog = page.getByRole('dialog', { name, exact: true });
		const nav = parents(dialog);

		await expect(nav.getByRole('link')).toHaveCount(2);
		await expect(nav).toBeInViewport({ ratio: 0.99 });
		await expect.poll(async () => (await top(content(dialog))) - (await bottom(nav))).toBeGreaterThanOrEqual(0);

		await tabTo(page, browserName, nav.getByRole('link', { name: named('Small Cell Tumor') }));
		await page.keyboard.press('Enter');

		await expect(heading(page)).toHaveText('Small Cell Tumor');
		await expect(heading(page)).toBeFocused();
		await expect(page.getByRole('dialog')).toHaveCount(0);
		await expect(page.locator('[inert]')).toHaveCount(0);
		await expect(parents(page)).toHaveCount(1);
	});
}

// The owner's sentence: from a deep concept up to the top concepts by links on the page alone, never by Back.

interface Step {
	code: string;
	name: string;
	/** Its direct parents' names; the climb takes the first. */
	above: string[];
}

const FROM_BONE: Step[] = [
	{ code: 'C18', name: 'Bone Ewing Sarcoma', above: ['Ewing Sarcoma'] },
	{ code: 'C15', name: 'Ewing Sarcoma', above: ['Sarcoma', 'Small Cell Tumor'] },
	{ code: 'C14', name: 'Sarcoma', above: ['Malignant Neoplasm', 'Soft Tissue Neoplasm'] },
	{ code: 'C13', name: 'Malignant Neoplasm', above: ['Neoplasm by Category'] },
	{ code: 'C12', name: 'Neoplasm by Category', above: ['Neoplasm'] },
	{ code: 'C11', name: 'Neoplasm', above: ['Disorder'] },
	{ code: 'C10', name: 'Disorder', above: [] }
];

const FROM_LESION: Step[] = [
	{ code: 'C620', name: 'Linked Lesion', above: ['Kin 6000'] },
	{ code: 'C6000', name: 'Kin 6000', above: ['Very Large Family'] },
	{ code: 'C500', name: 'Very Large Family', above: ['Neoplasm'] },
	...FROM_BONE.slice(-2)
];

/** From the page of the first step to the tree of the top concepts; each page keeps the arrangement. */
async function climb(page: Page, steps: Step[], view = ''): Promise<void> {
	for (const [place, { name, above }] of steps.entries()) {
		await expect(heading(page)).toHaveText(name);
		const nav = parents(page);
		const [first] = above;
		if (first === undefined) break;
		for (const parent of above) {
			await expect(nav.getByRole('link', { name: named(parent) })).toBeInViewport({ ratio: 0.99 });
		}
		await nav.getByRole('link', { name: named(first) }).click();
		await expect(page).toHaveURL(`${at(steps[place + 1]?.code ?? '')}${view}`);
	}
	await expect(topsLink(parents(page))).toBeInViewport({ ratio: 0.99 });
	await topsLink(parents(page)).click();
	await expect(page).toHaveURL('/');
	await expect(region(page, 'Browse all concepts').getByRole('treeitem', { name: /Disorder/ })).toBeVisible();
}

const WAYS: Record<string, { view: string; reach: (page: Page, info: TestInfo) => Promise<void> }> = {
	'a search': {
		view: '',
		reach: async (page) => {
			await page.goto('/');
			await openCode(page, 'Bone Ewing Sarcoma');
			await table(page).getByRole('link', { name: 'Bone Ewing Sarcoma', exact: true }).click();
		}
	},
	'a link in the tree': {
		view: '',
		reach: async (page) => {
			await page.goto(at('C15'));
			await treeRows(page).filter({ hasText: 'this concept' }).first().press('ArrowRight');
			await treeRow(page, 'Bone Ewing Sarcoma').getByText('Bone Ewing Sarcoma', { exact: true }).click();
		}
	},
	'a link in the table': {
		view: '',
		reach: async (page) => {
			await page.goto(at('C15'));
			await bodyRows(page).getByRole('link', { name: 'Bone Ewing Sarcoma', exact: true }).click();
		}
	},
	'the page link of a node chosen in the graph': {
		view: '?view=graph',
		reach: async (page) => {
			await page.goto(`${at('C15')}?view=graph`);
			const graph = page.getByRole('region', { name: 'Graph', exact: true });
			await graph.getByText(/^Graph as text: /).click();
			// The package names its graph as text by its public class `skg-text`.
			await graph
				.locator('.skg-text')
				.getByRole('button', { name: /^Bone Ewing Sarcoma,/ })
				.click();
			await graph.getByRole('link', { name: 'Bone Ewing Sarcoma', exact: true }).click();
		}
	},
	'an address opened directly': {
		view: '',
		reach: async (page) => {
			await page.goto(at('C18'));
		}
	}
};

for (const [way, { view, reach }] of Object.entries(WAYS)) {
	test(`reached by ${way}, a deep concept leads up to the top concepts by links`, async ({ page }, info) => {
		await page.setViewportSize({ width: 1280, height: 800 });
		await reach(page, info);
		await expect(page).toHaveURL(`${at('C18')}${view}`);

		await climb(page, FROM_BONE, view);
	});
}

for (const width of [1280, 390]) {
	for (const view of ['', '?view=graph-table', '?view=table-graph', '?view=table', '?view=graph']) {
		test(`at ${String(width)} px the climb to the top is by links in the arrangement ${view || 'side'}`, async ({
			page
		}) => {
			await page.setViewportSize({ width, height: 800 });
			await page.goto(`${at('C18')}${view}`);
			await expect(heading(page)).toHaveText('Bone Ewing Sarcoma');

			await climb(page, FROM_BONE, view);
		});
	}
}

test('with another group of relations chosen the climb to the top is by links', async ({ page }) => {
	await page.goto(at('C620'));
	const roles = page.getByRole('button', { name: /^Roles \(/ });
	await roles.click();
	await expect(roles).toHaveAttribute('aria-pressed', 'true');

	await climb(page, FROM_LESION);
});

test('with the hierarchy folded, at 390 px, the climb to the top is by links', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 800 });
	await page.goto(at('C18'));
	await page.getByRole('button', { name: 'Hierarchy', exact: true }).click();
	await expect(page.getByRole('tree')).toHaveCount(0);

	await climb(page, FROM_BONE);
});
