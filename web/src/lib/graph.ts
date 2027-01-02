import { STAGE_WORDS, type Item } from './concept';

/** How many of a concept's children are drawn at first and by an opening: with these every name is written (#118). */
export const FIRST_CHILDREN = 40;
/** The most concepts the graph takes. */
export const MOST = 500;

/** What the graph knows of a concept. */
export type Subject = Readonly<Pick<Item, 'code' | 'name' | 'stage' | 'deprecated' | 'childCount'>>;

export type Look = 'this' | 'parent' | 'branch' | 'leaf';
export interface Node {
	readonly id: string;
	readonly label: string;
	/** None for a code of which the release does not say whether it has children. */
	readonly type: Look | undefined;
	readonly data: Subject;
}
/** From a child to its parent. */
export interface Edge {
	readonly source: string;
	readonly target: string;
	readonly type: 'is_a';
}
export interface Picture {
	readonly nodes: readonly Node[];
	readonly edges: readonly Edge[];
}

/** The page's concept and the codes of its parents, which keep their looks wherever they stand. */
export interface Home {
	readonly code: string;
	readonly parents: ReadonlySet<string>;
}

export const homeOf = (code: string, parents: readonly Subject[]): Home => ({
	code,
	parents: new Set(parents.map((parent) => parent.code))
});

function lookOf({ code, childCount }: Subject, home: Home): Look | undefined {
	if (code === home.code) return 'this';
	if (home.parents.has(code)) return 'parent';
	if (childCount === undefined) return undefined;
	return childCount ? 'branch' : 'leaf';
}

export function nodeOf(concept: Subject, home: Home): Node {
	const name = concept.name ?? concept.code;
	const past = concept.stage && concept.stage !== 'active';
	const label = past ? `${name} (${STAGE_WORDS[concept.stage]})` : name;
	return { id: concept.code, label, type: lookOf(concept, home), data: concept };
}

const edge = (child: Subject, parent: Subject): Edge => ({ source: child.code, target: parent.code, type: 'is_a' });

/** A concept with the parents and children given. */
export const joined = (
	centre: Subject,
	parents: readonly Subject[],
	children: readonly Subject[],
	home: Home
): Picture => ({
	nodes: [centre, ...parents, ...children].map((concept) => nodeOf(concept, home)),
	edges: [...parents.map((parent) => edge(centre, parent)), ...children.map((child) => edge(child, centre))]
});

/** A concept as it is drawn at first: all its parents and its first children. */
export const around = (
	centre: Subject,
	parents: readonly Subject[],
	children: readonly Subject[],
	home: Home
): Picture => joined(centre, parents, children.slice(0, FIRST_CHILDREN), home);

/** `held` and what of `more` its keys do not hold yet; `held` itself where that is nothing. */
function added<T>(held: readonly T[], more: readonly T[], keyOf: (one: T) => string): readonly T[] {
	const keys = new Set(held.map(keyOf));
	const fresh = more.filter((one) => {
		const key = keyOf(one);
		if (keys.has(key)) return false;
		keys.add(key);
		return true;
	});
	return fresh.length ? [...held, ...fresh] : held;
}

/** Both as one picture, no concept and no edge twice; `picture` itself where `more` holds nothing new. */
export function merged(picture: Picture, more: Picture): Picture {
	const nodes = added(picture.nodes, more.nodes, ({ id }) => id);
	const edges = added(picture.edges, more.edges, ({ source, target }) => `${source} ${target}`);
	return nodes === picture.nodes && edges === picture.edges ? picture : { nodes, edges };
}

/** Both as one, or nothing where they would hold more concepts than the graph takes. */
export function fitted(picture: Picture, more: Picture): Picture | undefined {
	const all = merged(picture, more);
	return all.nodes.length > MOST ? undefined : all;
}

/** Those of `concepts` that stand in the picture. */
export function drawnOf<T extends Subject>({ nodes }: Picture, concepts: readonly T[]): T[] {
	const ids = new Set(nodes.map(({ id }) => id));
	return concepts.filter(({ code }) => ids.has(code));
}

export const childrenDrawn = ({ edges }: Picture, code: string) => edges.filter(({ target }) => target === code).length;
