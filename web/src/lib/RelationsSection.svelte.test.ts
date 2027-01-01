import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { flushSync, tick } from 'svelte';
import { expect, test, vi } from 'vitest';
import type { TableAddress } from './address';
import { Api } from './api.svelte';
import RelationsSection from './RelationsSection.svelte';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const item = (code: string, name: string, childCount = 0, ...types: string[]) => ({
	code,
	name,
	stage: 'active' as const,
	childCount,
	edges: [],
	...(types.length ? { semanticTypes: types } : {})
});

/** A service that states no relation of the concept beside its parents and children; `answer` answers the rest. */
const apiOf = (answer: typeof fetch) =>
	new Api((path, request) =>
		(path as string).includes('/relationships?')
			? Promise.resolve(Response.json({ relationships: [], total: 0, next: null }))
			: answer(path, request)
	);

/** The section over a parent C1 and a child C2; `away` turns the service off, `asked` holds what was asked of it. */
function section(view: Partial<TableAddress> = {}, next: string | null = null, types = [['Virus'], ['Finding']]) {
	const service = { away: false, asked: [] as string[] };
	const api = apiOf((path) => {
		service.asked.push(path as string);
		if (service.away) return Promise.reject(new Error('away'));
		const page = { children: [], total: 1, next: null };
		return Promise.resolve(Response.json(path === '/more' ? page : { results: [] }));
	});
	const onview = vi.fn<(shown: TableAddress) => void>();
	const [ofParent = [], ofChild = []] = types;
	const mount = () =>
		render(RelationsSection, {
			release,
			concept: { code: 'C9', name: 'Anatomy' },
			named: 'C9 Anatomy',
			parents: { items: [item('C1', 'Zeta', 1, ...ofParent)], total: 1, next: null },
			children: { items: [item('C2', 'Alpha', 0, ...ofChild)], total: next ? 2 : 1, next },
			api,
			view: { view: 'side', filter: '', order: '', page: 1, unknown: [], ...view },
			onview
		});
	return { service, onview, mount };
}
const rows = () => screen.getAllByRole('row').slice(1);
const firstRow = () => rows()[0]?.textContent ?? '';
/** What each row says under "Semantic type". */
const typeCells = () => {
	const at = screen.getAllByRole('columnheader').findIndex((head) => head.textContent.includes('Semantic type'));
	return rows().map((row) => row.children[at]?.textContent.trim());
};
const batches = (asked: string[]) => asked.filter((path) => path.includes('batchGet'));
const many = (count: number) =>
	Array.from({ length: count }, (_, at) => item(`C${String(1000 + at)}`, `Kin ${String(at)}`));
const header = (name: string) => screen.getByRole('button', { name });

test('each row says the types its list states, one stated twice once, and "none" without one; no batch', () => {
	const { mount, service } = section({}, null, [['Virus', 'Virus', 'Bacterium'], []]);

	mount();

	expect(typeCells()).toEqual(['Virus, Bacterium', 'none']);
	expect(batches(service.asked)).toEqual([]);
});

test('an order by name or type is given at once, told to the address, and asks nothing more', async () => {
	const { mount, onview, service } = section();
	mount();
	await fireEvent.click(header('Concept'));
	expect(firstRow()).toContain('Alpha');
	await fireEvent.click(header('Concept'));
	expect(firstRow()).toContain('Zeta');
	const before = service.asked.length;

	await fireEvent.click(header('Semantic type'));

	expect(typeCells()).toEqual(['Finding', 'Virus']);
	expect(onview).toHaveBeenLastCalledWith({ view: 'side', filter: '', order: 'type', page: 1 });
	expect(service.asked).toHaveLength(before);
	expect(batches(service.asked)).toEqual([]);
	await fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'zeta' } });
	await waitFor(() => {
		expect(rows()).toHaveLength(1);
	});
});

test('a list read only in part is said so, and read again on request; the rows held say their types', async () => {
	const { service, mount } = section({}, '/more');
	service.away = true;
	mount();
	await waitFor(() => {
		expect(document.body.textContent).toContain('1 of 2 children loaded');
	});
	expect(typeCells()).toEqual(['Virus', 'Finding']);
	service.away = false;

	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

	await waitFor(() => {
		expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
	});
	expect(batches(service.asked)).toEqual([]);
});

/** The section over 120 children, C101 to C220, whose types order them backwards: C220's, "Anatomy", comes first. */
function large(view: Partial<TableAddress> = {}) {
	const asked: string[] = [];
	const api = apiOf((path) => {
		asked.push(path as string);
		return Promise.resolve(Response.json({ results: [] }));
	});
	const items = Array.from({ length: 120 }, (_, at) => {
		const type = at === 119 ? 'Anatomy' : `Kind ${String(200 - at).padStart(3, '0')}`;
		return item(`C${String(101 + at)}`, `Member ${String(999 - at)}`, 0, type);
	});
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
	return { asked, onview };
}

test('while a list is read on again, neither its pages nor "Try again" are offered', async () => {
	let answer: (() => void) | undefined;
	let away = true;
	const api = apiOf(async () => {
		if (away) throw new Error('away');
		await new Promise<void>((resolve) => (answer = resolve));
		return Response.json({ children: many(121).slice(120), total: 121, next: null });
	});
	render(RelationsSection, {
		release,
		concept: { code: 'C9', name: 'Anatomy' },
		named: 'C9 Anatomy',
		parents: { items: [], total: 0, next: null },
		children: { items: many(120), total: 121, next: '/more' },
		api,
		view: { view: 'side', filter: '', order: '', page: 1, unknown: [] },
		onview: vi.fn()
	});
	const again = await screen.findByRole('button', { name: 'Try again' });
	expect(screen.getByRole('navigation')).toBeTruthy();
	away = false;

	await fireEvent.click(again);

	expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
	expect(screen.queryByRole('navigation')).toBeNull();
	await waitFor(() => {
		expect(answer).toBeDefined();
	});
	answer?.();
	expect(await screen.findByRole('navigation')).toBeTruthy();
	expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
});

test('an address ordered by type on its second page opens there, ordered, with no batch', () => {
	const { asked } = large({ order: 'type', page: 2 });

	// "Anatomy", then "Kind 082" on: the 51st by type is "Kind 131", of C170.
	expect(typeCells()[0]).toBe('Kind 131');
	expect(firstRow()).toContain('C170');
	expect(batches(asked)).toEqual([]);
});

test('an order by type pressed on the third page starts at the first, at once', async () => {
	const { asked, onview } = large({ page: 3 });

	await fireEvent.click(header('Semantic type'));

	expect(typeCells()[0]).toBe('Anatomy');
	expect(screen.queryByRole('navigation')).not.toBeNull();
	expect(onview).toHaveBeenLastCalledWith({ view: 'side', filter: '', order: 'type', page: 1 });
	expect(batches(asked)).toEqual([]);
});

test('a row that a further page brings takes its place in an order by type, with the type that page states', async () => {
	let broken = true;
	const asked: string[] = [];
	const api = apiOf((path) => {
		asked.push(path as string);
		if (path !== '/more') return Promise.resolve(Response.json({ results: [] }));
		if (broken) return Promise.reject(new Error('away'));
		const late = item('C300', 'Late', 0, 'Virus');
		return Promise.resolve(Response.json({ children: [late], total: 61, next: null }));
	});
	const items = Array.from({ length: 60 }, (_, at) => item(`C${String(101 + at)}`, 'Member', 0, 'Finding'));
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
	await waitFor(() => {
		expect(typeCells()[0]).toBe('Finding');
	});
	broken = false;

	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

	await waitFor(() => {
		expect(firstRow()).toContain('Late');
	});
	expect(typeCells()[0]).toBe('Virus');
	expect(batches(asked)).toEqual([]);
});

test('one column orders the table, also with Shift; and the filter does not look at the semantic types', async () => {
	const { onview } = large();
	expect(typeCells()[0]).toBe('Kind 200');
	await fireEvent.click(header('Relation'));

	await fireEvent.click(header('Concept'), { shiftKey: true });

	expect(onview).toHaveBeenLastCalledWith({ view: 'side', filter: '', order: 'name', page: 1 });
	expect(document.querySelectorAll('th[aria-sort]')).toHaveLength(1);
	await fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'anatomy' } });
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
