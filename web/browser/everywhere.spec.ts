import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { at, bodyRows, heading, region, table } from './support';

/** Opens everything that is folded on C15's page, each part once it is there. */
async function unfolded(page: Page): Promise<void> {
	await page.goto(at('C15'));
	await region(page, 'Definition').getByText('2 other definitions').click();
	await region(page, /^History/)
		.getByText('History (1)')
		.click();
	await region(page, /^Hierarchy/)
		.getByRole('treeitem', { name: '7 more under Neoplasm', exact: true })
		.click();
	await expect(region(page, /^Hierarchy/).getByRole('treeitem', { name: /^Very Large Family/ })).toBeVisible();
	await page.getByText('Show the API requests').click();
	await expect(region(page, /^History/).getByRole('listitem')).toHaveCount(1);
	await expect(page.getByRole('link', { name: /^(GET )?\/terminology/ }).first()).toBeVisible();
}

async function opened(page: Page, address: string, name: string): Promise<void> {
	await page.goto(address);
	await expect(heading(page)).toHaveText(name);
}

async function ordered(page: Page): Promise<void> {
	await opened(page, `${at('C400')}?filter=Member&order=-type&page=2`, 'Large Family');
	await expect(table(page).getByRole('columnheader', { name: 'Semantic type' })).toHaveAttribute(
		'aria-sort',
		'descending'
	);
	await expect(bodyRows(page)).toHaveCount(50);
}

async function untyped(page: Page): Promise<void> {
	await page.route(/concepts(:|%3A)batchGet/, (route) => route.abort());
	await opened(page, at('C400'), 'Large Family');
	await expect(table(page)).toContainText('not loaded');
	await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible();
}

async function arranged(page: Page, view: string, name: string): Promise<void> {
	await opened(page, `${at('C400')}?view=${view}`, 'Large Family');
	await expect(page.getByRole('button', { name, exact: true })).toHaveAttribute('aria-pressed', 'true');
	// The rows and their types are there, or the check would read a page half made.
	await expect(page.getByRole('main')).not.toContainText('being read');
	if (view !== 'table') await expect(graphText(page)).toBeVisible();
}

const graphText = (page: Page) =>
	page.getByRole('region', { name: 'Graph', exact: true }).getByText(/^Graph as text: \d+ nodes/);

/** C15's graph with a parent chosen and opened, and the graph as text open. */
async function grown(page: Page): Promise<void> {
	await opened(page, at('C15'), 'Ewing Sarcoma');
	await page.getByRole('checkbox', { name: 'Mark Sarcoma in the graph', exact: true }).check();
	await page.getByRole('button', { name: 'Open its parents and children' }).click();
	await expect(graphText(page)).toHaveText('Graph as text: 7 nodes, 6 edges');
	await graphText(page).click();
	await expect(page.getByRole('button', { name: 'Malignant Neoplasm, Has children' })).toBeVisible();
}

const pages: readonly { called: string; open: (page: Page) => Promise<void> }[] = [
	{
		called: 'the start page',
		open: async (page) => {
			await opened(page, '/', 'Look up a concept of the NCI Thesaurus');
			await expect(page.getByRole('main').getByRole('listitem')).toHaveCount(3);
		}
	},
	{ called: "C15's page with everything unfolded", open: unfolded },
	{ called: 'a table of several pages, ordered and filtered', open: ordered },
	{ called: 'a table whose semantic types did not come', open: untyped },
	{ called: 'a graph with a concept chosen and opened, and its text open', open: grown },
	...(
		[
			['side', 'Side by side'],
			['graph-table', 'Graph above table'],
			['table-graph', 'Table above graph'],
			['table', 'Table only'],
			['graph', 'Graph only']
		] as const
	).map(([view, name]) => ({
		called: `a concept's page in the arrangement "${name}"`,
		open: (page: Page) => arranged(page, view, name)
	})),
	{
		called: "a retired code's page",
		open: async (page) => {
			await opened(page, at('C21'), 'Old Sarcoma');
			await expect(page.getByRole('note').getByRole('link')).toBeVisible();
		}
	},
	{
		called: 'the page of a code only the history knows',
		open: async (page) => {
			await opened(page, at('C22'), 'C22');
			await expect(page.getByRole('main')).toContainText('it was merged into');
		}
	},
	{ called: 'the page of an unknown code', open: (page) => opened(page, at('C999'), 'No concept C999') }
];

for (const { called, open } of pages) {
	test(`${called} breaks no rule of the automatic accessibility check, light or dark`, async ({ page }) => {
		const findings = async () => {
			const report = await new AxeBuilder({ page })
				.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
				.analyze();
			return report.violations;
		};
		await page.emulateMedia({ colorScheme: 'light' });
		await open(page);

		expect(await findings(), 'light').toEqual([]);
		await page.emulateMedia({ colorScheme: 'dark' });
		expect(await findings(), 'dark').toEqual([]);
	});

	test(`${called} does not scroll sideways at 320 px`, async ({ page }) => {
		await page.setViewportSize({ width: 320, height: 640 });

		await open(page);

		await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
	});
}
