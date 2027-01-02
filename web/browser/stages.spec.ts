import { expect, test, type Page } from '@playwright/test';
import { at, bodyRows, codeField, findings, heading, holding, openCode, tabTo, treeRows, word } from './support';

// The stages of a search (#203, D45). "lantern" finds two active concepts, two deprecated, three obsolete and four
// retired (tests/web_service.py), in 99.02b, which is searched by words, and in 99.01a, which is searched by meaning.

const address = (text: string, more = '', release = '99.02b') =>
	`/ncit@${release}/search?q=${encodeURIComponent(text)}${more}`;

const main = (page: Page) => page.getByRole('main');
const links = (page: Page) => bodyRows(page).getByRole('link');
const steps = (page: Page) => page.getByRole('group', { name: 'Show concepts' });
const step = (page: Page, name: string) => steps(page).getByRole('button', { name, exact: true });
const STEPS = ['Active', '+ deprecated', '+ obsolete', '+ retired'];
const asTyped = 'shown because its name is what you typed';

/** The names the API gives for the stages, in the order of its answer; without stages, all. */
async function names(page: Page, text: string, stages: string[]) {
	const query = stages.map((stage) => `&stage=${stage}`).join('');
	const answer = await page.request.get(`/terminology/ncit@99.02b/concepts:search?q=${text}&match=any${query}`);
	const { hits } = (await answer.json()) as { hits: { name: string }[] };
	return hits.map(({ name }) => name);
}

/** Exactly the chosen step is pressed. */
async function chosen(page: Page, name: string) {
	for (const one of STEPS) await expect(step(page, one)).toHaveAttribute('aria-pressed', String(one === name));
}

const deprecated = ['active', 'deprecated'];
const obsolete = [...deprecated, 'obsolete'];

test('a search starts with active concepts alone, and a line says what is left out', async ({ page }) => {
	await page.goto(address('lantern'));

	await expect(links(page)).toHaveText(await names(page, 'lantern', ['active']));
	await expect(links(page)).toHaveCount(2);
	await expect(steps(page).getByRole('button')).toHaveText(STEPS);
	await chosen(page, 'Active');
	await expect(main(page)).toContainText(
		'Left out: 2 deprecated, 3 obsolete and 4 retired concepts with at least one of the words'
	);
	await expect(page).toHaveURL(address('lantern'));
});

for (const [from, name, upto, stages, rows, told] of [
	['', '+ deprecated', '&upto=deprecated', deprecated, 4, 'Left out: 3 obsolete and 4 retired concepts'],
	['', '+ obsolete', '&upto=obsolete', obsolete, 7, 'Left out: 4 retired concepts'],
	['', '+ retired', '&upto=retired', [], 11, 'Nothing is left out.'],
	['&upto=retired', 'Active', '', ['active'], 2, 'Left out: 2 deprecated, 3 obsolete and 4 retired concepts']
] as const) {
	test(`"${name}" shows the stages up to it and writes the step into the address`, async ({ page }) => {
		await page.goto(address('lantern', from));

		await step(page, name).click();

		await expect(page).toHaveURL(address('lantern', upto));
		await chosen(page, name);
		await expect(links(page)).toHaveText(await names(page, 'lantern', [...stages]));
		await expect(links(page)).toHaveCount(rows);
		await expect(main(page)).toContainText(told);
	});
}

test('a step that is included looks unlike one that is not', async ({ page }) => {
	await page.goto(address('lantern', '&upto=obsolete'));
	const look = (name: string) =>
		step(page, name).evaluate((button) => {
			const { backgroundColor, color, borderColor, borderStyle, fontWeight } = getComputedStyle(button);
			return [backgroundColor, color, borderColor, borderStyle, fontWeight].join(' ');
		});
	await chosen(page, '+ obsolete');

	await expect.poll(async () => (await look('+ deprecated')) === (await look('+ retired'))).toBe(false);
});

test('"+ deprecated" is offered only where the search has such a concept, or the address asks for it', async ({
	page
}) => {
	await page.goto(address('shelf'));
	await expect(main(page)).toContainText('Nothing is left out.');
	await expect(step(page, '+ obsolete')).toBeVisible();
	await expect(step(page, '+ deprecated')).toHaveCount(0);

	await page.goto(address('shelf', '&upto=deprecated'));

	await chosen(page, '+ deprecated');
});

test('a step takes the place of the search in the history, so Back leaves the search', async ({ page }) => {
	await page.goto(at('C15'));
	await openCode(page, 'lantern');
	await step(page, '+ obsolete').click();
	await expect(links(page)).toHaveCount(7);
	await step(page, '+ retired').click();
	await expect(links(page)).toHaveCount(11);

	await page.goBack();

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
});

test('Back from a concept finds the step as it was left', async ({ page }) => {
	await page.goto(address('lantern'));
	await step(page, '+ retired').click();
	await links(page).filter({ hasText: 'Burnt Lantern' }).click();
	await expect(heading(page)).toHaveText('Burnt Lantern');

	await page.goBack();

	await chosen(page, '+ retired');
	await expect(links(page)).toHaveCount(11);
});

test('the step stays for the next search', async ({ page }) => {
	await page.goto(address('shelf'));
	await step(page, '+ retired').click();
	await expect(step(page, '+ retired')).toHaveAttribute('aria-pressed', 'true');

	await openCode(page, 'lantern');

	await expect(page).toHaveURL(address('lantern', '&upto=retired'));
	await chosen(page, '+ retired');
	await expect(links(page)).toHaveCount(11);
});

test('a step is chosen by keyboard, and the focus stays on its button', async ({ page, browserName }) => {
	await page.goto(address('lantern'));

	await tabTo(page, browserName, step(page, '+ retired'));
	await page.keyboard.press('Enter');

	await expect(links(page)).toHaveCount(11);
	await expect(step(page, '+ retired')).toBeFocused();
});

test('each row says its stage', async ({ page }) => {
	await page.goto(address('lantern', '&upto=retired'));

	for (const [code, stage] of [
		['C861', 'Active'],
		['C863', 'Deprecated'],
		['C865', 'Obsolete'],
		['C868', 'Retired']
	] as const) {
		const row = bodyRows(page).filter({ has: page.getByText(code, { exact: true }) });
		await expect(row.locator('th, td').nth(1)).toHaveText(stage);
	}
});

for (const [code, name, stage] of [
	['C863', 'Faded Lantern', 'Deprecated'],
	['C865', 'Stale Lantern', 'Obsolete']
] as const) {
	test(`the page of ${name} marks it "${stage}", under the title and in the hierarchy`, async ({ page }) => {
		await page.goto(at(code));

		await expect(heading(page)).toHaveText(name);
		await expect(word(page, stage).first()).toBeVisible();
		await expect(treeRows(page).filter({ hasText: 'this concept' })).toContainText(
			new RegExp(`${name}[\\s\\S]*${stage}`)
		);
	});
}

test('a left-out concept whose name is typed, letter case aside, stands above the results', async ({ page }) => {
	await page.goto('/');

	await openCode(page, 'lost LANTERN');

	await expect(main(page)).toContainText(holding('Lost Lantern', 'Retired', asTyped));
	await expect(links(page)).toHaveText(await names(page, 'lost+lantern', ['active']));
	// The first link to a lantern on the page is its own: it stands above the table.
	await expect(
		main(page)
			.getByRole('link', { name: /Lantern$/ })
			.first()
	).toHaveAccessibleName('Lost Lantern');
	await main(page).getByRole('link', { name: 'Lost Lantern' }).click();
	await expect(heading(page)).toHaveText('Lost Lantern');
});

test('with nothing among the active concepts the page says that, and the step brings what is left', async ({
	page
}) => {
	await page.goto(address('unmarked'));

	await expect(main(page)).toContainText(/Left out: 1 retired concepts? with at least one of the words/);
	await expect(main(page)).toContainText(/\b(no|none|nothing)\b[^.]*\bactive\b|\bactive\b[^.]*\b(no|none|nothing)\b/i);
	await expect(main(page)).not.toContainText('No name holds any of these words.');
	await step(page, '+ retired').click();
	await expect(links(page)).toHaveText(['Unmarked Old Tumor']);
});

test('where a number does not come, the results stay and the stages are named without numbers', async ({ page }) => {
	await page.route(
		(url) => url.searchParams.getAll('stage').join() === 'retired',
		(route) => route.abort()
	);

	await page.goto(address('lantern'));

	await expect(main(page).getByText(/^\s*Left out:/)).toHaveText(/^\s*Left out:\D*deprecated\D*obsolete\D*retired\D*$/);
	await expect(links(page)).toHaveCount(2);
});

test('a search by meaning has the steps too, and names what is left out without numbers', async ({ page }) => {
	await page.goto(address('lantern', '', '99.01a'));

	await chosen(page, 'Active');
	await expect(links(page).filter({ hasText: 'Amber Lantern' })).toHaveCount(1);
	await expect(links(page).filter({ hasText: /(Faded|Stale|Lost) Lantern/ })).toHaveCount(0);
	await expect(main(page).getByText(/^\s*Left out:/)).toHaveText(/^\s*Left out:\D*deprecated\D*obsolete\D*retired\D*$/);

	await step(page, '+ retired').click();

	await expect(page).toHaveURL(address('lantern', '&upto=retired', '99.01a'));
	await expect(links(page).filter({ hasText: 'Lost Lantern' })).toHaveCount(1);
	await expect(step(page, '+ retired')).toBeFocused();
	await expect(main(page)).toContainText('Nothing is left out.');
});

const LACKING = 'No active concept has all of these words in one name. These have some of them.';
/** The address as the page writes it, with `+` for a blank. */
const written = (q: string, more: string) => `/ncit@99.02b/search?q=${q}${more}`;
const offer = (page: Page) => page.getByRole('link', { name: /Show also those with some of the words/ });

test('a text of two words finds the concepts with both, and offers those with one of them', async ({ page }) => {
	await page.goto(address('amber lantern'));

	await expect(links(page)).toHaveText(['Amber Lantern']);
	await expect(main(page)).toContainText('1 of 1 concept with all of the words');
	await expect(main(page)).toContainText('Nothing is left out.');
	await expect(main(page)).not.toContainText(LACKING);
	await expect(offer(page)).toHaveText(/\(2 concepts\)/);

	await offer(page).click();

	await expect(page).toHaveURL(written('amber+lantern', '&words=some'));
	await expect(links(page)).toHaveCount(2);
	await expect(main(page)).toContainText('2 of 2 concepts with at least one of the words');
	await expect(main(page)).toContainText(
		'Left out: 2 deprecated, 3 obsolete and 4 retired concepts with at least one of the words'
	);
	await expect(offer(page)).toHaveCount(0);
	await page.goBack();
	await expect(links(page)).toHaveText(['Amber Lantern']);
	await expect(main(page)).toContainText('with all of the words');
});

test('the choice of some of the words stays through a step, and not for the next text', async ({ page }) => {
	await page.goto(address('amber lantern', '&words=some'));

	await step(page, '+ retired').click();

	await expect(page).toHaveURL(written('amber+lantern', '&upto=retired&words=some'));
	await expect(links(page)).toHaveCount(11);

	await openCode(page, 'stale lantern');

	await expect(page).toHaveURL(written('stale+lantern', '&upto=retired'));
});

test('where no concept at the chosen steps has all of the words, the page says so and shows some', async ({ page }) => {
	await page.goto(address('stale lantern'));

	await expect(main(page)).toContainText(LACKING);
	await expect(main(page)).toContainText('2 of 2 concepts with at least one of the words');
	await expect(links(page)).toHaveText(await names(page, 'stale+lantern', ['active']));

	await step(page, '+ obsolete').click();

	await expect(links(page)).toHaveCount(3);
	await expect(main(page)).toContainText('3 of 3 concepts with all of the words');
	await expect(main(page)).not.toContainText('These have some of them.');
	await expect(main(page)).toContainText('Nothing is left out.');
});

/** The release's concepts of the statuses, which the small test service does not hold; `C43637` stays unknown to it. */
const STATUSES: Record<string, string> = {
	C43634: 'Not to be used except in old data.',
	C43635: 'Being phased out (example: Mesenchymoma). -- 2004.',
	C43636: 'Concept is a novel one.'
};

test("the meanings of the words are read from the release's own concepts when the part is opened", async ({ page }) => {
	const reads: string[] = [];
	let away = true;
	await page.route(/\/concepts\/C4363[4-7]$/, async (route) => {
		const code = new URL(route.request().url()).pathname.slice(-6);
		reads.push(code);
		const value = STATUSES[code];
		if (away) return route.abort();
		if (!value) return route.continue();
		const definitions = [
			{ type: 'ALT_DEFINITION', value: 'Of another source.' },
			{ type: 'DEFINITION', value }
		];
		return route.fulfill({ json: { concept: { code, definitions } } });
	});
	await page.goto(address('lantern'));
	const part = main(page).getByRole('group').filter({ hasText: 'What do these words mean?' });
	await expect(links(page)).toHaveCount(2);
	expect(reads).toEqual([]);

	await part.getByText('What do these words mean?').click();

	await expect(part).toContainText('The definitions did not come.');
	away = false;
	await part.getByRole('button', { name: 'Try again' }).click();
	for (const value of Object.values(STATUSES)) await expect(part).toContainText(`“${value}”`);
	await expect(part).toContainText('This release has no definition of it.'); // C43637
	await expect(part).not.toContainText('Of another source.');
	await expect(part).toContainText("OncoSpec's reading");
	await expect(part.getByRole('link', { name: 'C43634' })).toHaveAttribute('href', at('C43634'));
});

test('at 390 px the steps and the line fit the page, without a fault of accessibility', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 900 });
	await page.goto(address('lost lantern'));
	await expect(main(page)).toContainText(asTyped);

	for (const name of STEPS) await expect(step(page, name)).toBeInViewport({ ratio: 1 });
	await expect(codeField(page)).toBeVisible();
	await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
	expect(await findings(page)).toEqual([]);
});
