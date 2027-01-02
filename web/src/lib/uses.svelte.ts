import type { components } from './api-types';
import type { Release } from './address';
import { Asking, ProblemError, type Api } from './api.svelte';
import { Growing } from './growing.svelte';

type Schemas = components['schemas'];
export type Use = Schemas['ConceptUse'];
export type Role = Schemas['ConceptRole'];
type Page = Schemas['ConceptUsesPage'];

/** A first page of the data elements that use a concept, and the list that grows from it. */
interface Listed {
	page: Page;
	list: Growing<Use>;
}

/** Which data elements are listed: those with one role, or all; without those caDSR has retired, or with them. */
export interface Asked {
	role?: Role | undefined;
	current: boolean;
}

/** The workflow status with which caDSR takes a data element out of use. */
const ARCHIVED = 'RETIRED ARCHIVED';
/** How many of a page's data elements caDSR has retired and archived, whether they are hidden or not. */
export const archivedIn = ({ byWorkflowStatus }: Page) =>
	byWorkflowStatus.find(({ value }) => value === ARCHIVED)?.count ?? 0;

/** The filters that keep every status of these data elements but that one; no filter where there is nothing to hide. */
function statusesInUse(page: Page) {
	if (!archivedIn(page)) return [];
	const kept = page.byWorkflowStatus.map(({ value }) => value).filter((value) => value !== ARCHIVED);
	// Where caDSR has retired them all, `none` asks for those without a status, and there are none.
	return (kept.length ? kept : ['none']).map((value) => ['workflowStatus', value] as const);
}

/** The data elements of the current caDSR export that use a concept (B6). */
export class Uses {
	/** All of them: the first page, read for the number on the button. */
	all = $state.raw<Listed>();
	/** Why there is none: no export is loaded, or it did not come. */
	lack = $state<'no export' | 'failed'>();
	/** The choice, which may still be on its way. */
	role = $state<Role>();
	current = $state(false);
	/** The list that stands: that of the choice, or of the one before until it is there. */
	shown = $state.raw<Listed>();
	reading = $state(false);
	/** Whether the list of the choice did not come. */
	failed = $state(false);
	/** Which read is the last; the answer of an earlier one is let go. */
	#last = 0;
	/** The first read of all, which the button and the list share. */
	#first: Promise<Listed> | undefined;
	readonly asking: Asking;
	readonly #from: string;

	constructor(api: Api, release: Release, code: string) {
		this.asking = new Asking(api);
		this.#from = `/registry/data-elements?concept=${code}&terminology=${release.terminology}@${release.version}`;
	}

	async count(): Promise<void> {
		this.lack = undefined;
		try {
			this.all = await this.#whole();
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			this.lack = error.type === '/problems/unknown-state' ? 'no export' : 'failed';
		}
	}

	/** Reads the list of the choice, as it stands or changed. */
	async choose(change: Partial<Asked> = {}): Promise<void> {
		if ('role' in change) this.role = change.role;
		this.current = change.current ?? this.current;
		this.#last += 1;
		const read = this.#last;
		this.reading = true;
		this.failed = false;
		try {
			const listed = await this.#listed({ role: this.role, current: this.current });
			if (this.#last !== read) return;
			this.shown = listed;
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			if (this.#last !== read) return;
			this.failed = true;
		}
		this.reading = false;
	}

	async #listed({ role, current }: Asked): Promise<Listed> {
		const statuses = current ? statusesInUse((await this.#whole()).page) : [];
		if (!role && !statuses.length) return this.#whole();
		return this.#read(
			[...(role ? [['role', role] as const] : []), ...statuses]
				.map(([name, value]) => `&${name}=${encodeURIComponent(value)}`)
				.join('')
		);
	}

	#whole(): Promise<Listed> {
		this.#first ??= this.#read('').catch((error: unknown) => {
			this.#first = undefined; // so that a new try asks again
			throw error;
		});
		return this.#first;
	}

	async #read(narrowed: string): Promise<Listed> {
		const pageOf = ({ dataElements: items, total, next }: Page) => ({ items, total, next });
		const page = await this.asking.read<Page>(this.#from + narrowed);
		const pageAt = async (path: string) => pageOf(await this.asking.read<Page>(path));
		return { page, list: new Growing(pageOf(page), 100, pageAt) };
	}
}
