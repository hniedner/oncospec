import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import type { Release } from '#lib/address.ts';
import { way } from '#lib/way.ts';
import { load } from './[release]/data-elements/[item]/+page';
import Route from './[release]/data-elements/[item]/+page.svelte';
import Layout from './+layout.svelte';
import {
	conceptAnswer,
	concept,
	COUNTS,
	countsAnswer,
	domain,
	element,
	ELEMENT,
	elementAnswer,
	EXPORT,
	freeDomain,
	GROUPS,
	ITEM,
	objectClassAnswer,
	property,
	propertyAnswer,
	related,
	relatedAnswer,
	ROWS,
	state,
	valueDomain,
	valueDomainAnswer,
	VALUES,
	valuesAnswer,
	type ComponentWord,
	type DomainWord,
	type List,
	type Related
} from './data-element.support.ts';

// SvelteKit's router runs in a browser alone, where the browser tests meet it. Here its place is taken by what it gives.
const kit = vi.hoisted(() => ({
	page: { params: {}, url: new URL('http://localhost/'), data: {}, error: null },
	navigating: { to: null as object | null },
	goto: vi.fn<(to: string | URL, options?: object) => Promise<void>>(() => Promise.resolve()),
	replaceState: vi.fn<(to: string | URL, state: object) => void>()
}));
vi.mock('$app/state', () => ({ page: kit.page, navigating: kit.navigating }));
vi.mock('$app/navigation', () => ({
	onNavigate: vi.fn(),
	beforeNavigate: vi.fn(),
	afterNavigate: vi.fn(),
	goto: kit.goto,
	replaceState: kit.replaceState
}));

const now: Release = { terminology: 'ncit', version: '26.09d', current: true };
const past: Release = { terminology: 'ncit', version: '26.08e', current: false };
const VALUES_AT = '/registry/value-domains/830001@1/permissible-values';
const PAGE = `/ncit@26.09d/data-elements/${ITEM}`;

beforeEach(() => {
	// jsdom has none; the sizes it would tell are all 0 here.
	vi.stubGlobal(
		'ResizeObserver',
		class {
			observe = vi.fn();
			disconnect = vi.fn();
		}
	);
	Object.assign(kit.page, { params: {}, url: new URL(PAGE, 'http://localhost'), data: {}, error: null });
	kit.goto.mockClear();
	kit.replaceState.mockClear();
	kit.navigating.to = null;
	way.back = false;
});

afterEach(() => {
	vi.unstubAllGlobals();
});

type Answer = (asked: URL) => Response | Promise<Response>;
const problem = (type: string, status: number) => Response.json({ type: `/problems/${type}` }, { status });
const never = () => new Promise<Response>(() => undefined);
const listed: List = { rows: ROWS, counts: COUNTS };

/** A service that holds one element, by the path of what is asked; a test changes single answers. */
function service(list: List = listed, changed: Record<string, Answer> = {}) {
	const asked: URL[] = [];
	const answers: Record<string, Answer> = {
		[ELEMENT]: () => Response.json(elementAnswer),
		'/registry/data-element-concepts/800001@1': () => Response.json(conceptAnswer),
		'/registry/object-classes/810001@1': () => Response.json(objectClassAnswer),
		'/registry/properties/820001@1': () => Response.json(propertyAnswer),
		'/registry/value-domains/830001@1': () => Response.json(valueDomainAnswer),
		[VALUES_AT]: () => Response.json(valuesAnswer),
		[`${ELEMENT}/related-counts`]: () => Response.json(countsAnswer(list)),
		[`${ELEMENT}/related`]: (url) => Response.json(relatedAnswer(list, url.searchParams)),
		...changed
	};
	const fetch = ((path: string) => {
		const url = new URL(path, 'http://localhost');
		asked.push(url);
		const answer = answers[decodeURIComponent(url.pathname)];
		return Promise.resolve(answer ? answer(url) : problem('unknown-registry-item', 404));
	}) as typeof globalThis.fetch;
	const askedFor = (end: string) => asked.filter(({ pathname }) => decodeURIComponent(pathname).endsWith(end));
	return { fetch, asked, askedFor };
}

const loaded = (fetch: typeof globalThis.fetch, item = ITEM, release = now) =>
	Promise.resolve(
		load({ depends: vi.fn(), fetch, params: { item }, parent: () => Promise.resolve({ release }) } as never)
	);

async function open(list: List = listed, changed: Record<string, Answer> = {}) {
	const held = service(list, changed);
	const data = await loaded(held.fetch);
	const view = render(Route, { props: { data: data as never, params: {} as never } });
	return { ...held, data, ...view };
}

/** The frame around the page, with its footer and what it says of an address. */
function frame(data: unknown) {
	Object.assign(kit.page, { params: { release: 'ncit@26.09d', item: ITEM }, data });
	render(Layout, {
		props: { data: { releases: [now, past] } as never, params: {} as never, children: (() => undefined) as never }
	});
}

const words = (text: string | null | undefined) => (text ?? '').replace(/\s+/g, ' ').trim();
const shown = () => words(document.body.textContent);
/** The text of an element with a space between its parts, however the page writes them. */
function text(node: Node): string {
	return words(
		node.nodeType === Node.TEXT_NODE ? node.textContent : Array.from(node.childNodes, text).join(' ')
	).replace(/ ([,.])/g, '$1');
}
const box = (name: string) => screen.getByRole('region', { name });
const links = (name: string) =>
	within(box(name))
		.queryAllByRole('link')
		.map((link) => [words(link.textContent), link.getAttribute('href')]);
const concepts = (code: string) => `/ncit@26.09d/concepts/${code}`;

/** The table of the related elements: the one with a column of data elements; the grid is another. */
const table = () => {
	const found = screen
		.queryAllByRole('table')
		.find((one) => within(one).queryByRole('columnheader', { name: /^Data element/ }));
	if (!found) throw new Error('no table of related data elements');
	return found;
};
/** The cells of the row of one related element. */
const cells = (name: string) => {
	const row = within(table()).getByRole('link', { name }).closest('tr');
	if (!row) throw new Error(`no row of ${name}`);
	return [...row.querySelectorAll('th, td')];
};
const cell = (name: string, column: number): Element => {
	const found = cells(name)[column];
	if (!found) throw new Error(`no cell ${String(column)} of ${name}`);
	return found;
};
const names = () =>
	within(table())
		.queryAllByRole('link')
		.map((link) => words(link.textContent));
/** The tables of the related elements; that of the values is another. */
const relatedTables = () => within(box('Related data elements')).queryAllByRole('table');
/** The rows and the grid stand: two answers, and either can come first. */
const rowsStand = () =>
	waitFor(() => {
		expect(names().length).toBeGreaterThan(0);
		expect(relatedTables()).toHaveLength(2);
	});

/** A field of the grid, by the start of its name. */
const field = (objectClass: string, property: string) =>
	screen.getByRole('button', {
		name: new RegExp(`^\\d+ data elements?: object class ${objectClass}, property ${property}(;|$)`)
	});
const GROUP_BUTTONS = {
	same: /^same(?! words)/,
	overlap: /^overlap/,
	some: /^some in common/,
	words: /^same words/,
	'not-related': /^not related/
};
const group = (name: keyof typeof GROUP_BUTTONS) => screen.getByRole('button', { name: GROUP_BUTTONS[name] });
const pressed = (button: HTMLElement) => button.getAttribute('aria-pressed');

/** The query of the address the page wrote last, without a new step in the history. */
function written(): Record<string, string> | undefined {
	const replaced = kit.goto.mock.calls.filter(([, options]) => (options as { replace?: boolean } | undefined)?.replace);
	const last = [...replaced, ...kit.replaceState.mock.calls].at(-1)?.[0];
	if (last === undefined) return undefined;
	const url = new URL(last, 'http://localhost');
	expect(decodeURIComponent(url.pathname)).toBe(PAGE);
	return Object.fromEntries(url.searchParams);
}

/** The words the page last asked the list for, each filter sorted. */
const filters = (asked: URL[]) => {
	const url = asked.at(-1);
	return Object.fromEntries(
		['objectClass', 'property', 'valueDomain'].flatMap((name) => {
			const value = url?.searchParams.get(name);
			return value ? [[name, value.split(',').sort()]] : [];
		})
	);
};

test.each(['700001', '700001@', 'C15', '0@1', '700001@1.12345'])('%s is no page of a data element', async (item) => {
	await expect(loaded(service().fetch, item)).rejects.toMatchObject({ status: 404 });
});

test('the element is shown with its name, id, statuses, context, definition and preferred question', async () => {
	await open();

	const heading = screen.getByRole('heading', { level: 1 });
	expect(heading.textContent).toBe('Widget Colour Category');
	expect(heading.nextElementSibling?.textContent).toBe(ITEM);
	expect(document.title).toBe(`Widget Colour Category ${ITEM} · OncoSpec`);
	for (const told of [ITEM, 'RELEASED', 'Qualified', 'DEMO', 'The colour a widget is filed under.']) {
		expect(shown()).toContain(told);
	}
	expect(shown()).toContain('What colour is the widget?');
	expect(shown()).not.toContain('Which shade?');
});

test('the element copies its id with its name, and the address of its page', async () => {
	const writeText = vi.fn(() => Promise.resolve());
	vi.stubGlobal('navigator', { clipboard: { writeText } });
	await open();

	await fireEvent.click(screen.getByRole('button', { name: /^Copy .*name/ }));
	await fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));

	expect(writeText.mock.calls).toEqual([[`${ITEM} Widget Colour Category`], [`http://localhost${PAGE}`]]);
});

test('the element has a box for the object class, its concepts in the order of the export, each with what the release says of it', async () => {
	await open();
	const oc = await screen.findByRole('region', { name: 'Object class' });

	expect(oc.textContent).toContain('Painted Widget');
	// A concept the release lacks and a code that is not NCIt's are no links.
	expect(links('Object class')).toEqual([
		['Painted', concepts('C1002')],
		['Widget', concepts('C1001')],
		['Bygone Widget', concepts('C1003')]
	]);
	expect(text(oc)).toMatch(/Painted[^]*Widget[^]*primary/);
	expect(text(oc)).toMatch(/Retired[^]*Bygone Widget[^]*history of this release is not published[^]*Vanished Widget/);
	expect(text(oc)).toContain('MedDRA');
	expect(text(oc)).not.toContain('NCI Thesaurus'); // a checked concept needs no system word
	expect(text(oc)).toContain('10000001');
	expect(within(oc).getAllByText('primary')).toHaveLength(1);
	expect(within(oc).getAllByText('Retired')).toHaveLength(1);
});

test('the element has a box for the property and one for the value domain, with type, datatype and values', async () => {
	await open();
	await screen.findByRole('region', { name: 'Value domain' });

	expect(links('Property')).toEqual([['Colour', concepts('C2001')]]);
	expect(links('Value domain')).toEqual([['Category', concepts('C3001')]]);
	for (const told of ['Colour List', 'Enumerated', 'CHARACTER', '23 permissible values']) {
		expect(text(box('Value domain'))).toContain(told);
	}
	expect(text(box('Value domain'))).not.toContain('free entry');
});

test('a part without a long name has its preferred name, a code is linked without blanks, an unstated system is said', async () => {
	const unnamed = {
		id: '820001',
		version: '1',
		preferredName: 'OUTER_COLOUR',
		concepts: [
			concept('property', ' C2001 ', 'Colour'),
			{ system: 'unknown', code: 'X1', role: 'property', name: 'Stray', primary: false }
		]
	};
	await open(listed, {
		'/registry/properties/820001@1': () => Response.json({ ...propertyAnswer, property: unnamed })
	});
	await screen.findByRole('region', { name: 'Property' });

	expect(text(box('Property'))).toContain('OUTER_COLOUR');
	expect(links('Property')).toEqual([['Colour', concepts('C2001')]]);
	expect(text(box('Property'))).toContain('terminology not stated');
	expect(text(box('Property'))).not.toContain('unknown');
});

const entries = () =>
	within(box('Permissible values'))
		.getAllByRole('row')
		.slice(1)
		.map((row) => text(row));

test('a concept that is no longer for new use stands apart, with its stage and what took its place', async () => {
	await open();
	await screen.findByText('red');

	const [red = '', mauve = ''] = entries();
	expect(red).toBe(
		'red Meaning of red Name of C4001 C4001 Retired Name of C4002 C4002 Replaced by Modern Shade C4003 Retired'
	);
	expect(mauve).toBe(
		'mauve Meaning of mauve Obsolete Name of C4004 C4004 The release names no concept in its place. ' +
			'Retired Name of C4005 C4005 The release names no concept in its place. C4006 not in NCIt 26.09d'
	);
	expect(links('Permissible values').slice(0, 5)).toEqual([
		['Name of C4001', concepts('C4001')],
		['Name of C4002', concepts('C4002')],
		['Modern Shade', concepts('C4003')],
		['Name of C4004', concepts('C4004')],
		['Name of C4005', concepts('C4005')]
	]);
});

test('a concept that the export names otherwise than the release has both names', async () => {
	const held = {
		...property,
		concepts: [
			{ ...concept('property', 'C2001', 'Colour'), check: { stage: 'active' as const, name: 'Hue' } },
			{ ...concept('property', 'C2002', 'Shade '), check: { stage: 'active' as const, name: 'shade' } }
		]
	};
	await open(listed, { '/registry/properties/820001@1': () => Response.json({ ...propertyAnswer, property: held }) });
	await screen.findByRole('region', { name: 'Property' });

	expect(text(box('Property'))).toContain('Colour C2001 in NCIt 26.09d: Hue');
	expect(text(box('Property'))).not.toContain(': shade');
});

test('without a published history a retired concept says that its replacement is not known', async () => {
	const values = [
		{
			value: 'red',
			meaning: {
				id: '1',
				version: '1',
				concepts: [{ system: 'NCI Thesaurus', code: 'C4002', role: 'value meaning', check: { stage: 'retired' } }]
			}
		}
	];
	await open(listed, { [VALUES_AT]: () => Response.json({ ...valuesAnswer, total: 1, values }) });

	expect(await screen.findByText(/^The history of this release is not published/)).toBeTruthy();
});

test('the values stand in the order of the export, 20 at first and the rest on request, each with its codes', async () => {
	const { askedFor } = await open();
	await screen.findByText('red');
	expect(askedFor('/permissible-values').map(({ search }) => search)).toEqual(['?terminology=ncit@26.09d']);
	expect(entries()).toHaveLength(20);
	expect(text(box('Permissible values'))).toContain('20 of 23, in the order of the export');
	expect(entries().slice(2, 4)).toEqual([
		'foreign until 2009-05-31 Meaning of foreign 10000002 MedDRA',
		'plain Meaning of plain none named'
	]);

	await fireEvent.click(within(box('Permissible values')).getByRole('button', { name: 'Show 3 more' }));

	await waitFor(() => {
		expect(entries().map((row) => row.split(' Meaning')[0])).toEqual(
			VALUES.map(({ value, endDate }) => (endDate ? `${value} until ${endDate}` : value))
		);
	});
	expect(within(box('Permissible values')).queryByRole('button')).toBeNull();
});

test('values that do not come are said to have failed, the page stays, and a new try reads them', async () => {
	let away = true;
	await open(listed, {
		[VALUES_AT]: () => (away ? problem('store-unavailable', 503) : Response.json(valuesAnswer))
	});
	expect(await screen.findByText('The values did not come.')).toBeTruthy();
	expect(box('Object class')).toBeTruthy();
	away = false;

	await fireEvent.click(within(box('Permissible values')).getByRole('button', { name: 'Try again' }));

	expect(await screen.findByText('red')).toBeTruthy();
	expect(document.activeElement?.textContent).toBe('Permissible values');
});

test('an element with a value domain of free entries says so, with the unit', async () => {
	const free = { ...valueDomain, type: 'Non-enumerated', datatype: 'NUMBER', unitOfMeasure: 'mg', valueCount: 0 };
	await open(listed, {
		'/registry/value-domains/830001@1': () => Response.json({ ...valueDomainAnswer, valueDomain: free })
	});
	await screen.findByRole('region', { name: 'Value domain' });

	for (const told of ['free entry', 'NUMBER', 'mg']) expect(text(box('Value domain'))).toContain(told);
	expect(text(box('Value domain'))).not.toContain('permissible value');
	expect(screen.queryByRole('region', { name: 'Permissible values' })).toBeNull();
});

test('the element reads its concepts with the release of the address', async () => {
	const held = service();
	const data = await loaded(held.fetch, ITEM, past);
	render(Route, { props: { data: data as never, params: {} as never } });
	await rowsStand();

	const released = ['810001@1', '820001@1', '830001@1', '/related', '/related-counts'];
	for (const end of released) {
		expect([end, held.askedFor(end)[0]?.searchParams.get('terminology')]).toEqual([end, 'ncit@26.08e']);
	}
	expect(held.askedFor(ITEM)[0]?.searchParams.get('view')).toBe('full');
	expect(links('Property')).toEqual([['Colour', '/ncit@26.08e/concepts/C2001']]);
});

test('the element is read before anything of the related ones is asked', async () => {
	let answer: (response: Response) => void = () => undefined;
	const held = service(listed, { [ELEMENT]: () => new Promise<Response>((resolve) => (answer = resolve)) });
	const loading = loaded(held.fetch);
	await new Promise((resolve) => setTimeout(resolve));

	expect(held.asked.map(({ pathname }) => decodeURIComponent(pathname))).toEqual([ELEMENT]);
	answer(Response.json(elementAnswer));
	await loading;
});

test('the element stands while the related ones are still being read', async () => {
	await open(listed, { [`${ELEMENT}/related`]: never, [`${ELEMENT}/related-counts`]: never });

	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Widget Colour Category');
	expect(await screen.findByRole('region', { name: 'Property' })).toBeTruthy();
	expect(relatedTables()).toEqual([]);
});

test('until the first page of the list is there, the table says that it is loading', async () => {
	await open(listed, { [`${ELEMENT}/related`]: never });

	expect(await screen.findByText('Loading the related data elements…')).toBeTruthy();
	expect(shown()).not.toContain('No data element for this choice.');
});

test('the element names the export in the footer without a licence, and the NCIt release it was checked against', async () => {
	const data = await loaded(service().fetch);
	frame(data);

	const footer = words(screen.getByRole('contentinfo').textContent);
	expect(footer).toContain(EXPORT);
	expect(footer).not.toContain(`${EXPORT}. Licence: CC BY`);
	expect(footer).toContain('NCIt. Licence: CC BY 4.0');
});

test('an element that the export lacks has a page that says so and names the export', async () => {
	const lacking = () => Response.json({ type: '/problems/unknown-registry-item', state, detail: '' }, { status: 404 });
	const held = service(listed, { '/registry/data-elements/999@1': lacking });
	const data = await loaded(held.fetch, '999@1');
	render(Route, { props: { data: data as never, params: {} as never } });

	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('No data element 999@1');
	expect(shown()).toContain('2026-07-01');
	expect(held.askedFor('/related')).toEqual([]);
});

test('an element whose read fails otherwise is a failure of the page, which can be tried again', async () => {
	const away = service(listed, { [ELEMENT]: () => problem('store-unavailable', 503) });

	await expect(loaded(away.fetch)).rejects.toMatchObject({ type: '/problems/store-unavailable', passing: true });
});

test('an element without a loaded caDSR export has a page that says so', async () => {
	await open(listed, { [ELEMENT]: () => problem('unknown-state', 404) });

	expect(shown()).toMatch(/no caDSR export/i);
	expect(screen.queryByRole('region', { name: 'Object class' })).toBeNull();
});

test('the element names a retired workflow status, and offers the API requests', async () => {
	const retired = { ...elementAnswer, dataElement: { ...element, workflowStatus: 'RETIRED ARCHIVED' } };
	await open(listed, { [ELEMENT]: () => Response.json(retired) });

	expect(screen.getByText('RETIRED ARCHIVED').className).toMatch(/\bretired\b/);
	expect(screen.getByText('Show the API requests')).toBeTruthy();
});

test('the related elements are counted above the table, with those that differ in the value domain alone', async () => {
	await open();
	await rowsStand();

	expect(screen.getByRole('heading', { level: 2, name: 'Related data elements' })).toBeTruthy();
	expect(shown()).toContain('26 related data elements, the closest first.');
	expect(shown()).toContain('14 of them differ only in the value domain.');
	expect(shown()).toContain('Worked out by OncoSpec from the concepts (rule 1), not stated by caDSR.');
	expect(shown()).not.toContain('Without an NCIt release');
});

test('with none that differs in the value domain alone, nothing is said of those', async () => {
	await open({
		rows: ROWS,
		counts: [{ objectClass: 'same-concepts', property: 'same-concepts', valueDomain: 'same-value-domain', count: 2 }]
	});

	await waitFor(() => {
		expect(shown()).toContain('2 related data elements, the closest first.');
	});
	expect(shown()).not.toMatch(/only in the value domain/);
});

test('of an element without a value domain, none is said to differ in the value domain alone', async () => {
	const without = { ...element };
	delete without.valueDomain;
	const count = {
		objectClass: 'same-concepts',
		property: 'same-concepts',
		valueDomain: 'not-related',
		count: 2
	} as const;
	await open(
		{ rows: ROWS, counts: [count] },
		{ [ELEMENT]: () => Response.json({ ...elementAnswer, dataElement: without }) }
	);

	await waitFor(() => {
		expect(shown()).toContain('2 related data elements, the closest first.');
	});
	expect(shown()).not.toMatch(/only in the value domain/);
});

test('related elements without an NCIt release say that nothing is narrower or broader', async () => {
	await open({ ...listed, noHierarchy: true });
	await rowsStand();

	expect(shown()).toContain('Without an NCIt release nothing is told narrower or broader.');
});

test('related elements that are none have neither table nor grid', async () => {
	await open({ rows: [], counts: [] });

	await waitFor(() => {
		expect(shown()).toContain('No related data element.');
	});
	expect(relatedTables()).toEqual([]);
	expect(screen.queryByRole('button', { name: /data elements?:/ })).toBeNull();
});

test('the related elements are rows in the order of the service, each a link with id and status', async () => {
	const unnamed: Related = { ...related('700202', ''), version: '2.1' };
	delete unnamed.longName;
	delete unnamed.registrationStatus;
	await open({
		rows: [related('700201', 'Zeta Colour'), unnamed, related('700203', 'Alpha Colour')],
		counts: COUNTS
	});
	await rowsStand();

	expect(names()).toEqual(['Zeta Colour', '700202', 'Alpha Colour']);
	expect(within(table()).getByRole('link', { name: 'Zeta Colour' }).getAttribute('href')).toBe(
		'/ncit@26.09d/data-elements/700201@1'
	);
	expect(text(cell('Zeta Colour', 0))).toContain('700201@1 · RELEASED · Qualified');
	expect(text(cell('700202', 0))).toContain('700202@2.1 · RELEASED');
	for (const column of [/^Data element/, /^Object class/, /^Property/, /^Value domain/]) {
		expect(within(table()).getByRole('columnheader', { name: column })).toBeTruthy();
	}
	expect(within(table()).queryAllByRole('button')).toEqual([]); // no sorting of its own
});

test.each([
	[['other-version', 'same-data-element-concept'], 'other version'],
	[['same-data-element-concept', 'same-concepts-divided-differently'], 'same DEC'],
	[['same-concepts-divided-differently'], 'same concepts, divided differently'],
	[[], '']
] as const)('related elements tied by %o have the tag "%s"', async (ties, tag) => {
	const row = related('700201', 'Zeta Colour', ties.length ? { ties: [...ties] } : {});
	await open({ rows: [row], counts: COUNTS });
	await rowsStand();

	const told = text(cell('Zeta Colour', 0));
	const tags = ['other version', 'same DEC', 'same concepts, divided differently'];
	expect(tags.filter((one) => told.includes(one))).toEqual(tag ? [tag] : []);
});

test('the rows say in words how the object class and the property stand, with their names', async () => {
	const said: [ComponentWord, string][] = [
		['same-concepts', 'same concepts'],
		['same-primary-concept', 'same primary concept'],
		['narrower', 'narrower'],
		['broader', 'broader'],
		['no-primary-concept', 'no primary concept'],
		['not-related', 'not related']
	];
	const rows = said.map(([word], at) =>
		related(`70030${String(at)}`, `Other ${String(at)}`, {
			objectClass: { word, longName: `Class ${String(at)}` },
			property: { word: said.at(-1 - at)?.[0] ?? word, longName: `Trait ${String(at)}` }
		})
	);
	await open({ rows, counts: COUNTS });
	await rowsStand();

	for (const [at, [, told]] of said.entries()) {
		expect(text(cell(`Other ${String(at)}`, 1))).toBe(`${told} Class ${String(at)}`);
		expect(text(cell(`Other ${String(at)}`, 2))).toBe(`${said.at(-1 - at)?.[1] ?? ''} Trait ${String(at)}`);
	}
});

test('the rows say in words how the value domain stands, and what of the meanings is shared', async () => {
	const said: [DomainWord, string][] = [
		['same-value-domain', 'same value domain'],
		['same-meanings', 'same meanings, other domain'],
		['all-meanings-and-more', 'all these meanings and more'],
		['part-of-meanings', 'part of these meanings'],
		['half-or-more', 'half or more in common'],
		['same-words', 'same words, other meanings'],
		['some-in-common', 'some in common'],
		['not-related', 'not related']
	];
	const rows = said.map(([word], at) =>
		related(`70040${String(at)}`, `Other ${String(at)}`, { valueDomain: domain(word) })
	);
	await open({ rows, counts: COUNTS });
	await rowsStand();

	for (const [at, [, told]] of said.entries()) {
		expect(text(cell(`Other ${String(at)}`, 3))).toBe(`${told} 5 of 7 meanings, 0 of 12 written alike`);
	}
});

test('the rows of free entry say their datatype and unit, as far as given', async () => {
	const free = (at: number, valueDomain: Related['valueDomain']) =>
		related(`70050${String(at)}`, `Other ${String(at)}`, { valueDomain });
	const rows = [
		free(0, freeDomain('same-kind-of-entry', 'NUMBER', 'mg/dL')),
		free(1, freeDomain('not-related', 'CHARACTER')),
		free(2, freeDomain('not-related'))
	];
	await open({ rows, counts: COUNTS });
	await rowsStand();

	expect([0, 1, 2].map((at) => text(cell(`Other ${String(at)}`, 3)))).toEqual([
		'same kind of entry free entry, NUMBER, mg/dL',
		'not related free entry, CHARACTER',
		'not related free entry'
	]);
});

test('the row with a list, beside this free entry, say how many values it has', async () => {
	const list = domain('not-related', { valueCount: 7 });
	delete list.meanings;
	delete list.written;
	const free = { ...valueDomain, type: 'Non-enumerated', valueCount: 0 };
	await open(
		{ rows: [related('700201', 'Zeta Colour', { valueDomain: list })], counts: COUNTS },
		{ '/registry/value-domains/830001@1': () => Response.json({ ...valueDomainAnswer, valueDomain: free }) }
	);
	await rowsStand();

	expect(text(cell('Zeta Colour', 3))).toBe('not related list of 7 values');
});

test('a row whose element has no value domain says so', async () => {
	await open({ rows: [related('700201', 'Zeta Colour', { valueDomain: { word: 'not-related' } })], counts: COUNTS });
	await rowsStand();

	expect(text(cell('Zeta Colour', 3))).toBe('not related no value domain');
});

test('related elements beyond the first page come on demand', async () => {
	const next = `${ELEMENT}/related?terminology=ncit@26.09d&cursor=second`;
	const first = { ...relatedAnswer(listed, new URLSearchParams()), total: 102, next, nextCursor: 'second' };
	const second = { ...first, related: [related('700601', 'Later Colour')] };
	const held = await open(listed, {
		[`${ELEMENT}/related`]: (url) => Response.json(url.searchParams.has('cursor') ? second : first)
	});
	await rowsStand();
	expect(shown()).toContain(`${String(ROWS.length)} of 102`);

	await fireEvent.click(screen.getByRole('button', { name: 'Show 97 more' }));

	await waitFor(() => {
		expect(names()).toEqual([...ROWS.map((row) => row.longName), 'Later Colour']);
	});
	expect(shown()).toContain(`${String(ROWS.length + 1)} of 102`);
	expect(held.askedFor('/related').at(-1)?.searchParams.get('cursor')).toBe('second');
});

test('related elements whose next page fails keep the rows, and the reader can ask again', async () => {
	const next = `${ELEMENT}/related?terminology=ncit@26.09d&cursor=second`;
	const first = { ...relatedAnswer(listed, new URLSearchParams()), total: 102, next, nextCursor: 'second' };
	let failing = true;
	const retried = later();
	await open(listed, {
		[`${ELEMENT}/related`]: (url) => {
			if (!url.searchParams.has('cursor')) return Response.json(first);
			return failing ? problem('store-unavailable', 503) : retried.promise;
		}
	});
	await rowsStand();
	await fireEvent.click(screen.getByRole('button', { name: 'Show 97 more' }));
	const again = await screen.findByRole('button', { name: /^(Try again|Show 97 more)$/ });
	await waitFor(() => {
		expect(screen.getByRole('alert').textContent).not.toBe('');
	});
	expect(names()).toEqual(ROWS.map((row) => row.longName));

	failing = false;
	await fireEvent.click(screen.queryByRole('button', { name: 'Try again' }) ?? again);

	expect(screen.queryByRole('alert')).toBeNull(); // taken back as the next read begins
	retried.resolve(Response.json({ ...first, related: [related('700601', 'Later Colour')] }));
	await waitFor(() => {
		expect(names()).toContain('Later Colour');
	});
	expect(screen.queryByRole('alert')).toBeNull();
});

test.each([['related'], ['related-counts']])(
	'related elements whose read of %s fails leave the element standing, and are read again on demand',
	async (route) => {
		let failing = true;
		await open(listed, {
			[`${ELEMENT}/${route}`]: (url) =>
				failing
					? problem('store-unavailable', 503)
					: Response.json(route === 'related' ? relatedAnswer(listed, url.searchParams) : countsAnswer(listed))
		});
		const again = await screen.findByRole('button', { name: 'Try again' });
		expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Widget Colour Category');
		expect(await screen.findByRole('region', { name: 'Object class' })).toBeTruthy();
		expect(shown()).not.toContain('No related data element.');

		failing = false;
		await fireEvent.click(again);

		await rowsStand();
		await waitFor(() => {
			expect(field('same', 'same')).toBeTruthy();
			expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
		});
	}
);

test('the grid counts object class against property, and how many are alike in the value domain', async () => {
	await open();
	await rowsStand();

	const fields = screen
		.getAllByRole<HTMLButtonElement>('button', { name: /data elements?:/ })
		.filter((button) => !button.disabled);
	expect(fields.map((button) => button.getAttribute('aria-label') ?? text(button))).toHaveLength(4);
	expect(
		screen.getByRole('button', {
			name: '15 data elements: object class same, property same; 10 of them alike in the value domain'
		})
	).toBeTruthy();
	for (const [button, number, alike] of [
		[field('same', 'same'), '15', '10 alike'],
		[field('same primary', 'broader'), '3', '2 alike'],
		[field('narrower', 'not related'), '1', '1 alike'],
		[field('not related', 'same'), '7', '']
	] as const) {
		expect(text(button)).toContain(number);
		expect(/\d+ alike/.exec(text(button))?.[0] ?? '').toBe(alike);
	}
	const grid = field('same', 'same').closest('table');
	expect(grid).not.toBe(table());
	for (const name of ['same', 'same primary', 'narrower', 'broader', 'not related']) {
		expect(within(grid as HTMLElement).getByRole('columnheader', { name })).toBeTruthy();
		expect(within(grid as HTMLElement).getByRole('rowheader', { name })).toBeTruthy();
	}
});

test('the grid narrows the table to a chosen field, says so, and writes it in the address', async () => {
	const held = await open();
	await rowsStand();

	await fireEvent.click(field('same', 'same'));

	await waitFor(() => {
		expect(names()).toEqual(['Widget Colour Type']);
	});
	expect(filters(held.askedFor('/related'))).toEqual({
		objectClass: ['same-concepts'],
		property: ['same-concepts']
	});
	const told = '15 of 26 shown: object class same, property same';
	expect(shown()).toContain(told);
	expect(screen.getAllByRole('status').map((status) => words(status.textContent))).toContainEqual(
		expect.stringContaining(told)
	);
	expect(pressed(field('same', 'same'))).toBe('true');
	expect(pressed(field('same primary', 'broader'))).toBe('false');
	// The grid keeps the numbers of the whole list.
	expect(text(field('same primary', 'broader'))).toContain('3');
	expect(shown()).toContain('26 related data elements');
	await waitFor(() => {
		expect(written()).toEqual({ class: 'same', property: 'same' });
	});
});

test('the grid asks for both words of "not related"', async () => {
	const held = await open();
	await rowsStand();

	await fireEvent.click(field('not related', 'same'));

	await waitFor(() => {
		expect(names()).toEqual(['Gadget Colour Name', 'Gizmo Hue Text']);
	});
	expect(filters(held.askedFor('/related'))).toEqual({
		objectClass: ['no-primary-concept', 'not-related'],
		property: ['same-concepts']
	});
	await waitFor(() => {
		expect(written()).toEqual({ class: 'not-related', property: 'same' });
	});

	await fireEvent.click(field('not related', 'same'));
	await fireEvent.click(field('narrower', 'not related'));
	await waitFor(() => {
		expect(filters(held.askedFor('/related'))).toEqual({
			objectClass: ['narrower'],
			property: ['no-primary-concept', 'not-related']
		});
	});
});

test.each([
	['same', ['same-meanings', 'same-value-domain']],
	['overlap', ['all-meanings-and-more', 'half-or-more', 'part-of-meanings', 'same-kind-of-entry']],
	['some', ['some-in-common']],
	['words', ['same-words']],
	['not-related', ['not-related']]
] as const)('the grid narrows by the group "%s" of its legend', async (name, asked) => {
	const held = await open();
	await rowsStand();

	await fireEvent.click(group(name));

	await waitFor(() => {
		expect(written()).toEqual({ domain: name });
	});
	expect(filters(held.askedFor('/related'))).toEqual({ valueDomain: [...asked] });
	expect(pressed(group(name))).toBe('true');
});

test('the grid narrows by a field and a group together, and a second press takes each back', async () => {
	await open();
	await rowsStand();

	await fireEvent.click(field('same primary', 'broader'));
	await fireEvent.click(group('overlap'));
	await waitFor(() => {
		expect(written()).toEqual({ class: 'same-primary', property: 'broader', domain: 'overlap' });
	});
	await waitFor(() => {
		expect(shown()).toContain('2 of 26 shown');
	});
	await fireEvent.click(field('same primary', 'broader'));
	await waitFor(() => {
		expect(written()).toEqual({ domain: 'overlap' });
	});
	expect(pressed(field('same primary', 'broader'))).toBe('false');
	await fireEvent.click(group('overlap'));

	await waitFor(() => {
		expect(names()).toEqual(ROWS.map((row) => row.longName));
	});
	expect(written()).toEqual({});
	expect(shown()).not.toContain('shown:');
});

test('the grid shows the whole list again on "Show all"', async () => {
	await open();
	await rowsStand();
	await fireEvent.click(field('same', 'same'));
	await fireEvent.click(group('some'));

	await fireEvent.click(await screen.findByRole('button', { name: 'Show all' }));

	await waitFor(() => {
		expect(names()).toEqual(ROWS.map((row) => row.longName));
	});
	await waitFor(() => {
		expect(written()).toEqual({});
	});
	expect([pressed(field('same', 'same')), pressed(group('some'))]).toEqual(['false', 'false']);
	expect(screen.queryByRole('button', { name: 'Show all' })).toBeNull();
});

test('a grid choice whose filtered read fails says so, and reads it again on demand', async () => {
	let failing = true;
	await open(listed, {
		[`${ELEMENT}/related`]: (url) =>
			failing && url.searchParams.has('objectClass')
				? problem('internal-error', 500)
				: Response.json(relatedAnswer(listed, url.searchParams))
	});
	await rowsStand();

	await fireEvent.click(field('same', 'same'));
	const again = await screen.findByRole('button', { name: 'Try again' });
	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Widget Colour Category');
	failing = false;
	await fireEvent.click(again);

	await waitFor(() => {
		expect(names()).toEqual(['Widget Colour Type']);
	});
});

test.each([
	['answer', () => Response.json(relatedAnswer(listed, new URLSearchParams('objectClass=same-concepts')))],
	['failure', () => problem('store-unavailable', 503)]
])('a late %s for an earlier choice leaves the later one as it is', async (_, answer) => {
	let late: (response: Response) => void = () => undefined;
	await open(listed, {
		[`${ELEMENT}/related`]: (url) =>
			url.searchParams.get('objectClass') === 'same-concepts'
				? new Promise<Response>((resolve) => (late = resolve))
				: Response.json(relatedAnswer(listed, url.searchParams))
	});
	await rowsStand();
	await fireEvent.click(field('same', 'same'));
	await fireEvent.click(field('not related', 'same'));
	await waitFor(() => {
		expect(names()).toEqual(['Gadget Colour Name', 'Gizmo Hue Text']);
	});

	late(answer());
	await new Promise((resolve) => setTimeout(resolve));

	expect(names()).toEqual(['Gadget Colour Name', 'Gizmo Hue Text']);
	expect(shown()).toContain('7 of 26 shown');
	expect(screen.queryByRole('alert')).toBeNull();
});

test('the page opens with the choice the address holds', async () => {
	Object.assign(kit.page, {
		url: new URL(`${PAGE}?class=same&property=same&domain=overlap`, 'http://localhost')
	});
	const held = await open();
	await rowsStand();

	expect(filters(held.askedFor('/related'))).toEqual({
		objectClass: ['same-concepts'],
		property: ['same-concepts'],
		valueDomain: ['all-meanings-and-more', 'half-or-more', 'part-of-meanings', 'same-kind-of-entry']
	});
	expect([pressed(field('same', 'same')), pressed(group('overlap'))]).toEqual(['true', 'true']);
	expect(shown()).toContain('3 of 26 shown: object class same, property same');
	frame(held.data);
	expect(shown()).not.toContain('does not know');
	expect(shown()).not.toContain('not followed');
});

test.each([
	['colour=blue', 'colour'],
	['class=same', 'class'],
	['property=same', 'property'],
	['class=same&property=sideways', 'property'],
	['domain=both', 'domain'],
	['domain=toString', 'domain'],
	['class=toString&property=same', 'class'],
	['class=same&property=constructor', 'property']
])('the page does not follow "%s", and says so', async (query, name) => {
	Object.assign(kit.page, { url: new URL(`${PAGE}?${query}`, 'http://localhost') });
	const held = await open();
	await rowsStand();
	frame(held.data);

	expect(filters(held.askedFor('/related'))).toEqual({});
	expect(names()).toEqual(ROWS.map((row) => row.longName));
	expect(shown()).toMatch(new RegExp(`(does not know|not followed)[^.]*\\b${name}\\b`));
});

/** An answer a test gives when it wants to. */
function later() {
	const { promise, resolve } = Promise.withResolvers<Response>();
	return { promise, resolve };
}
const heard = () => screen.getByRole('heading', { name: 'Related data elements' });
const press = async (name: string | RegExp) => {
	const button = await screen.findByRole('button', { name });
	button.focus();
	await fireEvent.click(button);
};

test('the grid takes no choice while the reader is on the way to another page', async () => {
	await open();
	await rowsStand();
	kit.navigating.to = {};

	await fireEvent.click(field('same', 'same'));

	expect(pressed(field('same', 'same'))).toBe('false');
	expect(kit.goto).not.toHaveBeenCalled();
});

test('a list without values is no free entry, on the page and in a row', async () => {
	const empty = { ...valueDomain, type: 'Enumerated', valueCount: 0 };
	const row = related('700201', 'Zeta Colour', {
		valueDomain: { ...domain('not-related'), type: 'Enumerated', valueCount: 0 }
	});
	delete row.valueDomain.meanings;
	delete row.valueDomain.written;
	await open(
		{ rows: [row], counts: COUNTS },
		{ '/registry/value-domains/830001@1': () => Response.json({ ...valueDomainAnswer, valueDomain: empty }) }
	);
	await rowsStand();

	expect(text(box('Value domain'))).toContain('no permissible values');
	expect(text(cell('Zeta Colour', 3))).toContain('list without values');
	expect(shown()).not.toContain('free entry');
});

test('a row shows both statuses, a retired workflow status marked', async () => {
	const rows = [
		related('700201', 'Zeta Colour', { workflowStatus: 'DRAFT MOD', registrationStatus: 'Standard' }),
		related('700202', 'Old Colour', { workflowStatus: 'RETIRED ARCHIVED' })
	];
	await open({ rows, counts: COUNTS });
	await rowsStand();

	expect(text(cell('Zeta Colour', 0))).toContain('700201@1 · DRAFT MOD · Standard');
	expect(within(cell('Old Colour', 0) as HTMLElement).getByText('RETIRED ARCHIVED').className).toContain('retired');
	expect(within(cell('Zeta Colour', 0) as HTMLElement).getByText(/DRAFT MOD/).className).not.toContain('retired');
});

test("a row marks each concept of its object class and property that is past use, with the concept's link", async () => {
	const checked = (code: string, stage: 'active' | 'deprecated' | 'obsolete' | 'retired' | 'absent') => ({
		system: 'NCI Thesaurus',
		code,
		role: 'object class' as const,
		check: { stage, ...(stage !== 'absent' && { name: `Name of ${code}` }) }
	});
	const row = related('700201', 'Zeta Colour', {
		objectClass: {
			word: 'same-concepts',
			longName: 'Painted Widget',
			concepts: [checked('C1', 'retired'), checked('C2', 'active'), checked('C3', 'absent')]
		},
		property: { word: 'same-concepts', longName: 'Outer Colour', concepts: [checked('C4', 'obsolete')] }
	});
	await open({ rows: [row], counts: COUNTS });
	await rowsStand();

	for (const [column, word, code] of [
		[1, 'Retired', 'C1'],
		[2, 'Obsolete', 'C4']
	] as const) {
		const held = cell('Zeta Colour', column) as HTMLElement;
		expect(within(held).getByText(word).className).toContain(word.toLowerCase());
		expect(
			within(held)
				.getByRole('link', { name: `Name of ${code}` })
				.getAttribute('href')
		).toContain(code);
		expect(within(held).getAllByRole('link')).toHaveLength(1);
	}
});

test.each([
	['HL7 FHIR Terminology|C213710', 'values of HL7 FHIR Terminology'],
	[undefined, 'values kept elsewhere']
])('a domain whose values are kept elsewhere (%s) is no free entry', async (referenceTerminology, said) => {
	const kept = {
		type: 'Enumerated by Reference',
		valueCount: 0,
		...(referenceTerminology && { referenceTerminology })
	};
	const row = related('700201', 'Zeta Colour', {
		valueDomain: { ...freeDomain('same-kind-of-entry', 'CHARACTER'), ...kept }
	});
	const own = { ...valueDomainAnswer, valueDomain: { ...valueDomain, ...kept } };
	await open({ rows: [row], counts: COUNTS }, { '/registry/value-domains/830001@1': () => Response.json(own) });
	await rowsStand();

	expect(text(box('Value domain'))).toContain(said);
	expect(text(cell('Zeta Colour', 3))).toBe(`same kind of entry ${said}, CHARACTER`);
	expect(shown()).not.toContain('free entry');
});

test.each([['related'], ['related-counts']])('after "Try again" for %s the focus is on the heading', async (route) => {
	let failing = true;
	await open(listed, {
		[`${ELEMENT}/${route}`]: (url) =>
			failing
				? problem('store-unavailable', 503)
				: Response.json(route === 'related' ? relatedAnswer(listed, url.searchParams) : countsAnswer(listed))
	});
	await screen.findByRole('button', { name: 'Try again' });
	failing = false;

	await press('Try again');

	expect(document.activeElement).toBe(heard());
});

test('after "Show all" the focus is on the heading', async () => {
	await open();
	await rowsStand();
	await fireEvent.click(field('same', 'same'));

	await press('Show all');

	expect(document.activeElement).toBe(heard());
});

test('without the counts, the number of a choice is never told as that of all', async () => {
	const whole = later();
	kit.page.url = new URL(`${PAGE}?class=same&property=same`, 'http://localhost');
	await open(listed, {
		[`${ELEMENT}/related-counts`]: () => problem('store-unavailable', 503),
		[`${ELEMENT}/related`]: (url) =>
			url.searchParams.has('property')
				? Response.json({ ...relatedAnswer(listed, url.searchParams), related: [], total: 0 })
				: whole.promise
	});
	await waitFor(() => {
		expect(shown()).toContain('0 of the related data elements shown');
	});

	await press('Show all');

	expect(shown()).not.toContain('No related data element.');
	expect(shown()).not.toMatch(/\d+ related data elements?/);
	whole.resolve(Response.json(relatedAnswer(listed, new URLSearchParams())));
	await waitFor(() => {
		expect(shown()).toContain('26 related data elements');
	});
});

test('a page of the list that is asked for twice, with a choice between, is added once', async () => {
	const next = `${ELEMENT}/related?terminology=ncit@26.09d&cursor=second`;
	const first = { ...relatedAnswer(listed, new URLSearchParams()), total: 102, next, nextCursor: 'second' };
	const second = { ...first, related: [related('700601', 'Later Colour')], next: null, nextCursor: null };
	const slow = [later(), later()];
	const waiting = slow.values();
	await open(listed, {
		[`${ELEMENT}/related`]: (url) => {
			if (url.searchParams.has('cursor')) return waiting.next().value?.promise ?? never();
			return Response.json(url.searchParams.has('property') ? relatedAnswer(listed, url.searchParams) : first);
		}
	});
	await rowsStand();
	await fireEvent.click(within(box('Related data elements')).getByRole('button', { name: /^Show \d+ more$/ }));
	await fireEvent.click(field('same', 'same'));
	await waitFor(() => {
		expect(names()).toEqual(['Widget Colour Type']);
	});
	await fireEvent.click(screen.getByRole('button', { name: 'Show all' }));
	await fireEvent.click(await within(box('Related data elements')).findByRole('button', { name: /^Show \d+ more$/ }));

	for (const { resolve } of slow) resolve(Response.json(second));

	await waitFor(() => {
		expect(names()).toEqual([...ROWS.map((row) => row.longName), 'Later Colour']);
	});
});

test('while a choice is being read the table says that it is busy', async () => {
	await open(listed, {
		[`${ELEMENT}/related`]: (url) =>
			url.searchParams.has('property') ? never() : Response.json(relatedAnswer(listed, url.searchParams))
	});
	await rowsStand();
	const busy = () => table().closest('[aria-busy="true"]') ?? table().querySelector('[aria-busy="true"]');
	expect(busy()).toBeNull();

	await fireEvent.click(field('same', 'same'));

	expect(busy()).not.toBeNull();
	// No number is told of a choice that is still being read.
	expect(shown()).not.toContain('shown:');
});

// Two fields more than "same, same": each shares only its object class or only its property with it.
const NEIGHBOURS: List = {
	rows: ROWS,
	counts: [...COUNTS, { objectClass: 'same-concepts', property: 'broader', valueDomain: 'not-related', count: 1 }]
};

test('the grid presses the one field chosen, none that shares only its object class or only its property', async () => {
	await open(NEIGHBOURS);
	await rowsStand();

	await fireEvent.click(field('same', 'same'));

	expect(
		[field('same', 'same'), field('same', 'broader'), field('not related', 'same')].map((button) => pressed(button))
	).toEqual(['true', 'false', 'false']);
});

test('only the same concepts in both object class and property make a difference in the value domain alone', async () => {
	await open(NEIGHBOURS);
	await rowsStand();

	// 14 as before: not the one with another property, nor the 7 with another object class.
	expect(shown()).toContain('27 related data elements');
	expect(shown()).toContain('14 of them differ only in the value domain.');
});

/** A list of two pages, the second answered when the test says, after the reader has pressed for it. */
async function pressedForMore() {
	const next = `${ELEMENT}/related?terminology=ncit@26.09d&cursor=second`;
	const first = { ...relatedAnswer(listed, new URLSearchParams()), total: 102, next, nextCursor: 'second' };
	const second = later();
	await open(listed, {
		[`${ELEMENT}/related`]: (url) => (url.searchParams.has('cursor') ? second.promise : Response.json(first))
	});
	await rowsStand();
	const button = screen.getByRole('button', { name: 'Show 97 more' });
	expect(button.getAttribute('aria-disabled')).toBeNull();
	await press('Show 97 more');
	const answer = () => {
		second.resolve(
			Response.json({ ...first, related: [related('700601', 'Later Colour')], next: null, nextCursor: null })
		);
	};
	const arrived = () =>
		waitFor(() => {
			expect(names()).toContain('Later Colour');
		});
	const fail = () => {
		second.resolve(problem('store-unavailable', 503));
	};
	return { button, answer, arrived, fail };
}
const settled = () => new Promise((resolve) => setTimeout(resolve));

test('"Show more" is disabled while it reads, and then the focus is on the first new row', async () => {
	const { button, answer, arrived } = await pressedForMore();
	expect(button.getAttribute('aria-disabled')).toBe('true');

	answer();
	await arrived();
	await settled();

	expect(document.activeElement).toBe(within(table()).getByRole('link', { name: 'Later Colour' }));
});

test('"Show more" leaves the focus of a reader who has gone elsewhere', async () => {
	const { answer, arrived } = await pressedForMore();
	heard().focus();

	answer();
	await arrived();
	await settled();

	expect(document.activeElement).toBe(heard());
});

test('"Show more" that fails leaves the focus on the button', async () => {
	const { button, fail } = await pressedForMore();

	fail();
	await screen.findByRole('alert');
	await settled();

	expect(document.activeElement).toBe(button);
	expect(button.getAttribute('aria-disabled')).toBeNull();
});

// The groups of the related data elements (#173). The picture is met here as buttons under headings.

const GROUPED = `${ELEMENT}/related-groups`;
/** A service whose list, filtered in any way, holds 3 of the 26. */
const grouped = (changed: Record<string, Answer> = {}, groups = GROUPS, list: List = listed) => ({
	[GROUPED]: () => Response.json(groups),
	[`${ELEMENT}/related`]: (url: URL) =>
		Response.json(
			['component', 'objectClass', 'property', 'valueDomain'].some((name) => url.searchParams.has(name))
				? { ...relatedAnswer(list, new URLSearchParams()), total: 3, related: [ROWS[1]] }
				: relatedAnswer(list, url.searchParams)
		),
	...changed
});
const switchGroup = () => screen.getByRole('group', { name: 'Related data elements by' });
const by = (name: 'All' | 'Object class' | 'Property' | 'Value domain') =>
	within(switchGroup()).getByRole('button', { name });
const headed = (name: string) => screen.getByRole('heading', { name });
const BY_CLASS = '26 related data elements, grouped by object class';
const BY_PROPERTY = '26 related data elements, grouped by property';
const BY_DOMAIN = '26 related data elements, grouped by value domain';
/** The page with the related elements there and one picture opened. */
async function pictured(name: 'Object class' | 'Property' | 'Value domain', changed: Record<string, Answer> = {}) {
	const held = await open(listed, grouped(changed));
	await rowsStand();
	await fireEvent.click(by(name));
	return held;
}
/** A group of the picture, by the start of its name. */
const groupButton = (start: string) => screen.findByRole('button', { name: new RegExp(`^${start}\\b`) });
const listedFor = (asked: URL[]) =>
	Object.fromEntries([...(asked.at(-1)?.searchParams ?? [])].filter(([name]) => name !== 'terminology'));
const onlyRow = () =>
	waitFor(() => {
		expect(names()).toEqual(['Widget Tint Code']);
	});
const everyRow = () =>
	waitFor(() => {
		expect(names()).toEqual(ROWS.map((row) => row.longName));
	});

test('a switch above the related data elements stands on "All", and the groups are not asked for', async () => {
	const held = await open(listed, grouped());
	await rowsStand();

	const buttons = within(switchGroup()).getAllByRole('button');

	expect(buttons.map((button) => [words(button.textContent), pressed(button)])).toEqual([
		['All', 'true'],
		['Object class', 'false'],
		['Property', 'false'],
		['Value domain', 'false']
	]);
	await fireEvent.click(field('same', 'same'));
	await onlyRow();
	expect(held.askedFor('/related-groups')).toEqual([]);
});

test("a picture takes the grid's place beside the table, and the groups are read once for all of them", async () => {
	const held = await pictured('Object class');
	await screen.findByRole('heading', { name: BY_CLASS });

	expect(relatedTables()).toEqual([table()]);
	expect(pressed(by('Object class'))).toBe('true');
	expect(pressed(by('All'))).toBe('false');
	await fireEvent.click(by('Property'));
	await screen.findByRole('heading', { name: BY_PROPERTY });
	expect(screen.queryByRole('heading', { name: BY_CLASS })).toBeNull();
	await fireEvent.click(by('All'));
	await rowsStand();
	expect(screen.queryByRole('heading', { name: BY_PROPERTY })).toBeNull();
	await fireEvent.click(by('Value domain'));
	await screen.findByRole('heading', { name: BY_DOMAIN });

	expect(held.askedFor('/related-groups').map(({ search }) => decodeURIComponent(search))).toEqual([
		'?terminology=ncit@26.09d'
	]);
});

test('a picture shows each group with its number, and says how many of the related stand in one', async () => {
	await pictured('Object class');

	for (const [start, number] of [
		['Same concepts', '10'],
		['Appliance', '3'],
		['and 34 more', '5'],
		['Miniature Widget', '2'],
		['Widget alone', '2'],
		['with Glossy', '1']
	] as const) {
		const button = await groupButton(start);
		expect(text(button.closest('li') ?? button)).toContain(number);
	}
	expect(shown()).toContain(
		'23 of the 26 related data elements are in the groups shown here; 3 have an unrelated object class.'
	);
	expect(shown()).toContain('Worked out by OncoSpec from the concepts (rule 1), not stated by caDSR.');
});

test('a concept of a group has a link to its page', async () => {
	await pictured('Object class');
	await groupButton('Appliance');

	for (const [name, code] of [
		['Appliance', 'C900'],
		['Miniature Widget', 'C901']
	] as const)
		expect(screen.getByRole('link', { name: new RegExp(name) }).getAttribute('href')).toBe(concepts(code));
});

test.each([
	[
		'Object class',
		'Appliance',
		{ component: 'object-class', primary: 'C900' },
		'object class Appliance, broader',
		{ by: 'object-class', primary: 'C900' }
	],
	[
		'Object class',
		'Widget alone',
		{ component: 'object-class', concepts: 'C1001' },
		'object class Widget alone',
		{ by: 'object-class', concepts: 'C1001' }
	],
	[
		'Object class',
		'with Glossy',
		{ component: 'object-class', concepts: 'C1001|C1005' },
		'object class with Glossy',
		{ by: 'object-class', concepts: 'C1001|C1005' }
	],
	[
		'Object class',
		'and 34 more',
		{ objectClass: 'broader' },
		'object class broader',
		{ by: 'object-class', side: 'broader' }
	],
	[
		'Object class',
		'Same concepts',
		{ objectClass: 'same-concepts' },
		'object class',
		{ by: 'object-class', side: 'same' }
	],
	[
		'Value domain',
		'Shade List',
		{ component: 'value-domain', domain: '830002@1' },
		'value domain',
		{ by: 'value-domain', in: '830002@1' }
	],
	[
		'Value domain',
		'Same value domain',
		{ valueDomain: 'same-value-domain' },
		'',
		{ by: 'value-domain', side: 'same-domain' }
	]
] as const)('%s: a press on "%s" filters the table to its elements', async (name, start, asked, said, address) => {
	const held = await pictured(name);

	await fireEvent.click(await groupButton(start));

	await onlyRow();
	expect(listedFor(held.askedFor('/related'))).toEqual(asked);
	await waitFor(() => {
		expect(screen.getAllByRole('status').map((status) => words(status.textContent))).toContainEqual(
			expect.stringContaining(`3 of 26 shown: ${said}`)
		);
	});
	await waitFor(() => {
		expect(written()).toEqual(address);
	});
});

test.each([['the group again'], ['"Show all"']])(
	'a press on %s takes the choice away and leaves the picture',
	async (way) => {
		await pictured('Object class');
		await fireEvent.click(await groupButton('Appliance'));
		await onlyRow();

		await fireEvent.click(
			way === '"Show all"' ? await screen.findByRole('button', { name: 'Show all' }) : await groupButton('Appliance')
		);

		await everyRow();
		await waitFor(() => {
			expect(written()).toEqual({ by: 'object-class' });
		});
		expect(screen.queryByRole('button', { name: 'Show all' })).toBeNull();
		expect(headed(BY_CLASS)).toBeTruthy();
	}
);

test('a picture takes the choice of the grid away, and "All" that of the picture', async () => {
	await open(listed, grouped());
	await rowsStand();
	await fireEvent.click(field('same', 'same'));
	await onlyRow();

	await fireEvent.click(by('Object class'));

	await everyRow();
	await waitFor(() => {
		expect(written()).toEqual({ by: 'object-class' });
	});
	await fireEvent.click(await groupButton('Appliance'));
	await onlyRow();
	await fireEvent.click(by('All'));
	await everyRow();
	await waitFor(() => {
		expect(written()).toEqual({});
	});
	expect(pressed(field('same', 'same'))).toBe('false');
});

test('while the groups are read the page says so; a failure leaves the table, and they can be read again', async () => {
	const reads = [later(), later()];
	const waiting = reads.values();
	const held = await pictured('Object class', { [GROUPED]: () => waiting.next().value?.promise ?? never() });
	await waitFor(() => {
		expect(shown()).toContain('Loading the groups…');
	});

	reads[0]?.resolve(problem('store-unavailable', 503));

	await waitFor(() => {
		expect(screen.getByRole('alert').textContent).toContain('The groups did not come.');
	});
	expect(names()).toEqual(ROWS.map((row) => row.longName));
	await press('Try again');
	reads[1]?.resolve(Response.json(GROUPS));
	await screen.findByRole('heading', { name: BY_CLASS });
	expect(screen.queryByRole('alert')).toBeNull();
	expect(held.askedFor('/related-groups')).toHaveLength(2);
});

test.each([
	['All', undefined],
	['Property', BY_PROPERTY]
] as const)('groups that come late are shown for the choice made since, "%s"', async (name, heading) => {
	const read = later();
	await pictured('Object class', { [GROUPED]: () => read.promise });
	await fireEvent.click(by(name));

	read.resolve(Response.json(GROUPS));
	await settled();
	await settled();

	expect(pressed(by(name))).toBe('true');
	expect(screen.queryByRole('heading', { name: BY_CLASS })).toBeNull();
	if (heading) expect(headed(heading)).toBeTruthy();
	else expect(relatedTables()).toHaveLength(2);
});

test('without an NCIt release the groups stand without broader and narrower, and the page says so', async () => {
	const none = { groups: [], more: { groups: 0, elements: 0 } };
	const { hierarchyOf, ...held } = GROUPS;
	expect(hierarchyOf).toBeDefined();
	const groups = {
		...held,
		noHierarchy: 'no NCIt release is there',
		objectClass: { ...GROUPS.objectClass, broader: none, narrower: none, otherwise: 13 }
	};
	await open({ ...listed, noHierarchy: true }, grouped({}, groups, { ...listed, noHierarchy: true }));
	await rowsStand();

	await fireEvent.click(by('Object class'));

	await groupButton('with Glossy');
	expect(screen.queryByRole('button', { name: /^(Appliance|Miniature Widget|and \d+ more)/ })).toBeNull();
	expect(shown()).toContain('Without an NCIt release nothing is told narrower or broader.');
});

test('a component with every place empty has no picture, and says why', async () => {
	const groups = { ...GROUPS, property: { ...GROUPS.property, sameConcepts: 0, otherwise: 26 } };
	await open(listed, grouped({}, groups));
	await rowsStand();

	await fireEvent.click(by('Property'));

	await waitFor(() => {
		expect(shown()).toContain('No related data element shares a concept of the property.');
	});
	expect(screen.queryByRole('button', { name: /^(Same concepts|Colour)/ })).toBeNull();
	expect(names()).toEqual(ROWS.map((row) => row.longName));
});

test('a free entry has no picture for the value domain, and says why', async () => {
	const free = { ...valueDomain, type: 'Non-enumerated', valueCount: 0 };

	await pictured('Value domain', {
		'/registry/value-domains/830001@1': () => Response.json({ ...valueDomainAnswer, valueDomain: free })
	});

	await waitFor(() => {
		expect(shown()).toContain('The value domain is a free entry, so there is no picture. Of the ');
	});
	expect(screen.queryByRole('button', { name: /^Shade List/ })).toBeNull();
	await fireEvent.click(screen.getByRole('button', { name: 'Same value domain' }));
	expect(screen.getByRole('button', { name: 'Same value domain' }).getAttribute('aria-pressed')).toBe('true');
});

test('the page opens with the picture and the choice the address holds', async () => {
	kit.page.url = new URL(`${PAGE}?by=object-class&primary=C900`, 'http://localhost');
	const held = await open(listed, grouped());

	await groupButton('Appliance');

	await onlyRow();
	expect(listedFor(held.askedFor('/related'))).toEqual({ component: 'object-class', primary: 'C900' });
	expect(pressed(by('Object class'))).toBe('true');
	expect(shown()).toContain('3 of 26 shown: object class Appliance, broader');
	expect(held.askedFor('/related-groups')).toHaveLength(1);
	frame(held.data);
	expect(shown()).not.toContain('does not know');
});

test.each([
	['by=colour', 'by'],
	['by=object-class&side=sideways', 'side']
])('an address with "%s" is not followed there, and the page says so', async (query, name) => {
	kit.page.url = new URL(`${PAGE}?${query}`, 'http://localhost');
	const held = await open(listed, grouped());
	await everyRow();
	frame(held.data);

	expect(shown()).toMatch(new RegExp(`(does not know|not followed)[^.]*: ${name}\\.`));
	expect(pressed(by(name === 'by' ? 'All' : 'Object class'))).toBe('true');
});

test.each<[string, string, string[], string[]]>([
	[
		'/registry/object-classes/810001@1',
		'Object class',
		['The object class did not come.'],
		['Property', 'Value domain']
	],
	['/registry/properties/820001@1', 'Property', ['The property did not come.'], ['Object class', 'Value domain']],
	[
		'/registry/value-domains/830001@1',
		'Value domain',
		['The value domain did not come.'],
		['Object class', 'Property']
	],
	[
		'/registry/data-element-concepts/800001@1',
		'Object class',
		['The object class did not come.', 'The property did not come.'],
		['Value domain']
	]
])('%s that does not come costs its own box alone, and is read again', async (path, title, said, others) => {
	let down = true;
	const answer = {
		'/registry/object-classes/810001@1': objectClassAnswer,
		'/registry/properties/820001@1': propertyAnswer,
		'/registry/value-domains/830001@1': valueDomainAnswer,
		'/registry/data-element-concepts/800001@1': conceptAnswer
	}[path];
	const { askedFor, asked } = await open(listed, {
		[path]: () => (down ? problem('store-unavailable', 503) : Response.json(answer))
	});

	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Widget Colour Category');
	for (const one of said) expect(shown()).toContain(one);
	expect(shown()).not.toContain('The export names none.');
	for (const other of others) expect(box(other).textContent).not.toContain('did not come');
	const before = asked.length;
	down = false;

	const button = within(box(title)).getByRole('button', { name: 'Try again' });
	button.focus();
	await fireEvent.click(button);

	await waitFor(() => {
		expect(within(box(title)).queryByRole('button', { name: 'Try again' })).toBeNull();
		expect(box(title).textContent).not.toContain('Reading');
	});
	expect(document.activeElement).not.toBe(document.body);
	expect(askedFor(path)).toHaveLength(2);
	const more = asked.slice(before).filter(({ pathname }) => !/related|permissible/.test(pathname));
	expect(more).toHaveLength(path.includes('data-element-concepts') ? 2 : 1);
});

test('the data element itself fails the page', async () => {
	await expect(open(listed, { [ELEMENT]: () => problem('store-unavailable', 503) })).rejects.toMatchObject({
		type: '/problems/store-unavailable'
	});
});

// The related ones that caDSR has retired and archived: the API lists and counts them only where `retired` asks.

const GONE = related('700900', 'Old Widget Colour', {
	workflowStatus: 'RETIRED ARCHIVED',
	registrationStatus: 'Retired'
});
const WITH_GONE: List = {
	rows: [...ROWS, GONE],
	counts: [
		...COUNTS,
		{ objectClass: 'same-concepts', property: 'same-concepts', valueDomain: 'same-meanings', count: 2 }
	]
};
const asksRetired = (url: URL) => url.searchParams.get('retired') === 'include';
const nothing: List = { rows: [], counts: [] };
/** A service that has retired related elements beside those of `current`. */
const retiring = (current: List = listed, all: List = WITH_GONE): Record<string, Answer> => ({
	[`${ELEMENT}/related-counts`]: (url) => Response.json(countsAnswer(asksRetired(url) ? all : current)),
	[`${ELEMENT}/related`]: (url) => Response.json(relatedAnswer(asksRetired(url) ? all : current, url.searchParams)),
	[GROUPED]: (url) => Response.json(asksRetired(url) ? { ...GROUPS, total: 28 } : GROUPS)
});
const HIDE = /^Hide what caDSR has retired and archived/;
const hide = () => screen.getByRole<HTMLInputElement>('checkbox', { name: HIDE });
const hideSays = (label: string) =>
	waitFor(() => {
		expect(words(hide().closest('label')?.textContent)).toBe(label);
	});

test('the related ones that are retired and archived are left out, counted, and shown on demand', async () => {
	const held = await open(listed, retiring());
	await rowsStand();
	await hideSays('Hide what caDSR has retired and archived (2)');
	expect(hide().checked).toBe(true);
	expect(shown()).toContain('26 related data elements');
	expect(names()).not.toContain('Old Widget Colour');
	expect(held.askedFor('/related').every((url) => !asksRetired(url))).toBe(true);
	hide().focus();

	await fireEvent.click(hide());

	await waitFor(() => {
		expect(names()).toContain('Old Widget Colour');
		expect(shown()).toContain('28 related data elements');
	});
	expect(document.activeElement).toBe(hide());
	expect(hide().checked).toBe(false);
	await hideSays('Hide what caDSR has retired and archived (2)');
	expect(within(cell('Old Widget Colour', 0) as HTMLElement).getByText('RETIRED ARCHIVED').className).toMatch(
		/\bretired\b/
	);
	expect(text(cell('Old Widget Colour', 0))).toContain('700900@1 · RETIRED ARCHIVED · Retired');

	await fireEvent.click(hide());
	await waitFor(() => {
		expect(names()).not.toContain('Old Widget Colour');
	});
});

test('where only retired ones are related the page says so, and shows them on demand', async () => {
	await open(listed, retiring(nothing, { rows: [GONE], counts: WITH_GONE.counts.slice(-1) }));

	await waitFor(() => {
		expect(shown()).toContain('No related data element that is not retired and archived.');
	});
	expect(shown()).not.toContain('No related data element.');
	expect(relatedTables()).toEqual([]);

	await fireEvent.click(hide());

	await waitFor(() => {
		expect(names()).toEqual(['Old Widget Colour']);
	});
});

test('where none is related, retired or not, there is nothing to switch', async () => {
	await open(listed, retiring(nothing, nothing));

	await waitFor(() => {
		expect(shown()).toContain('No related data element.');
		expect(screen.queryByRole('checkbox', { name: HIDE })).toBeNull();
	});
});

test('the count of the retired ones holds nothing up, and where it does not come it is said to be not counted', async () => {
	const count = later();
	await open(listed, {
		...retiring(),
		[`${ELEMENT}/related-counts`]: (url) => (asksRetired(url) ? count.promise : Response.json(countsAnswer(listed)))
	});
	await rowsStand();
	await hideSays('Hide what caDSR has retired and archived');

	count.resolve(problem('store-unavailable', 503));

	await hideSays('Hide what caDSR has retired and archived (not counted)');
	expect(screen.queryByRole('alert')).toBeNull();
});

test('the groups of a picture follow the switch', async () => {
	const held = await open(listed, retiring());
	await rowsStand();
	await fireEvent.click(by('Object class'));
	await screen.findByRole('heading', { name: BY_CLASS });

	await fireEvent.click(hide());

	await screen.findByRole('heading', { name: '28 related data elements, grouped by object class' });
	expect(held.askedFor('/related-groups').map(asksRetired)).toEqual([false, true]);
	await fireEvent.click(hide());
	await screen.findByRole('heading', { name: BY_CLASS });
	expect(held.askedFor('/related-groups')).toHaveLength(2);
});

test('Back brings back the values that were opened, and the switch and rows of the related list', async () => {
	const next = `${ELEMENT}/related?terminology=ncit@26.09d&retired=include&cursor=second`;
	const changed: Record<string, Answer> = {
		...retiring(),
		[`${ELEMENT}/related`]: (url) => {
			if (url.searchParams.has('cursor'))
				return Response.json({ ...relatedAnswer(listed, new URLSearchParams()), total: 7, related: [GONE] });
			const first = relatedAnswer(listed, url.searchParams);
			return Response.json(asksRetired(url) ? { ...first, total: 7, next, nextCursor: 'second' } : first);
		}
	};
	const values = () => within(box('Permissible values')).getAllByRole('row');
	const first = await open(listed, changed);
	await rowsStand();
	await fireEvent.click(await screen.findByRole('button', { name: /^Show \d+ more$/ }));
	await waitFor(() => {
		expect(values().length).toBeGreaterThan(21);
	});
	const opened = values().length;
	await fireEvent.click(hide());
	await fireEvent.click(await screen.findByRole('button', { name: 'Show 2 more' }));
	await waitFor(() => {
		expect(names()).toContain('Old Widget Colour');
	});
	const listedRows = names();
	first.unmount();

	way.back = true;
	const back = await open(listed, changed);
	await rowsStand();

	expect(values()).toHaveLength(opened);
	expect(hide().checked).toBe(false);
	expect(names()).toEqual(listedRows);
	expect(back.askedFor('/related')).toEqual([]);
	expect(back.askedFor('/permissible-values')).toEqual([]);
	back.unmount();

	way.back = false;
	await open(listed, changed);
	await rowsStand();
	expect(values()).toHaveLength(21);
	expect(hide().checked).toBe(true);
	expect(names()).not.toContain('Old Widget Colour');
});

// What a fresh reader of these pages found.

test('where the counts fail and the list is empty, the page says so and reads the counts again', async () => {
	let away = true;
	await open(nothing, {
		...retiring(nothing, WITH_GONE),
		[`${ELEMENT}/related-counts`]: (url) =>
			away ? problem('store-unavailable', 503) : Response.json(countsAnswer(asksRetired(url) ? WITH_GONE : nothing))
	});

	await screen.findByText('The number of the retired and archived ones did not come.');
	expect(shown()).toContain('No related data element that is not retired and archived.');
	away = false;
	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

	await hideSays('Hide what caDSR has retired and archived (28)');
	expect(screen.queryByRole('alert')).toBeNull();
});

test('a list of the other kind is not taken for "none" while the new one is on its way', async () => {
	const late = later();
	await open(nothing, {
		[`${ELEMENT}/related-counts`]: (url) =>
			asksRetired(url) ? problem('store-unavailable', 503) : Response.json(countsAnswer(nothing)),
		[`${ELEMENT}/related`]: (url) =>
			asksRetired(url) ? late.promise : Response.json(relatedAnswer(nothing, url.searchParams))
	});
	await hideSays('Hide what caDSR has retired and archived (not counted)');

	await fireEvent.click(hide());

	expect(shown()).not.toContain('No related data element.');
	late.resolve(Response.json(relatedAnswer(WITH_GONE, new URLSearchParams())));
	await waitFor(() => {
		expect(names()).toContain('Old Widget Colour');
	});
});

test.each([
	['value-domain', 'value domain', '/registry/value-domains/830001@1'],
	['object-class', 'object class', '/registry/object-classes/810001@1']
])(
	'a part that did not come has no picture by %s, and the page does not say that nothing is shared',
	async (...row) => {
		const [part, named, path] = row;
		kit.page.url = new URL(`${PAGE}?by=${part}`, 'http://localhost');
		await open(listed, grouped({ [path]: () => problem('store-unavailable', 503) }));

		await screen.findByText(`The ${named} of this data element did not come, so there is no picture.`);
		expect(shown()).not.toContain('something in common');
		expect(screen.queryByRole('button', { name: /^with / })).toBeNull();
	}
);

test('after a new export Back shows nothing of the former one', async () => {
	const first = await open();
	first.unmount();

	way.back = true;
	const later = { ...elementAnswer, state: { ...state, version: '2026-08-01' } };
	const back = await open(listed, { [ELEMENT]: () => Response.json(later) });
	await rowsStand();

	expect(back.askedFor('/permissible-values')).toHaveLength(1);
	expect(back.askedFor('/related')).toHaveLength(1);
});

test('a next page that the changed export refuses is said to be that, for values and related ones', async () => {
	const refused = { next: '/registry/gone', nextCursor: 'x', total: 33 };
	await open(listed, {
		[VALUES_AT]: () => Response.json({ ...valuesAnswer, ...refused }),
		[`${ELEMENT}/related`]: (url) =>
			Response.json({ ...relatedAnswer(listed, url.searchParams), ...refused, total: 99 }),
		'/registry/gone': () => problem('invalid-request', 400)
	});
	await rowsStand();

	await fireEvent.click(await screen.findByRole('button', { name: 'Show 13 more' })); // values
	await fireEvent.click(screen.getByRole('button', { name: /^Show (?!13 )\d+ more$/ }));

	await waitFor(() => {
		expect(screen.getAllByText('caDSR’s export has changed since this list was read.')).toHaveLength(2);
	});
	expect(screen.getAllByRole('button', { name: 'Load the page again' })).toHaveLength(2);
	expect(shown()).not.toContain('Try once more');
});

test('the last press of "Show more" goes on at the first value it brought', async () => {
	const many = Array.from({ length: 23 }, (_, at) => ({ value: `shade ${String(at)}`, meaning: {} }));
	await open(listed, {
		[VALUES_AT]: () => Response.json({ ...valuesAnswer, values: many, total: 23 })
	});
	const more = await screen.findByRole('button', { name: 'Show 3 more' });
	more.focus();

	await fireEvent.click(more);

	await waitFor(() => {
		expect(document.activeElement?.textContent.trim()).toBe('shade 20');
	});
});

test('after Back "Show the API requests" names what the kept lists asked, and what they ask now', async () => {
	const first = await open(listed, retiring());
	await rowsStand();
	await hideSays('Hide what caDSR has retired and archived (2)');
	first.unmount();

	way.back = true;
	const back = await open(listed, retiring());
	await rowsStand();
	await fireEvent.click(hide());
	await waitFor(() => {
		expect(names()).toContain('Old Widget Colour');
	});

	const told = (back.data as { asked: string[] }).asked;
	expect(told.some((path) => path.includes('/permissible-values'))).toBe(true);
	expect(told.filter((path) => path.includes('/related-counts'))).toHaveLength(2);
	expect(told.some((path) => path.includes('/related?') && path.includes('retired=include'))).toBe(true);
});
