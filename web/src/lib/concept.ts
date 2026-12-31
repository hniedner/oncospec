import type { components } from './api-types';

type Schemas = components['schemas'];
export type Concept = Schemas['Concept'];
export type Entry = NonNullable<Concept['definitions']>[number];
export type Event = Schemas['HistoryEvent'];
export type Item = Schemas['Related'] | Schemas['TopConcept'];

/**
 * The words for a concept's standing: "Retired" where the release marks it so; otherwise the release's own words, where
 * it gives any; "In use" only where it gives none (docs/CONCEPT-PAGE.md, the two pages).
 */
export function statusWords({ deprecated, status }: Pick<Schemas['PathConcept'], 'deprecated' | 'status'>): string[] {
	if (deprecated) return ['Retired'];
	if (!status?.length) return ['In use'];
	return [...new Set(status)].map((word) =>
		word
			.replace(/^Concept_/, '')
			.replace(/_Concept$/, '')
			.replaceAll('_', ' ')
	);
}

type Typed = Pick<Schemas['PathConcept'], 'active' | 'semanticTypes'>;

/** Each semantic type once: a release may state one twice. */
export const typesOf = ({ semanticTypes = [] }: Typed) => [...new Set(semanticTypes)];

/** The semantic types of a concept in a list; "none" only of a concept the release holds. */
export const typeWords = (concept: Typed) =>
	typesOf(concept).join(', ') || (concept.active === undefined ? 'not in this release' : 'none');

/** Where a definition comes from, as the release states it. */
export const sourcesOf = ({ axioms = [] }: Entry) =>
	axioms.flat().flatMap(({ type, value }) => (type === 'Definition Source' ? [value] : []));

/** The definitions: NCI's own first, then the others. */
export function definitionsOf({ definitions = [] }: Concept): { own: Entry[]; others: Entry[] } {
	return {
		own: definitions.filter(({ type }) => type === 'DEFINITION'),
		others: definitions.filter(({ type }) => type !== 'DEFINITION')
	};
}

/** Each synonym once: the release repeats one for each of its sources. */
export const synonymsOf = ({ synonyms = [] }: Concept) =>
	[...new Set(synonyms.map(({ value }) => value))].sort((a, b) => a.localeCompare(b, 'en'));

/** What took the place of `code`: each merge into another concept, and each part it was split into. */
export const successorsOf = (events: Event[], code: string) =>
	events.flatMap(({ action, date, reference }) =>
		(action === 'merge' || action === 'split') && reference && reference.code !== code
			? [{ date, how: action === 'merge' ? 'merged into' : 'split into', into: reference }]
			: []
	);

/** A sentence's end that says how a concept another one refers to stands now, by the words of its own page. */
export function standing(concept: Schemas['PathConcept']): string {
	if (concept.active === undefined) return 'which this release does not hold';
	const [first = '', ...more] = statusWords(concept);
	if (first === 'Retired' || first === 'In use') return `which is ${first.toLowerCase()}`;
	return `which the release has marked ${[first, ...more].join(' and ')}`;
}

/** What an event of `code` says; `into` is the other concept it leads to, never a retire's old superconcept. */
export function eventText({ action, reference }: Event, code: string): { text: string; into?: Event['reference'] } {
	if (action === 'create') return { text: 'Created' };
	if (action === 'retire') return { text: 'Retired' };
	const [alone, other, itself] = LEADS[action];
	if (!reference) return { text: alone };
	return reference.code === code ? { text: itself } : { text: other, into: reference };
}
/** What a merge or a split says without a code beside it, with another one, and with the concept's own. */
const LEADS = {
	merge: ['Merged', 'Merged into', 'Another concept was merged into this one'],
	split: ['Split', 'Split into', 'Split; a part keeps this code']
} as const;

export function counted(count: number, one: string, many: string): string {
	if (count === 0) return `no ${many}`;
	return `${count.toLocaleString('en-US')} ${count === 1 ? one : many}`;
}
