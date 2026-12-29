import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { Regrown } from './regrown';

let resized: () => void = vi.fn();
const disconnected = vi.fn();

beforeEach(() => {
	vi.useFakeTimers();
	disconnected.mockClear();
	vi.stubGlobal(
		'ResizeObserver',
		class {
			constructor(heard: () => void) {
				resized = heard;
			}
			observe = resized;
			disconnect = disconnected;
		}
	);
});
afterEach(() => {
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

/** A drawing that is told its size, and how often it was laid out anew. */
function drawn() {
	const around = document.createElement('div');
	const drawing = document.createElement('div');
	drawing.className = 'skg-drawing';
	around.append(drawing);
	const relayout = vi.fn();
	const regrown = new Regrown(relayout);
	const leave = regrown.attach(around) as () => void;
	const size = (width: number, height: number, wait = 200) => {
		drawing.getBoundingClientRect = () => ({ width, height }) as DOMRect;
		resized();
		vi.advanceTimersByTime(wait);
	};
	return { around, relayout, regrown, leave, size };
}

/** A finger that moves, the first one or another; jsdom has no pointer events. */
function touch(isPrimary: boolean) {
	const moved = new MouseEvent('pointermove', { buttons: 1, clientY: 60 });
	return Object.assign(moved, { pointerType: 'touch', isPrimary });
}

test('a drawing that has grown again is laid out anew once, when its size rests; its first size and a smaller one are not', () => {
	const { relayout, size } = drawn();
	size(580, 359);
	size(580, 198);
	expect(relayout).not.toHaveBeenCalled();

	size(580, 250, 50);
	size(580, 300, 50);
	expect(relayout).not.toHaveBeenCalled();
	size(580, 359);

	expect(relayout).toHaveBeenCalledOnce();
	size(700, 359);
	expect(relayout).toHaveBeenCalledTimes(2);
});

test('a drawing that was hidden and comes back as it was stays', () => {
	const { relayout, size } = drawn();
	size(580, 359);
	size(0, 0);
	size(580, 359);

	expect(relayout).not.toHaveBeenCalled();
});

test.each([
	['dragged', new MouseEvent('pointermove', { buttons: 1, clientX: 0, clientY: 60 })],
	['moved with two fingers', touch(false)],
	['zoomed by a second click', new MouseEvent('dblclick')],
	['zoomed by the wheel', new WheelEvent('wheel', { ctrlKey: true })],
	['zoomed by a key', new KeyboardEvent('keydown', { key: '+' })],
	['moved by the keys', new KeyboardEvent('keydown', { key: 'ArrowUp', shiftKey: true })]
])('what the reader has %s stays, until the graph is shown whole again', (_how, event) => {
	const { around, relayout, regrown, size } = drawn();
	size(580, 198);
	around.dispatchEvent(event);

	size(580, 359);
	expect(relayout).not.toHaveBeenCalled();
	regrown.moved = false;
	size(580, 400);

	expect(relayout).toHaveBeenCalledOnce();
});

test.each([
	['pointing', new MouseEvent('pointermove', { clientX: 60 })],
	['a click by a hand that shakes', new MouseEvent('pointermove', { buttons: 1, clientX: 1, clientY: 2 })],
	['one finger that scrolls the page', touch(true)],
	["the browser's own zoom", new KeyboardEvent('keydown', { key: '+', ctrlKey: true })],
	['scrolling the page', new WheelEvent('wheel')],
	['going to another node', new KeyboardEvent('keydown', { key: 'ArrowUp' })]
])('%s moves nothing', (_what, event) => {
	const { around, regrown } = drawn();

	around.dispatchEvent(event);

	expect(regrown.moved).toBe(false);
});

test('the key that shows the whole graph gives it back, and a drag is measured from where it began', () => {
	const { around, regrown } = drawn();
	around.dispatchEvent(new MouseEvent('dblclick'));
	around.dispatchEvent(new KeyboardEvent('keydown', { key: '0' }));
	expect(regrown.moved).toBe(false);

	around.dispatchEvent(new MouseEvent('pointerdown', { buttons: 1, clientX: 300, clientY: 200 }));
	around.dispatchEvent(new MouseEvent('pointermove', { buttons: 1, clientX: 301, clientY: 200 }));
	expect(regrown.moved).toBe(false);
	around.dispatchEvent(new MouseEvent('pointermove', { buttons: 1, clientX: 310, clientY: 200 }));

	expect(regrown.moved).toBe(true);
});

test('nothing is done after the page is left, nor where nothing is drawn', () => {
	const { relayout, leave, size } = drawn();
	size(580, 198);
	size(580, 359, 50);
	leave();
	vi.advanceTimersByTime(500);

	expect(relayout).not.toHaveBeenCalled();
	expect(disconnected).toHaveBeenCalledOnce();
	expect(new Regrown(relayout).attach(document.createElement('div'))).toBeUndefined();
});
