import { ProblemError } from './api.svelte';
import type { Item } from './concept';
import type { ListPage } from './growing.svelte';
import type { components } from './api-types';
import type { Group, Order } from './address';

/** A row of the table of a concept's parents and children. */
export type Row = Readonly<Item & { relation: 'Parent' | 'Child' }>;

export const rowKey = ({ relation, code }: Row) => `${relation}:${code}`;

export const rowsOf = (parents: readonly Item[], children: readonly Item[]): Row[] => [
	...parents.map((item) => rowOf('Parent', item)),
	...children.map((item) => rowOf('Child', item))
];

const rowOf = (relation: Row['relation'], item: Item): Row => Object.freeze({ ...item, relation });

/** A list as far as it was read, and whether a page of it did not come. */
export type ReadList<T = Item> = ListPage<T> & { failed: boolean };

/** Reads on, by `next`, until `limit` items are held or the list ends. Stops where `wanted` says so. */
export async function readOn<T>(
	list: ListPage<T>,
	limit: number,
	pageAt: (path: string) => Promise<ListPage<T>>,
	wanted: () => boolean
): Promise<ReadList<T>> {
	let { items, next, total } = list;
	while (wanted() && next !== null && items.length < limit) {
		let page: ListPage<T>;
		try {
			page = await pageAt(next);
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			return { items, total, next, failed: true };
		}
		items = [...items, ...page.items];
		({ next, total } = page);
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

export type Relationship = components['schemas']['Relationship'];
export type Kinds = ReadonlyMap<string, components['schemas']['RelationshipKind']>;

export const byCode = (kinds: components['schemas']['RelationshipKind'][]): Kinds =>
	new Map(kinds.map((kind) => [kind.code, kind]));

const keyOf = ({ kind, concept }: Relationship) => `${kind.code} ${concept.code}`;

const inUnion = ({ nesting = [] }: Relationship) => nesting.some(({ operator }) => operator === 'unionOf');

/** Whether a relation is only one of alternatives: stated once by itself, it holds by itself. */
export function alternatives(relationships: readonly Relationship[]): (one: Relationship) => boolean {
	const plain = new Set(relationships.filter((one) => !inUnion(one)).map(keyOf));
	return (one) => !plain.has(keyOf(one));
}

/** Each relation to each concept once: NCIt states some twice, in two parts of a class. */
export function distinct(relationships: readonly Relationship[]): Relationship[] {
	return [...new Map(relationships.toReversed().map((one) => [keyOf(one), one])).values()].reverse();
}

export const within =
	(group: Group) =>
	({ kind }: Relationship): boolean =>
		group === 'others' || kind.type === (group === 'roles' ? 'role' : 'association');
