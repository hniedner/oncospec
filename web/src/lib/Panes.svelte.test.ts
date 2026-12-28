import { fireEvent, render, screen } from '@testing-library/svelte';
import { createRawSnippet, tick } from 'svelte';
import { afterEach, expect, test, vi } from 'vitest';
import type { View } from './address';
import Panes from './Panes.svelte';

// What the engines do with the panes is for the browser tests; here what the block itself decides.

const snippet = (html: string) => createRawSnippet(() => ({ render: () => html }));

function panes(view: View) {
	const shown = render(Panes, {
		view,
		table: snippet('<div class="sdt-region">table</div>'),
		graph: snippet('<p>graph</p>')
	});
	const box = shown.container.querySelector<HTMLElement>('.sdt-region');
	if (!box) throw new Error('no table');
	return { ...shown, box };
}
const divider = () => screen.getByRole('separator');
const value = () => Number(divider().getAttribute('aria-valuenow'));

/** jsdom lays nothing out and captures no pointer: the divider is given both. */
function laidOut() {
	const bar = divider();
	const block = bar.parentElement;
	if (!block) throw new Error('no block');
	Object.defineProperties(block, { clientWidth: { value: 1024 }, clientHeight: { value: 524 } });
	Object.defineProperties(bar, { offsetWidth: { value: 24 }, offsetHeight: { value: 24 } });
	bar.setPointerCapture = vi.fn();
	return bar;
}

/** jsdom has no pointer events of its own. */
const pointer = (bar: Element, type: string, x: number, y = 0, button = 0) =>
	fireEvent(bar, new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button }));

afterEach(() => {
	localStorage.clear();
});

test.each([
	['side', 'ArrowRight', 'ArrowDown', 52],
	['table-graph', 'ArrowDown', 'ArrowRight', 57]
] as const)('in "%s" %s moves the divider, %s does not', async (view, along, across, moved) => {
	panes(view);
	const start = value();

	await fireEvent.keyDown(divider(), { key: across });
	await fireEvent.keyDown(divider(), { key: along, altKey: true });
	expect(value()).toBe(start);
	await fireEvent.keyDown(divider(), { key: along });

	expect(value()).toBe(moved);
	await fireEvent.keyDown(divider(), { key: 'Home' });
	expect(value()).toBe(30);
	await fireEvent.keyDown(divider(), { key: 'End' });
	expect(value()).toBe(70);
});

test.each([
	['side', [100, 0], 60],
	['graph-table', [0, 50], 65]
] as const)('in "%s" a drag by %o takes the divider to %s, and is remembered', async (view, [x, y], share) => {
	panes(view);
	const bar = laidOut();

	await pointer(bar, 'pointerdown', 0);
	await pointer(bar, 'pointermove', x, y);
	await pointer(bar, 'pointerup', x, y);

	expect(value()).toBe(share);
	expect(localStorage.getItem('oncospec.divider')).toBe(JSON.stringify({ [view]: share }));
});

test('a press within 4 px steps on; another button and a lost pointer do not', async () => {
	panes('side');
	const bar = laidOut();

	await pointer(bar, 'pointerdown', 0, 0, 2);
	await pointer(bar, 'pointerup', 0);
	await pointer(bar, 'pointerdown', 0);
	await fireEvent(bar, new Event('lostpointercapture'));
	await pointer(bar, 'pointermove', 100);
	await pointer(bar, 'pointerup', 100);
	expect(value()).toBe(50);

	await pointer(bar, 'pointerdown', 0);
	await pointer(bar, 'pointermove', 3);
	await pointer(bar, 'pointerup', 3);
	expect(value()).toBe(70);
});

test('the place the table is scrolled to is put back after it was not shown', async () => {
	const { box, rerender } = panes('side');
	const boxes = vi.spyOn(box, 'getClientRects').mockReturnValue([{}] as unknown as DOMRectList);
	box.scrollTop = 200;
	box.scrollLeft = 40;

	await rerender({ view: 'graph' });
	await tick();
	boxes.mockReturnValue([] as unknown as DOMRectList); // hidden, and the engine forgets the place
	box.scrollTop = 0;
	box.scrollLeft = 0;
	await rerender({ view: 'side' });
	await tick();

	expect([box.scrollTop, box.scrollLeft]).toEqual([200, 40]);
});
