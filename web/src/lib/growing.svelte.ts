const STEP = 100;

/** One page of a list as the API gives it: its items, the whole list's total and the next page's path. */
export interface ListPage<T> {
	items: T[];
	total: number;
	next: string | null;
}

/** A list shown in part, which grows by the API's pages when the reader asks for more. */
export class Growing<T> {
	readonly total: number;
	#loaded = $state.raw<T[]>([]);
	#count = $state(0);
	#next: string | null;
	#growing: Promise<void> | undefined;
	readonly #pageAt: (path: string) => Promise<ListPage<T>>;
	readonly shown = $derived(this.#loaded.slice(0, this.#count));
	/** How many the next step adds; 0 when all are shown. */
	readonly step = $derived.by(() => Math.min(STEP, this.total - this.shown.length));

	constructor(first: ListPage<T>, count: number, pageAt: (path: string) => Promise<ListPage<T>>) {
		this.total = first.total;
		this.#loaded = first.items;
		this.#next = first.next;
		this.#count = Math.min(count, first.items.length);
		this.#pageAt = pageAt;
	}

	/** The next step. A second call while one runs is that one. */
	more(): Promise<void> {
		this.#growing ??= this.#grow().finally(() => {
			this.#growing = undefined;
		});
		return this.#growing;
	}

	async #grow(): Promise<void> {
		const wanted = this.#count + this.step;
		while (this.#loaded.length < wanted && this.#next !== null) {
			const page = await this.#pageAt(this.#next);
			this.#loaded = [...this.#loaded, ...page.items];
			this.#next = page.next;
		}
		this.#count = Math.min(wanted, this.#loaded.length);
	}
}
