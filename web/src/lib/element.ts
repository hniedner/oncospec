import type { components } from './api-types';
import type { Release } from './address';
import { Api, ProblemError } from './api.svelte';
import { Growing } from './growing.svelte';
import { Part } from './part.svelte';

type Schemas = components['schemas'];
export type DataElement = Schemas['DataElement'];
export type StructuredConcept = Schemas['StructuredConcept'];
export type PermissibleValue = Schemas['PermissibleValue'];
/** A concept as a component of a data element or the meaning of a value names it. The latter gives codes alone. */
export type ReferredConcept = Pick<StructuredConcept, 'code' | 'system' | 'check'> &
	Partial<Pick<StructuredConcept, 'name' | 'primary'>>;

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

/** What the related data elements can be grouped by, and the sides of each picture that can be chosen whole. */
export const SIDES = {
	'object-class': ['same', 'same-primary', 'narrower', 'broader'],
	property: ['same', 'same-primary', 'narrower', 'broader'],
	'value-domain': ['same-domain', 'domains']
} as const;
export type Component = keyof typeof SIDES;
export type Side = (typeof SIDES)[Component][number];

/** The picture that is open, and what is chosen in it: at most one of the four. */
export interface GroupChoice {
	by: Component;
	/** The code of a group's one concept, narrower or broader. */
	primary?: string;
	/** The codes of a group with the same primary concept, joined by "|". */
	concepts?: string;
	/** The id and version of a value domain. */
	in?: string;
	side?: Side;
}

/** What the reader has chosen: in the grid a field, a group of value domains, both or nothing; or a picture. */
export interface Choice {
	field?: { objectClass: Nearness; property: Nearness };
	domain?: Sharing;
	picture?: GroupChoice;
}

const has = <K extends string>(groups: Record<K, unknown>, name: string | null): name is K =>
	name !== null && Object.hasOwn(groups, name);

const CODE = '[^|]+';
/** Whether a group's parameter can be meant with this picture. */
const FORMS: Record<'primary' | 'concepts' | 'in' | 'side', (value: string, by: Component) => boolean> = {
	primary: (value, by) => by !== 'value-domain' && new RegExp(`^${CODE}$`).test(value),
	concepts: (value, by) => by !== 'value-domain' && new RegExp(`^${CODE}([|]${CODE})*$`).test(value),
	in: (value, by) => by === 'value-domain' && /^\d+@\d+([.]\d+)?$/.test(value),
	side: (value, by) => (SIDES[by] as readonly string[]).includes(value)
};
const PRESSED = Object.keys(FORMS) as (keyof typeof FORMS)[];

/** The picture an address holds, with the group chosen in it where it names exactly one. */
function readPicture(params: Pick<URLSearchParams, 'get'>): GroupChoice | undefined {
	const by = params.get('by');
	if (!has(SIDES, by)) return undefined;
	const [name, ...more] = PRESSED.filter((one) => params.get(one) !== null);
	const value = name && params.get(name);
	return name && value && !more.length && FORMS[name](value, by) ? { by, [name]: value } : { by };
}

/** The choice an address holds, and the names of the parameters that are not followed. */
export function readChoice(params: Pick<URLSearchParams, 'get' | 'keys'>): Choice & { unknown: string[] } {
	const picture = readPicture(params);
	if (picture) {
		const unknown = [...new Set(params.keys())].filter((name) => !Object.hasOwn(picture, name));
		return { picture, unknown };
	}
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
export function choiceSearch({ field, domain, picture }: Choice): string {
	const params = new URLSearchParams(picture && { ...picture });
	if (field) {
		params.set('class', field.objectClass);
		params.set('property', field.property);
	}
	if (domain) params.set('domain', domain);
	const written = params.toString();
	return written && `?${written}`;
}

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

/** The reads of the parts, each of which came or did not. */
export interface PartsRead {
	objectClass: Part<Schemas['ObjectClassAnswer'] | undefined>;
	property: Part<Schemas['PropertyAnswer'] | undefined>;
	valueDomain: Part<Schemas['ValueDomainAnswer'] | undefined>;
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
	const { parts, credit } = await loadParts(api, release, element);
	const exportedBy = license.attribution;
	return { kind: 'element' as const, ...common, element, parts, credit, exportedBy, exported: state.version };
}

async function loadParts(
	api: Api,
	release: Release,
	element: DataElement
): Promise<{ parts: PartsRead; credit: () => string | undefined }> {
	const checked = `?terminology=${release.terminology}@${release.version}`;
	const read = async <T>(kind: string, reference: Schemas['ItemReference'] | undefined, query = checked) =>
		reference && (await api.read<T>(`/registry/${kind}/${itemOf(reference)}${query}`));
	// The data element concept names the object class and the property: where it did not come, reading either asks again.
	let held: Promise<Schemas['DataElementConceptAnswer'] | undefined> | undefined;
	const concept = () =>
		(held ??= read<Schemas['DataElementConceptAnswer']>('data-element-concepts', element.dataElementConcept, '').catch(
			(error: unknown) => {
				held = undefined;
				throw error;
			}
		));
	const above = concept();
	const domain = Part.of(() => read<Schemas['ValueDomainAnswer']>('value-domains', element.valueDomain));
	const objectClass = Part.of(async () =>
		read<Schemas['ObjectClassAnswer']>('object-classes', (await concept())?.dataElementConcept.objectClass)
	);
	const property = Part.of(async () =>
		read<Schemas['PropertyAnswer']>('properties', (await concept())?.dataElementConcept.property)
	);
	above.catch(() => undefined); // the two parts that wait for it say that it did not come
	const [objects, properties, values] = await Promise.all([objectClass, property, domain]);
	const parts = { objectClass: objects, property: properties, valueDomain: values };
	/** NCIt's attribution, of any part that was checked against it; a part that comes later brings it too. */
	const credit = () =>
		[objects.value, properties.value, values.value].find((answer) => answer?.checkedAgainst)?.checkedAgainst?.license
			.attribution;
	return { parts, credit };
}

/** The first values of a value domain, 20 of them shown; the list grows by the API's pages of 100. */
export async function loadValues(api: Pick<Api, 'read'>, release: Release, domain: Schemas['ItemReference']) {
	const page = async (path: string) => {
		const { values: items, total, next } = await api.read<Schemas['PermissibleValuesPage']>(path);
		return { items, total, next };
	};
	const against = `terminology=${release.terminology}@${release.version}`;
	const first = await page(`/registry/value-domains/${itemOf(domain)}/permissible-values?${against}`);
	return new Growing(first, 20, page);
}
