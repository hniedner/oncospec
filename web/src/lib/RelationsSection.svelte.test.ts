import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { flushSync, tick } from 'svelte';
import { expect, test, vi } from 'vitest';
import type { TableAddress } from './address';
import { Api } from './api.svelte';
import RelationsSection from './RelationsSection.svelte';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const item = (code: string, name: string, childCount = 0) => ({ code, name, active: true, childCount, edges: [] });
const concept = (code: string, type: string) => ({
	key: code,
	outcome: 'found',
	concept: { code, properties: [{ type: 'Semantic_Type', value: type }] }
});
const batch = { results: [concept('C1', 'Virus'), concept('C2', 'Finding')] };

/** A service that states no relation of the concept beside its parents and children; `answer` answers the rest. */
const apiOf = (answer: typeof fetch) =>
	new Api((path, request) =>
		(path as string).includes('/relationships?')
			? Promise.resolve(Response.json({ relationships: [], total: 0, next: null }))
			: answer(path, request)
	);

/** The section over a parent C1 and a child C2; `away` turns the service off. */
function section(view: Partial<TableAddress> = {}, next: string | null = null) {
	const service = { away: false };
	const api = apiOf((path) => {
		if (service.away) return Promise.reject(new Error('away'));
		const page = { children: [], total: 1, next: null };
		return Promise.resolve(Response.json(path === '/more' ? page : batch));
	});
	const onview = vi.fn<(shown: TableAddress) => void>();
	const mount = () =>
		render(RelationsSection, {
			release,
			concept: { code: 'C9', name: 'Anatomy' },
			named: 'C9 Anatomy',
			parents: { items: [item('C1', 'Zeta', 1)], total: 1, next: null },
			children: { items: [item('C2', 'Alpha')], total: next ? 2 : 1, next },
			api,
			view: { view: 'side', filter: '', order: '', page: 1, unknown: [], ...view },
			onview
		});
	return { service, onview, mount };
}
const rows = () => screen.getAllByRole('row').slice(1);
const firstRow = () => rows()[0]?.textContent ?? '';
const many = (count: number) =>
	Array.from({ length: count }, (_, at) => item(`C${String(1000 + at)}`, `Kin ${String(at)}`));
const header = (name: string) => screen.getByRole('button', { name });

test('an order by name or type is shown and told to the address', async () => {
	const { mount, onview } = section();
	mount();
	await waitFor(() => {
		expect(firstRow()).toContain('Virus');
	});

	await fireEvent.click(header('Concept'));
	expect(firstRow()).toContain('Alpha');
	await fireEvent.click(header('Semantic type'));

	expect(firstRow()).toContain('Finding');
	expect(onview).toHaveBeenLastCalledWith({ view: 'side', filter: '', order: 'type', page: 1 });
	await fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'zeta' } });
	await waitFor(() => {
		expect(rows()).toHaveLength(1);
	});
});

test('types that did not come are said so; a press on their order or "Try again" asks once more', async () => {
	const { service, mount } = section();
	service.away = true;
	mount();
	await waitFor(() => {
		expect(firstRow()).toContain('not loaded');
	});

	await fireEvent.click(header('Semantic type'));
	await waitFor(() => {
		expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
	});
	service.away = false;
	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

	await waitFor(() => {
		expect(firstRow()).toContain('Finding');
	});
	expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
});

test('a list read only in part is said so, and read again on request', async () => {
	const { service, mount } = section({ order: '-type' }, '/more');
	service.away = true;
	mount();
	await waitFor(() => {
		expect(document.body.textContent).toContain('1 of 2 children loaded');
		expect(firstRow()).toContain('not loaded');
	});
	service.away = false;

	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

	await waitFor(() => {
		expect(firstRow()).toContain('Virus');
		expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
	});
});

/** The section over 120 children, C101 to C220, of which C220 has the first type by name. Batch reads wait for `open`. */
function large(view: Partial<TableAddress> = {}, waits = false) {
	const held: (() => void)[] = [];
	const service = { waits, away: false };
	const api = apiOf(async (_, request) => {
		if (service.waits) await new Promise<void>((resolve) => held.push(resolve));
		if (service.away) throw new Error('away');
		const { codes } = JSON.parse(request?.body as string) as { codes: string[] };
		return Response.json({ results: codes.map((code) => concept(code, code === 'C220' ? 'Anatomy' : 'Virus')) });
	});
	const items = Array.from({ length: 120 }, (_, at) => item(`C${String(101 + at)}`, `Member ${String(999 - at)}`));
	const onview = vi.fn<(shown: TableAddress) => void>();
	render(RelationsSection, {
		release,
		concept: { code: 'C9', name: 'Anatomy' },
		named: 'C9 Anatomy',
		parents: { items: [], total: 0, next: null },
		children: { items, total: 120, next: null },
		api,
		view: { view: 'side', filter: '', order: '', page: 1, unknown: [], ...view },
		onview
	});
	const open = async () => {
		service.waits = false;
		while (held.length) {
			held.shift()?.();
			await new Promise((resolve) => setTimeout(resolve));
		}
	};
	return { service, onview, open };
}
const pager = () => screen.queryByRole('navigation');
const settled = async (text: string) => {
	await waitFor(() => {
		expect(firstRow()).toContain(text);
	});
};

test('an order by type starts at the first page, and shows no pager until it is there', async () => {
	const { service, onview, open } = large({ page: 3 });
	await settled('C201');
	expect(pager()).not.toBeNull();
	service.waits = true;

	await fireEvent.click(header('Semantic type'));

	expect(pager()).toBeNull();
	await open();
	await settled('Anatomy');
	expect(onview).toHaveBeenLastCalledWith({ view: 'side', filter: '', order: 'type', page: 1 });
	expect(pager()).not.toBeNull();
});

test('an order asked for while the types are read takes the place of the one by type', async () => {
	const { service, onview, open } = large();
	await settled('C101');
	service.waits = true;
	await fireEvent.click(header('Semantic type'));

	await fireEvent.click(header('Concept'));
	await open();

	await settled('C220'); // "Member 880" is the first by name
	await waitFor(() => {
		expect(firstRow()).toContain('Anatomy');
	});
	expect(onview).toHaveBeenLastCalledWith({ view: 'side', filter: '', order: 'name', page: 1 });
	expect(screen.getByRole('columnheader', { name: 'Semantic type' }).getAttribute('aria-sort')).toBeNull();
});

test('a filter typed while an address waits for its order by type is kept, and starts at the first page', async () => {
	const { onview, open } = large({ order: 'type', page: 2 }, true);

	await fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'member' } });
	await waitFor(() => {
		expect(onview).toHaveBeenLastCalledWith({ view: 'side', filter: 'member', order: 'type', page: 1 });
	});
	await open();

	await settled('Anatomy');
	expect(onview).toHaveBeenLastCalledWith({ view: 'side', filter: 'member', order: 'type', page: 1 });
});

test('a row that "Try again" brings takes its place in an order by type, also from a page out of sight', async () => {
	let broken = true;
	const api = apiOf((path, request) => {
		if (path === '/more') {
			if (broken) return Promise.reject(new Error('away'));
			return Promise.resolve(Response.json({ children: [item('C300', 'Late')], total: 61, next: null }));
		}
		const { codes } = JSON.parse(request?.body as string) as { codes: string[] };
		const results = codes.map((code) => concept(code, code === 'C300' ? 'Virus' : 'Finding'));
		return Promise.resolve(Response.json({ results }));
	});
	const items = Array.from({ length: 60 }, (_, at) => item(`C${String(101 + at)}`, 'Member'));
	render(RelationsSection, {
		release,
		concept: { code: 'C9', name: 'Anatomy' },
		named: 'C9 Anatomy',
		parents: { items: [], total: 0, next: null },
		children: { items, total: 61, next: '/more' },
		api,
		view: { view: 'side', filter: '', order: '-type', page: 1, unknown: [] },
		onview: vi.fn()
	});
	await settled('Finding');
	broken = false;

	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

	await waitFor(() => {
		expect(firstRow()).toContain('Late');
	});
});

test('a second press on the order by type asks again for the types that did not come', async () => {
	const { service } = large();
	await settled('Virus');
	service.away = true;
	await fireEvent.click(header('Semantic type'));
	await waitFor(() => {
		expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
	});
	service.away = false;

	await fireEvent.click(header('Semantic type'));

	await settled('Anatomy');
});

test('one column orders the table, also with Shift; and the filter does not look at the semantic types', async () => {
	const { onview } = large();
	await settled('Virus');
	await fireEvent.click(header('Relation'));

	await fireEvent.click(header('Concept'), { shiftKey: true });

	expect(onview).toHaveBeenLastCalledWith({ view: 'side', filter: '', order: 'name', page: 1 });
	expect(document.querySelectorAll('th[aria-sort]')).toHaveLength(1);
	await fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'virus' } });
	await waitFor(() => {
		expect(screen.queryByText('C220')).toBeNull();
		expect(screen.getByRole('table').textContent).toMatch(/no matching/i);
	});
});

test('the pressed arrangement is told to the address, with what the table shows', () => {
	const { mount, onview } = section({ view: 'table' });
	mount();
	expect(header('Table only').getAttribute('aria-pressed')).toBe('true');

	header('Graph above table').click();
	flushSync();

	expect(header('Graph above table').getAttribute('aria-pressed')).toBe('true');
	expect(onview).toHaveBeenLastCalledWith({ view: 'graph-table', filter: '', order: '', page: 1 });
});

/** The section over some of a concept's children and a filter that finds none among them. */
function filtered(children: { items: ReturnType<typeof item>[]; total: number; next: string | null }, more: unknown) {
	const fetcher = (path: string) =>
		path === '/more' ? Promise.resolve(more as Response) : Promise.resolve(Response.json({ results: [] }));
	render(RelationsSection, {
		release,
		concept: { code: 'C9', name: 'Anatomy' },
		named: 'C9 Anatomy',
		parents: { items: [], total: 0, next: null },
		children,
		api: apiOf(fetcher as typeof fetch),
		view: { view: 'table', filter: 'none of these', order: '', page: 1, unknown: [] },
		onview: vi.fn()
	});
}

test.each([
	['the concept has more than the table holds', many(5000), 6000, '/more', '5,000 of 6,000 children'],
	['the service gives fewer than it counted', many(2), 3, null, '2 of 3 children'],
	['the service counts some and gives none', [], 3, null, '0 of 3 children'],
	['a page did not come', many(2), 3, '/more', '2 of 3 children']
])('a filter that finds none says what was searched where %s', async (_case, items, total, next, held) => {
	filtered({ items, total, next }, Response.json({}, { status: 503 }));

	expect(await screen.findByText(`No matching rows. Only ${held} are loaded and searched.`)).toBeTruthy();
	expect(screen.getByText(`${held} loaded`)).toBeTruthy();
});

test('while the children are still being read, no filter is said to find none', async () => {
	const { promise, resolve } = Promise.withResolvers<Response>();
	filtered({ items: many(2), total: 3, next: '/more' }, promise);
	await tick();
	expect(screen.queryByText(/no matching rows/i)).toBeNull();

	resolve(Response.json({ children: [item('C1', 'One')], total: 3, next: null }));

	expect(await screen.findByText('No matching rows.')).toBeTruthy();
});

test('where all are held, a filter that finds none says no more than that', async () => {
	section({ filter: 'none of these' }).mount();

	expect(await screen.findByText('No matching rows.')).toBeTruthy();
});
