import type { components } from './api-types';
import { isCode, STAGES, type Release, type Stage, type Switches } from './address';
import { ProblemError, unless, type Api } from './api.svelte';
import { definitionsOf } from './concept';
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

/** What a search leaves out, by words: how many concepts at each stage, and those that have the text as their name. */
export class LeftOut {
	readonly stages: readonly Stage[];
	/** The concepts at each stage with at least one of the words, once all numbers came. */
	numbers = $state.raw<Partial<Record<Stage, number>>>();
	failed = $state(false);
	named = $state.raw<Hit[]>([]);

	/** The release's own definitions of its statuses by their codes, once the reader asked for them and they came. */
	meanings = $state.raw<Readonly<Record<string, string | undefined>>>();
	meaningsFailed = $state(false);
	readonly #api: Api;
	readonly #at: string;

	constructor(api: Api, release: Release, text: string, upto: Stage) {
		this.#api = api;
		this.#at = `/terminology/${release.terminology}@${release.version}/concepts`;
		this.stages = STAGES.slice(STAGES.indexOf(upto) + 1);
		void this.#read(api, release, text);
	}

	async #read(api: Api, release: Release, text: string): Promise<void> {
		const path = wordsPath(release, text);
		try {
			const pages = await Promise.all(
				this.stages.map((stage) => api.read<Schemas['SearchPage']>(`${path}&stage=${stage}`))
			);
			// A name equal to the text comes first, so the first page has it.
			this.named = pages.flatMap(({ hits }) => hits.filter(({ name }) => name?.toLowerCase() === text.toLowerCase()));
			this.numbers = Object.fromEntries(this.stages.map((stage, place) => [stage, pages[place]?.total ?? 0]));
		} catch {
			this.failed = true; // the results stand without it
		}
	}

	async readMeanings(codes: readonly string[]): Promise<void> {
		if (this.meanings) return;
		this.meaningsFailed = false;
		const read = (code: string) =>
			unless('/problems/unknown-concept', this.#api.read<Schemas['ConceptAnswer']>(`${this.#at}/${code}`));
		try {
			const answers = await Promise.all(codes.map(read));
			this.meanings = Object.fromEntries(
				codes.map((code, place) => {
					const concept = answers[place]?.concept;
					return [code, concept && definitionsOf(concept).own[0]?.value];
				})
			);
		} catch {
			this.meaningsFailed = true;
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
	| {
			found: Found;
			left: LeftOut;
			ranking: string;
			attribution: string;
			meaning?: Meant | undefined;
			/** The search by meaning was asked for and did not answer, so this one is by words alone. */
			byWords?: boolean;
	  }
	| { found?: never; reason: 'no text' | 'not built' | 'refused' };
export type Search = Outcome & { asked: string[] };

/**
 * The searches the reader made, by their address. Back leads to one as it was left: with the rows that were added, so
 * that the browser finds the place it was scrolled to.
 */
const made: Record<string, Search | undefined> = {};

const wordsPath = ({ terminology, version }: Release, text: string) =>
	`/terminology/${terminology}@${version}/concepts:search?q=${encodeURIComponent(text)}&match=any`;

/** How a text is searched. */
type Way = Pick<Switches, 'meaning' | 'upto'>;

function pathOf(release: Release, text: string, { meaning, upto }: Way): string {
	const { terminology, version } = release;
	const shown = upto === 'retired' ? [] : STAGES.slice(0, STAGES.indexOf(upto) + 1); // all of them are no filter
	const path = meaning
		? `/semantic/search?q=${encodeURIComponent(text)}&types=concept&mode=hybrid&terminology=${terminology}@${version}`
		: wordsPath(release, text);
	return path + shown.map((stage) => `&stage=${stage}`).join('');
}

export const heldSearch = (release: Release, text: string, way: Way) => made[pathOf(release, text, way)];

export async function loadSearch(api: Api, release: Release, text: string, way: Way): Promise<Search> {
	const path = pathOf(release, text, way);
	const left = () => new LeftOut(api, release, text, way.upto);
	try {
		const search = { ...(await outcome(api, text && path, left)), asked: api.asked };
		made[path] = search.found && search;
		return search;
	} catch (error) {
		if (!way.meaning || !(error instanceof ProblemError) || error.type !== '/problems/search-unavailable') throw error;
	}
	// Not kept: the next visit asks by meaning again.
	const found = await outcome(api, pathOf(release, text, { ...way, meaning: false }), left);
	return { ...found, ...(found.found && { byWords: true }), asked: api.asked };
}

async function outcome(api: Api, path: string, leftOut: () => LeftOut): Promise<Outcome> {
	if (!path) return { reason: 'no text' };
	try {
		const first = await api.read<First>(path);
		const meaning = 'model' in first ? { model: first.model, texts: first.texts } : undefined;
		const { ranking, license } = first;
		return { found: new Found(api, first), left: leftOut(), ranking, attribution: license.attribution, meaning };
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
