import { expect, test } from 'vitest';
import { ProblemError } from './api.svelte';
import { alternatives, orderOf, readOn, rowKey, rowsOf, sortOf, type Relationship } from './relations';

const item = (code: string) => ({ code, edges: [] });
const list = (from: number, next: string | null) => ({ items: [item(`C${String(from)}`)], total: 3, next });

test('rows are the parents and then the children, frozen, each with a key of its own', () => {
	const rows = rowsOf([item('C1')], [item('C1')]);

	expect(rows.map(rowKey)).toEqual(['Parent:C1', 'Child:C1']);
	expect(rows.every((row) => Object.isFrozen(row))).toBe(true);
});

test.each([
	[Infinity, ['C1', 'C2', 'C3'], null],
	[2, ['C1', 'C2'], '/3']
])('a list is read on by its next pages until %d items are held or it ends', async (limit, codes, left) => {
	const pageAt = (path: string) => Promise.resolve(path === '/2' ? list(2, '/3') : list(3, null));

	const read = await readOn(list(1, '/2'), limit, pageAt, () => true);

	expect(read.items.map(({ code }) => code)).toEqual(codes);
	expect(read).toMatchObject({ next: left, total: 3, failed: false });
});

test('a page that does not come ends the reading with what is held; another fault is not hidden', async () => {
	const away = () => Promise.reject(new ProblemError('away'));
	const broken = () => Promise.reject(new TypeError('undefined'));

	const read = await readOn(list(1, '/2'), Infinity, away, () => true);

	expect(read).toMatchObject({ next: '/2', failed: true });
	expect(read.items).toHaveLength(1);
	await expect(readOn(list(1, '/2'), Infinity, broken, () => true)).rejects.toThrow(TypeError);
});

test('nothing more is asked once nobody wants it', async () => {
	const asked: string[] = [];
	let wanted = true;
	const pageAt = (path: string) => {
		asked.push(path);
		wanted = false;
		return Promise.resolve(list(2, '/3'));
	};

	await readOn(list(1, '/2'), Infinity, pageAt, () => wanted);

	expect(asked).toEqual(['/2']);
});

test.each([
	['', []],
	['name', [{ id: 'name', direction: 'asc' }]],
	['-type', [{ id: 'type', direction: 'desc' }]]
] as const)('the order "%s" of an address is the table\'s order %o, and back', (order, sort) => {
	expect(sortOf(order)).toEqual(sort);
	expect(orderOf(sort)).toBe(order);
});

/** A role to `code` in one member of a union; `where` is the union's place in the class. */
const inUnion = (code: string, member: number, where = 0, more: Partial<Relationship> = {}): Relationship => ({
	direction: 'outgoing',
	kind: { code: 'R1', type: 'role' },
	concept: { code },
	in: 'equivalentClass',
	expression: 0,
	nesting: [
		{ operator: 'intersectionOf', member: where },
		{ operator: 'unionOf', member },
		{ operator: 'intersectionOf', member: 0 }
	],
	...more
});

/** A role to `code` at a place inside unions that stand inside each other, the outermost first. */
const nested = (code: string, ...members: [operator: 'unionOf' | 'intersectionOf', member: number][]) =>
	inUnion(code, 0, 0, { nesting: members.map(([operator, member]) => ({ operator, member })) });
const or = (member: number) => ['unionOf', member] as ['unionOf', number];
const and = (member: number) => ['intersectionOf', member] as ['intersectionOf', number];

test.each<[string, Relationship[], string[]]>([
	['stands in one member of two', [inUnion('C1', 0), inUnion('C2', 1)], ['C1', 'C2']],
	['stands in every member', [inUnion('C1', 0), inUnion('C2', 0), inUnion('C1', 1), inUnion('C3', 1)], ['C2', 'C3']],
	['stands in two members of three', [inUnion('C1', 0), inUnion('C1', 1), inUnion('C2', 2)], ['C1', 'C2']],
	['stands in the only member that has a role', [inUnion('C1', 0)], ['C1']],
	[
		'stands in both unions of two expressions, in one member of each',
		[
			inUnion('C1', 0),
			inUnion('C2', 1),
			inUnion('C3', 0, 0, { expression: 1 }),
			inUnion('C1', 1, 0, { expression: 1 })
		],
		['C1', 'C2', 'C3']
	],
	['stands in two unions', [inUnion('C1', 0, 1), inUnion('C2', 1, 1), inUnion('C1', 1, 2)], ['C1', 'C2']],
	['stands by itself too', [inUnion('C1', 0), inUnion('C2', 1), inUnion('C1', 0, 0, { nesting: [] })], ['C2']],
	[
		'is stated by another concept, whose other members are not known here',
		[inUnion('C1', 0, 0, { direction: 'incoming' }), inUnion('C1', 1, 0, { direction: 'incoming' })],
		['C1']
	],
	[
		'stands in every member of an outer union, but not in every branch of the unions inside: (C1 or C2) or (C1 or C3)',
		[nested('C1', or(0), or(0)), nested('C2', or(0), or(1)), nested('C1', or(1), or(0)), nested('C3', or(1), or(1))],
		['C1', 'C2', 'C3']
	],
	[
		'holds in every branch of unions inside each other: ((C1 and C2) or (C1 and C3)) or (C1 and C4)',
		[
			nested('C1', or(0), or(0), and(0)),
			nested('C2', or(0), or(0), and(1)),
			nested('C1', or(0), or(1), and(0)),
			nested('C3', or(0), or(1), and(1)),
			nested('C1', or(1), and(0)),
			nested('C4', or(1), and(1))
		],
		['C2', 'C3', 'C4']
	]
])('a role that %s: which are only alternatives', (_, relationships, expected) => {
	const found = relationships.filter(alternatives(relationships)).map(({ concept }) => concept.code);

	expect([...new Set(found)]).toEqual(expected);
});
