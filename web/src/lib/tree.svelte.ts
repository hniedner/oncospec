import type { components } from './api-types';
import type { Release } from './address';
import { ProblemError, type Api } from './api.svelte';
import type { ListPage } from './growing.svelte';
import { childrenOf } from './page';

type Schemas = components['schemas'];

/** What the tree says of a concept. Without `childCount` the release does not say how many children it has. */
export type Shown = Pick<Schemas['ConceptOnPath'], 'code' | 'name' | 'deprecated' | 'childCount'>;

export const nameOf = ({ name, code }: Shown) => name ?? code;

const byCode = new Intl.Collator('en', { numeric: true });

/** One place of a concept in the tree: a concept with several parents has several. */
export class Place {
	readonly id: string;
	readonly level: number;
	readonly concept: Shown;
	readonly parent: Place | undefined;
	open = $state(false);
	/** The children read, in the API's order. */
	#read = $state.raw<readonly Place[]>([]);
	/** The children that only a path brought, by their codes. */
	#others = $state.raw<readonly Place[]>([]);
	readonly below = $derived([...this.#read, ...this.#others]);
	reading = $state(false);
	failed = $state(false);
	/** The API path of the next page of children; nothing before the first read, null after the last. */
	next: string | null | undefined;

	constructor(concept: Shown, parent?: Place) {
		this.concept = concept;
		this.parent = parent;
		this.id = parent ? `${parent.id} ${concept.code}` : concept.code;
		this.level = parent ? parent.level + 1 : 1;
	}

	get opens(): boolean {
		return this.below.length > 0 || (this.concept.childCount ?? 0) > 0;
	}

	/** How many children are not in the tree. */
	get left(): number {
		return Math.max(0, (this.concept.childCount ?? 0) - this.below.length);
	}

	/** The child's place, made where there is none. */
	child(concept: Shown): Place {
		const held = this.below.find(({ concept: { code } }) => code === concept.code);
		if (held) return held;
		const made = new Place(concept, this);
		this.#others = [...this.#others, made].sort((a, b) => byCode.compare(a.concept.code, b.concept.code));
		return made;
	}

	/** Takes a page of children, and gives the first that was not there; one that was keeps what is open below it. */
	take({ items, next }: ListPage<Shown>): Place | undefined {
		const held = this.#others;
		const page = items.map((item) => held.find(({ concept }) => concept.code === item.code) ?? new Place(item, this));
		this.#read = [...this.#read, ...page];
		this.#others = held.filter((place) => !page.includes(place));
		this.next = next;
		return page.find((place) => !held.includes(place));
	}
}

/** A row in sight: a place, or with `rest` the row under an open place for its children that are not in the tree. */
export interface TreeRow {
	id: string;
	place: Place;
	rest: boolean;
	level: number;
	/** The row's number among its neighbours in the tree, and how many these are. */
	position: number;
	size: number;
}

function rowsOf(places: readonly Place[], above?: Place): TreeRow[] {
	const rest = above !== undefined && above.left > 0;
	const size = places.length + (rest ? 1 : 0);
	const rows = places.flatMap((place, at) => [
		{ id: place.id, place, rest: false, level: place.level, position: at + 1, size },
		...(place.open ? rowsOf(place.below, place) : [])
	]);
	if (rest) rows.push({ id: `${above.id} +`, place: above, rest, level: above.level + 1, position: size, size });
	return rows;
}

/** The rows the keys go to from the row `at`, by the tree view pattern. */
const TARGETS: Record<string, (rows: readonly TreeRow[], at: number) => TreeRow | undefined> = {
	ArrowDown: (rows, at) => rows[at + 1],
	ArrowUp: (rows, at) => rows[at - 1],
	Home: (rows) => rows[0],
	End: (rows) => rows.at(-1),
	ArrowRight: (rows, at) => (rows[at] && !rows[at].rest && rows[at].place.open ? rows[at + 1] : undefined),
	ArrowLeft: (rows, at) => {
		const from = rows[at];
		const parent = from?.rest ? from.place : from?.place.parent;
		return rows.find(({ place, rest }) => place === parent && !rest);
	}
};

/** The row a key goes to from the row `at`; for a letter the next concept whose name begins with it. */
export function target(rows: readonly TreeRow[], at: number, key: string): TreeRow | undefined {
	const named = TARGETS[key];
	if (named) return named(rows, at);
	if (key.length !== 1) return undefined;
	const begins = ({ place, rest }: TreeRow) =>
		!rest && nameOf(place.concept).toLowerCase().startsWith(key.toLowerCase());
	return [...rows.slice(at + 1), ...rows.slice(0, at)].find(begins);
}

/** The first page of a concept's children, or the one at `next`. */
export const childrenFrom =
	(api: Api, { terminology, version }: Release) =>
	async (code: string, next?: string) =>
		childrenOf(
			await api.read<Schemas['ChildList']>(next ?? `/terminology/${terminology}@${version}/concepts/${code}/children`)
		);

/** The hierarchy around one concept: its paths merged from the top down, and what the reader opens in it. */
export class Tree {
	#roots = $state.raw<readonly Place[]>([]);
	/** Where the reader stands: the row that has the focus, or had it last. */
	stand = $state.raw<Pick<TreeRow, 'place' | 'rest'>>();
	/** The last thing that happened, for a screen reader. */
	said = $state('');
	#left = false;
	readonly #code: string;
	readonly #children: (code: string, next?: string) => Promise<ListPage<Shown>>;

	readonly rows = $derived(rowsOf(this.#roots));
	/** The concept's own places in sight; each is one path. */
	readonly marked = $derived.by(() =>
		this.rows.filter(({ place, rest }) => !rest && place.concept.code === this.#code)
	);
	/** The tree's one Tab stop: at first the first place of the concept; where its row went, the nearest one above it. */
	readonly current = $derived.by(() => {
		const wanted = this.stand;
		if (!wanted) return this.marked[0] ?? this.rows[0];
		const inSight = (id: string) => this.rows.find((row) => row.id === id);
		let row = wanted.rest ? inSight(`${wanted.place.id} +`) : undefined;
		for (let place: Place | undefined = wanted.place; !row && place; place = place.parent) row = inSight(place.id);
		return row;
	});

	constructor(code: string, children: (code: string, next?: string) => Promise<ListPage<Shown>>) {
		this.#code = code;
		this.#children = children;
	}

	/** Puts paths, each from the top down, into the tree, open down to the concept; the places they add for it. */
	join(paths: readonly (readonly Shown[])[]): Place[] {
		return paths.flatMap(([top, ...steps]) => {
			if (!top) return [];
			let place = this.#roots.find(({ concept }) => concept.code === top.code);
			if (!place) {
				place = new Place(top);
				this.#roots = [...this.#roots, place];
			}
			for (const step of steps) {
				place.open = true;
				place = place.child(step);
			}
			return [place];
		});
	}

	/** Opens a place, or closes it; what is open below it stays so. */
	async toggle(place: Place): Promise<void> {
		place.open = !place.open;
		if (place.open && place.below.length === 0) await this.read(place);
	}

	/** Reads the next page of a place's children; the first child that it added. One read of a place at a time. */
	async read(place: Place): Promise<Place | undefined> {
		if (place.reading) return undefined;
		const name = nameOf(place.concept);
		place.reading = true;
		place.failed = false;
		this.said = `Reading the children of ${name}…`;
		try {
			const page = await this.#children(place.concept.code, place.next ?? undefined);
			if (this.#left) return undefined;
			this.said = `The children of ${name} are there.`;
			return place.take(page);
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			if (!this.#left) {
				place.failed = true;
				this.said = `The children of ${name} did not come.`;
			}
			return undefined;
		} finally {
			place.reading = false;
		}
	}

	/** The page is left: what still comes is dropped. */
	leave(): void {
		this.#left = true;
	}
}
