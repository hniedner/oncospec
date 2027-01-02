// A part of a concept's page that does not come says so in its own place and is read again by itself. Every name and
// code is invented.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { beforeEach, expect, test, vi } from 'vitest';
import type { Release } from '#lib/address.ts';
import { load } from './[release]/concepts/[code]/+page';
import Route from './[release]/concepts/[code]/+page.svelte';
import Layout from './+layout.svelte';

const kit = vi.hoisted(() => ({
	page: { params: {}, url: new URL('http://localhost/'), data: {}, error: null },
	navigating: { to: null as object | null }
}));
vi.mock('$app/state', () => ({ page: kit.page, navigating: kit.navigating }));
vi.mock('$app/navigation', () => ({
	onNavigate: vi.fn(),
	beforeNavigate: vi.fn(),
	afterNavigate: vi.fn(),
	goto: vi.fn(() => Promise.resolve())
}));

const now: Release = { terminology: 'ncit', version: '26.09d', current: true, meaning: false };
const AT = '/terminology/ncit@26.09d/concepts/C9';
const license = { attribution: 'NCIt' };
const parent = { code: 'C1', name: 'Whole', stage: 'active', childCount: 1, edges: [] };
const child = { code: 'C2', name: 'Piece', stage: 'active', childCount: 0, edges: [] };
const empty = { total: 0, next: null };

const answers = (concept: object = {}): Record<string, object> => ({
	[`${AT}?view=full`]: { license, concept: { code: 'C9', name: 'Anatomy', stage: 'active', ...concept } },
	[`${AT}/history`]: {
		license: { attribution: 'NCIt; history' },
		events: [{ action: 'create', date: '2003-08-12' }],
		predecessors: []
	},
	[`${AT}/paths`]: { total: 1, next: null, paths: [{ codes: ['C9', 'C1'] }], concepts: [parent] },
	[`${AT}/parents`]: { total: 1, next: null, parents: [parent] },
	[`${AT}/children`]: { total: 1, next: null, children: [child] }
});

/** A service of one concept; what is in `down` does not answer, and `asked` holds what was asked. */
function service(down: string[], held = answers()) {
	const asked: string[] = [];
	const away = new Set(down.map((part) => `${AT}${part}`));
	const fetch = ((path: string) => {
		asked.push(path);
		if (away.has(path)) return Promise.resolve(Response.json({ type: '/problems/store-unavailable' }, { status: 503 }));
		const answer = held[path];
		if (answer) return Promise.resolve(Response.json(answer));
		if (path.startsWith(AT) && !path.includes('relationships'))
			return Promise.resolve(Response.json({ type: '/problems/unknown-concept' }, { status: 404 }));
		return Promise.resolve(Response.json({ ...empty, relationships: [], dataElements: [] }));
	}) as typeof globalThis.fetch;
	const back = () => {
		away.clear();
	};
	return { fetch, asked, back };
}

async function open(down: string[], held = answers()) {
	const answering = service(down, held);
	const data = await load({
		depends: vi.fn(),
		fetch: answering.fetch,
		params: { code: 'C9' },
		parent: () => Promise.resolve({ release: now })
	} as never);
	const view = render(Route, { props: { data: data as never, params: {} as never } });
	return { ...answering, data: data as object, ...view };
}

const told = () => document.body.textContent.replace(/\s+/g, ' ');
const again = () => screen.getAllByRole('button', { name: 'Try again' });
const heading = () => screen.getByRole('heading', { level: 1 }).textContent;
const parents = () => screen.getByRole('navigation', { name: 'Parents' });

beforeEach(() => {
	vi.stubGlobal(
		'ResizeObserver',
		class {
			observe = vi.fn();
			disconnect = vi.fn();
		}
	);
	Object.assign(kit.page, { params: {}, url: new URL('http://localhost/'), data: {}, error: null });
});

/** Focuses and presses the first "Try again". */
async function press() {
	const [button] = again();
	if (!button) throw new Error('no button');
	button.focus();
	await fireEvent.click(button);
}

/** Presses the first "Try again" once the service is back, and gives what was asked for it. */
async function retry(held: { back: () => void; asked: string[] }) {
	const before = held.asked.length;
	held.back();
	await press();
	await waitFor(() => {
		expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
		expect(told()).not.toContain('Reading…');
	});
	expect(document.activeElement).not.toBe(document.body);
	return held.asked.slice(before).filter((path) => !/relationships|data-elements/.test(path));
}

test('a history that does not come says so, claims nothing, and is read again by itself', async () => {
	const held = await open(['/history']);

	expect(heading()).toBe('Anatomy');
	expect(told()).toContain('The history did not come.');
	expect(told()).not.toContain('is not published');
	expect(within(parents()).getByRole('link', { name: 'Whole' })).toBeTruthy();
	expect(await retry(held)).toEqual([`${AT}/history`]);
	expect(screen.getByRole('heading', { name: 'History (1)' })).toBeTruthy();
});

test('where the script of what it took the place of does not come, the history says so, and both come again', async () => {
	vi.doMock('#lib/Predecessors.svelte', () => {
		throw new Error('no network');
	});
	const merged = { code: 'C7', name: 'Older part', stage: 'retired', date: '2010-01-01' };
	const history = { license, events: [{ action: 'create', date: '2003-08-12' }], predecessors: [merged] };
	const held = await open([], { ...answers(), [`${AT}/history`]: history });
	expect(heading()).toBe('Anatomy');
	expect(told()).toContain('The history did not come.');
	expect(told()).not.toContain('Took the place of');
	vi.doUnmock('#lib/Predecessors.svelte');

	expect(await retry(held)).toEqual([`${AT}/history`]);

	expect(told()).toContain('Took the place of: Older part');
	expect(screen.getByRole('heading', { name: 'History (1)' })).toBeTruthy();
});

test('the licence names the history file once the history has come', async () => {
	const held = await open(['/history']);
	kit.page.data = held.data;
	render(Layout, { props: { data: { releases: [now] }, children: vi.fn() as never } as never });
	const footer = () => screen.getByRole('contentinfo').textContent;
	expect(footer()).not.toContain('NCIt; history');

	await retry(held);

	expect(footer()).toContain('NCIt; history');
});

test('of a retired concept, a history that does not come is not one that is not published', async () => {
	const held = await open(['/history'], answers({ deprecated: true, stage: 'retired' }));

	expect(told()).toContain('This code is retired.');
	expect(told()).toContain('What took its place did not come.');
	expect(told()).not.toContain('is not published');
	expect(told()).not.toContain('names no concept in its place');
	await retry(held);
	expect(told()).toContain('The release names no concept in its place.');
});

test('a code the release lacks, whose history does not come, is not said to be unknown to it', async () => {
	const held = await open(['/history'], { [`${AT}/history`]: answers()[`${AT}/history`] ?? {} });

	expect(heading()).toBe('No concept C9');
	expect(told()).toContain('The history did not come, so this page cannot say whether the code was ever used.');
	await retry(held);
	expect(heading()).toBe('C9');
	expect(screen.getByRole('heading', { name: 'History (1)' })).toBeTruthy();
});

test('paths that do not come say so in the hierarchy, without a number of paths', async () => {
	const held = await open(['/paths']);

	expect(told()).toContain('The paths to the top did not come.');
	expect(screen.queryByRole('tree')).toBeNull();
	expect(told()).not.toMatch(/no paths|0 paths/);
	expect(await retry(held)).toEqual([`${AT}/paths`]);
	expect(screen.getByRole('tree')).toBeTruthy();
});

test('parents that do not come are never "none" or "a top concept", and are read again by themselves', async () => {
	const held = await open(['/parents']);

	expect(told()).toContain('The parents did not come.');
	expect(told()).not.toMatch(/Parents: none|Parents: Whole|no parents|0 parents/);
	expect(told()).toContain('1 child');
	expect(screen.getByRole('button', { name: 'Parents and children' })).toBeTruthy();
	expect(screen.getByRole('link', { name: 'Piece' })).toBeTruthy();
	expect(await retry(held)).toEqual([`${AT}/parents`]);
	expect(within(parents()).getByRole('link', { name: 'Whole' })).toBeTruthy();
	expect(told()).toContain('1 parent, 1 child');
	expect(screen.getByRole('button', { name: 'Parents and children (2)' })).toBeTruthy();
});

test('children that do not come are never "no children", and are read again by themselves', async () => {
	const held = await open(['/children']);

	expect(told()).toContain('The children did not come.');
	expect(told()).not.toMatch(/0 children|1 parent, /);
	expect(screen.getByRole('button', { name: 'Parents and children' })).toBeTruthy();
	expect(await retry(held)).toEqual([`${AT}/children`]);
	expect(screen.getByRole('link', { name: 'Piece' })).toBeTruthy();
	expect(told()).toContain('1 parent, 1 child');
});

test('a part that does not come a second time says so again', async () => {
	const held = await open(['/paths']);

	await press();

	await waitFor(() => {
		expect(held.asked.filter((path) => path === `${AT}/paths`)).toHaveLength(2);
		expect(told()).toContain('The paths to the top did not come.');
		expect(again()).toHaveLength(1);
	});
});

test('the concept itself fails the page', async () => {
	await expect(open(['?view=full'])).rejects.toMatchObject({ type: '/problems/store-unavailable' });
});

test('the mapped codes stand there with the page, and do not come into it later', async () => {
	const axioms = [
		{ code: 'P393', type: 'Relationship_to_Target', value: 'Related To' },
		{ code: 'P395', type: 'Target_Code', value: 'primary_widget' },
		{ code: 'P396', type: 'Target_Terminology', value: 'GDC' }
	];
	await open([], answers({ properties: [{ code: 'P375', type: 'Maps_To', value: 'Widgetoma', axioms: [axioms] }] }));

	expect(screen.getByRole('region', { name: 'Mapped codes: 1 GDC value' })).toBeDefined(); // at once, without a wait
});
