import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';
import { beforeEach, expect, test, vi } from 'vitest';
import type { View } from './address';
import { ProblemError } from './api.svelte';
import ConceptGraph from './ConceptGraph.svelte';
import { GraphState, type Neighbours } from './graph.svelte';
import { rowsOf } from './relations';

// The browser tests hold what the package draws. Here, what it is given and told: a stand-in records both.

const drawing = vi.hoisted(() => ({
	props: undefined as undefined | Record<string, unknown>,
	/** Whether the stand-in makes the package's stage. */
	drawn: false,
	relayout: vi.fn(),
	fit: vi.fn(),
	zoomIn: vi.fn(),
	zoomOut: vi.fn()
}));
vi.mock('@coding_doc/sveltekg', () => ({
	GraphView: (anchor: Comment, props: Record<string, unknown>) => {
		drawing.props = props;
		if (drawing.drawn) {
			const stage = document.createElement('div');
			stage.className = 'skg-drawing';
			anchor.before(stage);
		}
		const { relayout, fit, zoomIn, zoomOut } = drawing;
		return { relayout, fit, zoomIn, zoomOut };
	},
	GraphLegend: () => ({})
}));

const release = { terminology: 'ncit', version: '26.09d', current: true };
const item = (code: string, name: string) => ({ code, name, active: true, childCount: 0, edges: [] });
const around: Neighbours = { parents: [item('C7', 'Above')], children: [] };

function shown(view: View = 'side', read = () => Promise.resolve(around), total = 1) {
	const rows = rowsOf([item('C1', 'Parent one')], [item('C2', 'Child one')]);
	const graph = new GraphState({ code: 'C9', name: 'Middle', childCount: total }, () => rows, read);
	const props = {
		graph,
		release,
		named: 'C9 Middle',
		view,
		total,
		filtered: false,
		large: false,
		rows,
		onfind: vi.fn()
	};
	return { graph, ...render(ConceptGraph, props), props };
}
const given = (name: string) => drawing.props?.[name];

beforeEach(() => {
	drawing.relayout.mockClear();
	drawing.fit.mockClear();
});

test('the layout is radial with the concept in the middle, and the opened concept after an opening', async () => {
	const { graph } = shown();
	expect(given('layout')).toBe('radial');
	expect(given('gestures')).toBe('shared');
	expect(given('layoutOptions')).toEqual({ center: ['C9'] });
	expect(drawing.fit).not.toHaveBeenCalled();

	graph.choose('C1', false);
	await tick();
	await fireEvent.click(screen.getByRole('button', { name: 'Open its parents and children' }));
	await vi.waitFor(() => {
		expect(drawing.fit).toHaveBeenCalledOnce();
	});

	expect(given('layoutOptions')).toEqual({ center: ['C1'] });
});

test('what is pointed at and chosen in the table reaches the graph, as the same arrays while nothing changes', async () => {
	const { graph } = shown();
	const nodes = given('nodes');

	graph.rowPointed = 'C2';
	graph.choose('C1', false);
	await tick();

	expect(given('pointedNode')).toBe('C2');
	expect(given('selected')).toEqual(['C1']);
	expect(given('nodes')).toBe(nodes);
});

test('the graph is laid out anew at each change of arrangement, once it is in sight', async () => {
	const { rerender, props } = shown();
	await tick();
	expect(drawing.relayout).not.toHaveBeenCalled();

	await rerender({ ...props, view: 'graph' });
	await vi.waitFor(() => {
		expect(drawing.relayout).toHaveBeenCalledTimes(1);
	});
	await rerender({ ...props, view: 'table' });
	await tick();
	expect(drawing.relayout).toHaveBeenCalledTimes(1);
	await rerender({ ...props, view: 'table-graph' });
	await vi.waitFor(() => {
		expect(drawing.relayout).toHaveBeenCalledTimes(2);
	});
	// The same again, as when something else of the page changes, is no change
	await rerender({ ...props, view: 'table-graph', filtered: true });
	await tick();
	expect(drawing.relayout).toHaveBeenCalledTimes(2);
});

test('the graph chooses, points, opens and lets go by what the drawing tells', async () => {
	const { graph } = shown();
	const node = (name: string) => given(name) as (node?: { id: string }) => void;
	const click = given('onnodeclick') as (node: { id: string }, click: { additive: boolean }) => void;
	const beside = () => {
		(given('onbackgroundclick') as () => void)();
	};

	click({ id: 'C1' }, { additive: false });
	click({ id: 'C2' }, { additive: true });
	expect(graph.chosen).toEqual(['C1', 'C2']);
	await tick();
	expect(screen.getByText('2 concepts chosen')).toBeTruthy();
	beside();
	expect(graph.chosen).toEqual([]);

	node('onnodepoint')({ id: 'C2' });
	expect(graph.nodePointed).toBe('C2');
	node('onnodepoint')(undefined);
	expect(graph.nodePointed).toBeUndefined();

	const twice = given('onnodedblclick') as (node: { id: string }, click: { additive: boolean }) => void;
	twice({ id: 'C1' }, { additive: true });
	expect(graph.reading).toBeUndefined();
	twice({ id: 'C1' }, { additive: false });
	await vi.waitFor(() => {
		expect(drawing.fit).toHaveBeenCalledOnce();
	});
	await fireEvent.click(screen.getByRole('button', { name: 'Start again' }));
	expect(graph.picture.nodes).toHaveLength(3);
	expect(drawing.fit).toHaveBeenCalledTimes(2);
});

const many = (count: number) =>
	Array.from({ length: count }, (_, at) => item(`C${String(1000 + at)}`, `Kin ${String(at)}`));
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const link = (name: string) => screen.queryByRole('link', { name })?.getAttribute('href');

test('a failed read is said, and "Try again" reads once more', async () => {
	let answers = false;
	const { graph } = shown('side', () => (answers ? Promise.resolve(around) : Promise.reject(new ProblemError('away'))));

	void graph.open('C1');
	await vi.waitFor(() => {
		expect(screen.getByText('The parents and children of Parent one did not come')).toBeTruthy();
	});
	answers = true;
	await press('Try again');

	await vi.waitFor(() => {
		expect(screen.queryByText(/did not come/)).toBeNull();
	});
	expect(graph.picture.nodes).toHaveLength(4);
});

test('a graph without room says so and offers the page of the concept', async () => {
	const { graph } = shown('side', () => Promise.resolve({ parents: many(600), children: [] }));

	await graph.open('C1');
	await tick();

	expect(screen.getByText('The graph is full (500 concepts)')).toBeTruthy();
	expect(link('Open the page of Parent one')).toBe('/ncit@26.09d/concepts/C1');
});

test('the lines say what is left out, of the page and of an opened concept', async () => {
	const parent = { ...item('C1', 'Parent one'), childCount: 105 };
	const rows = rowsOf([parent], many(41));
	const graph = new GraphState(
		{ code: 'C9', childCount: 41 },
		() => rows,
		() => Promise.resolve({ parents: [], children: many(40) })
	);
	const props = { graph, release, named: 'C9', view: 'side' as const, total: 41, filtered: true, rows };
	render(ConceptGraph, { ...props, large: false, onfind: vi.fn() });
	expect(screen.getByText('40 of 41 children drawn; choose others in the table')).toBeTruthy();
	expect(screen.getByText('The filter narrows the table, not the graph.')).toBeTruthy();

	await graph.open('C1');
	await tick();

	expect(screen.getByText('41 of 105 children drawn')).toBeTruthy();
	expect(screen.getByText('parent of C9')).toBeTruthy();
	expect(link('Open the page of Parent one')).toBe('/ncit@26.09d/concepts/C1');
});

test('the chosen concept is shown in the table on request, and "Choose none" lets several go', async () => {
	const { graph, props } = shown();
	graph.choose('C2', false);
	await tick();

	await press('Show in the table');
	expect(props.onfind).toHaveBeenCalledWith('C2');
	graph.choose('C1', true);
	await tick();
	await press('Choose none');

	expect(graph.chosen).toEqual([]);
});

test('a drawing that has grown back is laid out anew, but not once concepts have joined the graph', async () => {
	let resized: () => void = vi.fn();
	vi.stubGlobal(
		'ResizeObserver',
		class {
			constructor(heard: () => void) {
				resized = heard;
			}
			observe = vi.fn();
			disconnect = vi.fn();
		}
	);
	vi.useFakeTimers();
	drawing.drawn = true;
	const { graph, container } = shown();
	const stage = container.querySelector('.skg-drawing');
	if (!stage) throw new Error('nothing is drawn');
	const size = (height: number) => {
		stage.getBoundingClientRect = () => ({ width: 500, height }) as DOMRect;
		resized();
		vi.advanceTimersByTime(300);
	};
	size(200);
	size(300);
	expect(drawing.relayout).toHaveBeenCalledOnce();

	await graph.open('C1');
	size(400);

	expect(drawing.relayout).toHaveBeenCalledOnce();
	drawing.drawn = false;
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

test('what an opening added is told to a screen reader, politely and in one place', async () => {
	const { graph } = shown();

	await graph.open('C1');
	await tick();

	const told = screen.getByText('1 concept added around Parent one.');
	expect(told.getAttribute('aria-live')).toBe('polite');
	expect(told.closest('[role="status"]')).toBeNull();
});

test('three buttons zoom the view and show all of the graph', async () => {
	shown();
	for (const [name, done] of [
		['Zoom in', drawing.zoomIn],
		['Zoom out', drawing.zoomOut],
		['Show all', drawing.fit]
	] as const) {
		expect(done).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name }));
		expect(done).toHaveBeenCalledOnce();
	}
});

test('where the release does not say whether a concept has children, the graph does not say it either', async () => {
	const rows = rowsOf([], [{ code: 'C3', name: 'Named only', active: undefined, childCount: undefined }]);
	const graph = new GraphState(
		{ code: 'C9', name: 'Middle', childCount: 1 },
		() => rows,
		() => Promise.resolve(around)
	);
	render(ConceptGraph, {
		graph,
		release,
		named: 'C9 Middle',
		large: false,
		view: 'side',
		total: 1,
		filtered: false,
		rows,
		onfind: vi.fn()
	});

	graph.choose('C3', false);
	await tick();

	expect(given('nodes')).toContainEqual(expect.objectContaining({ id: 'C3', type: undefined }));
	screen.getByRole('link', { name: 'Named only' });
	expect(screen.queryByText(/child/, { selector: '.chosen *' })?.textContent).toBe('Open its parents and children');
});

test('in the whole window the graph is laid out anew, and does not lead to the table behind it', async () => {
	const { graph, rerender, props } = shown();
	graph.choose('C1', false);
	await screen.findByRole('button', { name: 'Show in the table' });

	await rerender({ ...props, large: true });

	expect(screen.queryByRole('button', { name: 'Show in the table' })).toBeNull();
	await waitFor(() => {
		expect(drawing.relayout).toHaveBeenCalledTimes(1);
	});
	await rerender({ ...props, large: false });
	await waitFor(() => {
		expect(drawing.relayout).toHaveBeenCalledTimes(2);
	});
});
