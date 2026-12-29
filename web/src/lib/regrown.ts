import type { Attachment } from 'svelte/attachments';

/** How long a size has to stay, in ms: a divider or a window passes through many. */
const REST = 200;
/** How far a hand moves the mouse in a mere click, in px. */
const SHAKE = 3;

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
		/** `moves` says that the reader moved something, or with `false` that all is shown again. */
		const hear = <Name extends keyof HTMLElementEventMap>(
			name: Name,
			moves: (event: HTMLElementEventMap[Name]) => boolean | undefined
		) => {
			const heard = (event: HTMLElementEventMap[Name]) => {
				this.moved = moves(event) ?? this.moved;
			};
			around.addEventListener(name, heard, { capture: true, passive: true, signal: ends.signal });
		};
		let down = { x: 0, y: 0 };
		hear('pointerdown', ({ clientX: x, clientY: y }) => {
			down = { x, y };
			return undefined;
		});
		hear('pointermove', ({ buttons, clientX, clientY, pointerType, isPrimary }) => {
			if (pointerType === 'touch') return isPrimary ? undefined : true; // one finger scrolls the page, two are for the graph
			return (buttons !== 0 && Math.hypot(clientX - down.x, clientY - down.y) > SHAKE) || undefined;
		});
		hear('dblclick', () => true);
		hear('wheel', ({ ctrlKey, metaKey }) => ctrlKey || metaKey || undefined);
		hear('keydown', ({ key, shiftKey, ctrlKey, metaKey, altKey }) => {
			if (ctrlKey || metaKey || altKey) return undefined; // the browser's own
			if (key === '0') return false;
			return ['+', '=', '-'].includes(key) || (shiftKey && key.startsWith('Arrow')) || undefined;
		});
		return () => {
			ends.abort();
			observer.disconnect();
			clearTimeout(timer);
		};
	};
}
