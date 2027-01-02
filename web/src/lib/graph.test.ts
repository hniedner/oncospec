import { expect, test } from 'vitest';
import { around, childrenDrawn, fitted, joined, merged, MOST, nodeOf, type Home, type Picture } from './graph';

const home: Home = { code: 'C9', parents: new Set(['C1', 'C2']) };
const of = (code: string, childCount = 0) => ({ code, name: `Name ${code}`, childCount });
const many = (count: number, from = 100) => Array.from({ length: count }, (_, at) => of(`C${String(from + at)}`));
const ids = ({ nodes }: Picture) => nodes.map(({ id }) => id);

test('a picture holds the concept, all its parents and its first 40 children, each edge from child to parent', () => {
	const picture = around(of('C9', 41), many(60, 500), many(41), home);

	expect(picture.nodes).toHaveLength(1 + 60 + 40);
	expect(ids(picture)).toContain('C139');
	expect(ids(picture)).not.toContain('C140');
	expect(picture.edges).toContainEqual({ source: 'C9', target: 'C500', type: 'is_a' });
	expect(picture.edges).toContainEqual({ source: 'C100', target: 'C9', type: 'is_a' });
	expect(picture.edges).toHaveLength(100);
});

test("a node's look: the page's concept, a parent of it, one with children, one without", () => {
	const look = (code: string, childCount?: number) => nodeOf({ code, childCount }, home).type;

	expect(look('C9', 3)).toBe('this');
	expect(look('C1', 3)).toBe('parent');
	expect(look('C2', 0)).toBe('parent');
	expect(look('C3', 3)).toBe('branch');
	expect(look('C3', 0)).toBe('leaf');
	expect(look('C3')).toBeUndefined(); // the release does not say, so neither does the graph
});

test('a label is the name, or the code where there is none, with its stage after it where it is not active', () => {
	expect(nodeOf(of('C3'), home).label).toBe('Name C3');
	expect(nodeOf({ code: 'C3' }, home).label).toBe('C3');
	expect(nodeOf({ ...of('C3'), stage: 'active' }, home).label).toBe('Name C3');
	expect(nodeOf({ ...of('C3'), stage: 'retired' }, home).label).toBe('Name C3 (Retired)');
	expect(nodeOf({ ...of('C3'), stage: 'obsolete' }, home).label).toBe('Name C3 (Obsolete)');
});

test('merging adds what is new, no node and no edge twice, and keeps the looks that stand', () => {
	const first = around(of('C9', 1), [of('C1', 1)], [of('C3')], home);
	const opened = around(of('C1', 1), [of('C7', 2)], [of('C9', 1), of('C8')], home);

	const all = merged(first, opened);

	expect(ids(all)).toEqual(['C9', 'C1', 'C3', 'C7', 'C8']);
	expect(all.edges).toHaveLength(4);
	expect(all.nodes.map(({ type }) => type)).toEqual(['this', 'parent', 'leaf', 'branch', 'leaf']);
});

test('merging nothing new gives the picture itself', () => {
	const first = around(of('C9', 1), [of('C1', 1)], [of('C3')], home);

	expect(merged(first, around(of('C9', 1), [of('C1', 1)], [], home))).toBe(first);
});

test('a picture takes 500 concepts and not one more, all or none', () => {
	const first = joined(of('C9'), [], many(498), home);

	expect(fitted(first, joined(of('C9'), [], many(1, 5000), home))?.nodes).toHaveLength(MOST);
	expect(fitted(first, joined(of('C9'), [], many(2, 5000), home))).toBeUndefined();
});

test('what is drawn already takes no room of the 500', () => {
	const full = joined(of('C9'), [], many(499), home);

	expect(fitted(full, joined(of('C9'), [], many(499), home))).toBe(full);
});

test('the children drawn of a concept are the edges that lead to it', () => {
	const picture = around(of('C9', 41), [of('C1', 1)], many(41), home);

	expect(childrenDrawn(picture, 'C9')).toBe(40);
	expect(childrenDrawn(picture, 'C1')).toBe(1);
});
