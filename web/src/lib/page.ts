import type { components } from './api-types';
import type { Release } from './address';
import { Api, ProblemError, unless } from './api.svelte';
import type { Event, Item } from './concept';
import { Growing, type ListPage } from './growing.svelte';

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

const childrenOf = ({ children, total, next }: Schemas['ChildList']): ListPage<Item> => ({
	items: children,
	total,
	next
});
const parentsOf = ({ parents, total, next }: Schemas['ParentList']): ListPage<Item> => ({
	items: parents,
	total,
	next
});

/** What the page of the concept `code` shows, or what stands in its place where the release holds no such concept. */
export async function loadConcept(fetcher: typeof fetch, release: Release, code: string) {
	const api = new Api(fetcher);
	const at = `/terminology/${release.terminology}@${release.version}/concepts/${code}`;
	const list = async <T>(name: string, count: number, pageAt: (path: string) => Promise<ListPage<T>>) =>
		new Growing(await pageAt(`${at}/${name}`), count, pageAt);

	const held = await unless('/problems/unknown-concept', api.read<Schemas['ConceptAnswer']>(`${at}?view=full`));
	const history = await loadHistory(api, at);
	const common = { release, code, asked: api.asked, history };
	if (!held) return { kind: 'absent' as const, ...common, attribution: history?.attribution };
	const [paths, parents, children] = await Promise.all([
		list('paths', 2, async (path) => pathsOf(await api.read(path))),
		list('parents', 100, async (path) => parentsOf(await api.read(path))),
		list('children', 100, async (path) => childrenOf(await api.read(path)))
	]);
	const attribution = history?.attribution ?? held.license.attribution;
	return { kind: 'concept' as const, ...common, concept: held.concept, paths, parents, children, attribution };
}

/** The history of the code at `at`; nothing where neither the release nor its history file knows the code. */
async function loadHistory(api: Api, at: string): Promise<History | undefined> {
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
