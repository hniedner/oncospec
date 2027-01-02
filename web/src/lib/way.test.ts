// @vitest-environment jsdom
import { afterEach, expect, test } from 'vitest';
import { kept, scrollPlace, way } from './way';

afterEach(() => {
	way.back = false;
});

test('what was kept at an address comes back with Back alone; a link followed begins anew', () => {
	const first = kept('/a', () => ({ at: 1 }));
	way.back = true;
	expect(kept('/a', () => ({ at: 2 }))).toBe(first);
	expect(kept('/never', () => ({ at: 3 }))).toEqual({ at: 3 });

	way.back = false;
	const anew = kept('/a', () => ({ at: 4 }));
	expect(anew).toEqual({ at: 4 });
	way.back = true;
	expect(kept('/a', () => ({ at: 5 }))).toBe(anew);
});

/** A box that scrolls, whose content is as high as the test makes it; jsdom lays nothing out. */
function box(room: number) {
	const node = document.createElement('div');
	let top = 0;
	const grow = (next: number) => {
		room = next;
		node.append(document.createElement('p'));
	};
	Object.defineProperty(node, 'scrollTop', {
		get: () => top,
		set: (wanted: number) => {
			top = Math.min(wanted, room);
		}
	});
	const scroll = (to: number) => {
		node.scrollTop = to;
		node.dispatchEvent(new Event('scroll'));
	};
	return { node, grow, scroll };
}
const settled = () => new Promise((resolve) => setTimeout(resolve));

/** A box left at 300, and then the same box after Back, with room for 100 as yet. */
function left() {
	const first = box(1000);
	const leave = scrollPlace('/b table')(first.node);
	first.scroll(300);
	leave();
	way.back = true;
	const again = box(100);
	scrollPlace('/b table')(again.node);
	return again;
}

test('after Back a box stands where it was left, as soon as its content is high enough', async () => {
	const again = left();
	again.scroll(again.node.scrollTop); // the clamped place is not taken for the reader's
	expect(again.node.scrollTop).toBe(100);

	again.grow(1000);
	await settled();

	expect(again.node.scrollTop).toBe(300);
	again.scroll(20);
	again.grow(1000);
	await settled();
	expect(again.node.scrollTop).toBe(20);
});

test('a reader who moves before the content is there is not moved again', async () => {
	const again = left();
	again.node.dispatchEvent(new Event('wheel'));
	again.scroll(40);

	again.grow(1000);
	await settled();

	expect(again.node.scrollTop).toBe(40);
});

test('a link followed anew begins at the top', () => {
	left();
	way.back = false;
	const fresh = box(1000);
	scrollPlace('/b table')(fresh.node);
	expect(fresh.node.scrollTop).toBe(0);
});
