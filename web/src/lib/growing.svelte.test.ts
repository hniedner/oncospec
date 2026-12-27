import { expect, test } from 'vitest';
import { Growing, type ListPage } from './growing.svelte';

/** A list of `total` numbers in pages of 100, the first `count` shown, and the pages asked for. */
function numbers(total: number, count: number) {
	const asked: string[] = [];
	const page = (start: number): ListPage<number> => ({
		items: Array.from({ length: Math.min(100, total - start) }, (_, at) => start + at),
		total,
		next: start + 100 < total ? String(start + 100) : null
	});
	const pageAt = (path: string) => {
		asked.push(path);
		return Promise.resolve(page(Number(path)));
	};
	return { list: new Growing(page(0), count, pageAt), asked };
}

test('a list grows from what is loaded first, then by the next pages, to its end', async () => {
	const { list, asked } = numbers(228, 2);
	expect([list.shown.length, list.step, asked]).toEqual([2, 100, []]);

	await list.more();
	expect([list.shown.length, list.step, asked]).toEqual([102, 100, ['100']]);

	await list.more();
	expect([list.shown.length, list.step, asked]).toEqual([202, 26, ['100', '200']]);

	await list.more();
	expect([list.shown.length, list.step, asked]).toEqual([228, 0, ['100', '200']]);
	expect(list.shown).toEqual(Array.from({ length: 228 }, (_, at) => at));
});

test('a second press while a page loads adds nothing of its own', async () => {
	const { list, asked } = numbers(328, 100);

	await Promise.all([list.more(), list.more()]);
	await list.more();

	expect(asked).toEqual(['100', '200']);
	expect(list.shown).toEqual(Array.from({ length: 300 }, (_, at) => at));
});

test('a list shorter than what is to be shown has no next step', () => {
	const { list } = numbers(2, 100);

	expect([list.shown, list.total, list.step]).toEqual([[0, 1], 2, 0]);
});

test('a page that does not come leaves the list as it was, to be asked for again', async () => {
	let away = true;
	const next: ListPage<string> = { items: ['b'], total: 2, next: null };
	const pageAt = () => (away ? Promise.reject(new Error('away')) : Promise.resolve(next));
	const list = new Growing({ items: ['a'], total: 2, next: '/2' }, 1, pageAt);

	await expect(list.more()).rejects.toThrow('away');
	expect([list.shown, list.step]).toEqual([['a'], 1]);

	away = false;
	await list.more();
	expect([list.shown, list.step]).toEqual([['a', 'b'], 0]);
});
