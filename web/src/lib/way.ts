/** How the reader comes to the page that is being loaded: the layout notes it before each move. */
export const way = { back: false };

/** What the reader opened and chose on the pages, by address and part. It lasts as long as the page is open in the browser. */
const held = new Map<string, unknown>();

/**
 * What a part of a page holds: on Back or Forward what stood there when it was left; for a link followed anew a new one,
 * from `make`.
 */
export function kept<T>(key: string, make: () => T): T {
	const value = (way.back ? (held.get(key) as T | undefined) : undefined) ?? make();
	held.set(key, value);
	return value;
}

/** What the reader does to move in a box themselves. */
const OWN = ['wheel', 'pointerdown', 'keydown', 'touchstart'];

/**
 * An attachment for a box that scrolls in itself: after Back it stands where it was left, once its content is high
 * enough, unless the reader has moved in it by then.
 */
export function scrollPlace(key: string): (box: HTMLElement) => () => void {
	const place = kept(key, () => ({ top: 0 }));
	return (box) => {
		let wanted = place.top;
		const note = () => {
			if (!wanted) place.top = box.scrollTop;
		};
		const done = () => {
			wanted = 0;
			watch.disconnect();
			for (const type of OWN) box.removeEventListener(type, done);
		};
		const settle = () => {
			box.scrollTop = wanted;
			if (Math.abs(box.scrollTop - wanted) < 1) done();
		};
		const watch = new MutationObserver(settle);
		box.addEventListener('scroll', note, { passive: true });
		if (wanted) {
			for (const type of OWN) box.addEventListener(type, done, { passive: true });
			watch.observe(box, { childList: true, subtree: true });
			settle();
		}
		return () => {
			done();
			box.removeEventListener('scroll', note);
		};
	};
}
