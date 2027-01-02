import type { components } from './api-types';
import type { StatedGroup, Release } from './address';
import { ProblemError, type Api } from './api.svelte';
import type { ListPage } from './growing.svelte';
import { byCode, distinct, readOn, within, type Kinds, type ReadList, type Relationship } from './relations';

type Schemas = components['schemas'];

/** The most relations a table holds. Value sets with more members are named by up to 33,183 others in 26.09d. */
const MOST = 5000;

const pageOf = ({ relationships, total, next }: Schemas['RelationshipList']): ListPage<Relationship> => ({
	items: relationships,
	total,
	next
});

type List = 'own' | 'others';
const listOf = (group: StatedGroup): List => (group === 'others' ? 'others' : 'own');

/** What a release states of a concept beside its parents and children, and what it states of others that name it. */
export class Stated {
	/** The concept's own relations, its roles before its associations; and those of others. Nothing until read. */
	own = $state.raw<ReadList<Relationship>>();
	others = $state.raw<ReadList<Relationship>>();
	kinds = $state.raw<Kinds>();
	kindsFailed = $state(false);
	/** How many calls of `open` still read each list. */
	#opening = $state({ own: 0, others: 0 });
	/** The last read of each list, and the one of the kinds: a list is never read twice at a time. */
	readonly #last = { own: Promise.resolve(), others: Promise.resolve() };
	#namesRead: Promise<void> | undefined;
	#left = false;
	readonly #api: Api;
	readonly #at: string;
	readonly #code: string;

	constructor(api: Api, release: Release, code: string) {
		this.#api = api;
		this.#at = `/terminology/${release.terminology}@${release.version}`;
		this.#code = code;
	}

	/** The first page of both lists, for their numbers. */
	async count(): Promise<void> {
		await Promise.all([this.#read('own', 0), this.#read('others', 0)]);
	}

	/** The list a group is in, once a page of it came. */
	list(group: StatedGroup): ReadList<Relationship> | undefined {
		const list = this[listOf(group)];
		return list?.items.length === 0 && list.next !== null ? undefined : list;
	}

	/** Whether what the table of a group needs is being read. */
	reading(group: StatedGroup): boolean {
		return this.#opening[listOf(group)] > 0;
	}

	/** How many relations a group has, as far as that is known. The API gives the roles before the associations. */
	number(group: StatedGroup): number | undefined {
		const list = this.list(group);
		if (!list) return undefined;
		const { items, next, total } = list;
		if (next === null) return distinct(items).filter(within(group)).length;
		if (group === 'others') return total;
		const first = items.findIndex(({ kind }) => kind.type === 'association');
		if (first === -1) return undefined;
		return group === 'roles' ? distinct(items.slice(0, first)).length : total - first;
	}

	/** Reads what the table of a group needs: all of its list, and the kinds. A second call reads what did not come. */
	async open(group: StatedGroup): Promise<void> {
		const list = listOf(group);
		this.#opening[list] += 1;
		await Promise.all([this.#read(list, MOST), this.#readKinds()]);
		this.#opening[list] -= 1;
	}

	leave(): void {
		this.#left = true;
	}

	/** Reads a list on from where the read before this one ends. */
	#read(list: List, most: number): Promise<void> {
		this.#last[list] = this.#last[list].then(() => this.#readOn(list, most));
		return this.#last[list];
	}

	async #readOn(list: List, most: number): Promise<void> {
		const pageAt = async (path: string) => pageOf(await this.#api.read(path));
		const direction = list === 'own' ? 'outgoing' : 'incoming';
		const first = `${this.#at}/concepts/${this.#code}/relationships?direction=${direction}`;
		const held = this[list] ?? { items: [], total: 0, next: first };
		this[list] = await readOn(held, Math.max(most, 1), pageAt, () => !this.#left);
	}

	#readKinds(): Promise<void> {
		if (this.kinds) return Promise.resolve();
		this.#namesRead ??= this.#askKinds().finally(() => {
			this.#namesRead = undefined;
		});
		return this.#namesRead;
	}

	async #askKinds(): Promise<void> {
		try {
			const { kinds } = await this.#api.read<Schemas['RelationshipKindsAnswer']>(`${this.#at}/relationship-kinds`);
			this.kinds = byCode(kinds);
			this.kindsFailed = false;
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			this.kindsFailed = true;
		}
	}
}
