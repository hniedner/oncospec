import type { components } from './api-types';
import { ProblemError } from './api.svelte';
import { Growing } from './growing.svelte';
import type { Uses } from './uses.svelte';

type Schemas = components['schemas'];
export type Use = Schemas['ConceptUse'];
/** A data element that uses a concept or one below it, with its first uses. */
export type UseBelow = Schemas['UsageEntry'];
export type Role = Schemas['ConceptRole'];
type Page = Schemas['ConceptUsesPage'];
type PageBelow = Schemas['UsagePage'];

/** A list of data elements that grows, and what is said of those that use the concept itself. */
interface Listed {
	page: Page;
	/** The day of the export that the list was read from. */
	day: string;
	total: number;
	list: Growing<Use | UseBelow>;
	/** Whether it has those that use a narrower concept too. */
	narrower: boolean;
}

/** Which data elements are listed: those with one role, or all; without those caDSR has retired, or with them; those of
 *  the concept alone, or of every concept below it too. */
export interface Asked {
	role?: Role | undefined;
	current: boolean;
	narrower: boolean;
}

/** The workflow status with which caDSR takes a data element out of use. */
const ARCHIVED = 'RETIRED ARCHIVED';
/** How many of a page's data elements caDSR has retired and archived, whether they are hidden or not. */
export const archivedIn = ({ byWorkflowStatus }: Page) =>
	byWorkflowStatus.find(({ value }) => value === ARCHIVED)?.count ?? 0;

/** These statuses without that one. */
const inUse = (statuses: { value: string }[]) =>
	statuses.map(({ value }) => value).filter((value) => value !== ARCHIVED);

/** The rest of an address with these filters. */
const filters = (named: string, role: Role | undefined, statuses: string[]) =>
	[...(role ? [[named, role] as const] : []), ...statuses.map((value) => ['workflowStatus', value] as const)]
		.map(([name, value]) => `&${name}=${encodeURIComponent(value)}`)
		.join('');

/** What a reader chose of the data elements that use a concept (B6), or that use it or one below it (S4). */
export class Choice {
	/** The choice, which may still be on its way. */
	role = $state<Role>();
	current = $state(false);
	narrower = $state(false);
	/** How many use the concept or one below it, once that is read. */
	below = $state<number>();
	/** The list that stands: that of the choice, or of the one before until it is there. */
	shown = $state.raw<Listed>();
	reading = $state(false);
	/** Whether the list of the choice did not come. */
	failed = $state(false);
	/** Which read is the last; the answer of an earlier one is let go. */
	#last = 0;
	/** The first page with the narrower concepts, which the number on the switch and the list share. */
	#first: Promise<PageBelow> | undefined;
	readonly #uses: Uses;

	constructor(uses: Uses) {
		this.#uses = uses;
	}

	/** Reads how many use the concept or one below it. Where that does not come, the switch has no number. */
	async countBelow(): Promise<void> {
		try {
			this.below = (await this.#wholeBelow()).total;
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
		}
	}

	/** Reads the list of the choice, as it stands or changed. */
	async choose(change: Partial<Asked> = {}): Promise<void> {
		if ('role' in change) this.role = change.role;
		this.current = change.current ?? this.current;
		this.narrower = change.narrower ?? this.narrower;
		this.#last += 1;
		const read = this.#last;
		this.reading = true;
		this.failed = false;
		try {
			const listed = await (this.narrower ? this.#listedBelow() : this.#listed());
			if (this.#last !== read) return;
			this.shown = listed;
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
			if (this.#last !== read) return;
			this.failed = true;
		}
		this.reading = false;
	}

	async #listed(): Promise<Listed> {
		const { role, current } = this;
		const whole = await this.#uses.whole();
		const kept = current && archivedIn(whole) ? inUse(whole.byWorkflowStatus) : undefined;
		// Where caDSR has retired them all, `none` asks for those without a status, and there are none.
		const narrowed = filters('role', role, kept?.length === 0 ? ['none'] : (kept ?? []));
		const page = narrowed ? await this.#uses.narrowed(narrowed) : whole;
		return { page, day: page.state.version, total: page.total, list: this.#growing(page), narrower: false };
	}

	async #listedBelow(): Promise<Listed> {
		const { role, current } = this;
		const page = await this.#uses.whole();
		let statuses: string[] = [];
		if (current) {
			// The narrower concepts' data elements can have other statuses, so the export's whole list is asked for.
			const held = await this.#uses.asking.read<Schemas['WorkflowStatusesList']>('/registry/workflow-statuses');
			statuses = [...inUse(held.workflowStatuses), 'none'];
		}
		const narrowed = filters('roles', role, statuses);
		const first = narrowed ? await this.#readBelow(narrowed) : await this.#wholeBelow();
		return { page, day: first.state.version, total: first.total, list: this.#growing(first), narrower: true };
	}

	#wholeBelow(): Promise<PageBelow> {
		this.#first ??= this.#readBelow('').catch((error: unknown) => {
			this.#first = undefined; // so that a new try asks again
			throw error;
		});
		return this.#first;
	}

	#readBelow(narrowed: string): Promise<PageBelow> {
		const { asking, concept } = this.#uses;
		return asking.read<PageBelow>(`/semantic/usage?${concept}&includeDescendants=true${narrowed}`);
	}

	#growing(first: Page | PageBelow): Growing<Use | UseBelow> {
		const pageOf = ({ dataElements: items, total, next }: Page | PageBelow) => ({ items, total, next });
		return new Growing<Use | UseBelow>(pageOf(first), 100, async (path) =>
			pageOf(await this.#uses.asking.read<Page | PageBelow>(path))
		);
	}
}
