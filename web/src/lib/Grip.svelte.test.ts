import { fireEvent, render, screen } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, expect, test, vi } from 'vitest';
import { Divided, type Edge } from './divided.svelte';
import Grip from './Grip.svelte';

// What the engines do with the panes is for the browser tests; here what a grip and the division decide.

function grip(edge: Edge, divided = new Divided()) {
	render(Grip, { divided, edge, label: 'Divide', controls: 'first' });
	return divided;
}
const bar = () => screen.getByRole('separator');
const value = () => Number(bar().getAttribute('aria-valuenow'));
const held = () => localStorage.getItem('oncospec.divider');

/** jsdom lays nothing out and captures no pointer: the grip is given both. */
function laidOut() {
	const block = bar().parentElement;
	if (!block) throw new Error('no block');
	Object.defineProperties(block, {
		clientWidth: { value: 1024, configurable: true },
		clientHeight: { value: 524, configurable: true }
	});
	Object.defineProperties(bar(), { offsetWidth: { value: 24 }, offsetHeight: { value: 24 } });
	bar().setPointerCapture = vi.fn();
}

/** jsdom has no pointer events of its own. */
const pointer = (type: string, x: number, y = 0, button = 0) =>
	fireEvent(bar(), new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button }));

afterEach(() => {
	vi.restoreAllMocks();
	localStorage.clear();
});

test.each([
	['lower', 'ArrowRight', 'ArrowDown', 50, 52],
	['above', 'ArrowDown', 'ArrowRight', 40, 42]
] as const)('"%s" starts at its place, %s moves it, %s does not', async (edge, along, across, start, moved) => {
	grip(edge);
	expect(value()).toBe(start);

	await fireEvent.keyDown(bar(), { key: across });
	await fireEvent.keyDown(bar(), { key: along, altKey: true });
	expect(value()).toBe(start);
	await fireEvent.keyDown(bar(), { key: along });

	expect(value()).toBe(moved);
	await fireEvent.keyDown(bar(), { key: 'Home' });
	expect(value()).toBe(25);
	await fireEvent.keyDown(bar(), { key: 'End' });
	expect(value()).toBe(75);
});

test.each([
	['upper', [100, 0], 60],
	['above', [0, 50], 50],
	['lower', [-900, 0], 25]
] as const)('a drag of "%s" by %o takes it to %s, and is remembered', async (edge, [x, y], share) => {
	grip(edge);
	laidOut();

	await pointer('pointerdown', 0);
	await pointer('pointermove', x, y);
	await pointer('pointerup', x, y);

	expect(value()).toBe(share);
	expect(held()).toBe(JSON.stringify({ [edge]: share }));
});

test('a press within 4 px steps on, round and round; another button and a lost pointer do not', async () => {
	grip('lower');
	laidOut();

	await pointer('pointerdown', 0, 0, 2);
	await pointer('pointerup', 0);
	await pointer('pointerdown', 0);
	await fireEvent(bar(), new Event('lostpointercapture'));
	await pointer('pointermove', 100);
	await pointer('pointerup', 100);
	expect(value()).toBe(50);

	for (const next of [75, 25, 50]) {
		await pointer('pointerdown', 0);
		await pointer('pointermove', 3);
		await pointer('pointerup', 3);
		expect(value()).toBe(next);
	}
});

test.each([
	['{"above":25,"upper":75,"side":60}', [25, 75, 50]],
	['{"above":24,"upper":76,"lower":"60"}', [40, 50, 50]],
	['null', [40, 50, 50]],
	['not JSON', [40, 50, 50]]
])('stored %s is read as %o', (stored, shares) => {
	localStorage.setItem('oncospec.divider', stored);
	const divided = new Divided();

	expect((['above', 'upper', 'lower'] as const).map((edge) => divided.share(edge))).toEqual(shares);
});

test('a reset brings every grip back to its place, and nothing stays stored', async () => {
	const divided = grip('upper');
	divided.move('above', 70);
	divided.move('upper', 30);
	await tick();
	expect(value()).toBe(30);

	divided.reset();
	await tick();

	expect([value(), divided.share('above'), held()]).toEqual([50, 40, null]);
});

test('a browser that refuses the storage still moves the grips and resets them', () => {
	for (const way of ['getItem', 'setItem', 'removeItem'] as const)
		vi.spyOn(Storage.prototype, way).mockImplementation(() => {
			throw new DOMException('refused', 'SecurityError');
		});
	const divided = new Divided();

	divided.move('lower', 60);
	expect(divided.share('lower')).toBe(60);
	divided.reset();
	expect(divided.share('lower')).toBe(50);
});
