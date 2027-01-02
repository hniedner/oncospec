// The stub answers of the data element's tests (data-element.svelte.test.ts), in the shapes of spec/openapi.yaml.
// Every name and code is invented.
import type { components } from '#lib/api-types.ts';

type Schemas = components['schemas'];
export type Related = Schemas['RelatedElement'];
export type ComponentWord = Schemas['ComponentWord'];
export type DomainWord = Schemas['DomainWord'];
type Count = Schemas['RelatedElementCounts']['counts'][number];

export const ITEM = '700001@1';
export const ELEMENT = `/registry/data-elements/${ITEM}`;

export const state = { registry: 'cadsr', version: '2026-07-01' };
export const EXPORT = 'caDSR public export of 2026-07-01, National Cancer Institute';
export const license = {
	stated: false as const,
	attribution: EXPORT,
	lookedAt: 'https://example.invalid/download',
	lookedOn: '2026-12-29'
};
const ncit = {
	spdx: 'CC-BY-4.0',
	url: 'https://creativecommons.org/licenses/by/4.0/',
	attribution: 'NCIt',
	statedBy: 'https://example.invalid/terms'
};
const release = { terminology: 'ncit', version: '26.09d', license: ncit };
const checked = { state, license, checkedAgainst: { ...release, note: 'A code alone is checked.' } };

export const element: Schemas['DataElement'] = {
	id: '700001',
	version: '1',
	longName: 'Widget Colour Category',
	definition: 'The colour a widget is filed under.',
	workflowStatus: 'RELEASED',
	registrationStatus: 'Qualified',
	context: { name: 'DEMO' },
	dataElementConcept: { id: '800001', version: '1', longName: 'Widget Colour' },
	valueDomain: { id: '830001', version: '1', longName: 'Colour List' },
	referenceDocuments: [
		{ type: 'Alternate Question Text', text: 'Which shade?' },
		{ type: 'Preferred Question Text', text: 'What colour is the widget?' }
	]
};

export const dataElementConcept: Schemas['DataElementConcept'] = {
	id: '800001',
	version: '1',
	longName: 'Widget Colour',
	objectClass: { id: '810001', version: '1', longName: 'Painted Widget' },
	property: { id: '820001', version: '1', longName: 'Outer Colour' }
};

export type Concept = Schemas['StructuredConcept'];
/** A concept of NCIt as a component holds it, checked against the release. */
export const concept = (
	role: Concept['role'],
	code: string,
	name: string,
	stage: 'active' | 'retired' | 'absent' = 'active',
	primary = false
): Concept => ({ system: 'NCI Thesaurus', code, role, name, primary, check: { stage } });

export const objectClass: Schemas['ObjectClass'] = {
	id: '810001',
	version: '1',
	longName: 'Painted Widget',
	// The qualifier first, as the export may order them.
	concepts: [
		concept('object class', 'C1002', 'Painted'),
		concept('object class', 'C1001', 'Widget', 'active', true),
		concept('object class', 'C1003', 'Bygone Widget', 'retired'),
		concept('object class', 'C1004', 'Vanished Widget', 'absent'),
		{ system: 'MedDRA', code: '10000001', role: 'object class', name: 'Foreign Widget', primary: false }
	]
};
export const property: Schemas['Property'] = {
	id: '820001',
	version: '1',
	longName: 'Outer Colour',
	concepts: [concept('property', 'C2001', 'Colour', 'active', true)]
};
export const valueDomain: Schemas['ValueDomain'] = {
	id: '830001',
	version: '1',
	longName: 'Colour List',
	type: 'Enumerated',
	datatype: 'CHARACTER',
	valueCount: 23,
	representation: {
		id: '840001',
		version: '1',
		longName: 'Category',
		concepts: [concept('representation', 'C3001', 'Category', 'active', true)]
	}
};

export const objectClassAnswer: Schemas['ObjectClassAnswer'] = { ...checked, objectClass };
export const propertyAnswer: Schemas['PropertyAnswer'] = { ...checked, property };
export const valueDomainAnswer: Schemas['ValueDomainAnswer'] = { ...checked, valueDomain };
export const elementAnswer: Schemas['DataElementAnswer'] = { state, license, dataElement: element };
export const conceptAnswer: Schemas['DataElementConceptAnswer'] = { state, license, dataElementConcept };

const meaning = (code: string, stage: 'active' | 'retired' | 'obsolete' | 'absent', after?: string) => ({
	system: 'NCI Thesaurus',
	code,
	role: 'value meaning' as const,
	check: {
		stage,
		...(stage !== 'absent' && { name: `Name of ${code}` }),
		...(stage === 'retired' && {
			replacements: after
				? [
						{
							code: after,
							name: 'Modern Shade',
							stage: 'retired' as const,
							action: 'merge' as const,
							date: '2020-01-31'
						}
					]
				: []
		})
	}
});
const value = (id: number, text: string, concepts?: Schemas['MeaningConcept'][]): Schemas['PermissibleValue'] => ({
	value: text,
	meaning: { id: String(id), version: '1', name: `Meaning of ${text}`, ...(concepts && { concepts }) }
});
/** 23 values: more than the 20 that the page shows at first. */
export const VALUES: Schemas['PermissibleValue'][] = [
	value(1, 'red', [meaning('C4001', 'active'), meaning('C4002', 'retired', 'C4003')]),
	value(2, 'mauve', [meaning('C4004', 'obsolete'), meaning('C4005', 'retired'), meaning('C4006', 'absent')]),
	{ ...value(3, 'foreign', [{ system: 'MedDRA', code: '10000002', role: 'value meaning' }]), endDate: '2009-05-31' },
	value(4, 'plain'),
	...Array.from({ length: 19 }, (_, at) => value(at + 5, `shade ${String(at + 5)}`, [meaning('C4001', 'active')]))
];
export const valuesAnswer: Schemas['PermissibleValuesPage'] = {
	...checked,
	valueDomain: { id: '830001', version: '1', longName: 'Colour List' },
	total: VALUES.length,
	values: VALUES,
	next: null,
	nextCursor: null
};

/** An element of the list: two lists, object class and property of the same concepts, unless changed. */
export const related = (id: string, longName: string, changed: Partial<Related> = {}): Related => ({
	id,
	version: '1',
	longName,
	workflowStatus: 'RELEASED',
	registrationStatus: 'Qualified',
	objectClass: { word: 'same-concepts', longName: 'Painted Widget' },
	property: { word: 'same-concepts', longName: 'Outer Colour' },
	valueDomain: {
		id: `9${id}`,
		version: '1',
		word: 'part-of-meanings',
		type: 'Enumerated',
		valueCount: 5,
		meanings: { common: 5, together: 7 },
		written: { common: 0, together: 12 }
	},
	...changed
});

export const domain = (word: DomainWord, changed: Partial<Related['valueDomain']> = {}): Related['valueDomain'] => ({
	...related('1', 'x').valueDomain,
	word,
	...changed
});
export const freeDomain = (word: DomainWord, datatype?: string, unit?: string): Related['valueDomain'] => ({
	id: '900',
	version: '1',
	word,
	type: 'Non-enumerated',
	valueCount: 0,
	...(datatype === undefined ? {} : { datatype }),
	...(unit === undefined ? {} : { unitOfMeasure: unit })
});

const count = (objectClass: ComponentWord, property: ComponentWord, valueDomain: DomainWord, count: number): Count => ({
	objectClass,
	property,
	valueDomain,
	count
});

// The grid of these counts, object class by property:
//   same x same                 15, of which 10 alike (1 + 2 + 3 + 4); 14 differ only in the value domain
//   same primary x broader       3, of which 2 alike
//   narrower x not related       1, of which 1 alike
//   not related x same           7 (5 of them without a primary concept), none alike
export const COUNTS: Count[] = [
	count('same-concepts', 'same-concepts', 'same-value-domain', 1),
	count('same-concepts', 'same-concepts', 'same-meanings', 2),
	count('same-concepts', 'same-concepts', 'part-of-meanings', 3),
	count('same-concepts', 'same-concepts', 'some-in-common', 4),
	count('same-concepts', 'same-concepts', 'same-words', 1),
	count('same-concepts', 'same-concepts', 'not-related', 4),
	count('same-primary-concept', 'broader', 'half-or-more', 2),
	count('same-primary-concept', 'broader', 'not-related', 1),
	count('no-primary-concept', 'same-concepts', 'not-related', 5),
	count('not-related', 'same-concepts', 'same-words', 2),
	count('narrower', 'not-related', 'same-kind-of-entry', 1)
];

/** One element for some of the counted combinations. */
export const ROWS: Related[] = [
	related('700101', 'Widget Colour Type', { ties: ['same-data-element-concept'] }),
	related('700102', 'Widget Tint Code', {
		objectClass: { word: 'same-primary-concept', longName: 'Widget' },
		property: { word: 'broader', longName: 'Appearance', steps: 1 },
		valueDomain: domain('half-or-more')
	}),
	related('700103', 'Gadget Colour Name', {
		objectClass: { word: 'no-primary-concept', longName: 'Gadget' },
		valueDomain: domain('not-related')
	}),
	related('700104', 'Gizmo Hue Text', {
		objectClass: { word: 'not-related', longName: 'Gizmo' },
		valueDomain: domain('same-words')
	}),
	related('700105', 'Small Widget Weight', {
		objectClass: { word: 'narrower', longName: 'Small Widget', steps: 2 },
		property: { word: 'not-related', longName: 'Weight' },
		valueDomain: freeDomain('same-kind-of-entry', 'NUMBER', 'mg')
	})
];

export const own = { rule: 'related data elements', version: '1', note: 'Worked out by OncoSpec.' };
const head = { state, license, own, dataElement: { id: '700001', version: '1', longName: 'Widget Colour Category' } };

export interface List {
	rows: Related[];
	counts: Count[];
	/** Without an NCIt release the answers say why nothing is narrower or broader. */
	noHierarchy?: boolean;
}

const hierarchy = (list: List) =>
	list.noHierarchy ? { noHierarchy: 'no NCIt release is there' } : { hierarchyOf: release };

export const countsAnswer = (list: List): Schemas['RelatedElementCounts'] => ({
	...head,
	...hierarchy(list),
	total: list.counts.reduce((sum, one) => sum + one.count, 0),
	counts: list.counts
});

/** A page of the list as the service filters it: the rows and the total of the words asked for. */
export function relatedAnswer(list: List, asked: URLSearchParams): Schemas['RelatedElementsPage'] {
	const takes = (name: string, word: string) => asked.get(name)?.split(',').includes(word) ?? true;
	const fits = (objectClass: string, property: string, valueDomain: string) =>
		takes('objectClass', objectClass) && takes('property', property) && takes('valueDomain', valueDomain);
	const matching = list.counts.filter((one) => fits(one.objectClass, one.property, one.valueDomain));
	return {
		...head,
		...hierarchy(list),
		total: matching.reduce((sum, one) => sum + one.count, 0),
		related: list.rows.filter((row) => fits(row.objectClass.word, row.property.word, row.valueDomain.word)),
		next: null,
		nextCursor: null
	};
}

const nothingLeft = { groups: 0, elements: 0 };

/** The groups of the 26 counted elements: each component's numbers add up to them. */
export const GROUPS: Schemas['RelatedElementGroups'] = {
	...head,
	hierarchyOf: release,
	total: 26,
	objectClass: {
		sameConcepts: 10,
		broader: {
			groups: [{ concept: { code: 'C900', name: 'Appliance' }, steps: 1, count: 3 }],
			more: { groups: 34, elements: 5 }
		},
		narrower: {
			groups: [{ concept: { code: 'C901', name: 'Miniature Widget' }, steps: 1, count: 2 }],
			more: nothingLeft
		},
		samePrimary: {
			groups: [
				{ concepts: [{ code: 'C1001', name: 'Widget' }], count: 2 },
				{
					concepts: [
						{ code: 'C1001', name: 'Widget' },
						{ code: 'C1005', name: 'Glossy' }
					],
					count: 1
				}
			],
			more: nothingLeft
		},
		otherwise: 3
	},
	property: {
		sameConcepts: 20,
		broader: { groups: [], more: nothingLeft },
		narrower: { groups: [], more: nothingLeft },
		samePrimary: { groups: [], more: nothingLeft },
		otherwise: 6
	},
	valueDomain: {
		groups: [
			{
				valueDomain: { id: '830002', version: '1', longName: 'Shade List' },
				word: 'part-of-meanings',
				meanings: { common: 5, together: 7 },
				count: 4
			}
		],
		more: { groups: 1, elements: 1 },
		sameValueDomain: 2,
		otherwise: 19
	}
};
