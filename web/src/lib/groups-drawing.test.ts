import { expect, test } from 'vitest';
import type { Entry } from './groups';
import { around, drawingOf, heightOf } from './groups-drawing';

// Where the groups of a picture stand. The package's part, the size of a box, is made up here.

const by = 'object-class';
const entry = (place: Entry['place'], name: string, count?: number, side?: 'same' | 'narrower'): Entry => ({
	place,
	name,
	...(count !== undefined && { count, choice: { by, ...(side ? { side } : { primary: name }) } })
});
const many = (place: Entry['place'], count: number) =>
	Array.from({ length: count }, (_, at) => entry(place, `${place} ${String(at)}`, 1));
const sized = (width: number) => ({ width, height: 50 });

async function laid(
	entries: Entry[],
	width: number,
	sizeOf = (id: string) => sized(100 + 10 * (Number(id.at(-1)) % 8))
) {
	const { nodes, edges } = drawingOf(entries, by);
	const places = await around({ nodes, edges }, {}, { sizeOf, view: { width, height: 400 } });
	const boxes = nodes.map(({ id, label, data }) => {
		const { x, y } = places.get(id) ?? { x: NaN, y: NaN };
		return { label, place: data.entry.place, x, y, ...sizeOf(id) };
	});
	return { boxes, places, sizeOf };
}
type Laid = Awaited<ReturnType<typeof laid>>['boxes'][number];
const overlap = (a: Laid, b: Laid) =>
	Math.abs(a.x - b.x) * 2 < a.width + b.width && Math.abs(a.y - b.y) * 2 < a.height + b.height;
/** Whether the line from the middle to one box runs through another. */
const through = (to: Laid, other: Laid) =>
	Array.from({ length: 99 }, (_, at) => (at + 1) / 100).some(
		(part) =>
			!(Math.abs(to.x - to.x * part) * 2 < to.width && Math.abs(to.y - to.y * part) * 2 < to.height) &&
			Math.abs(other.x - to.x * part) * 2 < other.width &&
			Math.abs(other.y - to.y * part) * 2 < other.height
	);
const full = [
	entry('middle', 'Neoplasm'),
	...many('above', 3),
	entry('left', 'Same concepts', 5, 'same'),
	...many('right', 9),
	...many('below', 9)
];

test('every group has its number, and a line from the middle', () => {
	const { nodes, edges } = drawingOf([entry('middle', 'Neoplasm'), entry('below', 'Sarcoma', 1234)], by);

	expect(nodes.map(({ label, data }) => [label, data.note])).toEqual([
		['Neoplasm', undefined],
		['Sarcoma', '1,234']
	]);
	expect(edges.map(({ source, target }) => [source, target])).toEqual([[nodes[0]?.id, nodes[1]?.id]]);
});

test('what a value domain has in common stands beside its number', () => {
	const around: Entry = { ...entry('around', 'Smoking', 2), note: 'some in common' };

	expect(drawingOf([around], 'value-domain').nodes[0]?.data.note).toBe('2 · some in common');
});

test('the same concepts and what is not drawn look different from a group of their place', () => {
	const type = (one: Entry) => drawingOf([one], by).nodes[0]?.type;

	const looks = [
		type(entry('below', 'Sarcoma', 1)),
		type(entry('left', 'Same concepts', 1, 'same')),
		type(entry('below', 'and 3 more', 9, 'narrower'))
	];

	expect(new Set(looks).size).toBe(3);
});

test.each([700, 1000, 1180])('no two groups overlap in a picture %i px wide', async (width) => {
	const { boxes } = await laid(full, width, () => sized(180)); // as wide as a box can be

	const pairs = boxes.flatMap((one, at) => boxes.slice(at + 1).filter((other) => overlap(one, other)));

	expect(pairs).toEqual([]);
	for (const { x, y } of boxes) expect([x, y].every(Number.isFinite)).toBe(true);
});

test.each([1000, 1180])('a picture %i px wide is seen whole without being made smaller', async (width) => {
	const { boxes } = await laid(full, width);

	for (const { x, width: wide } of boxes) expect(Math.abs(x) + wide / 2).toBeLessThanOrEqual(width / 2);
});

test('in the narrowest window that draws, 1,000 px for the picture, nine narrower groups stand in two rows', async () => {
	const { boxes } = await laid(full, 1000, () => sized(180));

	const heights = boxes.filter(({ place }) => place === 'below').map(({ y }) => y);
	expect(new Set(heights).size).toBe(2);
});

test('and value domains with their words, which are never cut, are seen whole there', async () => {
	// "39 · all these meanings and more: 25 of 25" takes about 300 px.
	const { boxes } = await laid([entry('middle', 'Status'), ...many('around', 9)], 1000, () => sized(320));

	for (const { x, width } of boxes) expect(Math.abs(x) + width / 2).toBeLessThanOrEqual(500);
});

test('each group stands on the side that the page names', async () => {
	const { boxes } = await laid(full, 1180);
	const all = (place: Entry['place']) => boxes.filter((box) => box.place === place);

	expect(all('above').every(({ y }) => y > 0)).toBe(true);
	expect(all('below').every(({ y }) => y < 0)).toBe(true);
	expect(all('left').every(({ x }) => x < 0)).toBe(true);
	expect(all('right').every(({ x }) => x > 0)).toBe(true);
	const right = all('right').map(({ y }) => y);
	expect(right, 'the first on top').toEqual(right.toSorted((a, b) => b - a));
});

test('in a wide picture no line to a group below runs through another one', async () => {
	const { boxes } = await laid(full, 1180);
	const below = boxes.filter(({ place }) => place === 'below');

	expect(below.flatMap((to) => below.filter((other) => other !== to && through(to, other)))).toEqual([]);
});

test('value domains stand on both sides, the closest first', async () => {
	const { boxes } = await laid([entry('middle', 'Status'), ...many('around', 5)], 1000);

	expect(boxes.slice(1).map(({ x }) => Math.sign(x))).toEqual([-1, -1, -1, 1, 1]);
});

test('the frame is as high as the groups in it', async () => {
	const { places, sizeOf } = await laid([entry('middle', 'Status'), entry('above', 'Finding', 1)], 1000);

	const high = Math.max(...[...places.values()].map(({ y }) => y));

	expect(heightOf(places, sizeOf)).toBe(high + 50);
	expect(heightOf(new Map(), sizeOf)).toBe(0);
});
