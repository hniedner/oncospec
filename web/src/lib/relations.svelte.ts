import type { components } from './api-types';
import type { Api } from './api.svelte';
import type { Item } from './concept';
import type { ListPage } from './growing.svelte';
import { childrenOf, parentsOf } from './page';
import { readOn, rowsOf, type ReadList, type Row } from './relations';

type Schemas = components['schemas'];

/** The most children the table holds: more than any concept of NCIt has (3,234 in 26.09d). */
const CHILDREN = 5000;

/** The rows of a concept's table: reads the rest of its lists, and stops when the page is left. */
export class Relations {
	/** What the table holds; nothing until the lists have been read. */
	rows = $state.raw<readonly Row[]>([]);
	reading = $state(false);
	/** The parents and children held, and whether a page of either list did not come. */
	parents = $state(0);
	children = $state(0);
	failed = $state(false);
	#parents: ListPage<Item>;
	#children: ListPage<Item>;
	#left = false;
	/** The lists as they were given, and how often: what a read of earlier ones brings is not taken. */
	#given: readonly [ListPage<Item>, ListPage<Item>];
	#era = 0;
	readonly #api: Api;

	constructor(api: Api, parents: ListPage<Item>, children: ListPage<Item>) {
		this.#api = api;
		this.#given = [parents, children];
		this.#parents = parents;
		this.#children = children;
		this.#start();
	}

	/** Takes the lists anew, where one of them has come since. */
	take(parents: ListPage<Item>, children: ListPage<Item>): void {
		if (parents === this.#given[0] && children === this.#given[1]) return;
		this.#given = [parents, children];
		this.#parents = parents;
		this.#children = children;
		this.#era += 1;
		this.reading = this.failed = false;
		this.#start();
	}

	#start(): void {
		const parents = this.#parents;
		const children = this.#children;
		if (parents.next === null && (children.next === null || children.items.length >= CHILDREN)) this.#show();
		else void this.read();
	}

	/** Reads the lists on. */
	async read(): Promise<void> {
		this.reading = true;
		const era = this.#era;
		const wanted = () => !this.#left && era === this.#era;
		const api = this.#api;
		const lists: [ReadList, ReadList] = await Promise.all([
			readOn(this.#parents, Infinity, async (path) => parentsOf(await api.read<Schemas['ParentList']>(path)), wanted),
			readOn(this.#children, CHILDREN, async (path) => childrenOf(await api.read<Schemas['ChildList']>(path)), wanted)
		]);
		if (!wanted()) return;
		[this.#parents, this.#children] = lists;
		this.failed = lists.some(({ failed }) => failed);
		this.#show();
		this.reading = false;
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
