import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';
import { Api } from './api.svelte';
import { Divided } from './divided.svelte';
import RelationsSection from './RelationsSection.svelte';

// The table and the graph together. A stand-in for the drawing records what it is given.

const drawing = vi.hoisted(() => ({ props: undefined as undefined | Record<string, unknown> }));
vi.mock('@coding_doc/sveltekg', () => ({
	GraphView: (_anchor: unknown, props: Record<string, unknown>) => {
		drawing.props = props;
		return { relayout: vi.fn(), fit: vi.fn() };
	},
	GraphLegend: () => ({})
}));

const item = (code: string, name: string) => ({ code, name, stage: 'active' as const, childCount: 0, edges: [] });
const given = (name: string) => drawing.props?.[name];

async function section(stage: 'active' | 'obsolete' = 'active') {
	drawing.props = undefined; // the last test's graph is not this one's
	render(RelationsSection, {
		release: { terminology: 'ncit', version: '26.09d', current: true },
		concept: { code: 'C9', name: 'Middle', stage },
		named: 'C9 Middle',
		parents: { items: [item('C1', 'Above')], total: 1, next: null },
		children: { items: [item('C2', 'Below')], total: 1, next: null },
		api: new Api((path) =>
			Promise.resolve(
				Response.json(
					(path as string).includes('/relationships?')
						? { relationships: [], total: 0, next: null }
						: { results: [], dataElements: [], total: 0, next: null }
				)
			)
		),
		divided: new Divided(),
		view: { filter: '', order: '', page: 1, unknown: [] },
		onview: vi.fn()
	});
	await waitFor(() => {
		expect(drawing.props).toBeDefined();
	});
}
const row = (name: string) => screen.getByRole('row', { name: new RegExp(name) });
const box = (name: string) => screen.getByRole('checkbox', { name });

test('the row pointed at reaches the graph, and the node pointed at marks its row', async () => {
	await section();

	await fireEvent.pointerOver(within(row('Below')).getByRole('link'), { pointerType: 'mouse' });
	await waitFor(() => {
		expect(given('pointedNode')).toBe('C2');
	});

	(given('onnodepoint') as (node: { id: string }) => void)({ id: 'C1' });
	await waitFor(() => {
		expect(row('Above').classList).toContain('sdt-pointed');
	});
});

test("the table's boxes and the graph share one choice", async () => {
	await section();

	await fireEvent.click(box('Mark Above in the graph'));
	await waitFor(() => {
		expect(given('selected')).toEqual(['C1']);
	});
	await fireEvent.click(box('Mark all rows of this page in the graph'));
	await waitFor(() => {
		expect(given('selected')).toEqual(['C1', 'C2']);
	});
	await fireEvent.click(box('Mark Above in the graph'));
	await waitFor(() => {
		expect(given('selected')).toEqual(['C2']);
	});
	await fireEvent.click(screen.getByRole('button', { name: 'Show in the table' }));
	await waitFor(() => {
		expect(screen.getAllByRole('row')).toHaveLength(2);
	});
});

test("the table's losing its pointed row does not take away the mark of the node pointed at", async () => {
	await section();
	const below = within(row('Below')).getByRole('link');
	(given('onnodepoint') as (node: { id: string }) => void)({ id: 'C1' });
	await fireEvent.pointerOver(below, { pointerType: 'mouse' });

	await fireEvent.pointerLeave(screen.getByRole('table'), { pointerType: 'mouse' });
	await fireEvent.pointerOut(below, { pointerType: 'mouse', relatedTarget: document.body });

	await waitFor(() => {
		expect(given('pointedNode')).toBeUndefined();
		expect(row('Above').classList).toContain('sdt-pointed');
	});
});

/** The section of C9 with a second parent, C7, which the release names and does not hold: no `stage`, no name. */
async function withMissingParent() {
	drawing.props = undefined;
	const asked: string[] = [];
	const answer = (path: string) => {
		if (path.includes('/relationships?')) return { relationships: [], total: 0, next: null };
		if (path.startsWith('/registry/')) return { dataElements: [], total: 0, next: null };
		if (path.endsWith('/parents')) return { parents: [], total: 0, next: null };
		if (path.endsWith('/children')) return { children: [], total: 0, next: null };
		return {
			results: [
				{ key: 'C1', outcome: 'found', concept: { code: 'C1' } },
				{ key: 'C2', outcome: 'found', concept: { code: 'C2' } },
				{ key: 'C7', outcome: 'not_found' }
			]
		};
	};
	render(RelationsSection, {
		release: { terminology: 'ncit', version: '26.09d', current: true },
		concept: { code: 'C9', name: 'Middle', stage: 'active' },
		named: 'C9 Middle',
		parents: { items: [item('C1', 'Above'), { code: 'C7', edges: [] }], total: 2, next: null },
		children: { items: [item('C2', 'Below')], total: 1, next: null },
		api: new Api((path) => {
			asked.push(path as string);
			return Promise.resolve(Response.json(answer(path as string)));
		}),
		divided: new Divided(),
		view: { filter: '', order: '', page: 1, unknown: [] },
		onview: vi.fn()
	});
	await waitFor(() => {
		expect(drawing.props).toBeDefined();
	});
	return { asked };
}
/** The cell of a concept's row in the column of the name given. */
function cell(concept: string, column: string) {
	const heads = screen.getAllByRole('columnheader').map((head) => head.textContent.trim());
	const at = heads.findIndex((head) => head.startsWith(column));
	return (row(concept) as HTMLTableRowElement).cells[at]?.textContent.replace(/\s+/g, ' ').trim();
}

test('a parent that the release does not hold reads "not in this release" where its semantic types would stand', async () => {
	await withMissingParent();

	await waitFor(() => {
		expect(cell('Above', 'Semantic type')).toBe('none'); // the types are read: a held concept has none
	});
	expect(cell('C7', 'Semantic type')).toBe('not in this release');
});

test('the graph offers to open a parent that the release holds, not one that it does not', async () => {
	const { asked } = await withMissingParent();
	const open = () => screen.queryByRole('button', { name: 'Open its parents and children' });
	const choose = (id: string) => {
		(given('onnodeclick') as (node: { id: string }, how: object) => void)({ id }, { additive: false });
	};
	const twice = (id: string) => {
		(given('onnodedblclick') as (node: { id: string }, how: object) => void)({ id }, { additive: false });
	};

	choose('C7');
	await waitFor(() => {
		expect(given('selected')).toEqual(['C7']);
	});
	expect(open()).toBeNull();
	twice('C7');
	choose('C1');
	await waitFor(() => {
		expect(open()).not.toBeNull();
	});
	twice('C1');

	await waitFor(() => {
		expect(asked).toContain('/terminology/ncit@26.09d/concepts/C1/parents');
	});
	expect(asked.filter((path) => path.includes('/concepts/C7/'))).toEqual([]);
});

test('the concept of the page is marked in the graph too where it is not active', async () => {
	await section('obsolete');

	const nodes = given('nodes') as { id: string; label: string }[];
	expect(nodes.find(({ id }) => id === 'C9')?.label).toBe('Middle (Obsolete)');
});
