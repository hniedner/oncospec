import type { components } from './api-types';
import type { Release } from './address';
import { Api, ProblemError, unless } from './api.svelte';
import type { Event, Item } from './concept';
import { Growing, type ListPage } from './growing.svelte';
import { readOn } from './relations';

type Schemas = components['schemas'];
export type Path = Schemas['PathConcept'][];

/** A code's events as the release's history file gives them; nothing where this release was built without the file. */
export interface History {
	events: Event[] | undefined;
	attribution: string | undefined;
}

/** A page of paths, each from the top down, with its concepts in place of their codes. */
function pathsOf({ paths, concepts, total, next }: Schemas['PathList']): ListPage<Path> {
	const named = new Map(concepts.map((concept) => [concept.code, concept]));
	const items = paths.map(({ codes }) => codes.toReversed().map((code) => named.get(code) ?? { code }));
	return { items, total, next };
}

export const childrenOf = ({ children, total, next }: Schemas['ChildList']): ListPage<Item> => ({
	items: children,
	total,
	next
});
export const parentsOf = ({ parents, total, next }: Schemas['ParentList']): ListPage<Item> => ({
	items: parents,
	total,
	next
});

/** What the page of the concept `code` shows, or what stands in its place where the release holds no such concept. */
export async function loadConcept(fetcher: typeof fetch, release: Release, code: string) {
	const api = new Api(fetcher);
	const at = `/terminology/${release.terminology}@${release.version}/concepts/${code}`;
	const pageAt = async (path: string) => pathsOf(await api.read(path));

	const [held, history] = await Promise.all([
		unless('/problems/unknown-concept', api.read<Schemas['ConceptAnswer']>(`${at}?view=full`)),
		loadHistory(api, at)
	]);
	const common = { release, code, asked: api.asked, history };
	if (!held) return { kind: 'absent' as const, ...common, attribution: history?.attribution };
	const parentsAt = async (path: string) => parentsOf(await api.read<Schemas['ParentList']>(path));
	const [first, parents, children] = await Promise.all([
		pageAt(`${at}/paths`),
		parentsAt(`${at}/parents`).then((list) => readOn(list, Infinity, parentsAt, () => true)),
		api.read<Schemas['ChildList']>(`${at}/children`).then(childrenOf)
	]);
	// The first paths are one through each parent, so that the hierarchy shows every parent (D46).
	const shown = Math.max(3, parents.total);
	const paths = new Growing(await readOn(first, shown, pageAt, () => true), shown, pageAt);
	const attribution = history?.attribution ?? held.license.attribution;
	return { kind: 'concept' as const, ...common, api, concept: held.concept, paths, parents, children, attribution };
}

/** The history of the code at `at`; nothing where neither the release nor its history file knows the code. */
export async function loadHistory(api: Api, at: string): Promise<History | undefined> {
	try {
		const { events, license } = await api.read<Schemas['HistoryAnswer']>(`${at}/history`);
		return { events, attribution: license.attribution };
	} catch (error) {
		if (!(error instanceof ProblemError)) throw error;
		if (error.type === '/problems/history-not-published') return { events: undefined, attribution: undefined };
		if (error.type === '/problems/unknown-concept') return undefined;
		throw error;
	}
}
