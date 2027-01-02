import type { components } from './api-types';

type Schemas = components['schemas'];
export type Concept = Schemas['Concept'];
export type Entry = NonNullable<Concept['definitions']>[number];
export type Event = Schemas['HistoryEvent'];
export type Predecessor = Schemas['Predecessor'];
export type Item = Schemas['Related'] | Schemas['TopConcept'];

export const STAGE_WORDS = { active: 'Active', deprecated: 'Deprecated', obsolete: 'Obsolete', retired: 'Retired' };
/** The release's own words that say more than a stage does. */
const MARKS: Partial<Record<Schemas['ConceptStatus'], string>> = {
	Header_Concept: 'Header, not for coding',
	Provisional_Concept: 'Provisional',
	Concept_Pending_Approval: 'Pending Approval'
};
export type Standing = Pick<Schemas['PathConcept'], 'stage' | 'status'>;

/** What a concept is marked with: its stage, unless it is active, and what else its status says. */
export const marksOf = ({ stage, status = [] }: Standing): { stage: string; word: string }[] => [
	...(stage && stage !== 'active' ? [{ stage, word: STAGE_WORDS[stage] }] : []),
	...[...new Set(status)].flatMap((word) => {
		const mark = MARKS[word];
		return mark ? [{ stage: 'active', word: mark }] : [];
	})
];

/** The words for a concept's standing: its stage (D45), then its other marks; none of a code the release lacks. */
export const statusWords = ({ stage, status }: Standing): string[] =>
	stage ? [...new Set([STAGE_WORDS[stage], ...marksOf({ stage, status }).map(({ word }) => word)])] : [];

type Typed = Pick<Schemas['PathConcept'], 'stage' | 'semanticTypes'>;

/** Each semantic type once: a release may state one twice. */
export const typesOf = ({ semanticTypes = [] }: Typed) => [...new Set(semanticTypes)];

/** The semantic types of a concept in a list; "none" only of a concept the release holds. */
export const typeWords = (concept: Typed) =>
	typesOf(concept).join(', ') || (concept.stage === undefined ? 'not in this release' : 'none');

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
	if (concept.stage === undefined) return 'which this release does not hold';
	if (concept.stage === 'retired') return 'which is retired';
	const words = [...new Set(concept.status)].map((word) =>
		word.replace(/^Concept_|_Concept$/g, '').replaceAll('_', ' ')
	);
	return words.length ? `which the release has marked ${words.join(' and ')}` : 'which is active';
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
