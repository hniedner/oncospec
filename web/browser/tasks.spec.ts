import { expect, test } from '@playwright/test';
import { at, codeField, fakeClipboard, heading, region, tabTo } from './support';

// The design sheet's tasks that need neither table nor graph (docs/CONCEPT-PAGE.md), each by keyboard alone.

test('task 1: type a code, read what it is and that it is in use, take it along', async ({ page, browserName }) => {
	const copied = await fakeClipboard(page);
	await page.goto('/');

	await tabTo(page, browserName, codeField(page));
	await page.keyboard.type('C15');
	await page.keyboard.press('Enter');

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await expect(heading(page)).toBeFocused();
	await expect(region(page, 'Definition')).toContainText('A small round cell tumor of bone or soft tissue.');
	await expect(page.getByRole('main').getByText('In use', { exact: true })).toBeVisible();
	await tabTo(page, browserName, page.getByRole('button', { name: 'Copy code and name' }));
	await page.keyboard.press('Enter');
	await expect(page.getByRole('status').filter({ hasText: 'Copied' })).toBeVisible();
	await expect.poll(copied).toEqual(['C15 Ewing Sarcoma']);
});

test('task 2: open all paths, then a parent to see what is below it', async ({ page, browserName }) => {
	await page.goto(at('C15'));
	const paths = region(page, /^Where it stands/);
	await expect(paths).toContainText(/(?<!\d)3 paths/);

	await tabTo(page, browserName, paths.getByRole('button', { name: 'Show 1 more path' }));
	await page.keyboard.press('Enter');
	await expect(paths.getByRole('link', { name: 'Small Cell Tumor' })).toBeVisible();
	await expect(region(page, /^Parents(?! and)/).getByRole('listitem')).toHaveCount(2);
	await tabTo(page, browserName, region(page, /^Parents(?! and)/).getByRole('link', { name: /Sarcoma/ }));
	await page.keyboard.press('Enter');

	await expect(page).toHaveURL(at('C14'));
	await expect(heading(page)).toHaveText('Sarcoma');
	await expect(heading(page)).toBeFocused();
	await expect(region(page, /^Children/).getByRole('link')).toHaveText([/Ewing Sarcoma/]);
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
	await expect(page.getByRole('main').getByText('In use', { exact: true })).toBeVisible();
});

test('task 5: walk down from the top concepts without a code, and Back returns', async ({
	page,
	browserName,
	baseURL
}) => {
	const copied = await fakeClipboard(page);
	await page.goto('/');

	await tabTo(page, browserName, page.getByRole('main').getByRole('link', { name: /Disorder/ }));
	await page.keyboard.press('Enter');
	await expect(heading(page)).toHaveText('Disorder');
	await expect(heading(page)).toBeFocused();
	for (const name of ['Neoplasm', 'Neoplasm by Category', 'Malignant Neoplasm']) {
		const child = region(page, /^Children/).getByRole('link', { name: new RegExp(`^${name}( C\\d+)?$`) });
		await tabTo(page, browserName, child);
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
