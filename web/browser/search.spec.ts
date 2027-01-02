import { gzipSync } from 'node:zlib';
import { expect, test, type APIRequestContext, type Page, type Request } from '@playwright/test';
import {
	at,
	bodyRows,
	codeField,
	complaints,
	findings,
	heading,
	hold,
	holding,
	openCode,
	table,
	twoFrames
} from './support';

// The search page (#42), over the current release of tests/web_service.py, the only one with a search index.
// "shelf" finds the 43 concepts C901 to C943; "kin" finds 1,005.

const searches = /concepts(:|%3A)search\?/;
const nextHits = /concepts(:|%3A)search\?.*cursor=/;
const batch = /concepts(:|%3A)batchGet/;

const wholeWords = 'Words are compared as NCIt writes them: “neoplasm” does not find “neoplasms”.';
const noIndex = 'The names of this release cannot be searched: the service has no search index of this release open.';

/** Types into the header's field, which takes names and codes, and presses "Find". */
const find = openCode;

const main = (page: Page) => page.getByRole('main');
const links = (page: Page) => bodyRows(page).getByRole('link');
const more = (page: Page, count: number) =>
	page.getByRole('button', { name: `Show ${String(count)} more`, exact: true });
const anyMore = (page: Page) => page.getByRole('button', { name: /^Show \d+ more$/ });

const address = (text: string, release = '99.02b') => `/ncit@${release}/search?q=${encodeURIComponent(text)}`;

/** The address of a search, however its text is written there. */
const searched =
	(text: string, release = '99.02b') =>
	(url: URL) =>
		url.pathname === `/ncit@${release}/search` && url.searchParams.get('q') === text;

/** A row's four cells. A cell has no name of its own: its place among them is its column. */
const cells = (page: Page, code: string) =>
	bodyRows(page)
		.filter({ has: page.getByText(code, { exact: true }) })
		.locator('th, td');

/** The links the table's rows hold, in their order. */
const targets = (page: Page) => () =>
	links(page).evaluateAll((found) => found.map((link) => link.getAttribute('href')));

/** Every code the API finds for the text, in the order of its answers. */
async function answered(request: APIRequestContext, text: string): Promise<string[]> {
	const codes: string[] = [];
	let next: string | null = `/terminology/ncit@99.02b/concepts:search?q=${text}&match=any&stage=active`;
	while (next) {
		const answer = await request.get(next);
		const body = (await answer.json()) as { hits: { code: string }[]; next: string | null };
		codes.push(...body.hits.map((hit) => hit.code));
		next = body.next;
	}
	return codes;
}

/** The batch reads the page asks for, from now on. */
function batches(page: Page): string[] {
	const asked: string[] = [];
	page.on('request', (sent: Request) => {
		if (batch.test(sent.url())) asked.push(sent.url());
	});
	return asked;
}

const scrolled = (page: Page) => () => page.evaluate(() => window.scrollY);

// The header's field

for (const release of ['99.02b', '99.01a']) {
	test(`a text is searched in the release of the header, ${release}, without the blanks at its ends`, async ({
		page
	}) => {
		await page.goto(release === '99.02b' ? '/' : `/ncit@${release}`);

		await find(page, '  shelf item  ');

		await expect(page).toHaveURL(searched('shelf item', release));
		await expect(heading(page)).toHaveText('Search for “shelf item”');
	});
}

for (const [called, text] of [
	['nothing', ''],
	['blanks', '   ']
] as const) {
	test(`${called} in the field goes nowhere and asks for a name or a code`, async ({ page }) => {
		await page.goto('/');

		await find(page, text);

		await expect(page.getByRole('alert')).toHaveText('Type a name or a code.');
		await expect(page).toHaveURL('/');
	});
}

test('an empty field is refused anew at a second try', async ({ page }) => {
	await page.goto('/');
	await find(page, '');
	await expect(page.getByRole('alert')).toHaveText('Type a name or a code.');
	// A screen reader tells an alert that changes: what it holds from now on is noted.
	await page.getByRole('alert').evaluate((alert) => {
		const told: string[] = [];
		new MutationObserver(() => told.push(alert.textContent)).observe(alert, {
			childList: true,
			characterData: true,
			subtree: true
		});
		Object.assign(window, { told });
	});

	await page.getByRole('button', { name: 'Find', exact: true }).click();

	await expect
		.poll(() => page.evaluate(() => (window as unknown as { told: string[] }).told.at(-1)))
		.toBe('Type a name or a code.');
});

test('the field holds the text searched for on the search page, and is empty after a move from it', async ({
	page
}) => {
	await page.goto(address('shelf'));
	await expect(codeField(page)).toHaveValue('shelf');

	await links(page).first().click();

	await expect(heading(page)).toHaveText(/^Shelf Item \d\d$/);
	await expect(codeField(page)).toHaveValue('');
});

test('the field takes no more than 200 characters', async ({ page }) => {
	await page.goto('/');

	await codeField(page).fill('a'.repeat(201));

	await expect(codeField(page)).toHaveValue('a'.repeat(200));
});

// Codes and names

for (const [called, text, code, name] of [
	['a code in small letters', 'c15', 'C15', 'Ewing Sarcoma'],
	['a code with its name, as the page copies it', 'C15 Ewing Sarcoma', 'C15', 'Ewing Sarcoma'],
	['a code that only the history knows', 'C22', 'C22', 'C22']
] as const) {
	test(`${called} opens its concept, and Back returns to the page before`, async ({ page }) => {
		await page.goto('/');

		await find(page, text);

		await expect(heading(page)).toHaveText(name);
		await expect(page).toHaveURL(at(code));
		await page.goBack();
		await expect(page).toHaveURL('/');
	});
}

for (const [text, name] of [
	['C3', 'C3'],
	['C1 Esterase Inhibitor', 'C1 Esterase Inhibitor']
] as const) {
	test(`"${text}" begins like a code the release does not know, and is searched as a name`, async ({ page }) => {
		await page.goto('/');

		await find(page, text);

		await expect(page).toHaveURL(searched(text));
		await expect(links(page).first()).toHaveText(name);
	});
}

test('a code that neither the release nor its history knows is searched', async ({ page }) => {
	await page.goto('/');

	await find(page, 'C999');

	await expect(page).toHaveURL(searched('C999'));
	await expect(main(page)).toContainText('No name holds any of these words.');
});

for (const [called, query, target] of [
	['a code of the release', 'q=C15', at('C15')],
	['a code with its name', 'q=c15%20Ewing%20Sarcoma', at('C15')],
	['a code that only the history knows', 'q=C22', at('C22')],
	['a code, from an old address with an arrangement', 'q=C15&view=table', at('C15')]
] as const) {
	test(`a search's address with ${called} ends at the concept, and Back leaves it`, async ({ page }) => {
		await page.goto('/');

		await page.goto(`/ncit@99.02b/search?${query}`);

		await expect(page).toHaveURL(target);
		await page.goBack();
		await expect(page).toHaveURL('/');
	});
}

test("a search's address with a name that begins like a code stays a search", async ({ page }) => {
	await page.goto(address('C3'));

	await expect(links(page).first()).toHaveText('C3');
	await expect(page).toHaveURL(searched('C3'));
});

test('a code with words after it opens its concept only where they are its name', async ({ page }) => {
	await page.goto('/');
	await find(page, 'C15 Antigen');
	await expect(page).toHaveURL(searched('C15 Antigen'));
	await expect(heading(page)).toHaveText('Search for “C15 Antigen”');

	await find(page, 'c15  ewing sarcoma');

	await expect(page).toHaveURL(at('C15'));
});

test('a tab in a pasted text is a blank', async ({ page }) => {
	await page.goto('/');

	await find(page, 'shelf\titem');

	await expect(page).toHaveURL(searched('shelf item'));
	await expect(bodyRows(page)).toHaveCount(20);
});

// The page

test('a search is headed by its text, names it in the title and says how it matches', async ({ page }) => {
	await page.goto(address('shelf'));

	await expect(heading(page)).toHaveText('Search for “shelf”');
	await expect(page).toHaveTitle(/^Search for “shelf”/);
	await expect(main(page)).toContainText(
		"Concepts with any of these words in one of their names, best match first in OncoSpec's order, not NCIt's."
	);
	await expect(main(page).getByText(wholeWords)).toBeHidden();
	await main(page).getByText('How is this ordered?').click();
	await expect(main(page).getByText(wholeWords)).toBeVisible();
});

test('the page says how typed words are read: "IL-2" as "IL" and "2"', async ({ page }) => {
	await page.goto(address('IL-2'));
	const said = main(page).getByText(
		'Letter case and accents make no difference, and signs separate words, so “IL-2” is searched as “IL” and “2”.'
	);
	await expect(said).toBeHidden();

	await main(page).getByText('How is this ordered?').click();

	await expect(said).toBeVisible();
});

test('the table holds the first 20 concepts in the order of the answer, without sorting or filter', async ({
	page,
	request
}) => {
	const codes = await answered(request, 'kin');

	await page.goto(address('kin'));

	await expect(table(page).getByRole('columnheader')).toHaveText(['Concept', 'Status', 'Semantic type', 'Children']);
	await expect(bodyRows(page)).toHaveCount(20);
	await expect.poll(targets(page)).toEqual(codes.slice(0, 20).map((code) => at(code)));
	await expect(table(page).getByRole('button')).toHaveCount(0);
	await expect(main(page).getByRole('searchbox')).toHaveCount(0);
});

for (const [text, code, name, status, types, children] of [
	['ewing', 'C15', 'Ewing Sarcoma', 'Active', 'Neoplastic Process', '2 children'],
	['ewing', 'C18', 'Bone Ewing Sarcoma', 'Active', 'Neoplastic Process', 'no children'],
	['sarcoma', 'C14', 'Sarcoma', 'Active', 'Neoplastic Process', '1 child'],
	['case', 'C4004', 'Retired Case', 'Retired', 'Neoplastic Process', 'no children'],
	['case', 'C4002', 'Typeless Case', 'Active', 'none', 'no children'],
	['member 005', 'C4005', 'Member 005', 'Active', 'Finding, Neoplastic Process', 'no children']
] as const) {
	test(`the row of ${name} says its name, code, status "${status}", types and ${children}`, async ({ page }) => {
		await page.goto(`${address(text)}&upto=retired`);

		await expect(cells(page, code)).toHaveText([holding(name, code), status, types, children]);
		await expect(table(page).getByRole('link', { name, exact: true })).toHaveAttribute('href', at(code));
	});
}

test('a concept found by a synonym says so, and one found by its preferred name does not', async ({ page }) => {
	await page.goto(address('tumor'));

	await expect(cells(page, 'C15').first()).toContainText('found by another of its names');
	await expect(cells(page, 'C17').first()).toContainText('Small Cell Tumor');
	await expect(cells(page, 'C17').first()).not.toContainText('found by another of its names');
});

test('a concept without a name shows its code as the link', async ({ page }) => {
	await page.goto(address('wonder'));

	await expect(links(page)).toHaveText(['C852']);
	await expect(links(page)).toHaveAttribute('href', at('C852'));
});

for (const [called, text] of [
	["a release's name", 'bold'],
	['the text searched for', '<img src=x onerror="document.documentElement.dataset.ran=1">']
] as const) {
	test(`${called} that looks like page code is shown as text`, async ({ page }) => {
		await page.goto(address(text));

		await expect(heading(page)).toHaveText(`Search for “${text}”`);
		await expect(
			table(page)
				.getByRole('link', { name: /<b>bold<\/b>|src=x/ })
				.first()
		).toBeVisible();
		// Elements made of the text have no role a reader could ask for, so they are looked for by their tag.
		await expect(page.locator('img[src="x"]')).toHaveCount(0);
		await expect(page.locator('html')).not.toHaveAttribute('data-ran');
	});
}

test('the rows that are added say their semantic types too, with no batch read', async ({ page, request }) => {
	const codes = await answered(request, 'shelf');
	const asked = batches(page);
	await page.goto(address('shelf'));
	await expect(cells(page, codes[0] ?? '').nth(2)).toHaveText(/Neoplastic|Factor/);

	await more(page, 20).click();
	await more(page, 3).click();

	await expect(bodyRows(page)).toHaveCount(43);
	await expect(cells(page, codes[42] ?? '').nth(2)).toHaveText(/Neoplastic|Factor/);
	await twoFrames(page);
	await expect.poll(() => asked).toEqual([]);
});

// More rows

test('"Show 20 more" and then the rest add their rows at the end, and the last page has no button', async ({
	page,
	request
}) => {
	const codes = await answered(request, 'shelf');
	await page.goto(address('shelf'));
	await expect(main(page)).toContainText('20 of 43 concepts with at least one of the words');

	await more(page, 20).click();

	await expect(bodyRows(page)).toHaveCount(40);
	await expect(main(page)).toContainText('40 of 43 concepts with at least one of the words');
	await more(page, 3).click();
	await expect(bodyRows(page)).toHaveCount(43);
	await expect.poll(targets(page)).toEqual(codes.map((code) => at(code)));
	await expect(anyMore(page)).toHaveCount(0);
});

test('a number of concepts above a thousand is written with a comma', async ({ page }) => {
	await page.goto(address('kin'));

	await expect(main(page)).toContainText('20 of 1,005 concepts with at least one of the words');
});

test('the reader who asked for more stands at the first new row, and what came is told', async ({ page }) => {
	await page.goto(address('shelf'));

	await more(page, 20).press('Enter');

	await expect(bodyRows(page)).toHaveCount(40);
	await expect
		.poll(() =>
			bodyRows(page)
				.nth(20)
				.evaluate((row) => row.contains(document.activeElement))
		)
		.toBe(true);
	// The table's own live count, which has no role.
	await expect(
		main(page).locator('[aria-live]').filter({ hasText: '40 of 43 concepts are in the table.' })
	).toHaveCount(1);
});

test('more rows that do not come are said to have failed, and a new press adds each of them once', async ({
	page,
	request
}) => {
	const codes = await answered(request, 'shelf');
	await page.route(nextHits, (route) => route.abort());
	await page.goto(address('shelf'));

	await more(page, 20).click();

	const said = main(page).getByRole('alert').or(main(page).getByRole('status'));
	await expect(said.filter({ hasText: /not|fail/i })).not.toHaveCount(0);
	await expect(bodyRows(page)).toHaveCount(20);
	await page.unroute(nextHits);
	await more(page, 20).click();
	await expect.poll(targets(page)).toEqual(codes.slice(0, 40).map((code) => at(code)));
});

test('rows that come late do not take the focus from who types meanwhile', async ({ page }) => {
	await page.goto(address('shelf'));
	const late = await hold(page, nextHits);
	await more(page, 20).click();
	await expect.poll(() => late.waiting.length).toBeGreaterThan(0);
	await codeField(page).fill('mel');

	await late.release();
	await expect(bodyRows(page)).toHaveCount(40);
	await page.keyboard.type('anoma');

	await expect(codeField(page)).toHaveValue('melanoma');
});

test('where the index was made anew meanwhile, the page says so and searches again', async ({ page }) => {
	await page.route(nextHits, (route) =>
		route.fulfill({
			status: 400,
			contentType: 'application/problem+json',
			body: JSON.stringify({ type: '/problems/invalid-request', title: 'Invalid request', status: 400 })
		})
	);
	await page.goto(address('shelf'));
	await more(page, 20).click();
	await expect(main(page).getByRole('alert')).toHaveText(
		'These results cannot be read on: the search has changed since it was made.'
	);

	await page.unroute(nextHits);
	await page.getByRole('button', { name: 'Search again' }).click();

	await expect(main(page).getByRole('alert')).toHaveCount(0);
	await more(page, 20).click();
	await expect(bodyRows(page)).toHaveCount(40);
});

// Back, another text, another release

test('Back to a search asks nothing again, also where its text begins like a code', async ({ page }) => {
	await page.goto(address('C3'));
	await links(page).first().click();
	await expect(page).toHaveURL(/\/concepts\/C850$/);
	await page.route(/\/terminology\//, (route) => route.abort());

	await page.goBack();

	await expect(heading(page)).toHaveText('Search for “C3”');
	await expect(links(page).first()).toHaveText('C3');
});

test('the same text searched anew from another page begins with 20 rows', async ({ page }) => {
	await page.goto(address('shelf'));
	await more(page, 20).click();
	await expect(bodyRows(page)).toHaveCount(40);
	await page.getByRole('link', { name: 'OncoSpec', exact: true }).click();
	await expect(heading(page)).not.toHaveText(/^Search/);

	await find(page, 'shelf');

	await expect(heading(page)).toHaveText('Search for “shelf”');
	await expect(bodyRows(page)).toHaveCount(20);
});

test('Back from a concept shows the rows as they were, also the added ones, at the same place', async ({ page }) => {
	await page.goto(address('shelf'));
	await more(page, 20).click();
	await expect(bodyRows(page)).toHaveCount(40);
	const chosen = links(page).nth(34);
	await chosen.scrollIntoViewIfNeeded();
	await expect.poll(scrolled(page)).toBeGreaterThan(0);
	const left = await scrolled(page)();
	const before = await targets(page)();
	await chosen.click();
	await expect(heading(page)).toHaveText(/^Shelf Item \d\d$/);

	await page.goBack();

	await expect(bodyRows(page)).toHaveCount(40);
	await expect.poll(targets(page)).toEqual(before);
	await expect.poll(scrolled(page)).toBe(left);
});

test('after a second search, Back twice shows the first with its added rows, at the same place', async ({ page }) => {
	await page.goto(address('shelf'));
	await more(page, 20).click();
	await expect(bodyRows(page)).toHaveCount(40);
	const chosen = links(page).nth(34);
	await chosen.scrollIntoViewIfNeeded();
	await expect.poll(scrolled(page)).toBeGreaterThan(0);
	const left = await scrolled(page)();
	const before = await targets(page)();
	await chosen.click();
	await expect(heading(page)).toHaveText(/^Shelf Item \d\d$/);
	const concept = page.url();
	await find(page, 'kin');
	await expect(heading(page)).toHaveText('Search for “kin”');
	await expect(bodyRows(page)).toHaveCount(20);
	await page.goBack();
	await expect(page).toHaveURL(concept);
	await expect(heading(page)).toHaveText(/^Shelf Item \d\d$/);

	await page.goBack();

	await expect(heading(page)).toHaveText('Search for “shelf”');
	await expect(bodyRows(page)).toHaveCount(40);
	await expect.poll(targets(page)).toEqual(before);
	await expect.poll(scrolled(page)).toBe(left);
});

test('another text searched from the search page replaces the results, and the heading has the focus', async ({
	page
}) => {
	await page.goto(address('shelf'));
	await expect(bodyRows(page)).toHaveCount(20);

	await find(page, 'ewing');

	await expect(page).toHaveURL(searched('ewing'));
	await expect(heading(page)).toHaveText('Search for “ewing”');
	await expect(heading(page)).toBeFocused();
	await expect(cells(page, 'C15').first()).toContainText('Ewing Sarcoma');
	await expect(table(page)).not.toContainText('Shelf Item');
});

test('an old search that is answered late does not show under a new text', async ({ page }) => {
	await page.goto(address('ewing'));
	await expect(links(page).first()).toBeVisible();
	const old = await hold(page, /concepts(:|%3A)search\?q=kin/);
	await find(page, 'kin');
	await expect.poll(() => old.waiting.length).toBeGreaterThan(0);
	await find(page, 'shelf');
	await expect(heading(page)).toHaveText('Search for “shelf”');
	await expect(bodyRows(page)).toHaveCount(20);

	await old.release();
	await twoFrames(page);

	await expect(heading(page)).toHaveText('Search for “shelf”');
	await expect(table(page)).not.toContainText('Kin ');
	await expect(page).toHaveURL(searched('shelf'));
});

test('more rows of an old search that come late are not added under a new text', async ({ page }) => {
	await page.goto(address('kin'));
	const old = await hold(page, nextHits);
	await more(page, 20).click();
	await expect.poll(() => old.waiting.length).toBeGreaterThan(0);
	await find(page, 'shelf');
	await expect(heading(page)).toHaveText('Search for “shelf”');
	await expect(bodyRows(page)).toHaveCount(20);

	await old.release();
	await twoFrames(page);

	await expect(bodyRows(page)).toHaveCount(20);
	await expect(table(page)).not.toContainText('Kin ');
});

test('another release chosen on the search page searches the same text there', async ({ page }) => {
	await page.goto(address('shelf', '99.01a'));

	await page.getByRole('combobox', { name: 'Release' }).selectOption({ label: 'NCIt 99.02b (current)' });
	await page.getByRole('button', { name: 'Change' }).click();

	await expect(page).toHaveURL(searched('shelf'));
	await expect(bodyRows(page)).toHaveCount(20);
});

// No results, and what goes wrong

test('a text that finds nothing is answered in words, without a table', async ({ page }) => {
	await page.goto(address('zzqx'));

	await expect(main(page)).toContainText('No name holds any of these words.');
	await expect(main(page)).toContainText(wholeWords);
	await expect(table(page)).toHaveCount(0);
	await expect(anyMore(page)).toHaveCount(0);
});

test('a release without an index of its names says so, and a code still opens its concept', async ({ page }) => {
	await page.goto(`${address('sarcoma', '99.01a')}&meaning=off`);
	await expect(main(page)).toContainText(noIndex);
	await expect(table(page)).toHaveCount(0);

	await find(page, 'C15');

	await expect(page).toHaveURL(at('C15', '99.01a'));
	await expect(heading(page)).toHaveText('Ewing Sarcoma');
});

for (const [called, open] of [
	[
		'65 words typed into the field',
		async (page: Page) => {
			await page.goto('/');
			await find(page, 'a '.repeat(65));
		}
	],
	[
		'201 characters in the address',
		async (page: Page) => {
			await page.goto(address('a'.repeat(201)));
		}
	],
	[
		'a control character in the address',
		async (page: Page) => {
			await page.goto(address('shelf\u0001'));
		}
	]
] as const) {
	test(`${called} are refused in words`, async ({ page }) => {
		await open(page);

		await expect(main(page)).toContainText(
			'This text cannot be searched: at most 200 characters and 64 words, and no control'
		);
		await expect(table(page)).toHaveCount(0);
	});
}

const problem = (type: string) => ({
	status: 503,
	contentType: 'application/problem+json',
	body: JSON.stringify({ type, title: 'Unavailable', status: 503 })
});

for (const [called, answer] of [
	['the search is unavailable', problem('/problems/search-unavailable')],
	['the store is unavailable', problem('/problems/store-unavailable')],
	['no answer comes', undefined]
] as const) {
	test(`where ${called}, the service is said to be away, and "Try again" searches anew`, async ({ page }) => {
		await page.route(searches, (route) => (answer ? route.fulfill(answer) : route.abort()));
		await page.goto(address('shelf'));
		await expect(heading(page)).toHaveText('The service does not answer just now');
		await expect(codeField(page)).toHaveValue('shelf');
		await expect(main(page)).not.toContainText('does not know');

		await page.unroute(searches);
		await page.getByRole('button', { name: 'Try again' }).click();

		await expect(heading(page)).toHaveText('Search for “shelf”');
		await expect(bodyRows(page)).toHaveCount(20);
	});
}

test('the search page without a text says what the field takes', async ({ page }) => {
	await page.goto('/ncit@99.02b/search');

	await expect(heading(page)).toHaveText('Find a concept');
	await expect(main(page)).toContainText(holding('name', 'code'));
	await expect(table(page)).toHaveCount(0);
});

test('parts of the address that the search page does not know are named, and "view" is known', async ({ page }) => {
	await page.goto(`${address('shelf')}&colour=blue&view=table`);

	await expect(bodyRows(page)).toHaveCount(20);
	await expect(main(page)).toContainText('shows itself without them: colour.');
});

test('the API requests of a search are listed, also that for more rows', async ({ page }) => {
	await page.goto(address('shelf'));
	await more(page, 20).click();
	await expect(bodyRows(page)).toHaveCount(40);

	await page.getByText('Show the API requests').click();

	const asked = page.getByRole('listitem').filter({ hasText: '/terminology/ncit@99.02b/concepts' });
	await expect(asked.filter({ hasText: /concepts:search\?q=shelf&match=any&stage=active(?!&cursor)/ })).toHaveCount(1);
	await expect(asked.filter({ hasText: /concepts:search\?q=shelf&match=any.*cursor=/ })).toHaveCount(1);
	await expect(asked.filter({ hasText: 'concepts:batchGet' })).toHaveCount(0);
});

test('the requests that asked whether a text is a code are shown too', async ({ page }) => {
	await page.goto(address('C3'));
	await expect(links(page).first()).toBeVisible();

	await page.getByText('Show the API requests').click();

	for (const path of ['/concepts/C3', '/concepts/C3/history']) {
		await expect(page.getByRole('link', { name: `GET /terminology/ncit@99.02b${path}`, exact: true })).toBeVisible();
	}
});

// Everywhere

for (const [called, text, release, told] of [
	['with results', 'shelf', '99.02b', '20 of 43 concepts'],
	['that found nothing', 'zzqx', '99.02b', 'No name holds any of these words.'],
	['of a release without an index of its names', 'shelf', '99.01a', noIndex]
] as const) {
	for (const width of [1280, 390]) {
		test(`a search page ${called}, ${String(width)} px wide, passes the accessibility check, light and dark`, async ({
			page
		}) => {
			await page.setViewportSize({ width, height: 800 });
			await page.emulateMedia({ colorScheme: 'light' });
			await page.goto(`${address(text, release)}&meaning=off`);
			await expect(main(page)).toContainText(told);

			expect(await findings(page), 'light').toEqual([]);
			await page.emulateMedia({ colorScheme: 'dark' });
			expect(await findings(page), 'dark').toEqual([]);
		});
	}
}

test('at 390 px the table scrolls sideways in its own box, and the page does not', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 800 });

	await page.goto(address('shelf item 01'));

	await expect(cells(page, 'C901').nth(2)).toContainText('Pharmacologic Substance');
	await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
	await expect
		.poll(() =>
			table(page).evaluate((element) => {
				for (let box = element.parentElement; box && box !== document.body; box = box.parentElement) {
					if (['auto', 'scroll'].includes(getComputedStyle(box).overflowX)) return box.scrollWidth > box.clientWidth;
				}
				return false;
			})
		)
		.toBe(true);
});

test('a search, more rows of it and a concept found break nothing of the policy', async ({ page }) => {
	const found = await complaints(page);
	await page.goto('/');

	await find(page, 'shelf');
	await more(page, 20).click();
	await expect(bodyRows(page)).toHaveCount(40);
	await links(page).first().click();

	await expect(heading(page)).toHaveText(/^Shelf Item \d\d$/);
	expect(found).toEqual([]);
});

test('the scripts of the search page stay within 100 kB, compressed', async ({ page }) => {
	const loaded: Promise<number>[] = [];
	page.on('response', (response) => {
		if (response.request().resourceType() !== 'script') return;
		loaded.push(response.body().then((body) => gzipSync(body).length));
	});

	await page.goto(address('shelf'), { waitUntil: 'networkidle' });

	await expect(bodyRows(page)).toHaveCount(20); // the weight is that of the page with its table
	const total = (await Promise.all(loaded)).reduce((sum, size) => sum + size, 0);
	expect(total).toBeGreaterThan(20_000); // the scripts were seen at all
	expect(total).toBeLessThanOrEqual(100_000);
});
