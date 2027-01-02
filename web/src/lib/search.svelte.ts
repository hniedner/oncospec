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

/** Which words of a text a concept has to have: all of them in one of its names, or any of them. */
export type Match = 'all' | 'any';

/** How many concepts have some of the words, where those shown have all: read once, and nothing waits for it. */
export class WithSome {
	total = $state.raw<number>();

	constructor(api: Api, path: string) {
		void this.#read(api, path);
	}

	async #read(api: Api, path: string): Promise<void> {
		try {
			this.total = (await api.read<Schemas['SearchPage']>(path)).total;
		} catch {
			// the offer stands without its number
		}
	}
}

/** What a search leaves out, by words: how many concepts at each stage, and those that have the text as their name. */
export class LeftOut {
	readonly stages: readonly Stage[];
	/** How the numbers count: as the results do. */
	readonly match: Match;
	/** The concepts at each stage with the words, once all numbers came. */
	numbers = $state.raw<Partial<Record<Stage, number>>>();
	failed = $state(false);
	named = $state.raw<Hit[]>([]);

	/** The release's own definitions of its statuses by their codes, once the reader asked for them and they came. */
	meanings = $state.raw<Readonly<Record<string, string | undefined>>>();
	meaningsFailed = $state(false);
	readonly #api: Api;
	readonly #at: string;

	constructor(api: Api, release: Release, text: string, upto: Stage, match: Match) {
		this.match = match;
		this.#api = api;
		this.#at = `/terminology/${release.terminology}@${release.version}/concepts`;
		this.stages = STAGES.slice(STAGES.indexOf(upto) + 1);
		void this.#read(api, release, text);
	}

	async #read(api: Api, release: Release, text: string): Promise<void> {
		const path = wordsPath(release, text, this.match);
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
			/** No concept has all of the words, so these have some of them. */
			lacking?: boolean;
			/** The shown have all of the words; how many have some. */
			more?: WithSome;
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

const wordsPath = ({ terminology, version }: Release, text: string, match: Match) =>
	`/terminology/${terminology}@${version}/concepts:search?q=${encodeURIComponent(text)}&match=${match}`;

/**
 * Whether the text has more than one word, as the search splits it: every sign but a letter or digit separates. It is
 * a second copy of the index's rule; where the two differ on one word, `all` and `any` find the same.
 */
const severalWords = (text: string) => (text.normalize('NFC').match(/[\p{L}\p{N}]+/gu)?.length ?? 0) > 1;

/** What a search by words asks first. */
const matchOf = (text: string, some: boolean): Match => (!some && severalWords(text) ? 'all' : 'any');

/** How a text is searched. */
type Way = Pick<Switches, 'meaning' | 'upto' | 'some'>;

function pathOf(release: Release, text: string, { meaning, upto, some }: Way): string {
	const { terminology, version } = release;
	const shown = upto === 'retired' ? [] : STAGES.slice(0, STAGES.indexOf(upto) + 1); // all of them are no filter
	const path = meaning
		? `/semantic/search?q=${encodeURIComponent(text)}&types=concept&mode=hybrid&terminology=${terminology}@${version}`
		: wordsPath(release, text, matchOf(text, some));
	return path + shown.map((stage) => `&stage=${stage}`).join('');
}

export const heldSearch = (release: Release, text: string, way: Way) => made[pathOf(release, text, way)];

export async function loadSearch(api: Api, release: Release, text: string, way: Way): Promise<Search> {
	const path = pathOf(release, text, way);
	try {
		const outcome = way.meaning ? await byMeaning(api, release, text, way) : await byWords(api, release, text, way);
		const search = { ...outcome, asked: api.asked };
		made[path] = search.found && search;
		return search;
	} catch (error) {
		if (!way.meaning || !(error instanceof ProblemError) || error.type !== '/problems/search-unavailable') throw error;
	}
	// Not kept: the next visit asks by meaning again.
	const found = await byWords(api, release, text, { ...way, meaning: false });
	return { ...found, ...(found.found && { byWords: true }), asked: api.asked };
}

/** The first page of a search, or why nothing was searched. */
type Read = { first: First } | { first?: never; reason: 'no text' | 'not built' | 'refused' };

async function read(api: Api, text: string, path: string): Promise<Read> {
	if (!text) return { reason: 'no text' };
	try {
		return { first: await api.read<First>(path) };
	} catch (error) {
		const type = error instanceof ProblemError ? error.type : undefined;
		if (type === '/problems/search-not-built') return { reason: 'not built' };
		if (type === '/problems/invalid-request') return { reason: 'refused' };
		throw error;
	}
}

/** What a first page shows; what is left out is counted by `match`. */
function shownOf(api: Api, release: Release, text: string, upto: Stage, match: Match, first: First) {
	const meaning = 'model' in first ? { model: first.model, texts: first.texts } : undefined;
	const { ranking, license } = first;
	const left = new LeftOut(api, release, text, upto, match);
	return { found: new Found(api, first), left, ranking, attribution: license.attribution, meaning };
}

/** By meaning any of the words counts, and so does what is left out. */
async function byMeaning(api: Api, release: Release, text: string, way: Way): Promise<Outcome> {
	const answer = await read(api, text, pathOf(release, text, way));
	return answer.first ? shownOf(api, release, text, way.upto, 'any', answer.first) : answer;
}

/** The concepts with all of the words, where the text has several; where there is none, those with some of them. */
async function byWords(api: Api, release: Release, text: string, way: Way): Promise<Outcome> {
	const match = matchOf(text, way.some);
	const answer = await read(api, text, pathOf(release, text, way));
	if (!answer.first) return answer;
	if (match === 'any') return shownOf(api, release, text, way.upto, match, answer.first);
	const some = pathOf(release, text, { ...way, some: true });
	if ('total' in answer.first && answer.first.total > 0) {
		const shown = shownOf(api, release, text, way.upto, match, answer.first);
		return { ...shown, more: new WithSome(api, some) };
	}
	const any = await read(api, text, some);
	if (!any.first) return any;
	const shown = shownOf(api, release, text, way.upto, 'any', any.first);
	return { ...shown, lacking: shown.found.hits.total > 0 };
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
