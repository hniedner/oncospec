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
	['dragged', new MouseEvent('pointermove', { buttons: 1 })],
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
	['pointing', new MouseEvent('pointermove')],
	['scrolling the page', new WheelEvent('wheel')],
	['going to another node', new KeyboardEvent('keydown', { key: 'ArrowUp' })]
])('%s moves nothing', (_what, event) => {
	const { around, regrown } = drawn();

	around.dispatchEvent(event);

	expect(regrown.moved).toBe(false);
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
