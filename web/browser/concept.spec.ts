import { expect, test, type Page } from '@playwright/test';
import { at, bodyRows, fakeClipboard, heading, holding, openCode, region, twoFrames, word, findings } from './support';

const history = (page: Page) => region(page, /^History/);

test('a concept is shown with its name, code, type, state, definitions, synonyms and licence', async ({ page }) => {
	await page.goto(at('C15'));

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await expect(word(page, 'C15').first()).toBeVisible();
	await expect(page).toHaveTitle('Ewing Sarcoma C15 · OncoSpec');
	await expect(word(page, 'Active')).toHaveCount(1);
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

test('a header and a provisional concept are "Active", with each second mark by itself', async ({ page }) => {
	await page.goto(at('C27'));

	await expect(word(page, 'Active')).toHaveCount(1);
	for (const shown of ['Header, not for coding', 'Provisional']) {
		await expect(word(page, shown)).toHaveCount(2); // under the heading, and in the tree
	}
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
	await expect(note).not.toContainText('which is active');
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
	await expect(note).toContainText(holding('C14', 'which is active'));
	await expect(note).not.toContainText('Malignant Neoplasm');
	await expect(note).not.toContainText('names no concept');
	await expect(word(page, 'Retired')).toHaveCount(2); // under the heading, and in the tree
	await expect(word(page, 'Active')).toHaveCount(0);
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

test('a retired neighbour is marked "Retired"', async ({ page }) => {
	await page.goto(at('C20'));

	await expect(bodyRows(page)).toHaveText([
		holding('Child', 'Old Sarcoma', 'C21', 'Retired', 'no children'),
		holding('Child', 'Unmarked Old Tumor', 'C24', 'Retired', 'no children')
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
	await expect(bodyRows(page)).toHaveCount(4);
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

test("a direction mark left open in a name turns none of the page's own words", async ({ page }) => {
	const turned = 'Turned \u202e name';
	await page.route(/\/concepts\/C15\?view=full$/, async (route) => {
		const answer = await route.fetch();
		const body = (await answer.json()) as { concept: { name: string } };
		body.concept.name = turned;
		await route.fulfill({ response: answer, json: body });
	});
	await page.route(/\/concepts\/C15\/parents$/, async (route) => {
		const answer = await route.fetch();
		const body = (await answer.json()) as { parents: { name: string }[] };
		for (const parent of body.parents) parent.name = turned;
		await route.fulfill({ response: answer, json: body });
	});
	await page.goto(at('C15'));
	await expect(heading(page)).toHaveText(turned);

	const names = [heading(page), page.getByRole('table').getByRole('link', { name: turned }).first()];
	for (const name of names)
		expect(await name.evaluate((element) => getComputedStyle(element).unicodeBidi)).toBe('isolate');
});

/** From now on C15 is mapped to one value of GDC and to one code of ICD-O-3.2. */
async function mapC15(page: Page) {
	// Invented codes: no list of ICD-O-3 is in this repository (D47).
	const stated = (terminology: string, code: string, version: string) => [
		{ code: 'P393', type: 'Relationship_to_Target', value: 'Related To' },
		{ code: 'P394', type: 'Target_Term_Type', value: 'PT' },
		{ code: 'P395', type: 'Target_Code', value: code },
		{ code: 'P396', type: 'Target_Terminology', value: terminology },
		{ code: 'P397', type: 'Target_Terminology_Version', value: version }
	];
	await page.route(/\/concepts\/C15\?view=full/, async (route) => {
		const answer = await route.fetch();
		const body = (await answer.json()) as { concept: { properties?: object[] } };
		const axioms = [stated('GDC', 'primary_widget', ''), stated('ICDO3', '0000/2', '3.2')];
		body.concept.properties = [{ code: 'P375', type: 'Maps_To', value: 'Widgetoma', axioms }];
		await route.fulfill({ response: answer, json: body });
	});
}

test('the mapped codes of a concept open under its synonyms, and axe finds nothing there', async ({ page }) => {
	await mapC15(page);
	await page.goto(at('C15'));

	await page.getByText('Mapped codes: 1 GDC value, 1 code of ICD-O-3.2').click();

	const mapped = page.getByRole('region', { name: /^Mapped codes/ });
	await expect(mapped).toContainText('primary_widget');
	await expect(mapped).toContainText('0000/2');
	expect(await findings(page)).toEqual([]);
});

test('a script for the mapped codes that does not come costs its own place alone, and is read again there', async ({
	page
}) => {
	await mapC15(page);
	let away = true;
	await page.route(/\/_app\/immutable\/.*\.js$/, async (route) => {
		const answer = await route.fetch();
		if (away && (await answer.text()).includes('Mapped codes')) await route.abort();
		else await route.fulfill({ response: answer });
	});
	await page.goto(at('C15'));

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	const details = region(page, 'Details');
	await expect(details).toContainText('The mapped codes did not come.');
	await expect(history(page)).toContainText('History (1)');
	expect(await findings(page)).toEqual([]);
	away = false;
	await details.getByRole('button', { name: 'Try again' }).click();

	await expect(details).toContainText('Mapped codes: 1 GDC value, 1 code of ICD-O-3.2');
	await expect(details).toBeFocused();
});

test('a history that does not come costs its own place alone, and is read again there', async ({ page }) => {
	const read = /\/concepts\/C15\/history$/;
	await page.route(read, (route) => route.abort());
	await page.goto(at('C15'));

	await expect(heading(page)).toHaveText('Ewing Sarcoma');
	await expect(region(page, 'Definition')).toBeVisible();
	await expect(history(page)).toContainText('The history did not come.');
	expect(await findings(page)).toEqual([]);
	await page.unroute(read);
	await history(page).getByRole('button', { name: 'Try again' }).click();

	await expect(history(page)).toContainText('History (1)');
	await expect(history(page)).toBeFocused();
	await expect(page.getByRole('contentinfo')).toContainText('history from');
});
