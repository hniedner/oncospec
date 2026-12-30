import type { components } from './api-types';
import type { Release } from './address';
import { Api, ProblemError } from './api.svelte';

type Schemas = components['schemas'];
export type DataElement = Schemas['DataElement'];
export type StructuredConcept = Schemas['StructuredConcept'];

/** The groups an object class or a property is put in for the grid, the closest first, and the words of each. */
export const NEARNESS = {
	same: ['same-concepts'],
	'same-primary': ['same-primary-concept'],
	narrower: ['narrower'],
	broader: ['broader'],
	'not-related': ['no-primary-concept', 'not-related']
} as const satisfies Record<string, readonly Schemas['ComponentWord'][]>;
export type Nearness = keyof typeof NEARNESS;

/** The groups of value domains in the bars, and the words of each. */
export const SHARING = {
	same: ['same-value-domain', 'same-meanings'],
	overlap: ['all-meanings-and-more', 'part-of-meanings', 'half-or-more', 'same-kind-of-entry'],
	some: ['some-in-common'],
	words: ['same-words'],
	'not-related': ['not-related']
} as const satisfies Record<string, readonly Schemas['DomainWord'][]>;
export type Sharing = keyof typeof SHARING;

/** What the reader has chosen in the grid: a field, a group of value domains, both or nothing. */
export interface Choice {
	field?: { objectClass: Nearness; property: Nearness };
	domain?: Sharing;
}

const has = <K extends string>(groups: Record<K, unknown>, name: string | null): name is K =>
	name !== null && Object.hasOwn(groups, name);

/** The choice an address holds, and the names of the parameters that are not followed. */
export function readChoice(params: Pick<URLSearchParams, 'get' | 'keys'>): Choice & { unknown: string[] } {
	const [objectClass, property, domain] = ['class', 'property', 'domain'].map((name) => params.get(name)) as [
		string | null,
		string | null,
		string | null
	];
	const field = has(NEARNESS, objectClass) && has(NEARNESS, property) ? { objectClass, property } : undefined;
	const shared = has(SHARING, domain) ? domain : undefined;
	const followed = [...(field ? ['class', 'property'] : []), ...(shared ? ['domain'] : [])];
	const unknown = [...new Set(params.keys())].filter((name) => !followed.includes(name));
	return { ...(field && { field }), ...(shared && { domain: shared }), unknown };
}

/** The end of an address, or of a request, for a choice. */
export function choiceSearch({ field, domain }: Choice): string {
	const params = new URLSearchParams();
	if (field) {
		params.set('class', field.objectClass);
		params.set('property', field.property);
	}
	if (domain) params.set('domain', domain);
	const written = params.toString();
	return written && `?${written}`;
}

/** A data element's page; `item` is its public id and version, `2181650@1`. */
export const elementPath = ({ terminology, version }: Release, item: string) =>
	`/${terminology}@${version}/data-elements/${item}`;

export const isItem = (text: string) => /^[1-9][0-9]{0,9}@[0-9]{1,4}(\.[0-9]{1,4})?$/.test(text);

export const itemOf = ({ id, version }: { id: string; version: string }) => `${id}@${version}`;

/** The question a data element asks, as its reference documents hold it. */
export const questionsOf = ({ referenceDocuments = [] }: DataElement) =>
	referenceDocuments.flatMap(({ type, text }) => (type === 'Preferred Question Text' && text ? [text] : []));

/** The concepts of a part, the primary one first. */
export const primaryFirst = (concepts: readonly StructuredConcept[] = []) =>
	concepts.toSorted((a, b) => Number(b.primary ?? false) - Number(a.primary ?? false));

/** The parts of a data element that are compared, as the page shows them. */
export interface Parts {
	objectClass: Schemas['ObjectClass'] | undefined;
	property: Schemas['Property'] | undefined;
	valueDomain: Schemas['ValueDomain'] | undefined;
}

/** What the page of the data element `item` shows, or why it shows none. */
export async function loadElement(fetcher: typeof fetch, release: Release, item: string) {
	const api = new Api(fetcher);
	const common = { release, item, api, asked: api.asked };
	let held: Schemas['DataElementAnswer'];
	try {
		held = await api.read(`/registry/data-elements/${item}?view=full`);
	} catch (error) {
		const reason = error instanceof ProblemError ? error.type : undefined;
		if (reason === '/problems/unknown-registry-item')
			return { kind: 'no element' as const, ...common, exported: (error as ProblemError).version };
		if (reason === '/problems/unknown-state') return { kind: 'no export' as const, ...common };
		throw error;
	}
	const { dataElement: element, license, state } = held;
	const { parts, attribution } = await loadParts(api, release, element);
	const exportedBy = license.attribution;
	return { kind: 'element' as const, ...common, element, parts, attribution, exportedBy, exported: state.version };
}

async function loadParts(api: Api, release: Release, element: DataElement) {
	const checked = `?terminology=${release.terminology}@${release.version}`;
	const read = async <T>(kind: string, reference: Schemas['ItemReference'] | undefined, query = checked) =>
		reference && (await api.read<T>(`/registry/${kind}/${itemOf(reference)}${query}`));
	const [concept, domain] = await Promise.all([
		read<Schemas['DataElementConceptAnswer']>('data-element-concepts', element.dataElementConcept, ''),
		read<Schemas['ValueDomainAnswer']>('value-domains', element.valueDomain)
	]);
	const [objectClass, property] = await Promise.all([
		read<Schemas['ObjectClassAnswer']>('object-classes', concept?.dataElementConcept.objectClass),
		read<Schemas['PropertyAnswer']>('properties', concept?.dataElementConcept.property)
	]);
	const parts: Parts = {
		objectClass: objectClass?.objectClass,
		property: property?.property,
		valueDomain: domain?.valueDomain
	};
	const against = [objectClass, property, domain].find((answer) => answer?.checkedAgainst)?.checkedAgainst;
	return { parts, attribution: against?.license.attribution };
}
