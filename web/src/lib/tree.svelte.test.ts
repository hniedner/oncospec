import { expect, test } from 'vitest';
import { ProblemError } from './api.svelte';
import type { ListPage } from './growing.svelte';
import { inPortions, target, Tree, type Place, type Shown } from './tree.svelte';

const concept = (code: string, childCount?: number): Shown => ({ code, name: `N${code}`, childCount });
const top = concept('C1', 5);
const mid = concept('C20', 1);
const own = concept('C3', 0);

const page = (codes: string[], total: number, next: string | null = null): ListPage<Shown> => ({
	items: codes.map((code) => concept(code, 0)),
	total,
	next
});

/** A tree of the paths given, whose reads give the pages in their order. */
function made(paths: Shown[][], ...pages: (ListPage<Shown> | Error)[]) {
	const asked: [string, string | undefined][] = [];
	const tree = new Tree('C3', (code, next) => {
		asked.push([code, next]);
		const answer = pages.shift() ?? new Error('not planned');
		return answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer);
	});
	tree.join(paths);
	return { tree, asked };
}

const seen = ({ rows }: Tree) => rows.map(({ id }) => id);
function at({ rows }: Tree, id: string): Place {
	const row = rows.find((one) => one.id === id);
	if (!row) throw new Error(`no row ${id}`);
	return row.place;
}

test('children that only a path brought stand after those read, in the order of their codes', async () => {
	const { tree, asked } = made(
		[
			[top, mid, own],
			[top, concept('C9', 1), own]
		],
		page(['C4', 'C20'], 5, '/2'),
		page(['C5', 'C9', 'C30'], 5)
	);
	expect(seen(tree)).toEqual(['C1', 'C1 C9', 'C1 C9 C3', 'C1 C20', 'C1 C20 C3', 'C1 +']);

	const first = await tree.read(at(tree, 'C1'));

	expect(first?.id).toBe('C1 C4');
	expect(seen(tree)).toEqual(['C1', 'C1 C4', 'C1 C20', 'C1 C20 C3', 'C1 C9', 'C1 C9 C3', 'C1 +']);
	expect(tree.rows.map(({ position, size }) => [position, size])).toEqual([
		[1, 1],
		[1, 4],
		[2, 4],
		[1, 1],
		[3, 4],
		[1, 1],
		[4, 4]
	]);

	await tree.read(at(tree, 'C1'));

	expect(seen(tree)).toEqual(['C1', 'C1 C4', 'C1 C20', 'C1 C20 C3', 'C1 C5', 'C1 C9', 'C1 C9 C3', 'C1 C30']);
	expect(asked).toEqual([
		['C1', undefined],
		['C1', '/2']
	]);
});

test('a concept whose number of children the release does not give has neither an arrow nor a row for the rest', () => {
	const { tree } = made([[{ code: 'C2' }, { code: 'C3' }]]);

	expect(seen(tree)).toEqual(['C2', 'C2 C3']);
	expect(tree.rows.map(({ place }) => place.opens)).toEqual([true, false]);
});

test('a further path opens the places it runs through, also one that was closed', () => {
	const { tree } = made([[top, mid, own]]);
	at(tree, 'C1').open = false;
	expect(seen(tree)).toEqual(['C1']);
	expect(tree.current?.id).toBe('C1');

	tree.join([[top, concept('C9', 1), own]]);

	expect(tree.marked.map(({ id }) => id)).toEqual(['C1 C9 C3', 'C1 C20 C3']);
});

test('the Tab stop goes to the nearest row above where the row it was on is gone', async () => {
	const { tree } = made([[top, mid, own]], page(['C4', 'C5', 'C6', 'C7', 'C20'], 5));
	tree.stand = { place: at(tree, 'C1 C20 C3'), rest: false };
	at(tree, 'C1 C20').open = false;
	expect(tree.current?.id).toBe('C1 C20');

	tree.stand = { place: at(tree, 'C1'), rest: true };
	expect(tree.current?.id).toBe('C1 +');
	await tree.read(at(tree, 'C1'));
	expect(tree.current?.id).toBe('C1');
});

test('a page whose children are all there leads on to the next one', async () => {
	const { tree, asked } = made([[top, mid, own]], page(['C20'], 5, '/2'), page(['C21', 'C22'], 5, '/3'));

	expect((await tree.read(at(tree, 'C1')))?.id).toBe('C1 C21');
	expect(asked).toHaveLength(2);
});

test('a read that fails is said and can be made again', async () => {
	const { tree } = made([[top, own]], new ProblemError('away'), page(['C3', 'C4', 'C5', 'C6', 'C7'], 5));
	const place = at(tree, 'C1');

	expect(await tree.read(place)).toBeUndefined();
	expect([place.failed, place.reading, tree.said]).toEqual([true, false, 'The children of NC1 did not come.']);

	expect((await tree.read(place))?.id).toBe('C1 C4');
	expect([place.failed, place.left, tree.said]).toEqual([false, 0, 'The children of NC1 are there.']);
});

test('a fault of the page itself is not told as a read that failed', async () => {
	const { tree } = made([[top, own]], new TypeError('a fault'));

	await expect(tree.read(at(tree, 'C1'))).rejects.toThrow('a fault');
});

test.each([[page(['C4'], 5)], [new ProblemError('away')]])(
	'what comes after the page was left is dropped',
	async (late) => {
		const { tree } = made([[top, own]], late);
		const reading = tree.read(at(tree, 'C1'));
		tree.leave();
		await reading;

		expect(seen(tree)).toEqual(['C1', 'C1 C3', 'C1 +']);
		expect(at(tree, 'C1').failed).toBe(false);
	}
);

test('keys go nowhere at the ends, from a closed row and for a letter no name begins with', () => {
	const { tree } = made([[top, own]]);
	const { rows } = tree;
	const to = (from: number, key: string) => target(rows, from, key)?.id;

	expect([to(0, 'ArrowUp'), to(2, 'ArrowDown'), to(1, 'ArrowRight'), to(0, 'ArrowLeft')]).toEqual(
		Array(4).fill(undefined)
	);
	expect([to(0, 'x'), to(0, 'Shift'), to(0, '+')]).toEqual(Array(3).fill(undefined));
	expect([to(2, 'ArrowLeft'), to(1, 'ArrowLeft'), to(2, 'n'), to(0, 'N')]).toEqual(['C1', 'C1', 'C1', 'C1 C3']);
});

test('a tree without paths is empty', () => {
	const { tree } = made([[]]);

	expect([tree.rows, tree.current]).toEqual([[], undefined]);
});

test('portions of 30 go on over pages of 100, each list by itself where two are read at the same time', async () => {
	const all = (code: string) => Array.from({ length: 250 }, (_, at) => ({ code: `${code}-${String(at)}` }));
	const reads: string[] = [];
	const children = inPortions(30, (code, path) => {
		reads.push(path ?? code);
		const from = Number(path ?? 0);
		const next = from + 100 < 250 ? String(from + 100) : null;
		return Promise.resolve({ items: all(code).slice(from, from + 100), total: 250, next });
	});
	const walk = async (code: string) => {
		const sizes: number[] = [];
		const codes: string[] = [];
		let next: string | null | undefined;
		do {
			const page = await children(code, next ?? undefined);
			sizes.push(page.items.length);
			codes.push(...page.items.map((item) => item.code));
			next = page.next;
		} while (next !== null);
		return { sizes, codes };
	};

	const [one, two] = await Promise.all([walk('C1'), walk('C2')]);

	expect(one.sizes).toEqual([30, 30, 30, 30, 30, 30, 30, 30, 10]);
	expect(one.codes).toEqual(all('C1').map(({ code }) => code));
	expect(two.codes).toEqual(all('C2').map(({ code }) => code));
	expect(reads).toHaveLength(6);
});
