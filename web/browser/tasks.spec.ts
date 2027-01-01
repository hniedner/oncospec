import { expect, test } from '@playwright/test';
import {
	arrowTo,
	at,
	bodyRows,
	codeField,
	fakeClipboard,
	filterField,
	heading,
	region,
	table,
	tabTo,
	tabToTreeRow,
	treeRow,
	treeRows,
	word
} from './support';

// The design sheet's tasks (docs/CONCEPT-PAGE.md), each by keyboard alone; task 2 without the graph and with it.

test('task 1: type a code, read what it is and that it is in use, take it along', async ({ page, browserName }) => {
	const copied = await fakeClipboard(page);
	await page.goto('/');

	await tabTo(page, browserName, codeField(page));
	await page.keyboard.type('C15');
	await page.keyboard.press('Enter');

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await expect(heading(page)).toBeFocused();
	await expect(region(page, 'Definition')).toContainText('A small round cell tumor of bone or soft tissue.');
	await expect(word(page, 'Active')).toBeVisible();
	await tabTo(page, browserName, page.getByRole('button', { name: 'Copy code and name' }));
	await page.keyboard.press('Enter');
	await expect(page.getByRole('status').filter({ hasText: 'Copied' })).toBeVisible();
	await expect.poll(copied).toEqual(['C15 Ewing Sarcoma']);
});

test('task 2: open all paths, then a parent to see what is below it', async ({ page, browserName }) => {
	await page.goto(at('C15'));
	await expect(region(page, /^Hierarchy/)).toContainText(/(?<!\d)3 paths/);
	await expect(treeRows(page).filter({ hasText: 'this concept' })).toHaveCount(3);

	await tabToTreeRow(page, browserName, treeRows(page).filter({ hasText: 'this concept' }).first());
	await page.keyboard.press('ArrowUp');
	await expect(treeRow(page, 'Sarcoma').first()).toBeFocused();
	await page.keyboard.press('Enter');

	await expect(page).toHaveURL(at('C14'));
	await expect(heading(page)).toHaveText('Sarcoma');
	await expect(heading(page)).toBeFocused();
	const place = treeRows(page).filter({ hasText: 'this concept' }).first();
	await tabToTreeRow(page, browserName, place);
	await page.keyboard.press('ArrowRight');
	await expect(treeRow(page, 'Ewing Sarcoma')).toBeVisible();
});

test('task 2 in the graph: open all paths, then a parent to see what shares it', async ({ page, browserName }) => {
	await page.goto(at('C400'));
	await expect(region(page, /^Hierarchy/)).toContainText(/(?<!\d)2 paths/);
	const graph = page.getByRole('region', { name: 'Graph', exact: true });
	const summary = graph.getByText(/^Graph as text: /);
	await expect(summary).toHaveText('Graph as text: 43 nodes, 42 edges');
	await expect(bodyRows(page).filter({ hasText: 'Parent' })).toHaveCount(2);

	await tabTo(page, browserName, page.getByRole('button', { name: 'Skip the table' }));
	await page.keyboard.press('Enter');
	const node = graph.getByRole('application').getByRole('button');
	await tabTo(page, browserName, node);
	await expect(node).toHaveAccessibleName('Large Family, This concept');
	// The two parents stand above. Which of them is the nearer one depends on the fonts of the machine.
	await arrowTo(page, node, 'Soft Tissue Neoplasm, Parent', ['ArrowUp', 'ArrowRight', 'ArrowLeft']);
	await page.keyboard.press('Enter');

	await expect(summary).toHaveText('Graph as text: 44 nodes, 44 edges');
	await expect(node).toBeFocused();
	await tabTo(page, browserName, summary);
	await page.keyboard.press('Enter');
	await expect(graph.getByRole('button', { name: 'Sarcoma, Has children', exact: true })).toBeVisible();
});

test('task 3: filter the children, open the one found, filter again', async ({ page, browserName }) => {
	await page.goto(at('C300'));

	await tabTo(page, browserName, filterField(page));
	await page.keyboard.type('recurrent');
	await expect(bodyRows(page)).toHaveCount(1);
	await tabTo(page, browserName, table(page).getByRole('link', { name: 'Recurrent Listed Sarcoma' }));
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(at('C301'));
	await expect(heading(page)).toBeFocused();
	await expect(filterField(page)).toHaveValue('');
	await tabTo(page, browserName, filterField(page));
	await page.keyboard.type('tissue recurrent');

	await expect(bodyRows(page)).toHaveText([/Recurrent Soft Tissue Listed Sarcoma[\s\S]*C302/]);
});

test('task 4: type a retired code, read the notice, follow its link to the concept in use', async ({
	page,
	browserName
}) => {
	await page.goto('/');

	await tabTo(page, browserName, codeField(page));
	await page.keyboard.type('C21');
	await page.keyboard.press('Enter');
	await expect(heading(page)).toHaveText('Old Sarcoma');
	await expect(page.getByRole('note')).toContainText('On 2026-08-31 it was merged into');
	await tabTo(page, browserName, page.getByRole('note').getByRole('link'));
	await page.keyboard.press('Enter');

	await expect(page).toHaveURL(at('C14'));
	await expect(heading(page)).toHaveText('Sarcoma');
	await expect(heading(page)).toBeFocused();
	await expect(word(page, 'Active')).toBeVisible();
});

test('task 5: walk down from the top concepts without a code, and Back returns', async ({
	page,
	browserName,
	baseURL
}) => {
	const copied = await fakeClipboard(page);
	await page.goto('/');

	const top = page.getByRole('tree', { name: 'Browse all concepts' });
	await tabTo(page, browserName, top.locator('a').filter({ hasText: 'Anatomy' }));
	await page.keyboard.press('ArrowDown');
	await expect(top.getByRole('treeitem', { name: /Disorder/ })).toBeFocused();
	await page.keyboard.press('Enter');
	await expect(heading(page)).toHaveText('Disorder');
	await expect(heading(page)).toBeFocused();
	// The name wanted is the first child each time: Right opens the concept, Right again goes to that child.
	for (const name of ['Neoplasm', 'Neoplasm by Category', 'Malignant Neoplasm']) {
		const place = treeRows(page).filter({ hasText: 'this concept' });
		await tabToTreeRow(page, browserName, place);
		await page.keyboard.press('ArrowRight');
		await expect(treeRow(page, name)).toBeVisible();
		await page.keyboard.press('ArrowRight');
		await expect(treeRow(page, name)).toBeFocused();
		await page.keyboard.press('Enter');
		await expect(heading(page)).toHaveText(name);
		await expect(heading(page)).toBeFocused();
	}
	await tabTo(page, browserName, page.getByRole('button', { name: 'Copy link' }));
	await page.keyboard.press('Enter');
	await expect.poll(copied).toEqual([`${String(baseURL)}${at('C13')}`]);

	await page.goBack();
	await expect(page).toHaveURL(at('C12'));
	await expect(heading(page)).toHaveText('Neoplasm by Category');
});
