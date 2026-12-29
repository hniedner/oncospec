import { flushSync, tick } from 'svelte';

/** What scrolls within a tile. */
const BOXES = '.sdt-region, .tree';

interface Place {
	box: Element;
	left: number;
	top: number;
}

/** Where the page is scrolled to, then the tile's boxes. */
const placesOf = (tile: HTMLElement): Place[] =>
	[document.documentElement, ...tile.querySelectorAll(BOXES)].map((box) => ({
		box,
		left: box.scrollLeft,
		top: box.scrollTop
	}));

/** Shuts off all of the page but the tile, and gives what opens it again. */
function shut(tile: HTMLElement): () => void {
	const others: HTMLElement[] = [];
	for (let at = tile; at !== document.body && at.parentElement; at = at.parentElement) {
		for (const other of at.parentElement.children) {
			if (other !== at && other instanceof HTMLElement && !other.inert) others.push(other);
		}
	}
	for (const other of others) other.inert = true;
	document.documentElement.classList.add('behind');
	return () => {
		for (const other of others) other.inert = false;
		document.documentElement.classList.remove('behind');
	};
}

/** Empties a search field with text, as Escape does in some browsers; whether there was one. */
function emptied(field: EventTarget | null): boolean {
	if (!(field instanceof HTMLInputElement) || field.type !== 'search' || field.value === '') return false;
	field.value = '';
	field.dispatchEvent(new Event('input', { bubbles: true }));
	return true;
}

/**
 * A tile of the page that can take the whole window. It stays where it is in the page, so nothing of it is made anew;
 * its styles (`large` in app.css) lay it over the rest, which is shut off as long.
 */
export class Tile {
	large = $state(false);
	button = $state<HTMLButtonElement>();
	#tile: HTMLElement | undefined;
	/** Where the page was scrolled to before, and the tile's boxes before and once they were large. */
	#places: { page: Place | undefined; before: Place[]; large: Place[] } = { page: undefined, before: [], large: [] };

	/** For the tile's element. However the large tile goes, with the page it is on too, the rest is opened again. */
	readonly attach = (tile: HTMLElement) => {
		this.#tile = tile;
		if (!this.large) return;
		const open = shut(tile);
		const key = (event: KeyboardEvent) => {
			if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
			event.preventDefault();
			if (!emptied(event.target)) void this.toggle();
		};
		document.addEventListener('keydown', key);
		return () => {
			document.removeEventListener('keydown', key);
			open();
		};
	};

	async toggle(): Promise<void> {
		const tile = this.#tile;
		if (!tile) return;
		const [page, ...boxes] = placesOf(tile);
		const to = this.large ? [this.#places.page, ...boxes.map((now) => this.#small(now))] : [page, ...boxes];
		this.large = !this.large;
		await tick();
		this.button?.focus({ preventScroll: true });
		// A larger box, or a page without its tile, can scroll less far, and the browser does not move it back.
		for (const place of to) place?.box.scrollTo({ ...place, behavior: 'instant' });
		if (this.large) this.#places = { page, before: boxes, large: placesOf(tile).slice(1) };
	}

	/** Where a box goes when its tile is small again: to where it was, or to where the reader has moved it meanwhile. */
	#small(now: Place): Place {
		const held = this.#places.large.find(({ box }) => box === now.box);
		const moved = held?.left !== now.left || held.top !== now.top;
		return moved ? now : (this.#places.before.find(({ box }) => box === now.box) ?? now);
	}

	/** The reader goes to another page, or to this one again: that page is seen at its usual size, from its top. */
	leave(): void {
		if (!this.large) return;
		this.large = false;
		flushSync(); // before the new page's heading takes the focus, which nothing shut off can
	}
}
