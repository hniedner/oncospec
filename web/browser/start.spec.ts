import { expect, test } from '@playwright/test';
import { at, codeField, heading, holding, openCode } from './support';

const title = 'Look up a concept of the NCI Thesaurus';

test('the start page offers a code field, the releases and the top concepts with their children', async ({ page }) => {
	await page.goto('/');

	await expect(heading(page)).toHaveText(title);
	await expect(page.getByRole('main')).toContainText(/name comes later/i);
	await expect(page.getByRole('heading', { name: 'Top concepts' })).toBeVisible();
	await expect(page.getByRole('main').getByRole('listitem')).toHaveText([
		holding('Anatomy', 'C9', 'no children'),
		holding('Disorder', 'C10', '3 children'),
		holding('Retired Concept', 'C20', '2 children')
	]);
	await expect(page.getByRole('link', { name: /Disorder/ })).toHaveAttribute('href', at('C10'));
	const releases = page.getByRole('combobox', { name: 'Release' });
	await expect(releases.getByRole('option')).toHaveText(['NCIt 99.02b (current)', 'NCIt 99.01a']);
	await expect(releases.getByRole('option', { name: 'NCIt 99.02b (current)', selected: true })).toHaveCount(1);
	await expect(codeField(page)).toBeVisible();
	const footer = page.getByRole('contentinfo');
	await expect(footer).toContainText('NCI Thesaurus 99.02b (September 28, 2026), National Cancer Institute');
	await expect(footer).not.toContainText('history from');
	await expect(footer).toContainText('not a service of the National Cancer Institute');
	await expect(footer.getByRole('link', { name: 'CC BY 4.0' })).toHaveAttribute(
		'href',
		'https://creativecommons.org/licenses/by/4.0/'
	);
});

test('choosing a release on the start page shows that release, and its links keep it', async ({ page }) => {
	await page.goto('/');

	await page.getByRole('combobox', { name: 'Release' }).selectOption({ label: 'NCIt 99.01a' });

	await expect(page).toHaveURL('/ncit@99.01a');
	await expect(page.getByRole('main').getByRole('listitem').filter({ hasText: 'C10' })).toContainText('1 child');
	await expect(page.getByRole('link', { name: /Disorder/ })).toHaveAttribute('href', at('C10', '99.01a'));
	await expect(page.getByRole('contentinfo')).toContainText('NCI Thesaurus 99.01a');
});

test('a code is trimmed, set in capitals and opened in the release of the page', async ({ page }) => {
	await page.goto('/ncit@99.01a');

	await openCode(page, '  c15 ');

	await expect(page).toHaveURL(at('C15', '99.01a'));
	await expect(heading(page)).toHaveText('Ewing Sarcoma');
});

test('a code of ten characters is a code', async ({ page }) => {
	await page.goto('/');

	await openCode(page, 'C123456789');

	await expect(page).toHaveURL(at('C123456789'));
	await expect(heading(page)).toHaveText('No concept C123456789');
});

for (const text of ['x1', 'C0123', 'C1234567890']) {
	test(`"${text}" is no code: the page stays and says what a code looks like`, async ({ page }) => {
		await page.goto('/');

		await openCode(page, text);

		await expect(page.getByRole('alert')).toContainText('C4817');
		await expect(page).toHaveURL('/');
		await expect(heading(page)).toHaveText(title);
	});
}
