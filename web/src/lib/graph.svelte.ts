import type { components } from './api-types';
import type { Release } from './address';
import { ProblemError, type Api } from './api.svelte';
import { counted, type Item } from './concept';
import { around, drawnOf, fitted, homeOf, joined, merged, type Picture, type Subject } from './graph';
import { childrenOf, parentsOf } from './page';
import { readOn, type Row } from './relations';

type Schemas = components['schemas'];

/** A concept's parents and its first children, as an opening reads them. */
export interface Neighbours {
	parents: readonly Item[];
	children: readonly Item[];
}

/** Reads all parents of a concept and the first page of its children. */
export const neighboursFrom =
	(api: Api, { terminology, version }: Release) =>
	async (code: string): Promise<Neighbours> => {
		const at = `/terminology/${terminology}@${version}/concepts/${code}`;
		const pageOfParents = async (path: string) => parentsOf(await api.read<Schemas['ParentList']>(path));
		const [parents, children] = await Promise.all([
			pageOfParents(`${at}/parents`).then((first) => readOn(first, Infinity, pageOfParents, () => true)),
			api.read<Schemas['ChildList']>(`${at}/children`).then(childrenOf)
		]);
		if (parents.failed) throw new ProblemError(`${at}/parents: a page did not come`);
		return { parents: parents.items, children: children.items };
	};

const EMPTY: Picture = { nodes: [], edges: [] };

/** What graph and table share of a concept's page: what is drawn, chosen, pointed at and opened. */
export class GraphState {
	chosen = $state.raw<readonly string[]>([]);
	/**
	 * The concept of the row pointed at in the table, and of the node pointed at in the graph. Each view writes its own:
	 * one losing its pointer does not take away what the other points at.
	 */
	rowPointed = $state<string>();
	nodePointed = $state<string>();
	/** The concept the layout has in its middle. */
	middle = $state.raw<string[]>([]);
	opened = $state.raw<readonly string[]>([]);
	/** The concept whose opening is being read, and the one whose read failed. */
	reading = $state<string>();
	failed = $state<string>();
	/** The last opening, for a screen reader. */
	said = $state('');
	/** The graph had no room: `code` is the one concept that was to be added, if it was one. */
	full = $state.raw<{ code: string | undefined }>();
	#added = $state.raw<Picture>(EMPTY);
	/** Counts the restarts and the leaving: what was asked before is not taken. */
	#era = 0;
	readonly #page: Subject;
	readonly #rows: () => readonly Row[];
	readonly #read: (code: string) => Promise<Neighbours>;

	readonly #home = $derived.by(() =>
		homeOf(
			this.#page.code,
			this.#rows().filter(({ relation }) => relation === 'Parent')
		)
	);
	readonly #first = $derived.by(() => {
		const rows = this.#rows();
		const of = (wanted: Row['relation']) => rows.filter(({ relation }) => relation === wanted);
		return around(this.#page, of('Parent'), of('Child'), this.#home);
	});
	/** All that is drawn; a parent or child of the page's concept has its edge to it, whatever brought it in. */
	readonly picture = $derived.by(() => {
		const all = merged(this.#first, this.#added);
		return merged(all, this.#around(drawnOf(all, this.#rows())));
	});

	constructor(page: Subject, rows: () => readonly Row[], read: (code: string) => Promise<Neighbours>) {
		this.#page = page;
		this.#rows = rows;
		this.#read = read;
		this.middle = [page.code];
	}

	/** Chooses one concept alone, or with `additive` adds it to the chosen ones or takes it away. */
	choose(code: string, additive: boolean): void {
		if (!additive) this.chosen = [code];
		else if (this.chosen.includes(code)) this.chosen = this.chosen.filter((one) => one !== code);
		else this.chosen = [...this.chosen, code];
	}

	chooseNone(): void {
		this.chosen = [];
		this.full = undefined;
	}

	/** The boxes of the table: chooses the rows' concepts and brings in those not drawn, all of them or none. */
	mark(rows: readonly Row[], on: boolean): void {
		const codes = rows.map(({ code }) => code);
		const others = this.chosen.filter((code) => !codes.includes(code));
		if (!on) {
			this.chosen = others;
			return;
		}
		const drawn = this.picture.nodes.map(({ id }) => id);
		const fits = this.#add(this.#around(rows.filter(({ code }) => !drawn.includes(code))));
		if (!fits) this.full = { code: rows.length === 1 ? codes[0] : undefined };
		this.chosen = [...others, ...(fits ? codes : codes.filter((code) => drawn.includes(code)))];
	}

	/** Whether there is anything to open: the release names some parents that it does not hold. */
	opens({ code, active }: Subject): boolean {
		return active !== undefined || code === this.#page.code;
	}

	/**
	 * Adds a concept's parents and first children, puts it in the middle and chooses it; whether that was done. One
	 * opening is read at a time.
	 */
	async open(code: string): Promise<boolean> {
		const concept = this.picture.nodes.find(({ id }) => id === code)?.data;
		if (this.reading !== undefined || !concept || !this.opens(concept)) return false;
		const name = concept.name ?? code;
		this.chosen = [code];
		this.failed = this.full = undefined;
		this.said = `Reading the parents and children of ${name}…`;
		const got = await this.#ask(code);
		if (!got) return false;
		const before = this.picture.nodes.length;
		if (!this.#add(around(concept, got.parents, got.children, this.#home))) {
			this.full = { code };
			this.said = '';
			return false;
		}
		const added = this.picture.nodes.length - before;
		this.said = added
			? `${counted(added, 'concept', 'concepts')} added around ${name}.`
			: `Nothing new around ${name}: its parents and first children were there.`;
		if (!this.opened.includes(code)) this.opened = [...this.opened, code];
		this.middle = [code];
		return true;
	}

	/** A concept's neighbours; nothing where the read failed, or a restart or the leaving came first. */
	async #ask(code: string): Promise<Neighbours | undefined> {
		const era = this.#era;
		this.reading = code;
		let got: Neighbours | undefined;
		try {
			got = await this.#read(code);
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
		}
		if (era !== this.#era) return undefined;
		this.reading = undefined;
		if (!got) {
			this.failed = code;
			this.said = '';
		}
		return got;
	}

	/** Back to the first picture. */
	restart(): void {
		this.#era += 1;
		this.#added = EMPTY;
		this.opened = [];
		this.middle = [this.#page.code];
		this.chosen = [];
		this.reading = this.failed = this.full = undefined;
		this.said = 'The graph is as it was at first.';
	}

	leave(): void {
		this.#era += 1;
	}

	/** The page's concept with these of its parents and children. */
	#around(rows: readonly Row[]): Picture {
		const of = (wanted: Row['relation']) => rows.filter(({ relation }) => relation === wanted);
		return joined(this.#page, of('Parent'), of('Child'), this.#home);
	}

	/** Adds to the picture if all of it has room. */
	#add(more: Picture): boolean {
		if (!fitted(this.picture, more)) return false;
		this.#added = merged(this.#added, more);
		this.full = undefined;
		return true;
	}
}
