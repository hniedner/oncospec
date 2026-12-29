import type { Attachment } from 'svelte/attachments';

/** How long a size has to stay, in ms: a divider or a window passes through many. */
const REST = 200;

/**
 * Lays the graph out anew once its drawing has grown and come to rest. SvelteKG 0.3.0 leaves the names in the places they
 * got in the smaller drawing, where some had no room; 0.4.0 is to repair it, and then this file goes. What the reader
 * moved or zoomed stays as it is.
 */
export class Regrown {
	/** Whether the view or a node is where the reader put it. */
	moved = false;
	readonly #relayout: () => void;

	constructor(relayout: () => void) {
		this.#relayout = relayout;
	}

	readonly attach: Attachment<HTMLElement> = (around) => {
		const drawing = around.querySelector('.skg-drawing');
		if (!drawing) return; // no WebGL2: the graph is text
		let rest: { width: number; height: number } | undefined;
		let timer: ReturnType<typeof setTimeout> | undefined;
		const settle = () => {
			const { width, height } = drawing.getBoundingClientRect();
			if (width === 0) return; // hidden: it comes back as it was
			const grown = rest !== undefined && (width > rest.width + 1 || height > rest.height + 1);
			rest = { width, height };
			if (grown && !this.moved) this.#relayout();
		};
		const observer = new ResizeObserver(() => {
			clearTimeout(timer);
			timer = setTimeout(settle, REST);
		});
		observer.observe(drawing);

		const ends = new AbortController();
		const hear = <Name extends 'pointermove' | 'wheel' | 'keydown'>(
			name: Name,
			moves: (event: HTMLElementEventMap[Name]) => boolean
		) => {
			const heard = (event: HTMLElementEventMap[Name]) => {
				if (moves(event)) this.moved = true;
			};
			around.addEventListener(name, heard, { capture: true, passive: true, signal: ends.signal });
		};
		hear('pointermove', ({ buttons }) => buttons !== 0);
		hear('wheel', ({ ctrlKey, metaKey }) => ctrlKey || metaKey);
		hear('keydown', ({ key, shiftKey }) => ['+', '=', '-'].includes(key) || (shiftKey && key.startsWith('Arrow')));
		return () => {
			ends.abort();
			observer.disconnect();
			clearTimeout(timer);
		};
	};
}
