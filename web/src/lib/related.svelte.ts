import type { components } from './api-types';
import type { Release } from './address';
import { ProblemError, type Api } from './api.svelte';
import type { RelatedElement } from './related';

type Schemas = components['schemas'];
type Counts = Schemas['RelatedElementCounts'];

/** The data elements related to one: their counts once, and the list for what is chosen, page by page. */
export class Related {
	counts = $state.raw<Counts>();
	countsFailed = $state(false);
	entries = $state.raw<RelatedElement[]>([]);
	/** How many the list holds for the choice; nothing until its first page came. */
	total = $state<number>();
	next = $state<string | null>(null);
	reading = $state(false);
	failed = $state(false);
	readonly #api: Api;
	readonly #at: string;
	readonly #release: string;
	/** What is read for the choice now; an answer for an earlier one is let go. */
	#path = '';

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

	/** The first page for the filters of a choice; what stood there goes once the new one is there. */
	async choose(query: string): Promise<void> {
		await this.#read(`${this.#at}/related${this.#release}${query}`, true);
	}

	async more(): Promise<void> {
		if (this.next !== null && !this.reading) await this.#read(this.next, false);
	}

	leave(): void {
		this.#path = '';
	}

	async #read(path: string, anew: boolean): Promise<void> {
		this.#path = path;
		this.reading = true;
		this.failed = false;
		try {
			const page = await this.#api.read<Schemas['RelatedElementsPage']>(path);
			if (this.#path !== path) return;
			this.entries = anew ? page.related : [...this.entries, ...page.related];
			this.total = page.total;
			this.next = page.next;
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			if (this.#path !== path) return;
			this.failed = true;
			if (anew) [this.entries, this.total, this.next] = [[], undefined, null];
		}
		this.reading = false;
	}
}
