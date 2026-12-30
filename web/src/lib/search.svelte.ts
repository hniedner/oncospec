import type { components } from './api-types';
import { isCode, type Release } from './address';
import { ProblemError, unless, type Api } from './api.svelte';
import { Growing, type ListPage } from './growing.svelte';
import { loadHistory } from './page';
import { SemanticTypes } from './semantic-types.svelte';

type Schemas = components['schemas'];
export type Hit = Schemas['SearchHit'];

/** What the API gives in one page of a search. */
export const STEP = 20;

/** The concepts found for a text, which grow as the reader asks for more, with their semantic types. */
export class Found {
	readonly hits: Growing<Hit>;
	readonly types: SemanticTypes;

	constructor(api: Api, release: Release, first: Schemas['SearchPage']) {
		this.hits = new Growing(pageOf(first), STEP, async (path) => pageOf(await api.read(path)));
		const batch = `/terminology/${release.terminology}@${release.version}/concepts:batchGet?view=full`;
		this.types = new SemanticTypes(
			(codes) => api.readBatch(batch, codes),
			() => true
		);
	}
}

const pageOf = ({ hits, total, next }: Schemas['SearchPage']): ListPage<Hit> => ({ items: hits, total, next });

/** What stands on the page of a search: what was found, or why nothing was searched. */
export type Outcome =
	{ found: Found; attribution: string } | { found?: never; reason: 'no text' | 'not built' | 'refused' };
export type Search = Outcome & { asked: string[] };

/**
 * The search the reader was last at. Back from a concept leads to it as it was left: with the rows that were added, so
 * that the browser finds the place it was scrolled to.
 */
let last: { of: string; search: Search } | undefined;

const pathOf = ({ terminology, version }: Release, text: string) =>
	`/terminology/${terminology}@${version}/concepts:search?q=${encodeURIComponent(text)}&match=any`;

export const heldSearch = (release: Release, text: string) =>
	last?.of === pathOf(release, text) ? last.search : undefined;

export async function loadSearch(api: Api, release: Release, text: string): Promise<Search> {
	const path = pathOf(release, text);
	const search = { ...(await outcome(api, release, text && path)), asked: api.asked };
	last = search.found && { of: path, search };
	return search;
}

async function outcome(api: Api, release: Release, path: string): Promise<Outcome> {
	if (!path) return { reason: 'no text' };
	try {
		const first = await api.read<Schemas['SearchPage']>(path);
		return { found: new Found(api, release, first), attribution: first.license.attribution };
	} catch (error) {
		const type = error instanceof ProblemError ? error.type : undefined;
		if (type === '/problems/search-not-built') return { reason: 'not built' };
		if (type === '/problems/invalid-request') return { reason: 'refused' };
		throw error;
	}
}

/**
 * The code a text stands for, where the release or its history knows it: alone, or with the concept's own name after it,
 * as the page copies them. "C1 Esterase Inhibitor" and "C242 Antigen" are names, whatever C1 and C242 are.
 */
export async function codeOf(api: Api, release: Release, text: string): Promise<string | undefined> {
	const [first = '', ...rest] = text.split(' ');
	const code = first.toUpperCase();
	if (!isCode(code)) return undefined;
	const at = `/terminology/${release.terminology}@${release.version}/concepts/${code}`;
	const held = await unless('/problems/unknown-concept', api.read<Schemas['ConceptAnswer']>(at));
	if (rest.length) return held?.concept.name?.toLowerCase() === rest.join(' ').toLowerCase() ? code : undefined;
	return held || (await loadHistory(api, at))?.events ? code : undefined;
}
