import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';
import { Api } from './api.svelte';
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

const item = (code: string, name: string) => ({ code, name, active: true, childCount: 0, edges: [] });
const given = (name: string) => drawing.props?.[name];

async function section() {
	drawing.props = undefined; // the last test's graph is not this one's
	render(RelationsSection, {
		release: { terminology: 'ncit', version: '26.09d', current: true },
		concept: { code: 'C9', name: 'Middle' },
		named: 'C9 Middle',
		parents: { items: [item('C1', 'Above')], total: 1, next: null },
		children: { items: [item('C2', 'Below')], total: 1, next: null },
		api: new Api((path) =>
			Promise.resolve(
				Response.json(
					(path as string).includes('/relationships?') ? { relationships: [], total: 0, next: null } : { results: [] }
				)
			)
		),
		view: { view: 'side', filter: '', order: '', page: 1, unknown: [] },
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
