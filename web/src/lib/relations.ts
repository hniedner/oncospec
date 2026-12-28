import { ProblemError } from './api.svelte';
import type { Item } from './concept';
import type { ListPage } from './growing.svelte';
import type { Order } from './address';

/** A row of the table of a concept's parents and children. */
export type Row = Readonly<Item & { relation: 'Parent' | 'Child' }>;

export const rowKey = ({ relation, code }: Row) => `${relation}:${code}`;

export const rowsOf = (parents: readonly Item[], children: readonly Item[]): Row[] => [
	...parents.map((item) => rowOf('Parent', item)),
	...children.map((item) => rowOf('Child', item))
];

const rowOf = (relation: Row['relation'], item: Item): Row => Object.freeze({ ...item, relation });

/** A list as far as it was read, and whether a page of it did not come. */
export type ReadList = ListPage<Item> & { failed: boolean };

/** Reads on, by `next`, until `limit` items are held or the list ends. Stops where `wanted` says so. */
export async function readOn(
	list: ListPage<Item>,
	limit: number,
	pageAt: (path: string) => Promise<ListPage<Item>>,
	wanted: () => boolean
): Promise<ReadList> {
	let { items, next } = list;
	const { total } = list;
	while (wanted() && next !== null && items.length < limit) {
		let page: ListPage<Item>;
		try {
			page = await pageAt(next);
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			return { items, total, next, failed: true };
		}
		items = [...items, ...page.items];
		next = page.next;
	}
	return { items, total, next, failed: false };
}

/** The table's order as an address writes it, and back. */
export interface Sort {
	id: string;
	direction: 'asc' | 'desc';
}

export const sortOf = (order: Order): Sort[] =>
	order ? [{ id: order.replace('-', ''), direction: order.startsWith('-') ? 'desc' : 'asc' }] : [];

export const orderOf = ([first]: readonly Sort[]): Order =>
	first ? (`${first.direction === 'desc' ? '-' : ''}${first.id}` as Order) : '';
