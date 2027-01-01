import type { components } from './api-types';
import { isCode, type Release } from './address';
import { ProblemError, unless, type Api } from './api.svelte';
import { Growing, type ListPage } from './growing.svelte';
import { loadHistory } from './page';

type Schemas = components['schemas'];
type WordHit = Schemas['SearchHit'];
type MeaningHit = Schemas['MeaningHit'];
/** A concept found by words, or by words and meaning; the second says how, and by which text. */
export type Hit = Omit<WordHit, 'matched'> & Pick<MeaningHit, 'matched'> & Partial<Pick<MeaningHit, 'found' | 'text'>>;
/** The first page of a search, of either kind. */
type First = Schemas['SearchPage'] | Schemas['MeaningPage'];
export type Near = Schemas['NearbyConcepts'];

/** What the API gives in one page of a search. */
export const STEP = 20;

/** How many of the best results the nearby concepts are taken from. */
const BEST = 3;

/** The concepts found for a text, which grow as the reader asks for more, and what stands around the best of them. */
export class Found {
	readonly hits: Growing<Hit>;
	/** The parents, children and siblings of the best results, once they were asked for and came. */
	nearby = $state.raw<Near>();
	nearbyFailed = $state(false);
	readonly #api: Api;
	readonly #nearbyPath: string;
	#reading: Promise<void> | undefined;

	constructor(api: Api, first: First) {
		this.#api = api;
		this.hits = new Growing(pageOf(first), STEP, async (path) => pageOf(await api.read(path)));
		const best = first.hits.slice(0, BEST).map(({ code }) => code);
		const { terminology, version } = first.state;
		this.#nearbyPath = `/terminology/${terminology}@${version}/concepts:nearby?codes=${best.join(',')}`;
	}

	/** Reads them once; a call while one runs is that one. */
	readNearby(): Promise<void> {
		this.#reading ??= this.#readNearby().finally(() => {
			this.#reading = undefined;
		});
		return this.#reading;
	}

	async #readNearby(): Promise<void> {
		if (this.nearby) return;
		this.nearbyFailed = false;
		try {
			this.nearby = await this.#api.read<Near>(this.#nearbyPath);
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			this.nearbyFailed = true;
		}
	}
}

const pageOf = (page: First): ListPage<Hit> => ({
	items: page.hits,
	total: 'offered' in page ? page.offered : page.total,
	next: page.next
});

/** What compared the meaning, and with which texts. */
type Meant = Pick<Schemas['MeaningPage'], 'model' | 'texts'>;

/** What stands on the page of a search: what was found, or why nothing was searched. */
export type Outcome =
	| { found: Found; ranking: string; attribution: string; meaning?: Meant | undefined }
	| { found?: never; reason: 'no text' | 'not built' | 'refused' };
export type Search = Outcome & { asked: string[] };

/**
 * The searches the reader made, by their address. Back leads to one as it was left: with the rows that were added, so
 * that the browser finds the place it was scrolled to.
 */
const made: Record<string, Search | undefined> = {};

const pathOf = ({ terminology, version }: Release, text: string, meaning: boolean) =>
	meaning
		? `/semantic/search?q=${encodeURIComponent(text)}&types=concept&mode=hybrid&terminology=${terminology}@${version}`
		: `/terminology/${terminology}@${version}/concepts:search?q=${encodeURIComponent(text)}&match=any`;

export const heldSearch = (release: Release, text: string, meaning: boolean) => made[pathOf(release, text, meaning)];

export async function loadSearch(api: Api, release: Release, text: string, meaning: boolean): Promise<Search> {
	const path = pathOf(release, text, meaning);
	const search = { ...(await outcome(api, text && path)), asked: api.asked };
	made[path] = search.found && search;
	return search;
}

async function outcome(api: Api, path: string): Promise<Outcome> {
	if (!path) return { reason: 'no text' };
	try {
		const first = await api.read<First>(path);
		const meaning = 'model' in first ? { model: first.model, texts: first.texts } : undefined;
		return { found: new Found(api, first), ranking: first.ranking, attribution: first.license.attribution, meaning };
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
