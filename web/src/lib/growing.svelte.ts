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

	constructor(first: ListPage<T>, count: number, pageAt: (path: string) => Promise<ListPage<T>>) {
		this.total = first.total;
		this.#loaded = first.items;
		this.#next = first.next;
		this.#count = Math.min(count, first.items.length);
		this.#pageAt = pageAt;
	}

	/** Shows `step` more, or all that are left. A second call while one runs is that one. */
	more(step: number): Promise<void> {
		this.#growing ??= this.#grow(step).finally(() => {
			this.#growing = undefined;
		});
		return this.#growing;
	}

	async #grow(step: number): Promise<void> {
		const wanted = Math.min(this.#count + step, this.total);
		while (this.#loaded.length < wanted && this.#next !== null) {
			const page = await this.#pageAt(this.#next);
			this.#loaded = [...this.#loaded, ...page.items];
			this.#next = page.next;
		}
		this.#count = Math.min(wanted, this.#loaded.length);
	}
}
