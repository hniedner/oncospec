import type { components } from './api-types';
import type { Api } from './api.svelte';
import type { Release } from './address';
import type { Item } from './concept';
import type { ListPage } from './growing.svelte';
import { childrenOf, parentsOf } from './page';
import { readOn, rowsOf, type ReadList, type Row, type Sort } from './relations';
import { SemanticTypes } from './semantic-types.svelte';

type Schemas = components['schemas'];

/** The most children the table holds: more than any concept of NCIt has (3,234 in 26.09d). */
const CHILDREN = 5000;

/** An order by semantic type that waits for the types, and where its page starts. */
export interface Wanted {
	sort: Sort[];
	offset: number;
}

/** The rows of a concept's table: reads the rest of its lists and the types, and stops when the page is left. */
export class Relations {
	/** What the table holds; nothing until the lists have been read. */
	rows = $state.raw<readonly Row[]>([]);
	reading = $state(false);
	/** The parents and children held, and whether a page of either list did not come. */
	parents = $state(0);
	children = $state(0);
	failed = $state(false);
	wanted = $state.raw<Wanted>();
	readonly types: SemanticTypes;
	#parents: ListPage<Item>;
	#children: ListPage<Item>;
	#left = false;
	#done: Promise<void> = Promise.resolve();
	readonly #api: Api;

	constructor(api: Api, release: Release, parents: ListPage<Item>, children: ListPage<Item>) {
		const batch = `/terminology/${release.terminology}@${release.version}/concepts:batchGet?view=full`;
		this.types = new SemanticTypes(
			(codes) => api.readBatch(batch, codes),
			() => !this.#left
		);
		this.#api = api;
		this.#parents = parents;
		this.#children = children;
		if (parents.next === null && (children.next === null || children.items.length >= CHILDREN)) this.#show();
		else void this.read(false);
	}

	/** An order by type waits for its types, unless one of them did not come. */
	get ordering(): boolean {
		return this.wanted !== undefined && this.types.failed.size === 0;
	}

	get codes(): string[] {
		return rowsOf(this.#parents.items, this.#children.items).map(({ code }) => code);
	}

	/** Reads the lists on; with `typed`, the new rows come with their types. */
	read(typed: boolean): Promise<void> {
		this.#done = this.#read(typed);
		return this.#done;
	}

	async #read(typed: boolean): Promise<void> {
		this.reading = true;
		const wanted = () => !this.#left;
		const api = this.#api;
		const lists: [ReadList, ReadList] = await Promise.all([
			readOn(this.#parents, Infinity, async (path) => parentsOf(await api.read<Schemas['ParentList']>(path)), wanted),
			readOn(this.#children, CHILDREN, async (path) => childrenOf(await api.read<Schemas['ChildList']>(path)), wanted)
		]);
		[this.#parents, this.#children] = lists;
		if (typed) await this.types.read(this.codes);
		if (this.#left) return;
		this.failed = lists.some(({ failed }) => failed);
		this.#show();
		this.reading = false;
	}

	/** Gives `apply` the order once every row's type is held. A later order, or none, takes its place. */
	async orderByType(wanted: Wanted, apply: (wanted: Wanted) => void): Promise<void> {
		this.wanted = wanted;
		await this.#done;
		const all = await this.types.read(this.codes);
		if (this.wanted !== wanted || !all) return;
		this.wanted = undefined;
		apply(wanted);
	}

	leave(): void {
		this.#left = true;
	}

	#show(): void {
		this.parents = this.#parents.items.length;
		this.children = this.#children.items.length;
		this.rows = rowsOf(this.#parents.items, this.#children.items);
	}
}
