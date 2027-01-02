import type { components } from './api-types';
import type { Release } from './address';
import { Asking, outdated, ProblemError, type Api } from './api.svelte';
import type { RelatedElement } from './related';

type Schemas = components['schemas'];
type Counts = Schemas['RelatedElementCounts'];
type Groups = Schemas['RelatedElementGroups'];
type Mode = 'current' | 'all';
const RETIRED: Record<Mode, string> = { current: '', all: '&retired=include' };

/** The data elements related to one: their counts once, and the list for what is chosen, page by page. */
export class Related {
	/** Whether those that caDSR has retired and archived are listed and counted too. */
	withRetired = $state(false);
	/** The counts and the groups, without those and with them. */
	#counts = $state.raw<Partial<Record<Mode, Counts>>>({});
	#groups = $state.raw<Partial<Record<Mode, Groups>>>({});
	countsFailed = $state(false);
	/** Whether the other counts, from which the number left out follows, did not come. */
	hiddenFailed = $state(false);
	#groupsLost = $state.raw<Partial<Record<Mode, boolean>>>({});
	entries = $state.raw<RelatedElement[]>([]);
	/** How many the list holds for the choice; nothing until its first page came. */
	total = $state<number>();
	/** Of which mode the list that stands here is the whole one, of no choice. */
	#whole = $state<Mode>();
	next = $state<string | null>(null);
	reading = $state(false);
	failed = $state(false);
	/** Whether the next page was refused, as the list is of an export that is no longer the current one. */
	outdated = $state(false);
	readonly asking: Asking;
	readonly #at: string;
	readonly #release: string;
	/** Which read is the last; the answer of an earlier one is let go. */
	#last = 0;
	/** The groups that are being read or are there. */
	readonly #grouping: Partial<Record<Mode, boolean>> = {};
	/** The path of the list that stands or is on its way, so that it is not asked for twice. */
	#wanted: string | undefined;

	constructor(api: Api, release: Release, item: string) {
		this.asking = new Asking(api);
		this.#at = `/registry/data-elements/${item}`;
		this.#release = `?terminology=${release.terminology}@${release.version}`;
	}

	get #mode(): Mode {
		return this.withRetired ? 'all' : 'current';
	}

	get counts(): Counts | undefined {
		return this.#counts[this.#mode];
	}

	get groups(): Groups | undefined {
		return this.#groups[this.#mode];
	}

	get groupsFailed(): boolean {
		return this.#groupsLost[this.#mode] ?? false;
	}

	/** How many there are without a choice: by the counts, or by the list where it is the whole one. */
	get all(): number | undefined {
		return this.counts?.total ?? (this.#whole === this.#mode ? this.total : undefined);
	}

	/** How many are retired and archived, once both counts came. */
	get hidden(): number | undefined {
		const { current, all } = this.#counts;
		return current && all && all.total - current.total;
	}

	/** Reads the counts that the page shows, and after them the others, for the number that is left out. */
	async count(): Promise<void> {
		this.countsFailed = false;
		this.hiddenFailed = false;
		const shown = this.#mode;
		if (!(await this.#count(shown))) this.countsFailed = true;
		else if (!(await this.#count(shown === 'all' ? 'current' : 'all'))) this.hiddenFailed = true;
	}

	async #count(mode: Mode): Promise<boolean> {
		if (this.#counts[mode]) return true;
		try {
			const counts = await this.asking.read<Counts>(`${this.#at}/related-counts${this.#release}${RETIRED[mode]}`);
			this.#counts = { ...this.#counts, [mode]: counts };
			return true;
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			return false;
		}
	}

	/** The groups of all three pictures: read as the first one opens, and once. */
	async group(): Promise<void> {
		const mode = this.#mode;
		this.#groupsLost = { ...this.#groupsLost, [mode]: false };
		if (this.#grouping[mode]) return;
		this.#grouping[mode] = true;
		try {
			const groups = await this.asking.read<Groups>(`${this.#at}/related-groups${this.#release}${RETIRED[mode]}`);
			this.#groups = { ...this.#groups, [mode]: groups };
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			this.#groupsLost = { ...this.#groupsLost, [mode]: true };
			this.#grouping[mode] = false;
		}
	}

	/** The first page for the filters of a choice; what stood there goes once the new one is there. */
	async choose(query: string): Promise<void> {
		const path = `${this.#at}/related${this.#release}${RETIRED[this.#mode]}${query}`;
		if (path === this.#wanted) return;
		this.#wanted = path;
		await this.#read(path, { whole: query === '' ? this.#mode : undefined });
	}

	async more(): Promise<void> {
		if (this.next !== null && !this.reading) await this.#read(this.next);
	}

	/** Reads a page: the first of a list that takes the place of the one held, `anew`, or the next of that one. */
	async #read(path: string, anew?: { whole: Mode | undefined }): Promise<void> {
		this.#last += 1;
		const read = this.#last;
		this.reading = true;
		this.failed = false;
		this.outdated = false;
		try {
			const page = await this.asking.read<Schemas['RelatedElementsPage']>(path);
			if (this.#last !== read) return;
			this.entries = anew ? page.related : [...this.entries, ...page.related];
			this.total = page.total;
			this.next = page.next;
			if (anew) this.#whole = anew.whole;
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			if (this.#last !== read) return;
			this.failed = true;
			this.outdated = !anew && outdated(error);
			if (anew) {
				[this.entries, this.total, this.next] = [[], undefined, null];
				this.#wanted = undefined; // so that it can be asked for again
			}
		}
		this.reading = false;
	}
}
