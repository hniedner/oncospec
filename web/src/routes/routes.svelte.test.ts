import { isHttpError, isRedirect } from '@sveltejs/kit';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { handleError } from '../hooks.client.ts';
import { ProblemError } from '#lib/api.svelte.ts';
import { way } from '#lib/way.ts';
import type { Release } from '#lib/address.ts';
import { load as loadConcept } from './[release]/concepts/[code]/+page';
import ConceptRoute from './[release]/concepts/[code]/+page.svelte';
import { load as loadRelease } from './[release]/+layout';
import { load as loadReleaseStart } from './[release]/+page';
import { load as loadSearch } from './[release]/search/+page';
import SearchRoute from './[release]/search/+page.svelte';
import ReleaseStart from './[release]/+page.svelte';
import Failure from './+error.svelte';
import { load as loadReleases } from './+layout';
import Layout from './+layout.svelte';
import { load as loadStart } from './+page';
import StartRoute from './+page.svelte';

// SvelteKit's router runs in a browser alone, where the browser tests meet it. Here its place is taken by what it gives.
const kit = vi.hoisted(() => ({
	page: { params: {}, url: new URL('http://localhost/'), data: {}, error: null },
	navigating: { to: null as object | null },
	arrivals: [] as ((navigation: { type: string; shallow?: boolean }) => void)[],
	goto: vi.fn(() => Promise.resolve())
}));
vi.mock('$app/state', () => ({ page: kit.page, navigating: kit.navigating }));
vi.mock('$app/navigation', () => ({
	onNavigate: vi.fn(),
	beforeNavigate: vi.fn(),
	goto: kit.goto,
	afterNavigate: (arrived: (navigation: { type: string; shallow?: boolean }) => void) => kit.arrivals.push(arrived)
}));

const now: Release = { terminology: 'ncit', version: '26.09d', current: true, meaning: false };
const past: Release = { terminology: 'ncit', version: '26.08e', current: false, meaning: false };
const license = { attribution: 'NCIt' };
const ANSWERS: Record<string, object> = {
	'/platform/states': { states: [{ kind: 'terminology', source: 'ncit', version: '26.09d', current: true }] },
	'/terminology/ncit@26.09d/top-concepts': { license, topConcepts: [] }
};
const answering = ((path: string) =>
	Promise.resolve(
		path in ANSWERS
			? Response.json(ANSWERS[path])
			: Response.json({ type: '/problems/unknown-concept' }, { status: 404 })
	)) as typeof fetch;

/** Runs a load function with what SvelteKit would hand it. */
async function run<T>(load: (event: never) => T, event: object) {
	return await load({ depends: vi.fn(), fetch: answering, ...event } as never);
}
const parent = (data: object) => () => Promise.resolve(data);
const at = (path: string) => new URL(path, 'http://localhost');

beforeEach(() => {
	Object.assign(kit.page, { params: {}, url: at('/'), data: {}, error: null });
	kit.arrivals.length = 0;
	kit.goto.mockClear();
	kit.navigating.to = null;
});

test('the releases are read; a service that is away is left for the page to say', async () => {
	expect(await run(loadReleases, { url: at('/') })).toEqual({ releases: [now] });

	const away = await run(loadReleases, { url: at('/'), fetch: () => Promise.reject(new Error('refused')) });
	expect(away).toMatchObject({ releases: [], away: { passing: true } });
	for (const load of [loadStart, loadRelease]) {
		await expect(run(load, { parent: parent(away as object), params: {}, url: at('/') })).rejects.toBeInstanceOf(
			ProblemError
		);
	}
});

test('the start page is that of the current release, or leads to the latest', async () => {
	expect(await run(loadStart, { parent: parent({ releases: [now, past] }) })).toMatchObject({ release: now });

	const moved = await run(loadStart, { parent: parent({ releases: [past] }) }).catch((thrown: unknown) => thrown);
	expect(isRedirect(moved) && moved.location).toBe('/ncit@26.08e');
	const none = await run(loadStart, { parent: parent({ releases: [] }) }).catch((thrown: unknown) => thrown);
	expect(isHttpError(none, 404)).toBe(true);
	expect(await run(loadReleaseStart, { parent: parent({ release: now }) })).toMatchObject({ release: now });
});

test.each([
	['ncit@26.09d', '/ncit@26.09d/concepts/C1', undefined],
	['ncit@current', '/ncit@current/concepts/C1?view=side', '/ncit@26.09d/concepts/C1?view=side'],
	['ncit@26.09d', '/ncit%4026.09d', '/ncit@26.09d']
])('the first part %s of %s leads to %s', async (release, path, target) => {
	const found = await run(loadRelease, {
		params: { release },
		url: at(path),
		parent: parent({ releases: [now] })
	}).catch((thrown: unknown) => thrown);

	expect(isRedirect(found) ? found.location : undefined).toBe(target);
	if (!target) expect(found).toEqual({ release: now });
});

test('a release that is not loaded and a text that is no code are no pages', async () => {
	const unloaded = { params: { release: 'ncit@1' }, url: at('/ncit@1'), parent: parent({ releases: [now] }) };
	await expect(run(loadRelease, unloaded)).rejects.toMatchObject({ status: 404, body: { release: 'ncit@1' } });

	const inside = { parent: parent({ release: now }) };
	await expect(run(loadConcept, { ...inside, params: { code: 'x1' } })).rejects.toMatchObject({ status: 404 });
	expect(await run(loadConcept, { ...inside, params: { code: 'C9' } })).toMatchObject({ kind: 'absent' });
});

test('a start page that is loaded again is the one left, and a read that failed is not kept', async () => {
	const release = { ...now, version: '26.10a' };
	const event = { parent: parent({ release }) };
	await expect(run(loadReleaseStart, event)).rejects.toBeInstanceOf(ProblemError);

	const fetch = vi.fn(() => Promise.resolve(Response.json({ license, topConcepts: [] })));
	const first = await run(loadReleaseStart, { ...event, fetch });
	expect(await run(loadReleaseStart, { ...event, fetch })).toEqual(first);
	expect(fetch).toHaveBeenCalledTimes(1);
});

test.each([
	['Retired Concept', ['Anatomy'], '1 top concept'],
	['Withdrawn', ['Anatomy', 'Withdrawn'], '2 top concepts']
])('of the top concepts, the one named "Retired Concept" alone stands apart: %s', async (name, rows, told) => {
	const release = { ...now, version: name };
	const topConcepts = [
		{ code: 'C9', name: 'Anatomy', childCount: 0 },
		{ code: 'C20', name, childCount: 2 }
	];
	const fetch = () => Promise.resolve(Response.json({ license, topConcepts }));
	const data = await run(loadReleaseStart, { parent: parent({ release }), fetch });
	render(ReleaseStart, { props: { data: data as never, params: {} as never } });

	expect(screen.getAllByRole('treeitem').map((row) => row.querySelector('.name')?.textContent)).toEqual(rows);
	expect(screen.getByText(told)).toBeTruthy();
	expect(screen.queryAllByRole('link', { name })).toHaveLength(2 - rows.length); // a row's link is a treeitem
});

test('the routes show what they loaded', async () => {
	const start = await run(loadStart, { parent: parent({ releases: [now] }) });
	for (const route of [StartRoute, ReleaseStart]) {
		const { unmount } = render(route, {
			props: { data: start as never, params: {} as never }
		});
		expect(screen.getByRole('heading', { name: 'Browse all concepts' })).toBeTruthy();
		unmount();
	}
	const data = await run(loadConcept, { parent: parent({ release: now }), params: { code: 'C9' } });
	render(ConceptRoute, { props: { data: data as never, params: {} as never } });
	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('No concept C9');
});

test('the route of a concept shows it, with the whole address to copy', async () => {
	const concept = { license, concept: { code: 'C9', name: 'Anatomy' } };
	const lists = {
		total: 0,
		next: null,
		paths: [],
		concepts: [],
		parents: [],
		children: [],
		relationships: [],
		dataElements: [],
		license,
		events: [],
		predecessors: []
	};
	const fetcher = (path: string) => Promise.resolve(Response.json(path.endsWith('?view=full') ? concept : lists));
	const data = await run(loadConcept, { fetch: fetcher, parent: parent({ release: now }), params: { code: 'C9' } });
	const writeText = vi.fn(() => Promise.resolve());
	vi.stubGlobal('navigator', { clipboard: { writeText } });

	render(ConceptRoute, { props: { data: data as never, params: {} as never } });
	await fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));

	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Anatomy');
	expect(writeText.mock.calls).toEqual([['http://localhost/ncit@26.09d/concepts/C9']]);
	vi.unstubAllGlobals();
});

test.each([
	[new ProblemError('x'), 'away'],
	[new ProblemError('unreadable', '/problems/unreadable-layout'), 'refused'],
	[new TypeError('undefined'), 'fault']
])('%s is told as %s', (error, failure) => {
	const logged = vi.spyOn(console, 'error').mockReturnValue();

	const told = handleError({ error, kind: 'unknown', event: {} as never });

	expect(told).toMatchObject({ failure });
	expect(logged).toHaveBeenCalledTimes(failure === 'fault' ? 1 : 0); // a fault is there to be found; the rest is no fault
	logged.mockRestore();
});

test('an address that is no page keeps its own words', () => {
	expect(handleError({ kind: 'framework', error: new Error('Not Found') } as never)).toBeUndefined();
});

test.each([
	[{ failure: 'away', message: 'x' }, 'The service does not answer just now', 'back in a moment'],
	[{ failure: 'refused', message: 'layout 3' }, 'The service cannot give this content', 'layout 3'],
	[{ failure: 'fault', message: 'x' }, 'This page failed', 'not in the content'],
	[{ release: 'ncit@26.07a', message: 'x' }, 'NCIt 26.07a is not loaded', 'NCIt 26.08e'],
	[{ message: 'Not Found' }, 'No page at this address', 'start page']
])('the failure %o has its own words', (error, heading, told) => {
	Object.assign(kit.page, { error, data: { releases: [now, past] }, params: { code: 'C15' } });
	render(Failure);

	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(heading);
	expect(document.body.textContent).toContain(told);
	const links = screen.queryAllByRole('link').map((link) => link.getAttribute('href'));
	if ('release' in error) expect(links).toEqual(['/ncit@26.09d/concepts/C15', '/ncit@26.08e/concepts/C15']);
});

test.each([
	['/ncit@26.09d/search?q=of+the+skin', true],
	['/ncit@26.09d/concepts/C15', false]
])('at %s a service that is away says what makes a search faster: %s', (path, told) => {
	Object.assign(kit.page, {
		url: new URL(path, 'http://localhost'),
		error: { failure: 'away', message: 'x' },
		data: { releases: [now] },
		params: {}
	});
	render(Failure);

	expect(document.body.textContent.includes('fewer or rarer words')).toBe(told);
});

test('two terminologies with one version are each offered for a release that is not loaded', () => {
	const other: Release = { terminology: 'mged', version: now.version, current: true };
	Object.assign(kit.page, {
		error: { release: 'ncit@26.07a', message: 'x' },
		data: { releases: [now, other] },
		params: { code: 'C15' }
	});

	render(Failure);

	expect(screen.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([
		'/ncit@26.09d/concepts/C15',
		'/mged@26.09d/concepts/C15'
	]);
});

test('a search in a release that is not loaded is offered in each that is', () => {
	Object.assign(kit.page, {
		error: { release: 'ncit@26.07a', message: 'x' },
		data: { releases: [now, past] },
		params: { release: 'ncit@26.07a' },
		url: at('/ncit@26.07a/search?q=ewing+sarcoma&upto=retired')
	});

	render(Failure);

	expect(screen.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([
		'/ncit@26.09d/search?q=ewing+sarcoma&upto=retired',
		'/ncit@26.08e/search?q=ewing+sarcoma&upto=retired'
	]);
});

test('a data element in a release that is not loaded is offered in each that is', () => {
	Object.assign(kit.page, {
		error: { release: 'ncit@26.07a', message: 'x' },
		data: { releases: [now, past] },
		params: { release: 'ncit@26.07a', item: '700001@1' }
	});

	render(Failure);

	expect(screen.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([
		'/ncit@26.09d/data-elements/700001@1',
		'/ncit@26.08e/data-elements/700001@1'
	]);
});

test('without any release the page says that none is loaded, and offers no choice', () => {
	Object.assign(kit.page, { error: { message: 'x' } });
	render(Failure);
	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('No release is loaded');
});

function layout(params: object, search = '', loaded: object = {}) {
	Object.assign(kit.page, { params, url: at(`/${search}`), data: { attribution: 'NCIt', ...loaded } });
	const data = { releases: [now, past] };
	render(Layout, { props: { data: data as never, params: {} as never, children: (() => undefined) as never } });
}

test('the header keeps the release of the address, and finds a text in it', async () => {
	layout({ release: 'ncit@26.08e' });
	const field = screen.getByRole('textbox', { name: 'Find a name or a code' });

	await fireEvent.input(field, { target: { value: ' ' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Find' }));
	await waitFor(() => {
		expect(screen.getByRole('alert').textContent).toBe('Type a name or a code.');
	});
	for (const arrived of kit.arrivals) arrived({ type: 'link' });
	await waitFor(() => {
		expect(screen.getByRole('alert').textContent).toBe('');
	});
	await fireEvent.input(field, { target: { value: ' 5-FU & c15' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Find' }));

	expect(kit.goto.mock.calls).toEqual([['/ncit@26.08e/search?q=5-FU+%26+c15']]);
	expect(screen.getByRole('contentinfo').textContent).toContain('NCIt. Licence: CC BY 4.0');
});

test.each([
	[{}, '/ncit@26.08e'],
	[{ release: 'ncit@26.09d', code: 'C15' }, '/ncit@26.08e/concepts/C15'],
	[{ release: 'ncit@26.07a', code: 'x1' }, '/ncit@26.08e']
])('from %o, another release is opened at %s by the button', async (params, target) => {
	layout(params, '?colour=blue');
	expect(screen.getByRole('main').textContent).toContain('colour');

	await fireEvent.change(screen.getByRole('combobox', { name: 'Release' }), { target: { value: '1' } });
	expect(kit.goto).not.toHaveBeenCalled();
	await fireEvent.click(screen.getByRole('button', { name: 'Change' }));

	expect(kit.goto.mock.calls).toEqual([[target]]);
});

test('on the page of a data element another release is opened at the same element', async () => {
	layout({ release: 'ncit@26.09d', item: '700001@1' });

	await fireEvent.change(screen.getByRole('combobox', { name: 'Release' }), { target: { value: '1' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Change' }));

	expect(kit.goto.mock.calls).toEqual([['/ncit@26.08e/data-elements/700001@1']]);
});

test('on the page of a search another release searches the same text, and the field holds it', async () => {
	Object.assign(kit.page, {
		params: { release: 'ncit@26.09d' },
		url: at('/ncit@26.09d/search?q=kin&view=table&size=1'),
		data: { kind: 'search', text: 'kin' }
	});
	const data = { releases: [now, past] };
	render(Layout, { props: { data: data as never, params: {} as never, children: (() => undefined) as never } });
	expect(screen.getByRole('main').textContent).toContain('without them: size.');
	for (const arrived of kit.arrivals) arrived({ type: 'link' });
	await waitFor(() => {
		expect(screen.getByRole<HTMLInputElement>('textbox').value).toBe('kin');
	});

	await fireEvent.change(screen.getByRole('combobox', { name: 'Release' }), { target: { value: '1' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Change' }));

	expect(kit.goto.mock.calls).toEqual([['/ncit@26.08e/search?q=kin']]);
});

test('the switch of a search writes the address alone, and goes along to another release', async () => {
	layout({ release: 'ncit@26.09d' }, 'ncit@26.09d/search?q=kin&nearby=on', { kind: 'search', text: 'kin' });
	const nearby = screen.getByRole<HTMLInputElement>('switch', { name: 'Nearby concepts' });
	expect(nearby.checked).toBe(true);
	expect(screen.getByRole('main').textContent).not.toContain('without them');

	await fireEvent.change(screen.getByRole('combobox', { name: 'Release' }), { target: { value: '1' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Change' }));
	await fireEvent.click(nearby);

	expect(kit.goto.mock.calls).toEqual([
		['/ncit@26.08e/search?q=kin&nearby=on'],
		['/ncit@26.09d/search?q=kin', { shallow: true, replace: true }]
	]);
});

const concepts = '/terminology/ncit@26.09d/concepts';
const problem = (type: string, status: number) => Response.json({ type: `/problems/${type}` }, { status });
const hit = (number: number) => ({
	code: `C${String(number)}`,
	stage: 'active' as const,
	childCount: 0,
	matched: 'P90'
});
const state = { terminology: 'ncit', version: '26.09d' };
const first = { state, license, hits: [hit(1)], total: 2, next: `${concepts}:search?page=2` };
/** What the service answers, by the beginning of what is asked; anything else is no concept and has no history. */
const answers = (known: Record<string, () => Response>) =>
	vi.fn((asked: string) => {
		const found = Object.entries(known).find(([beginning]) => asked.startsWith(beginning));
		return Promise.resolve(found ? found[1]() : problem('unknown-concept', 404));
	});
const searched = (text: string, fetch: ReturnType<typeof answers>, meaning = false) =>
	run(loadSearch, {
		fetch,
		parent: parent({ release: { ...now, meaning } }),
		url: at(`/ncit@26.09d/search?q=${text}`)
	});

describe('a search by meaning', () => {
	test('that has no answer now gives what the words find, says so, and asks by meaning the next time', async () => {
		let away = true;
		const fetch = answers({
			'/semantic/search': () =>
				away ? problem('search-unavailable', 503) : Response.json({ ...first, offered: 1, model: {}, texts: '' }),
			[`${concepts}:search`]: () => Response.json({ ...first, total: 1 })
		});
		const load = () => searched('kin', fetch, true);
		const data = await load();
		render(SearchRoute, { props: { data: data as never, params: {} as never } });

		expect(document.body.textContent).toContain(
			'The search by meaning did not answer just now, so only the words were searched.'
		);
		expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
		expect(screen.getAllByText('C1')).toHaveLength(1);
		away = false;
		way.back = true;
		const again = await load().finally(() => (way.back = false));
		expect(again).toMatchObject({ search: { meaning: { texts: '' } } });
	});

	test('that fails otherwise is not answered by words', async () => {
		const fetch = answers({
			'/semantic/search': () => problem('internal', 500),
			[`${concepts}:search`]: () => Response.json(first)
		});

		await expect(searched('kin', fetch, true)).rejects.toMatchObject({ type: '/problems/internal' });
	});
});

const unchanged = () => Response.json({ license, events: [], predecessors: [] });

describe('a search', () => {
	test.each([
		['a concept', 'c9 anatomy', { [`${concepts}/C9`]: () => Response.json({ concept: { name: 'Anatomy' } }) }, true],
		[
			'a concept of another name',
			'c9 b',
			{ [`${concepts}/C9`]: () => Response.json({ concept: { name: 'A' } }) },
			false
		],
		['a concept without a name', 'c9 b', { [`${concepts}/C9`]: () => Response.json({ concept: {} }) }, false],
		['the history', 'c9', { [`${concepts}/C9/history`]: unchanged }, true],
		['nothing', 'c9', {}, false],
		['no published history', 'c9', { [`${concepts}/C9/history`]: () => problem('history-not-published', 404) }, false]
	])('for a code that %s knows', async (_who, text, known, opens) => {
		const fetch = answers({ [`${concepts}:search`]: () => Response.json({ ...first, total: 1 }), ...known });
		const found = await searched(`${text}&view=graph`, fetch).catch((thrown: unknown) => thrown);

		if (opens) expect(isRedirect(found) && found.location).toBe('/ncit@26.09d/concepts/C9');
		else expect(found).toMatchObject({ kind: 'search', text, attribution: 'NCIt' });
	});

	test.each([
		['', {}, 'no text'],
		['kin', { [`${concepts}:search`]: () => problem('search-not-built', 404) }, 'not built'],
		['kin', { [`${concepts}:search`]: () => problem('invalid-request', 400) }, 'refused']
	])('for the text "%s" that finds nothing, says why', async (text, known, reason) => {
		expect(await searched(text, answers(known))).toMatchObject({ search: { reason }, attribution: undefined });
	});

	test('that has no answer now is for the error page, which offers to try again', async () => {
		const away = answers({ [`${concepts}:search`]: () => problem('search-unavailable', 503) });

		await expect(searched('kin', away)).rejects.toMatchObject({ passing: true });
	});

	test('keeps its rows for the way back, and reads anew for another text', async () => {
		let failing = true;
		const fetch = answers({
			[`${concepts}:search?page=2`]: () =>
				failing ? problem('internal-error', 500) : Response.json({ ...first, hits: [hit(2)], next: null }),
			[`${concepts}:search`]: () => Response.json(first)
		});
		const data = await searched('kin', fetch);
		const { unmount } = render(SearchRoute, { props: { data: data as never, params: {} as never } });
		await screen.findByText('C1');
		expect(screen.getAllByText('C1')).toHaveLength(1); // a concept without a name: its code stands once
		await fireEvent.click(screen.getByRole('button', { name: 'Show 1 more' }));
		expect((await screen.findByRole('alert')).textContent).toContain('did not come');
		failing = false;
		await fireEvent.click(screen.getByRole('button', { name: 'Show 1 more' }));
		await waitFor(() => {
			expect(document.activeElement?.textContent).toBe('C2');
		});
		unmount();

		const held = (data as unknown as { search: object }).search;
		way.back = true;
		expect(await searched('kin', fetch)).toHaveProperty('search', held);
		way.back = false;
		expect(await searched('kin', fetch)).not.toHaveProperty('search', held);
	});
});

describe('the concepts around the best results of a search', () => {
	const four = { ...first, hits: [1, 2, 3, 4].map(hit), total: 4, next: null };
	const none = { total: 0, concepts: [] };
	const child = (number: number) => ({ ...hit(number), of: 'C1' });

	test('are asked for once, for three, and hold no result shown; more than are read are owned up to', async () => {
		const siblings = { total: 12, concepts: [4, 11, 12, 13, 14].map(child) };
		const fetch = answers({
			[`${concepts}:nearby`]: () => Response.json({ parents: none, children: none, siblings }),
			[`${concepts}:search`]: () => Response.json(four)
		});
		const data = await searched('kin', fetch);
		Object.assign(kit.page, { url: at('/ncit@26.09d/search?q=kin&nearby=on') });
		render(SearchRoute, { props: { data: data as never, params: {} as never } }).unmount();
		render(SearchRoute, { props: { data: data as never, params: {} as never } });

		const list = await screen.findByRole('list', { name: 'Siblings 12' });
		expect([...list.querySelectorAll('a')].map((link) => link.textContent)).toEqual(['C11', 'C12', 'C13']);
		await fireEvent.click(screen.getByRole('button', { name: 'Show 1 more' }));
		expect(document.activeElement?.textContent).toBe('C14');
		const section = screen.getByRole('region', { name: 'Nearby concepts' }).textContent;
		expect(section).toContain('Only 5 are read here.');
		expect(section).toContain('1 more among the results.');
		expect(fetch.mock.calls.map(([path]) => path).filter((path) => path.includes('nearby'))).toEqual([
			`${concepts}:nearby?codes=C1,C2,C3`
		]);
	});
});

describe('a search by meaning', () => {
	const near = { ...hit(1), found: 'meaning', matched: 'P97', text: `A tumor ${'of bone '.repeat(40)}` };
	const model = { name: 'some/model', revision: 'r1' };
	const second = '/semantic/search?page=2';
	const page = {
		state,
		license,
		ranking: 'a package 1',
		model,
		texts: 'some texts, version 3',
		hits: [near],
		offered: 2,
		next: second
	};
	const byMeaning = (fetch: ReturnType<typeof answers>, more = '') =>
		run(loadSearch, {
			fetch,
			parent: parent({ release: { ...now, meaning: true } }),
			url: at(`/ncit@26.09d/search?q=kin${more}`)
		});

	test('shows a concept that the release lacks by its code, and the others as they are', async () => {
		const lost = { type: 'concept', code: 'C9', found: 'meaning', matched: 'P108', text: 'Kin' };
		const data = await byMeaning(
			answers({ '/semantic/search': () => Response.json({ ...page, hits: [lost, near], next: null }) })
		);
		render(SearchRoute, { props: { data: data as never, params: {} as never } });

		expect([...screen.getByRole('table').querySelectorAll('tbody td')].map((cell) => cell.textContent.trim())).toEqual([
			...['', 'not in this release', ''],
			...['Active', 'none', 'no children']
		]);
		expect(screen.getByRole('link', { name: 'C9' })).toBeTruthy();
	});

	test('says how each concept was found, names the model, and offers the best without a number of matches', async () => {
		const words = { ...near, code: 'C2', found: 'words-and-meaning', matched: 'P90', text: 'Kin' };
		const fetch = answers({
			[second]: () => Response.json({ ...page, hits: [words], next: null }),
			'/semantic/search': () => Response.json(page)
		});
		const data = await byMeaning(fetch);
		render(SearchRoute, { props: { data: data as never, params: {} as never } });

		const start = near.text.slice(0, 160).trimEnd();
		expect(screen.getByRole('table').textContent).toContain(`found by meaning: the definition “${start} …”`);
		await fireEvent.click(screen.getByRole('button', { name: 'Show 1 more' }));
		expect(await screen.findByText('found by words and meaning: the name “Kin”')).toBeTruthy();
		expect(document.body.textContent).toContain('2 of the 2 best');
		expect(document.body.textContent).toContain("in OncoSpec's order, not NCIt's");
		expect(document.body.textContent).toContain('some/model (r1)');
		expect(fetch.mock.calls.flat().filter((path) => path.startsWith('/semantic'))).toEqual([
			'/semantic/search?q=kin&types=concept&mode=hybrid&terminology=ncit@26.09d&stage=active',
			second
		]);
	});

	test('is by words where the switch is off or the release has no index for it', async () => {
		const fetch = answers({ [`${concepts}:search`]: () => Response.json({ ...first, total: 1, next: null }) });
		await byMeaning(fetch, '&meaning=off');
		await searched('kin', fetch);

		expect(fetch.mock.calls.filter(([path]) => path.startsWith('/semantic'))).toEqual([]);
		expect(fetch.mock.calls.filter(([path]) => /:search\?.*=active/.test(path))).toHaveLength(2);
	});
});

test('a search shows the types its hits state, one stated twice once, "none" without one; no batch', async () => {
	const hits = [{ ...hit(1), semanticTypes: ['Virus', 'Virus', 'Bacterium'] }, hit(2)];
	const fetch = answers({ [`${concepts}:search`]: () => Response.json({ ...first, hits, next: null }) });
	const data = await searched('typed', fetch);

	render(SearchRoute, { props: { data: data as never, params: {} as never } });

	const types = screen
		.getAllByRole('row')
		.slice(1)
		.map((row) => row.children[2]?.textContent.trim());
	expect(types).toEqual(['Virus, Bacterium', 'none']);
	expect(fetch.mock.calls.filter(([path]) => path.includes('batchGet'))).toEqual([]);
	expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
});

test('a search that was left and answers late does not take the place of the one shown, for the way back', async () => {
	const late = Promise.withResolvers<Response>();
	const fetch = vi.fn((asked: string) =>
		asked.includes('q=slow') ? late.promise : Promise.resolve(Response.json({ ...first, total: 1, next: null }))
	);
	const left = searched('slow', fetch);
	const shown = (await searched('quick', fetch)) as unknown as { search: object };
	late.resolve(Response.json({ ...first, total: 1, next: null }));
	await left;
	const asked = fetch.mock.calls.length;

	way.back = true;
	const back = (await searched('quick', fetch)) as unknown as { search: object };
	way.back = false;

	expect(fetch.mock.calls, 'asked anew: the late answer took its place').toHaveLength(asked);
	expect(back.search).toBe(shown.search);
});

test('a search that can no longer be made is not held for the way back with what it once found', async () => {
	let built = true;
	const fetch = answers({
		[`${concepts}:search`]: () =>
			built ? Response.json({ ...first, total: 1, next: null }) : problem('search-not-built', 404)
	});
	await searched('gone', fetch);
	built = false;
	expect(await searched('gone', fetch)).toMatchObject({ search: { reason: 'not built' } });

	way.back = true;
	const back = await searched('gone', fetch);
	way.back = false;

	expect(back).toMatchObject({ search: { reason: 'not built' } });
});

test('a search names what ordered its results, in the words of the API', async () => {
	const ranking = 'some-index 9.9, any word, bm25 over names, words as written v7';
	const page = { ...first, ranking, total: 1, next: null };
	const data = await searched('ordered', answers({ [`${concepts}:search`]: () => Response.json(page) }));

	render(SearchRoute, { props: { data: data as never, params: {} as never } });

	await waitFor(() => {
		expect(document.body.textContent).toContain(ranking);
	});
});

test('after a move the reader stands at the heading; an address the table writes is no move', () => {
	layout({});
	const heading = document.querySelector('main')?.appendChild(document.createElement('h1'));
	if (!heading) throw new Error('no main');
	heading.tabIndex = -1;

	for (const arrived of kit.arrivals) arrived({ type: 'goto', shallow: true });
	expect(document.activeElement).not.toBe(heading);
	for (const arrived of kit.arrivals) arrived({ type: 'link' });

	expect(document.activeElement).toBe(heading);
});

test('a concept follows its address, and writes what the reader changes back without a new step', async () => {
	const concept = { license, concept: { code: 'C9', name: 'Anatomy' } };
	const none = { total: 0, next: null, paths: [], concepts: [], relationships: [], results: [], dataElements: [] };
	const lists = { ...none, license, events: [], predecessors: [] };
	const parents = { ...lists, total: 1, parents: [{ code: 'C1', name: 'Part', edges: [] }] };
	const fetcher = (path: string) =>
		Promise.resolve(
			Response.json(
				path.endsWith('?view=full') ? concept : path.endsWith('/parents') ? parents : { ...lists, children: [] }
			)
		);
	const data = await run(loadConcept, { fetch: fetcher, parent: parent({ release: now }), params: { code: 'C9' } });
	const writeText = vi.fn(() => Promise.resolve());
	vi.stubGlobal('navigator', { clipboard: { writeText } });
	kit.page.url = at('/?filter=pa&size=1');
	render(ConceptRoute, { props: { data: data as never, params: {} as never } });
	expect(document.body.textContent).toContain('a part this page does not know: size.');
	expect(screen.getByText('Show the API requests')).toBeTruthy();

	await fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'part' } });
	await waitFor(() => {
		expect(kit.goto).toHaveBeenCalledWith('/ncit@26.09d/concepts/C9?filter=part', { shallow: true, replace: true });
	});
	await fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));

	expect(writeText).toHaveBeenCalledWith('http://localhost/ncit@26.09d/concepts/C9?filter=part');
	expect(document.body.textContent).not.toContain('concepts:batchGet');
	vi.unstubAllGlobals();
});

test.each([
	['while a move is under way', { to: {} }, 'C9'],
	['when another concept has just taken its place', { to: null }, 'C8']
])('a table writes no address %s', async (_when, moving, next) => {
	const lists = {
		total: 1,
		next: null,
		paths: [],
		concepts: [],
		license,
		events: [],
		predecessors: [],
		children: [],
		relationships: [],
		dataElements: []
	};
	const answer = { ...lists, concept: { code: 'C9' }, parents: [{ code: 'C1', name: 'Part', edges: [] }], results: [] };
	const fetcher = () => Promise.resolve(Response.json(answer));
	const data = await run(loadConcept, { fetch: fetcher, parent: parent({ release: now }), params: { code: 'C9' } });
	const { rerender } = render(ConceptRoute, { props: { data: data as never, params: {} as never } });
	await new Promise((resolve) => setTimeout(resolve));
	kit.goto.mockClear();

	const typed = fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'part' } });
	Object.assign(kit.navigating, moving);
	await typed;
	await rerender({ data: { ...data, code: next } as never });
	await new Promise((resolve) => setTimeout(resolve, 300)); // longer than the pause between two writes

	expect(kit.goto).not.toHaveBeenCalled();
});

test('the code of the open concept goes nowhere; another is searched, without the old `view`', async () => {
	layout({ release: 'ncit@26.09d', code: 'C15' }, '?view=table', { kind: 'concept' });
	const field = screen.getByRole<HTMLInputElement>('textbox', { name: 'Find a name or a code' });

	await fireEvent.input(field, { target: { value: ' c15 ' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Find' }));
	expect([field.value, kit.goto.mock.calls]).toEqual(['', []]);
	await fireEvent.input(field, { target: { value: 'C9' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Find' }));

	expect(kit.goto.mock.calls).toEqual([['/ncit@26.09d/search?q=C9']]);
});

test.each([
	['?view=graph&size=1', 'without them: size.'],
	['?view=grid', 'without them: view.']
])('the page of a code the release does not hold, at %s, ends "%s"', (search, told) => {
	Object.assign(kit.page, { params: { code: 'C999' }, url: at(`/${search}`), data: { kind: 'absent' } });
	const data = { releases: [now] };
	render(Layout, { props: { data: data as never, params: {} as never, children: (() => undefined) as never } });

	expect(screen.getByRole('main').textContent).toContain(told);
});

test('the code of a page that failed can be opened again', async () => {
	Object.assign(kit.page, { error: { message: 'away' } });
	layout({ release: 'ncit@26.09d', code: 'C15' });

	await fireEvent.input(screen.getByRole('textbox', { name: 'Find a name or a code' }), { target: { value: 'C15' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Find' }));

	expect(kit.goto.mock.calls).toEqual([['/ncit@26.09d/search?q=C15']]);
});

test.each([
	['neither the release nor its history knows', 'is searched', {}, [['/ncit@26.09d/search?q=C3']]],
	[
		'the release does not hold, in a release without its history',
		'is searched',
		{ '/history': () => problem('history-not-published', 404) },
		[['/ncit@26.09d/search?q=C3']]
	],
	[
		'only the history knows',
		'goes nowhere',
		{ '/history': () => Response.json({ license, events: [], predecessors: [] }) },
		[]
	]
])('on the page of a code that %s, the same text typed into Find %s', async (_which, _then, known, moves) => {
	const fetcher = answers(
		Object.fromEntries(Object.entries(known).map(([end, body]) => [`${concepts}/C3${end}`, body]))
	);
	const loaded = await run(loadConcept, { fetch: fetcher, parent: parent({ release: now }), params: { code: 'C3' } });
	expect(loaded).toMatchObject({ kind: 'absent' });
	layout({ release: 'ncit@26.09d', code: 'C3' }, '', loaded as object);

	await fireEvent.input(screen.getByRole('textbox', { name: 'Find a name or a code' }), { target: { value: 'C3' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Find' }));

	expect(kit.goto.mock.calls).toEqual(moves);
});

// The stage of a search (#203, D45).

const stagesOf = (path: string) => at(path).searchParams.getAll('stage').sort();
/** The stage of a request for what is left out: a search for one stage that is not "active". */
const leftOut = (path: string) => {
	const [stage, ...more] = stagesOf(path);
	return path.includes('search') && !more.length && stage !== 'active' ? stage : undefined;
};
const named = (number: number, name: string, stage = 'active') => ({ ...hit(number), name, stage });
const answer = (hits: object[], total = hits.length) => Response.json({ ...first, hits, total, next: null });
const meant = { model: { name: 'm', revision: 'r' }, texts: 't', ranking: 'r', offered: 1 };

/** A service that answers a search with `found` by words and by meaning, and each stage left out with `left`. */
const service = (left: (stage: string) => Response | Promise<Response>, found = [named(1, 'Kin')]) =>
	vi.fn((asked: string) => {
		if (asked.startsWith('/semantic/search')) {
			const hits = found.map((one) => ({ ...one, found: 'words-and-meaning', text: one.name }));
			return Promise.resolve(Response.json({ state, license, hits, next: null, ...meant }));
		}
		const stage = leftOut(asked);
		if (stage) return Promise.resolve(left(stage));
		return Promise.resolve(asked.startsWith(`${concepts}:search`) ? answer(found) : problem('unknown-concept', 404));
	});

/** Loads the search at the address and shows it, as the router does. */
async function shown(query: string, fetch: ReturnType<typeof service>, meaning = false) {
	const url = at(`/ncit@26.09d/search?${query}`);
	const data = await run(loadSearch, { fetch, parent: parent({ release: { ...now, meaning } }), url });
	Object.assign(kit.page, { url, params: { release: 'ncit@26.09d' } });
	render(SearchRoute, { props: { data: data as never, params: {} as never } });
}
const told = () => document.body.textContent.replace(/\s+/g, ' ');

test.each(
	[
		['', ['active'], ['deprecated', 'obsolete', 'retired']],
		['&upto=deprecated', ['active', 'deprecated'], ['obsolete', 'retired']],
		['&upto=obsolete', ['active', 'deprecated', 'obsolete'], ['retired']],
		['&upto=retired', [], []],
		['&upto=gone', ['active'], ['deprecated', 'obsolete', 'retired']]
	].flatMap((row) => [false, true].map((meaning) => [...row, meaning] as [string, string[], string[], boolean]))
)('"%s" searches the stages %j and counts %j by words (by meaning: %s)', async (upto, searched, counted, meaning) => {
	const fetch = service(() => answer([], 0));

	await shown(`q=kin${upto}`, fetch, meaning);

	const asked = () => fetch.mock.calls.map(([path]) => path).filter((path) => path.includes('search'));
	await waitFor(() => {
		expect(asked().map(leftOut).filter(Boolean).sort()).toEqual(counted);
		expect(
			asked()
				.filter((path) => !leftOut(path))
				.map(stagesOf)
		).toEqual([searched]);
	});
	for (const path of asked().filter(leftOut)) {
		expect(path.startsWith(`${concepts}:search?`)).toBe(true);
		expect([at(path).searchParams.get('q'), at(path).searchParams.get('match')]).toEqual(['kin', 'any']);
	}
	// The numbers are of words: what a search by meaning leaves out is more than that.
	await waitFor(() => {
		expect(told()).toContain(
			meaning && counted.length ? 'concepts; none of them has one of the words.' : 'Nothing is left out.'
		);
	});
	if (meaning && counted.length) expect(told()).not.toContain('Nothing is left out');
});

test('the results do not wait for the numbers of what is left out, which then stand by stage', async () => {
	const totals: Record<string, number> = { deprecated: 0, obsolete: 7, retired: 119 };
	const late = Promise.withResolvers<undefined>();
	const fetch = service(async (stage) => {
		await late.promise;
		return answer([], totals[stage]);
	});

	await shown('q=kin', fetch);

	expect(await screen.findByRole('link', { name: 'Kin' })).toBeTruthy();
	expect(told()).not.toMatch(/\d (obsolete|retired)/);
	late.resolve(undefined);
	await waitFor(() => {
		expect(told()).toContain('Left out: 7 obsolete and 119 retired concepts with at least one of the words');
	});
});

test('a release whose index the service has not open says that, not that it has none', async () => {
	const unbuilt = () => Promise.resolve(problem('search-not-built', 404));

	await shown('q=kin', vi.fn(unbuilt));

	expect(told()).toContain(
		'The names of this release cannot be searched: the service has no search index of this release open.'
	);
});

test.each([
	['one of the requests fails', (stage: string) => stage === 'retired', 'internal-error', 500, false],
	['the search by words is not built', () => true, 'search-not-built', 404, true]
])('where %s, the results stay and the stages left out are named without numbers', async (...row) => {
	const [, fails, type, status, meaning] = row;
	const fetch = service((stage) => (fails(stage) ? problem(type, status) : answer([], 5)));

	await shown('q=kin', fetch, meaning);

	await waitFor(() => {
		expect(told()).toMatch(/Left out:[^.\d]*deprecated[^.\d]*obsolete[^.\d]*retired/);
	});
	expect(screen.getByRole('link', { name: 'Kin' })).toBeTruthy();
});

test('the meanings of the statuses are read once the reader opens them, and again where they did not come', async () => {
	const search = service(() => answer([], 0));
	let away = true;
	const fetch = vi.fn((asked: string) => {
		const code = /concepts\/(C4363[4-7])$/.exec(asked)?.[1];
		if (!code) return search(asked);
		if (away) return Promise.reject(new Error('away'));
		if (code === 'C43637') return Promise.resolve(problem('unknown-concept', 404));
		const definitions = code === 'C43636' ? undefined : [{ type: 'DEFINITION', value: `Meaning of ${code}.` }];
		return Promise.resolve(Response.json({ concept: { code, definitions } }));
	});
	await shown('q=kin', fetch);
	const part = screen.getByText('What do these words mean?').closest('details');
	if (!part) throw new Error('no such part');
	expect(fetch.mock.calls.filter(([path]) => path.includes('C4363'))).toEqual([]);

	part.open = true;
	await fireEvent(part, new Event('toggle'));
	const again = await screen.findByRole('button', { name: 'Try again' });
	away = false;
	await fireEvent.click(again);

	await waitFor(() => {
		expect(told()).toContain('Obsolete C43634 “Meaning of C43634.”');
	});
	expect(part.textContent.match(/This release has no definition of it\./g)).toHaveLength(2);
	await fireEvent(part, new Event('toggle'));
	expect(fetch.mock.calls.filter(([path]) => path.includes('C4363'))).toHaveLength(8);
});

test.each([
	['words', false],
	['meaning', true]
])('by %s, a left-out concept named as typed stands above the results', async (_kind, meaning) => {
	const left: Record<string, object[]> = {
		deprecated: [],
		obsolete: [named(8, 'Old Kin Tumor', 'obsolete')],
		retired: [named(7, 'Old Kin', 'retired')]
	};
	const fetch = service((stage) => answer(left[stage] ?? []), [named(1, 'Old Kin')]);

	await shown('q=old%20KIN', fetch, meaning);

	await waitFor(() => {
		expect(told()).toContain('shown because its name is what you typed');
	});
	const links = screen.getAllByRole('link', { name: 'Old Kin' });
	expect(links.map((link) => link.getAttribute('href'))).toEqual([
		'/ncit@26.09d/concepts/C7',
		'/ncit@26.09d/concepts/C1'
	]);
	const [above] = links;
	if (!above) throw new Error('no link');
	expect(above.compareDocumentPosition(screen.getByRole('table')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
	expect(screen.getByRole('table').contains(above)).toBe(false);
	expect(told()).toContain('Retired');
	expect(screen.queryByRole('link', { name: 'Old Kin Tumor' })).toBeNull();
});

test('the stage of a search goes along to the next search, to another release and through the switch', async () => {
	layout({ release: 'ncit@26.09d' }, 'ncit@26.09d/search?q=kin&upto=retired', { kind: 'search', text: 'kin' });
	expect(screen.getByRole('main').textContent).not.toContain('without them');

	await fireEvent.change(screen.getByRole('combobox', { name: 'Release' }), { target: { value: '1' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Change' }));
	await fireEvent.click(screen.getByRole('switch', { name: 'Nearby concepts' }));
	await fireEvent.input(screen.getByRole('textbox', { name: 'Find a name or a code' }), {
		target: { value: 'bone' }
	});
	await fireEvent.click(screen.getByRole('button', { name: 'Find' }));

	// The order of the parameters is not the behaviour.
	const went = (kit.goto.mock.calls as unknown as [string][]).map(([path]) => {
		const { pathname, searchParams } = at(path);
		return [pathname, Object.fromEntries(searchParams)];
	});
	expect(went).toEqual([
		['/ncit@26.08e/search', { q: 'kin', upto: 'retired' }],
		['/ncit@26.09d/search', { q: 'kin', nearby: 'on', upto: 'retired' }],
		['/ncit@26.09d/search', { q: 'bone', upto: 'retired' }]
	]);
});

test('another value of the stage is not followed, and the page says so', () => {
	layout({ release: 'ncit@26.09d' }, 'ncit@26.09d/search?q=kin&upto=gone', { kind: 'search', text: 'kin' });

	expect(screen.getByRole('main').textContent).toContain('without them: upto.');
});

/** A service that has `all` concepts with all of the words and `any` with some, whatever stages are asked. */
const ofWords = (all: number, any: number) =>
	vi.fn((asked: string) => {
		if (!asked.startsWith(`${concepts}:search`)) return Promise.resolve(problem('unknown-concept', 404));
		const total = at(asked).searchParams.get('match') === 'all' ? all : any;
		return Promise.resolve(answer(total ? [named(total, `Kin ${String(total)}`)] : [], total));
	});
const matchesOf = (fetch: ReturnType<typeof ofWords>) =>
	fetch.mock.calls
		.map(([path]) => path)
		.filter((path) => path.includes(':search') && stagesOf(path).join() === 'active')
		.map((path) => at(path).searchParams.get('match'));
const offer = () => screen.queryByRole('link', { name: /Show also those with some of the words/ });

describe('a search of several words', () => {
	test('asks for all of them first, says so, and offers those with some, with their number', async () => {
		const fetch = ofWords(2, 1005);

		await shown('q=kin%20bone', fetch);

		await waitFor(() => {
			expect(offer()?.textContent).toContain('1,005 concepts');
		});
		const link = at(offer()?.getAttribute('href') ?? '');
		expect([link.pathname, link.searchParams.get('q'), link.searchParams.get('words')]).toEqual([
			'/ncit@26.09d/search',
			'kin bone',
			'some'
		]);
		expect(told()).toContain('Concepts with all of these words in one of their names');
		expect(told()).toContain('1 of 2 concepts with all of the words');
		expect(told()).not.toContain('These have some of them');
		expect(matchesOf(fetch)).toEqual(['all', 'any']);
		await waitFor(() => {
			expect(told()).toContain('Left out: 2 deprecated, 2 obsolete and 2 retired concepts with all of the words');
		});
		const left = fetch.mock.calls.map(([path]) => path).filter((path) => leftOut(path));
		expect(left.map((path) => at(path).searchParams.get('match'))).toEqual(['all', 'all', 'all']);
	});

	test('offers nothing more where those with some are no more', async () => {
		await shown('q=kin%20bone', ofWords(2, 2));

		await waitFor(() => {
			expect(offer()).toBeNull();
		});
		expect(told()).toContain('with all of the words');
	});
});

describe('a search of several words that no concept has all of', () => {
	test.each([
		['', 'No active concept has all of these words in one name. These have some of them.'],
		['&upto=obsolete', 'No active or deprecated or obsolete concept has all of these words in one name.'],
		['&upto=retired', 'No concept has all of these words in one name. These have some of them.']
	])('that finds none with all of them "%s" shows those with some and says so', async (upto, said) => {
		const fetch = ofWords(0, 7);

		await shown(`q=kin%20bone${upto}`, fetch);

		expect(told()).toContain(said);
		expect(told()).toContain('Concepts with any of these words in one of their names');
		expect(told()).toContain('1 of 7 concepts with at least one of the words');
		expect(offer()).toBeNull();
		const asked = fetch.mock.calls.map(([path]) => at(path).searchParams).filter((query) => query.has('match'));
		expect(asked.filter((query) => query.get('match') === 'all')).toHaveLength(1);
		if (upto !== '&upto=retired') {
			await waitFor(() => {
				expect(told()).toMatch(/Left out: [^.]*concepts? with at least one of the words/);
			});
		}
	});

	test('that finds nothing either way says that no name holds any of them', async () => {
		await shown('q=kin%20bone', ofWords(0, 0));

		await waitFor(() => {
			expect(told()).toContain('No name holds any of these words.');
		});
		expect(told()).not.toContain('These have some of them');
		expect(offer()).toBeNull();
	});

	test('with `words=some` in the address asks for those with some alone, and says so', async () => {
		const fetch = ofWords(2, 7);

		await shown('q=kin%20bone&words=some', fetch);

		expect(matchesOf(fetch)).toEqual(['any']);
		expect(told()).toContain('Concepts with any of these words in one of their names');
		expect(told()).toContain('1 of 7 concepts with at least one of the words');
		expect(told()).not.toContain('These have some of them');
		expect(offer()).toBeNull();
	});
});

describe('the words of a search, as they are split', () => {
	test.each(['kin', 'Kin%C3%A9', '%28kin%29'])('a text of one word, "%s", needs none of this', async (text) => {
		const fetch = ofWords(0, 7);

		await shown(`q=${text}`, fetch);

		expect(matchesOf(fetch)).toEqual(['any']);
		expect(told()).toContain('with any of these words');
		expect(told()).not.toContain('These have some of them');
		expect(offer()).toBeNull();
	});

	test.each(['HER2%2Fneu', 'CD8%2B%20cell'])('signs separate words, so "%s" has several', async (text) => {
		const fetch = ofWords(2, 7);

		await shown(`q=${text}`, fetch);

		expect(matchesOf(fetch)[0]).toBe('all');
	});

	test('for "IL-2" says that it was searched as "IL" and "2", since signs separate words', async () => {
		const fetch = ofWords(2, 7);

		await shown('q=IL-2', fetch);

		expect(matchesOf(fetch)[0]).toBe('all');
		expect(told()).toContain(
			'Letter case and accents make no difference, and signs separate words, so “IL-2” is searched as “IL” and “2”.'
		);
	});
});

describe('the words of a search, by its other ways', () => {
	test('is held for the way back apart from the one with some of the words', async () => {
		const fetch = ofWords(2, 7);
		const load = (query: string) =>
			run(loadSearch, { fetch, parent: parent({ release: now }), url: at(`/ncit@26.09d/search?${query}`) });
		const all = (await load('q=held%20words')) as unknown as { search: object };
		const any = (await load('q=held%20words&words=some')) as unknown as { search: object };
		const asked = fetch.mock.calls.length;

		way.back = true;
		const again = [await load('q=held%20words'), await load('q=held%20words&words=some')] as unknown as {
			search: object;
		}[];
		way.back = false;

		expect(again.map(({ search }) => search)).toEqual([all.search, any.search]);
		expect(fetch.mock.calls).toHaveLength(asked);
	});

	test('by meaning that does not answer follows the same rule', async () => {
		const byWords = ofWords(2, 7);
		const away = vi.fn((asked: string) =>
			asked.startsWith('/semantic/search') ? Promise.resolve(problem('search-unavailable', 503)) : byWords(asked)
		);

		await shown('q=kin%20bone', away, true);

		expect(matchesOf(byWords)[0]).toBe('all');
		expect(told()).toContain('with all of the words');
		expect(offer()).not.toBeNull();
		cleanup();
	});

	test('by meaning compares any word, says so, and counts what is left out that way', async () => {
		const fetch = service(() => answer([named(2, 'Old', 'retired')], 3));

		await shown('q=kin%20bone', fetch, true);

		await waitFor(() => {
			expect(told()).toContain('with at least one of the words');
		});
		expect(told()).toContain('A concept need not have all of the words.');
		expect(told()).toContain('so “IL-2” is searched as “IL” and “2”.');
		expect(fetch.mock.calls.map(([path]) => at(path).searchParams.get('match')).filter(Boolean)).toEqual([
			'any',
			'any',
			'any'
		]);
		expect(offer()).toBeNull();
	});
});
