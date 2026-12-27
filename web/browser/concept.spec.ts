import { expect, test, type Page } from '@playwright/test';
import { at, fakeClipboard, heading, holding, openCode, region, twoFrames } from './support';

/** A word that stands by itself on the screen, as a status or a semantic type does. */
const word = (page: Page, text: string) =>
	page.getByRole('main').getByText(text, { exact: true }).filter({ visible: true });

const paths = (page: Page) => region(page, /^Where it stands/);

const history = (page: Page) => region(page, /^History/);

test('a concept is shown with its name, code, type, state, definitions, synonyms and licence', async ({ page }) => {
	await page.goto(at('C15'));

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await expect(word(page, 'C15').first()).toBeVisible();
	await expect(page).toHaveTitle('Ewing Sarcoma C15 · OncoSpec');
	await expect(word(page, 'In use')).toHaveCount(1);
	await expect(word(page, 'Neoplastic Process')).toHaveCount(1);
	await expect(page.getByRole('note')).toHaveCount(0);
	const definition = region(page, 'Definition');
	await expect(definition).toContainText('A small round cell tumor of bone or soft tissue.');
	await expect(definition).toContainText(/\bNCI\b/);
	const other = definition.getByText('A malignant neoplasm of the bone.');
	await expect(other).toBeHidden();
	await definition.getByText('2 other definitions').click();
	await expect(other).toBeVisible();
	await expect(definition).toContainText('A type of cancer that forms in bone or soft tissue.');
	await expect(definition).toContainText(holding('NCI-GLOSS', 'NICHD'));
	const synonyms = region(page, 'Synonyms');
	await expect(synonyms).toContainText(holding('Ewing Sarcoma', "Ewing's Tumor", 'Ewing Tumor'));
	await expect(synonyms).not.toContainText(/Ewing Tumor[\s\S]*Ewing Tumor/);
	const footer = page.getByRole('contentinfo');
	await expect(footer).toContainText(
		'NCI Thesaurus 99.02b (September 28, 2026), National Cancer Institute; history from subset_cumulative_history_99.02b.zip'
	);
	await expect(footer).toContainText('not a service of the National Cancer Institute');
	await expect(footer.getByRole('link', { name: 'CC BY 4.0' })).toBeVisible();
	await page.getByRole('link', { name: 'OncoSpec', exact: true }).click();
	await expect(page).toHaveURL('/');
});

test('what the release does not hold is said to be absent, and a concept without a name has its code', async ({
	page
}) => {
	await page.goto(at('C26'));

	await expect(heading(page)).toHaveText('C26');
	await expect(region(page, 'Definition')).toContainText('The release holds no definition.');
	await expect(region(page, 'Synonyms')).toContainText('The release holds no synonym.');
});

test('the release\'s own words stand in place of "In use", each by itself', async ({ page }) => {
	await page.goto(at('C27'));

	for (const shown of ['Header', 'Provisional']) await expect(word(page, shown)).toHaveCount(1);
	await expect(word(page, 'In use')).toHaveCount(0);
});

test('a code merged twice into the same concept names each merge', async ({ page }) => {
	await page.goto(at('C28'));

	const note = page.getByRole('note');
	await expect(note).toContainText(holding('On 2017-05-24 it was merged into', 'On 2017-05-30 it was merged into'));
	await expect(note.getByRole('link', { name: 'Sarcoma' })).toHaveCount(2);
});

test('what took the place of a code is described by the words of its own page', async ({ page }) => {
	await page.goto(at('C29'));

	const note = page.getByRole('note');
	await expect(note).toContainText(holding('Obsolete Tumor', 'marked Obsolete'));
	await expect(note).not.toContainText('in use');
});

test('a code retired by a split names what it was split into', async ({ page }) => {
	await page.goto(at('C30'));

	const note = page.getByRole('note');
	await expect(note).toContainText('On 2020-05-05 it was split into');
	await expect(note.getByRole('link')).toHaveText(['Bone Ewing Sarcoma', 'Skin Ewing Sarcoma']);
	await expect(note).not.toContainText('no concept in its place');
});

test('a concept without an entry in the history file says so', async ({ page }) => {
	await page.goto(at('C16'));

	await expect(history(page)).toContainText('The history file has no entry for this code.');
});

test('the last step of a list puts the focus on the first entry it added', async ({ page }) => {
	await page.goto(at('C15'));
	await paths(page).getByRole('button', { name: 'Show 1 more path' }).press('Enter');

	await expect(paths(page).getByRole('listitem')).toHaveCount(3);
	await expect(paths(page).getByRole('listitem').nth(2).getByRole('link').first()).toBeFocused();
});

test('Back returns to the place on the page that was left', async ({ page }) => {
	await page.setViewportSize({ width: 800, height: 300 });
	await page.goto(at('C15'));
	const child = page.getByRole('link', { name: 'Skin Ewing Sarcoma' });
	await child.scrollIntoViewIfNeeded();
	const left = await page.evaluate(() => scrollY);
	expect(left).toBeGreaterThan(50);
	await child.click();
	await expect(heading(page)).toHaveText('Skin Ewing Sarcoma');

	await page.goBack();

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(left - 30);
});

test('parts of an address the page does not know are named, and it is shown without them', async ({ page }) => {
	await page.goto(`${at('C15')}?colour=blue`);

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await expect(page.getByRole('main')).toContainText(holding('does not know', 'colour'));
});

test('a retired code names the concept it was merged into, and never its old superconcept', async ({ page }) => {
	await page.goto(at('C21'));

	const note = page.getByRole('note');
	await expect(note).toContainText('This code is retired.');
	await expect(note).toContainText('On 2026-08-31 it was merged into');
	await expect(note.getByRole('link')).toHaveText([/Sarcoma/]);
	await expect(note.getByRole('link')).toHaveAttribute('href', at('C14'));
	await expect(note).toContainText(holding('C14', 'in use'));
	await expect(note).not.toContainText('Malignant Neoplasm');
	await expect(note).not.toContainText('names no concept');
	await expect(word(page, 'Retired')).toHaveCount(1);
	await expect(word(page, 'In use')).toHaveCount(0);
});

test('a retired code without a merge says that the release names no concept in its place', async ({ page }) => {
	await page.goto(at('C24'));

	const note = page.getByRole('note');
	await expect(note).toContainText('This code is retired.');
	await expect(note).toContainText('The release names no concept in its place.');
	await expect(note.getByRole('link')).toHaveCount(0);
	await expect(note).not.toContainText('Malignant Neoplasm');
});

test('the history is folded and gives each event its date, without passing a retirement off as a merge', async ({
	page
}) => {
	await page.goto(at('C21'));

	const events = history(page).getByRole('listitem');
	const toggle = history(page).getByText('History (3)');
	await expect(toggle).toBeVisible();
	await expect(events).toHaveCount(0);
	await toggle.click();

	await expect(events).toHaveText([
		holding('2003-08-12', 'Created'),
		holding('2026-08-31', 'Merged into', 'Sarcoma'),
		holding('2026-08-31', 'Retired')
	]);
	await expect(events.last()).not.toContainText(/merged|split/i);
	await expect(history(page)).toContainText(/edits[\s\S]*not included|not included[\s\S]*edits/i);
});

for (const { code, event } of [
	{ code: 'C14', event: holding('2026-08-31', 'Another concept was merged into this one') },
	{ code: 'C19', event: holding('2020-05-05', 'Split into', 'Bone Ewing Sarcoma') }
]) {
	test(`the history of ${code} tells its second event as it was`, async ({ page }) => {
		await page.goto(at(code));

		await history(page).getByText('History (2)').click();

		await expect(history(page).getByRole('listitem')).toHaveText([holding('2003-08-12', 'Created'), event]);
		await expect(page.getByRole('note')).toHaveCount(0);
	});
}

test('two paths are shown from the top down, and the rest on request', async ({ page }) => {
	const first = ['Disorder', 'Neoplasm', 'Neoplasm by Category', 'Malignant Neoplasm', 'Sarcoma'];
	const second = ['Disorder', 'Neoplasm', 'Soft Tissue Neoplasm', 'Sarcoma'];
	const third = ['Disorder', 'Neoplasm', 'Neoplasm by Category', 'Small Cell Tumor'];

	await page.goto(at('C15'));

	await expect(paths(page)).toContainText(/(?<!\d)3 paths/);
	await expect(paths(page).getByRole('link')).toHaveText([...first, ...second]);
	await paths(page).getByRole('button', { name: 'Show 1 more path' }).click();
	await expect(paths(page).getByRole('link')).toHaveText([...first, ...second, ...third]);
	await expect(paths(page).getByRole('button', { name: /more path/ })).toHaveCount(0);
});

/** The number of different paths among C100's links: each of its paths has eight concepts above it. */
const different = (page: Page) => async () => {
	const names = await paths(page).getByRole('link').allTextContents();
	const found = new Set<string>();
	for (let from = 0; from < names.length; from += 8) found.add(names.slice(from, from + 8).join('>'));
	return found.size;
};

test('many paths unfold in the pages of the API, each path once', async ({ page }) => {
	await page.goto(at('C100'));
	const links = paths(page).getByRole('link');
	await expect(paths(page)).toContainText(/(?<!\d)128 paths/);
	await expect(links).toHaveCount(2 * 8);

	await paths(page).getByRole('button', { name: 'Show 100 more paths' }).click();
	await expect(links).toHaveCount(102 * 8);
	await paths(page).getByRole('button', { name: 'Show 26 more paths' }).click();

	await expect(links).toHaveCount(128 * 8);
	await expect.poll(different(page)).toBe(128);
	await expect(paths(page).getByRole('button', { name: /more path/ })).toHaveCount(0);
});

test('a second press while the next paths load adds nothing twice', async ({ page }) => {
	await page.goto(at('C100'));
	const more = paths(page).getByRole('button', { name: 'Show 100 more paths' });
	await expect(more).toBeVisible();
	const held: (() => Promise<void>)[] = [];
	await page.route(/\/paths\?cursor=/, (route) => {
		held.push(async () => {
			await route.continue();
			await (await route.request().response())?.finished();
		});
	});

	await more.dblclick();
	await expect.poll(() => held.length).toBeGreaterThan(0);
	await Promise.all(held.map((release) => release()));

	await expect(paths(page).getByRole('button', { name: 'Show 26 more paths' })).toBeVisible();
	await twoFrames(page);
	await expect(paths(page).getByRole('link')).toHaveCount(102 * 8);
	await expect.poll(different(page)).toBe(102);
});

test('parents and children are linked, each with its exact number of children', async ({ page }) => {
	await page.goto(at('C15'));

	const parents = region(page, /^Parents(?! and)/);
	await expect(parents).toContainText(/(?<![\dC])2(?!\d)/);
	await expect(parents.getByRole('listitem')).toHaveText([
		holding('Sarcoma', 'C14', '1 child'),
		holding('Small Cell Tumor', 'C17', '1 child')
	]);
	await expect(parents.getByRole('link', { name: /Small Cell Tumor/ })).toHaveAttribute('href', at('C17'));
	const children = region(page, /^Children/);
	await expect(children).toContainText(/(?<![\dC])2(?!\d)/);
	await expect(children.getByRole('listitem')).toHaveText([
		holding('Bone Ewing Sarcoma', 'C18', 'no children'),
		holding('Skin Ewing Sarcoma', 'C19', 'no children')
	]);
	await expect(children.getByRole('link', { name: /Bone/ })).toHaveAttribute('href', at('C18'));
});

test('a retired neighbour is marked "Retired"', async ({ page }) => {
	await page.goto(at('C20'));

	await expect(region(page, /^Children/).getByRole('listitem')).toHaveText([
		holding('Old Sarcoma', 'C21', 'Retired', 'no children'),
		holding('Unmarked Old Tumor', 'C24', 'Retired', 'no children')
	]);
});

test('the buttons copy the code with its name, and the whole address with the release', async ({ page, baseURL }) => {
	const copied = await fakeClipboard(page);
	await page.goto('/ncit@current/concepts/C15');
	await expect(heading(page)).toHaveText('Ewing Sarcoma');

	await page.getByRole('button', { name: 'Copy code and name' }).click();
	await expect(page.getByRole('status').filter({ hasText: 'Copied' })).toBeVisible();
	await page.getByRole('button', { name: 'Copy link' }).click();

	await expect.poll(copied).toEqual(['C15 Ewing Sarcoma', `${String(baseURL)}${at('C15')}`]);
});

test('a copy that the browser refuses is not called "Copied"', async ({ page }) => {
	const copied = await fakeClipboard(page, true);
	await page.goto(at('C15'));
	await expect(heading(page)).toHaveText('Ewing Sarcoma');

	await page.getByRole('button', { name: 'Copy code and name' }).click();

	await expect.poll(copied).toEqual(['C15 Ewing Sarcoma']);
	await twoFrames(page);
	await expect(page.getByText('Copied', { exact: true })).toHaveCount(0);
});

test('the current release in an address is replaced by the one of today, and Back does not loop', async ({ page }) => {
	await page.goto('/');

	await page.goto('/ncit@current/concepts/C15');

	await expect(page).toHaveURL(at('C15'));
	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await page.goBack();
	await expect(page).toHaveURL('/');
});

test('another release of a concept has no history, and keeps every link in that release', async ({ page }) => {
	await page.goto(at('C15'));
	await expect(heading(page)).toHaveText('Ewing Sarcoma');

	await page.getByRole('combobox', { name: 'Release' }).selectOption({ label: 'NCIt 99.01a' });
	await page.getByRole('button', { name: 'Change' }).click();

	await expect(page).toHaveURL(at('C15', '99.01a'));
	await expect(history(page)).toContainText('The history of this release is not published.');
	await expect(page.getByRole('contentinfo')).toContainText('NCI Thesaurus 99.01a');
	await expect(page.getByRole('contentinfo')).not.toContainText('history from');
	await expect(region(page, /^Children/).getByRole('listitem')).toHaveCount(2);
	const concepts = page.getByRole('main').locator('a[href*="/concepts/"]:not([href^="/terminology/"])');
	// The address is what the claim is about, so the links are taken by their address, not by their name.
	await expect
		.poll(async () => {
			const found = await concepts.evaluateAll((links) => links.map((link) => link.getAttribute('href') ?? ''));
			return { some: found.length > 0, others: found.filter((href) => !href.includes('/ncit@99.01a/')) };
		})
		.toEqual({ some: true, others: [] });
});

test('a late answer for a concept that was left does not replace the one opened since', async ({ page }) => {
	await page.goto('/');
	await expect(page.getByRole('combobox', { name: 'Release' })).toBeVisible();
	const held: (() => Promise<void>)[] = [];
	await page.route(/\/concepts\/C15(\/|\?|$)/, (route) => {
		if (route.request().resourceType() === 'document') return route.continue();
		held.push(async () => {
			await route.continue();
			await (await route.request().response())?.finished();
		});
		return undefined;
	});

	await openCode(page, 'C15');
	await expect.poll(() => held.length).toBeGreaterThan(0);
	await openCode(page, 'C14');
	await expect(heading(page)).toHaveText('Sarcoma');
	await Promise.all(held.map((release) => release()));
	await twoFrames(page);

	await expect(heading(page)).toHaveText('Sarcoma');
	await expect(page.getByRole('main')).not.toContainText('A small round cell tumor');
});

test('a request made for more of a list joins the API requests of the page', async ({ page }) => {
	await page.goto(at('C100'));
	await paths(page).getByRole('button', { name: 'Show 100 more paths' }).click();
	await expect(paths(page).getByRole('button', { name: 'Show 26 more paths' })).toBeVisible();

	await page.getByText('Show the API requests').click();

	await expect(page.getByRole('link', { name: /\/paths\?cursor=/ })).toBeVisible();
});

test('the API requests of the page are folded, and each is a link that answers', async ({ page, request }) => {
	const made: string[] = [];
	page.on('request', (asked) => {
		const address = new URL(asked.url());
		if (address.pathname.startsWith('/terminology')) made.push(address.pathname + address.search);
	});
	await page.goto(at('C15'));
	const links = page.getByRole('link', { name: /^(GET )?\/terminology/ });
	const toggle = page.getByText('Show the API requests');
	await expect(toggle).toBeVisible();
	await expect(links).toHaveCount(0);

	await toggle.click();

	const shown = () => links.evaluateAll((found) => found.map((link) => link.getAttribute('href') ?? ''));
	await expect
		.poll(async () => {
			const addresses = await shown();
			return {
				unasked: addresses.filter((address) => !made.includes(address)),
				parts: ['', '/history', '/paths', '/parents', '/children'].filter((part) =>
					addresses.some((address) => address.split('?')[0] === `/terminology${at('C15')}${part}`)
				)
			};
		})
		.toEqual({ unasked: [], parts: ['', '/history', '/paths', '/parents', '/children'] });
	for (const address of await shown()) expect((await request.get(address)).status(), address).toBe(200);
});

test("a release's text that looks like page code is shown as text", async ({ page }) => {
	const hostile = '<img src=x onerror="document.documentElement.dataset.ran=1"> & <b>bold</b>';

	await page.goto(at('C25'));

	await expect(heading(page)).toHaveText(hostile);
	await expect(region(page, 'Definition')).toContainText(hostile);
	// Elements made of the text have no role a reader could ask for, so they are looked for by their tag.
	await expect(page.locator('img[src="x"]')).toHaveCount(0);
	await expect(page.locator('b', { hasText: /^bold$/ })).toHaveCount(0);
	await expect(page.locator('html')).not.toHaveAttribute('data-ran');
});
