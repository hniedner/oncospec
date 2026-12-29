import { expect, test } from '@playwright/test';
import { at, codeField, heading, holding, openCode } from './support';

const title = 'Look up a concept of the NCI Thesaurus';

test('the start page offers a code field, the releases and the top concepts with their children', async ({ page }) => {
	await page.goto('/');

	await expect(heading(page)).toHaveText(title);
	await expect(page.getByRole('main')).toContainText('Type a name or a code above, or walk down from the top.');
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
	await expect(page).toHaveURL('/'); // a choice by keyboard passes over others: only the button moves
	await page.getByRole('button', { name: 'Change' }).click();

	await expect(page).toHaveURL('/ncit@99.01a');
	await expect(page.getByRole('main').getByRole('listitem').filter({ hasText: 'C10' })).toContainText('1 child');
	await expect(page.getByRole('link', { name: /Disorder/ })).toHaveAttribute('href', at('C10', '99.01a'));
	await expect(page.getByRole('contentinfo')).toContainText('NCI Thesaurus 99.01a');
});

test('a tab that stays open follows the service to another current release with its next move', async ({ page }) => {
	await page.goto(at('C15'));
	const chosen = (name: string) => page.getByRole('option', { name, exact: true, selected: true });
	await expect(chosen('NCIt 99.02b (current)')).toHaveCount(1);
	await page.route('/platform/states', async (route) => {
		const answer = await route.fetch();
		const body = (await answer.json()) as { states: { current: boolean }[] };
		for (const state of body.states) state.current = !state.current;
		await route.fulfill({ response: answer, json: body });
	});

	await page.getByRole('main').getByRole('table').getByRole('link', { name: 'Sarcoma', exact: true }).click();
	await expect(page).toHaveURL(at('C14'));
	await expect(chosen('NCIt 99.02b')).toHaveCount(1);
	await page.getByRole('link', { name: 'OncoSpec', exact: true }).click();

	await expect(chosen('NCIt 99.01a (current)')).toHaveCount(1);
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

test('what is no code stays on the page, which says what a code looks like until the reader moves on', async ({
	page
}) => {
	await page.goto('/');

	await openCode(page, 'x1');

	await expect(page.getByRole('alert')).toContainText('C4817');
	await expect(codeField(page)).toHaveAttribute('aria-invalid', 'true');
	await expect(page).toHaveURL('/');
	await page.getByRole('link', { name: 'Disorder' }).click();
	await expect(heading(page)).toHaveText('Disorder');
	await expect(page.getByRole('alert')).toBeEmpty();
	await expect(codeField(page)).toHaveAttribute('aria-invalid', 'false');
	await expect(codeField(page)).toHaveValue('');
});

test('without a current release the start page is that of the latest one', async ({ page }) => {
	await page.route('/platform/states', async (route) => {
		const answer = await route.fetch();
		const { states } = (await answer.json()) as { states: object[] };
		await route.fulfill({ response: answer, json: { states: states.map((state) => ({ ...state, current: false })) } });
	});

	await page.goto('/');

	await expect(page).toHaveURL('/ncit@99.02b');
	await expect(heading(page)).toHaveText(title);
});
