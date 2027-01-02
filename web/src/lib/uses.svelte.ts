import type { components } from './api-types';
import type { Release } from './address';
import { Asking, ProblemError, type Api } from './api.svelte';
import type { Choice } from './choice.svelte';

type Page = components['schemas']['ConceptUsesPage'];

/** The data elements of the current caDSR export that use a concept (B6): how many, and the first page of them. */
export class Uses {
	/** The first page, read for the number on the button. */
	all = $state.raw<Page>();
	/** Why there is none: no export is loaded, or it did not come. */
	lack = $state<'no export' | 'failed'>();
	/** What was chosen of them and is shown; its script comes as they are first looked at. */
	choice: Choice | undefined;
	/** The first read of all, which the button and the list share. */
	#first: Promise<Page> | undefined;
	readonly asking: Asking;
	/** The concept and the release, as an address asks for them. */
	readonly concept: string;

	constructor(api: Api, release: Release, code: string) {
		this.asking = new Asking(api);
		this.concept = `concept=${code}&terminology=${release.terminology}@${release.version}`;
	}

	async count(): Promise<void> {
		this.lack = undefined;
		try {
			this.all = await this.whole();
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			this.lack = error.type === '/problems/unknown-state' ? 'no export' : 'failed';
		}
	}

	whole(): Promise<Page> {
		this.#first ??= this.narrowed('').catch((error: unknown) => {
			this.#first = undefined; // so that a new try asks again
			throw error;
		});
		return this.#first;
	}

	/** The first page with these filters, as an address holds them. */
	narrowed(filters: string): Promise<Page> {
		return this.asking.read<Page>(`/registry/data-elements?${this.concept}${filters}`);
	}
}
