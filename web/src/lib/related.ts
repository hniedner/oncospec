import type { components } from './api-types';
import { NEARNESS, SHARING, type Choice, type Nearness, type Sharing } from './element';

type Schemas = components['schemas'];
export type RelatedElement = Schemas['RelatedElement'];
type Counts = Schemas['RelatedElementCounts'];

/** What a field of the grid counts: all its elements, and those of each group of value domains. */
export interface Field {
	count: number;
	shared: Record<Sharing, number>;
}

/** Which group a word is in. */
const byWord = <K extends string, W extends string>(groups: Record<K, readonly W[]>) =>
	Object.fromEntries(
		(Object.entries(groups) as [K, readonly W[]][]).flatMap(([name, words]) => words.map((word) => [word, name]))
	) as Record<W, K>;
const NEAR = byWord<Nearness, Schemas['ComponentWord']>(NEARNESS);
const SHARED = byWord<Sharing, Schemas['DomainWord']>(SHARING);

/** The counts by the grid's groups: a field by `<object class> <property>`, none where nothing is counted. */
export function fieldsOf({ counts }: Pick<Counts, 'counts'>): Map<string, Field> {
	const fields = new Map<string, Field>();
	for (const { objectClass, property, valueDomain, count } of counts) {
		const at = `${NEAR[objectClass]} ${NEAR[property]}`;
		const field = fields.get(at) ?? { count: 0, shared: { same: 0, overlap: 0, some: 0, words: 0, 'not-related': 0 } };
		field.count += count;
		field.shared[SHARED[valueDomain]] += count;
		fields.set(at, field);
	}
	return fields;
}

/** How many have the same concepts in object class and property, and another value domain. */
export const differingInDomain = ({ counts }: Pick<Counts, 'counts'>) =>
	counts
		.filter(
			({ objectClass, property, valueDomain }) =>
				objectClass === 'same-concepts' && property === 'same-concepts' && valueDomain !== 'same-value-domain'
		)
		.reduce((sum, { count }) => sum + count, 0);

export const SIGNS = ['full', 'half', 'quarter', 'none'] as const;
export type SignName = (typeof SIGNS)[number];

/** How the page says a word of the API, and the sign before it. */
export const COMPONENT_SAID: Record<Schemas['ComponentWord'], { words: string; sign: SignName }> = {
	'same-concepts': { words: 'same concepts', sign: 'full' },
	'same-primary-concept': { words: 'same primary concept', sign: 'half' },
	narrower: { words: 'narrower', sign: 'quarter' },
	broader: { words: 'broader', sign: 'quarter' },
	'no-primary-concept': { words: 'no primary concept', sign: 'none' },
	'not-related': { words: 'not related', sign: 'none' }
};
export const DOMAIN_SAID: Record<Schemas['DomainWord'], { words: string; sign: SignName }> = {
	'same-value-domain': { words: 'same value domain', sign: 'full' },
	'same-meanings': { words: 'same meanings, other domain', sign: 'full' },
	'all-meanings-and-more': { words: 'all these meanings and more', sign: 'half' },
	'part-of-meanings': { words: 'part of these meanings', sign: 'half' },
	'half-or-more': { words: 'half or more in common', sign: 'half' },
	'same-kind-of-entry': { words: 'same kind of entry', sign: 'half' },
	'same-words': { words: 'same words, other meanings', sign: 'quarter' },
	'some-in-common': { words: 'some in common', sign: 'quarter' },
	'not-related': { words: 'not related', sign: 'none' }
};
const TIES_SAID = {
	'other-version': 'other version',
	'same-data-element-concept': 'same DEC',
	'same-concepts-divided-differently': 'same concepts, divided differently'
} as const;
export const tieOf = ({ ties: [first] = [] }: RelatedElement) => first && TIES_SAID[first];

/** What is entered into a domain that has no values in the export, by its type; nothing of a list. */
export function enteredWithout({ type, referenceTerminology }: { type?: string; referenceTerminology?: string }) {
	if (type === 'Non-enumerated') return 'free entry';
	if (type !== 'Enumerated by Reference') return undefined;
	// The export writes the terminology's name, a bar and the code of its concept.
	const named = referenceTerminology?.split('|')[0]?.trim();
	return named ? `values of ${named}` : 'values kept elsewhere';
}

/** The line below a value domain's word: both shares, or what is entered. */
export function domainDetail(domain: Schemas['RelatedDomain']) {
	const { id, meanings, written, valueCount, datatype, unitOfMeasure } = domain;
	if (!id) return 'no value domain';
	if (meanings && written) return `${of(meanings)} meanings, ${of(written)} written alike`;
	if (valueCount) return `list of ${listOf(valueCount)}`;
	return [enteredWithout(domain) ?? 'list without values', datatype, unitOfMeasure].filter(Boolean).join(', ');
}
const number = (count: number) => count.toLocaleString('en-US');
const of = ({ common, together }: Schemas['Share']) => `${number(common)} of ${number(together)}`;
export const listOf = (count: number) => `${number(count)} ${count === 1 ? 'value' : 'values'}`;

export const NEARNESS_SAID: Record<Nearness, string> = {
	same: 'same',
	'same-primary': 'same primary',
	narrower: 'narrower',
	broader: 'broader',
	'not-related': 'not related'
};
export const SHARING_SAID: Record<Sharing, string> = {
	same: 'same',
	overlap: 'overlap',
	some: 'some in common',
	words: 'same words, other meanings',
	'not-related': 'not related'
};
/** What is chosen, in words. */
export const choiceSaid = ({ field, domain }: Choice) =>
	[
		field && `object class ${NEARNESS_SAID[field.objectClass]}, property ${NEARNESS_SAID[field.property]}`,
		domain && `value domain ${SHARING_SAID[domain]}`
	]
		.filter(Boolean)
		.join(', ');

/** The filters of the API for a choice in the grid. */
export function filters({ field, domain }: Choice): string {
	return [
		field && `&objectClass=${NEARNESS[field.objectClass].join(',')}&property=${NEARNESS[field.property].join(',')}`,
		domain && `&valueDomain=${SHARING[domain].join(',')}`
	]
		.filter(Boolean)
		.join('');
}
