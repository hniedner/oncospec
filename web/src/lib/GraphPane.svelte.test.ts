import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';
import GraphPane from './GraphPane.svelte';
import { GraphState } from './graph.svelte';

// What the engines do with a script that does not come is for the browser tests.
vi.mock('./ConceptGraph.svelte', () => {
	throw new Error('the script did not come');
});

const props = {
	graph: new GraphState(
		{ code: 'C9' },
		() => [],
		() => Promise.resolve({ parents: [], children: [] })
	),
	release: { terminology: 'ncit', version: '26.09d', current: true },
	named: 'C9',
	view: 'side' as const,
	total: 0,
	filtered: false,
	large: false,
	rows: [],
	onfind: vi.fn()
};

test('the graph is not loaded until it is wanted; a script that does not come is said, with another try', async () => {
	const { rerender } = render(GraphPane, { ...props, wanted: false });
	expect(screen.queryByRole('button')).toBeNull();

	await rerender({ ...props, wanted: true });
	await waitFor(() => {
		expect(screen.getByRole('status').textContent).toContain('The graph did not load');
	});
	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

	await waitFor(() => {
		expect(screen.getByRole('status').textContent).toContain('The graph did not load');
	});
});
