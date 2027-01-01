import type { components } from './api-types';
import type { Release } from './address';
import { ProblemError, type Api } from './api.svelte';
import type { RelatedElement } from './related';

type Schemas = components['schemas'];
type Counts = Schemas['RelatedElementCounts'];
type Groups = Schemas['RelatedElementGroups'];

/** The data elements related to one: their counts once, and the list for what is chosen, page by page. */
export class Related {
	counts = $state.raw<Counts>();
	countsFailed = $state(false);
	groups = $state.raw<Groups>();
	groupsFailed = $state(false);
	entries = $state.raw<RelatedElement[]>([]);
	/** How many the list holds for the choice; nothing until its first page came. */
	total = $state<number>();
	/** Whether what stands here is the whole list, of no choice. */
	whole = $state(false);
	next = $state<string | null>(null);
	reading = $state(false);
	failed = $state(false);
	readonly #api: Api;
	readonly #at: string;
	readonly #release: string;
	/** Which read is the last; the answer of an earlier one is let go. */
	#last = 0;
	/** Whether the groups are being read or are there. */
	#grouping = false;

	constructor(api: Api, release: Release, item: string) {
		this.#api = api;
		this.#at = `/registry/data-elements/${item}`;
		this.#release = `?terminology=${release.terminology}@${release.version}`;
	}

	async count(): Promise<void> {
		this.countsFailed = false;
		try {
			this.counts = await this.#api.read<Counts>(`${this.#at}/related-counts${this.#release}`);
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			this.countsFailed = true;
		}
	}

	/** The groups of all three pictures: read as the first one opens, and once. */
	async group(): Promise<void> {
		if (this.#grouping) return;
		this.#grouping = true;
		this.groupsFailed = false;
		try {
			this.groups = await this.#api.read<Groups>(`${this.#at}/related-groups${this.#release}`);
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			this.groupsFailed = true;
			this.#grouping = false;
		}
	}

	/** The first page for the filters of a choice; what stood there goes once the new one is there. */
	async choose(query: string): Promise<void> {
		await this.#read(`${this.#at}/related${this.#release}${query}`, { whole: query === '' });
	}

	async more(): Promise<void> {
		if (this.next !== null && !this.reading) await this.#read(this.next);
	}

	/** Reads a page: the first of a list that takes the place of the one held, `anew`, or the next of that one. */
	async #read(path: string, anew?: { whole: boolean }): Promise<void> {
		this.#last += 1;
		const read = this.#last;
		this.reading = true;
		this.failed = false;
		try {
			const page = await this.#api.read<Schemas['RelatedElementsPage']>(path);
			if (this.#last !== read) return;
			this.entries = anew ? page.related : [...this.entries, ...page.related];
			this.total = page.total;
			this.next = page.next;
			if (anew) this.whole = anew.whole;
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			if (this.#last !== read) return;
			this.failed = true;
			if (anew) [this.entries, this.total, this.next] = [[], undefined, null];
		}
		this.reading = false;
	}
}
