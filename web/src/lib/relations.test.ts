import { expect, test } from 'vitest';
import { ProblemError } from './api.svelte';
import { orderOf, readOn, rowKey, rowsOf, sortOf } from './relations';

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
