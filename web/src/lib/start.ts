import type { components } from './api-types';
import type { Release } from './address';
import { Api } from './api.svelte';
import { childrenFrom, inPortions, Tree } from './tree.svelte';

const PORTION = 30;
/** The name of the top concept under which NCIt files what it has retired. */
const RETIRED = 'Retired Concept';

/** The trees of the start pages seen, by their releases, so that Back finds each as the reader left it. */
const kept = new Map<string, Awaited<ReturnType<typeof read>>>();

async function read(fetcher: typeof fetch, release: Release, name: string) {
	const api = new Api(fetcher);
	const answer = await api.read<components['schemas']['TopConceptList']>(`/terminology/${name}/top-concepts`);
	const tree = new Tree('', inPortions(PORTION, childrenFrom(api, release)));
	const tops = answer.topConcepts.filter((top) => top.name !== RETIRED);
	tree.join(tops.map((top) => [top]));
	const apart = answer.topConcepts.find((top) => top.name === RETIRED);
	return { tree, count: tops.length, apart, attribution: answer.license.attribution, asked: api.asked };
}

export async function loadStart(fetcher: typeof fetch, release: Release) {
	const name = `${release.terminology}@${release.version}`;
	const page = kept.get(name) ?? (await read(fetcher, release, name));
	kept.set(name, page);
	return { kind: 'start' as const, release, ...page };
}
