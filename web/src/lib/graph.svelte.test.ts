import { expect, test } from 'vitest';
import { Api, ProblemError } from './api.svelte';
import { childrenDrawn } from './graph';
import { GraphState, neighboursFrom, type Neighbours } from './graph.svelte';
import { rowsOf } from './relations';

const item = (code: string, childCount = 0) => ({
	code,
	name: `Name ${code}`,
	stage: 'active' as const,
	childCount,
	edges: []
});
const many = (count: number, from = 1000) => Array.from({ length: count }, (_, at) => item(`C${String(from + at)}`));
const page = { code: 'C9', name: 'Page', childCount: 2 };

/** A state over the parents C1 and C2 and the children given; `answers` are those of the openings, in turn. */
function state(children = [item('C3'), item('C4')]) {
	const rows = rowsOf([item('C1', 1), item('C2', 1)], children);
	const asked: { code: string; answer: (got: Neighbours) => void; fail: () => void }[] = [];
	const graph = new GraphState(
		page,
		() => rows,
		(code) => {
			return new Promise((answer, reject) => {
				const fail = () => {
					reject(new ProblemError('away'));
				};
				asked.push({ code, answer, fail });
			});
		}
	);
	const open = async (code: string, got: Neighbours | 'fails') => {
		const opening = graph.open(code);
		const last = asked.at(-1);
		if (got === 'fails') last?.fail();
		else last?.answer(got);
		return opening;
	};
	return { graph, rows, asked, open };
}
const ids = (graph: GraphState) => graph.picture.nodes.map(({ id }) => id);
const looks = (graph: GraphState) => Object.fromEntries(graph.picture.nodes.map(({ id, type }) => [id, type]));
const aroundC1: Neighbours = { parents: [item('C7', 1)], children: [item('C9', 2), item('C8')] };

test('the first picture is the concept, its parents and its children, and nothing is chosen', () => {
	const { graph } = state();

	expect(ids(graph)).toEqual(['C9', 'C1', 'C2', 'C3', 'C4']);
	expect(graph.chosen).toEqual([]);
	expect(graph.middle).toEqual(['C9']);
});

test('a node is chosen alone; added to the chosen ones it is added or taken away', () => {
	const { graph } = state();

	graph.choose('C1', false);
	graph.choose('C3', false);
	expect(graph.chosen).toEqual(['C3']);
	graph.choose('C1', true);
	expect(graph.chosen).toEqual(['C3', 'C1']);
	graph.choose('C3', true);
	expect(graph.chosen).toEqual(['C1']);
	graph.chooseNone();
	expect(graph.chosen).toEqual([]);
});

test('an opening adds parents and children, chooses the concept and puts it in the middle', async () => {
	const { graph, open } = state();

	await expect(open('C1', aroundC1)).resolves.toBe(true);

	expect(ids(graph)).toEqual(['C9', 'C1', 'C2', 'C3', 'C4', 'C7', 'C8']);
	expect(graph.chosen).toEqual(['C1']);
	expect(graph.middle).toEqual(['C1']);
	expect(graph.opened).toContain('C1');
	expect(looks(graph)).toMatchObject({ C9: 'this', C1: 'parent', C2: 'parent', C7: 'branch', C8: 'leaf' });
});

test('an opening is told as it begins, and with what it added; a concept opened again is held once', async () => {
	const { graph, open } = state();
	const opening = open('C1', aroundC1);
	expect(graph.said).toBe('Reading the parents and children of Name C1…');
	await opening;
	const added = graph.picture.nodes.length - 5;
	expect(graph.said).toBe(`${String(added)} concepts added around Name C1.`);

	await open('C1', aroundC1);
	expect(graph.said).toBe('Nothing new around Name C1: its parents and first children were there.');
	expect(graph.opened).toEqual(['C1']);

	await open('C2', 'fails');
	expect(graph.said).toBe('');
	graph.restart();
	expect(graph.said).toBe('The graph is as it was at first.');
});

test('while an opening is read, another is not started', async () => {
	const { graph, asked } = state();
	const first = graph.open('C1');

	await expect(graph.open('C2')).resolves.toBe(false);

	expect(graph.reading).toBe('C1');
	expect(asked).toHaveLength(1);
	asked[0]?.answer(aroundC1);
	await first;
	expect(graph.reading).toBeUndefined();
});

test('a failed read leaves everything as it was and is told; the next try forgets it', async () => {
	const { graph, open } = state();
	const before = graph.picture;

	await expect(open('C1', 'fails')).resolves.toBe(false);

	expect(graph.picture).toBe(before);
	expect(graph.middle).toEqual(['C9']);
	expect(graph.opened).toEqual([]);
	expect(graph.failed).toBe('C1');
	await open('C1', aroundC1);
	expect(graph.failed).toBeUndefined();
});

test('a fault of the page itself is not told as a read that failed', async () => {
	const graph = new GraphState(
		page,
		() => [],
		() => Promise.reject(new Error('a defect'))
	);

	await expect(graph.open('C9')).rejects.toThrow('a defect');
});

test('an answer that comes after the page was left is dropped', async () => {
	const { graph, asked } = state();
	const opening = graph.open('C1');

	graph.leave();
	asked[0]?.answer(aroundC1);

	await expect(opening).resolves.toBe(false);
	expect(ids(graph)).toHaveLength(5);
});

test('"Start again" goes back to the first picture, lets the choice go and drops what is on its way', async () => {
	const { graph, asked, open } = state();
	await open('C1', aroundC1);
	const late = graph.open('C2');

	graph.restart();
	asked.at(-1)?.answer({ parents: [item('C70')], children: [] });

	await expect(late).resolves.toBe(false);
	expect(ids(graph)).toEqual(['C9', 'C1', 'C2', 'C3', 'C4']);
	expect(graph.chosen).toEqual([]);
	expect(graph.middle).toEqual(['C9']);
	expect(graph.opened).toEqual([]);
	expect(graph.reading).toBeUndefined();
});

test('an opening that would pass 500 adds none, says so and names the concept', async () => {
	const { graph, open } = state();

	await expect(open('C1', { parents: many(496), children: [] })).resolves.toBe(false);

	expect(ids(graph)).toHaveLength(5);
	expect(graph.full).toEqual({ code: 'C1' });
	expect(graph.opened).toEqual([]);
});

test('a box brings in a child that is not drawn, with its edge to the concept, and chooses it', () => {
	const { graph, rows } = state(many(41));
	const last = rows.slice(-1);
	expect(ids(graph)).not.toContain('C1040');

	graph.mark(last, true);

	expect(graph.picture.edges).toContainEqual({ source: 'C1040', target: 'C9', type: 'is_a' });
	expect(graph.chosen).toEqual(['C1040']);
	graph.mark(last, false);
	expect(graph.chosen).toEqual([]);
	expect(ids(graph)).toContain('C1040');
});

test('a child that an opening has drawn has its edge to the concept, once, and is counted, and so once it is marked', async () => {
	const { graph, rows, open } = state(many(41));

	await open('C1', { parents: [], children: [item('C1040')] });

	const lines = () => graph.picture.edges.map(({ source, target }) => `${source} ${target}`);
	expect(graph.picture.edges).toContainEqual({ source: 'C1040', target: 'C9', type: 'is_a' });
	expect(childrenDrawn(graph.picture, 'C9')).toBe(41);
	const before = lines();
	graph.mark(rows.slice(-1), true);
	expect(graph.chosen).toContain('C1040');
	expect(lines()).toEqual(before);
	expect(lines()).toEqual([...new Set(lines())]);
	expect(ids(graph)).toEqual([...new Set(ids(graph))]);
});

test("a row that does not fit into 500 is not chosen, and its concept's page is offered", () => {
	const { graph, rows } = state(many(600));
	const children = rows.slice(2);
	graph.mark(children.slice(40, 497), true);
	expect(ids(graph)).toHaveLength(500);
	expect(graph.full).toBeUndefined();

	graph.mark(children.slice(497, 498), true);

	expect(ids(graph)).toHaveLength(500);
	expect(graph.chosen).not.toContain('C1497');
	expect(graph.full).toEqual({ code: 'C1497' });
});

test("the head's box adds none of its rows where not all fit, chooses those drawn and offers no page", () => {
	const { graph, rows } = state(many(600));
	const children = rows.slice(2);
	graph.mark(children.slice(40, 490), true);
	graph.chooseNone();

	graph.mark([...children.slice(0, 1), ...children.slice(490, 500)], true);

	expect(ids(graph)).toHaveLength(493);
	expect(graph.chosen).toEqual(['C1000']);
	expect(graph.full).toEqual({ code: undefined });
});

test('the neighbours are all parents, over the pages, and the first page of the children', async () => {
	const at = '/terminology/ncit@26.09d/concepts/C1';
	const answers: Record<string, unknown> = {
		[`${at}/parents`]: { parents: [item('C2')], total: 2, next: '/more' },
		'/more': { parents: [item('C3')], total: 2, next: null },
		[`${at}/children`]: { children: [item('C4')], total: 101, next: '/never' }
	};
	const api = new Api((path) => Promise.resolve(Response.json(answers[path as string])));
	const read = neighboursFrom(api, { terminology: 'ncit', version: '26.09d', current: true });

	const got = await read('C1');

	expect(got.parents.map(({ code }) => code)).toEqual(['C2', 'C3']);
	expect(got.children.map(({ code }) => code)).toEqual(['C4']);
	expect(api.asked).toContain(`${at}/children`);
});

test('a page of parents that does not come fails the whole read', async () => {
	const api = new Api((path) =>
		path === '/more'
			? Promise.reject(new Error('away'))
			: Promise.resolve(Response.json({ parents: [], children: [], total: 1, next: '/more' }))
	);
	const read = neighboursFrom(api, { terminology: 'ncit', version: '26.09d', current: true });

	await expect(read('C1')).rejects.toThrow(ProblemError);
});

test('a read that fails after "Start again" says nothing on the first picture', async () => {
	const { graph, asked } = state();
	const late = graph.open('C1');
	graph.restart();

	asked[0]?.fail();

	await expect(late).resolves.toBe(false);
	expect(graph.failed).toBeUndefined();
});
