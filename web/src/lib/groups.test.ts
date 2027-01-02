// The groups of related data elements on a data element's page (#173). Every name and code is invented.
//
// What `./groups` offers, and `./element` for the types:
//   type Component = 'object-class' | 'property' | 'value-domain'
//   type GroupChoice = { by: Component; primary?: string; concepts?: string; in?: string; side?: Side }   (element.ts)
//     Side = 'same' | 'same-primary' | 'narrower' | 'broader' | 'same-domain' | 'domains'; concepts joined by "|"
//   interface Entry { place: 'middle' | 'above' | 'below' | 'left' | 'right' | 'around'; name: string; count?: number;
//     note?: string; choice?: GroupChoice; leads?: string[] }   (leads: the codes of the concepts whose pages it links)
//   entriesOf(groups, parts: Parts, by): Entry[]                  the picture, each place in the read's order
//   headingOf(groups, by): string
//   remainderOf(groups, by): string                               the sentence below
//   emptyOf(groups, parts, by): string | undefined                why there is no picture
//   chosenSaid(groups, parts, choice: GroupChoice): string        what follows "n of m shown: "
//   groupFilters(choice: GroupChoice): string                     "&…" for the list, "" for a picture without a press
import { expect, test } from 'vitest';
import type { components } from './api-types';
import type { GroupChoice, Parts, StructuredConcept } from './element';
import { chosenSaid, emptyOf, entriesOf, freeEntries, groupFilters, headingOf, remainderOf } from './groups';

type Schemas = components['schemas'];
type Groups = Schemas['RelatedElementGroups'];
type Component = Schemas['ComponentGroups'];
type Domains = Schemas['DomainGroups'];

const left = (groups = 0, elements = 0) => ({ groups, elements });
const component = (changed: Partial<Component> = {}): Component => ({
	sameConcepts: 0,
	broader: { groups: [], more: left() },
	narrower: { groups: [], more: left() },
	samePrimary: { groups: [], more: left() },
	otherwise: 0,
	...changed
});
const domains = (changed: Partial<Domains> = {}): Domains => ({
	groups: [],
	more: left(),
	sameValueDomain: 0,
	otherwise: 0,
	...changed
});
const answer = (changed: Partial<Groups> = {}): Groups => ({
	state: { registry: 'cadsr', version: '2026-07-01' },
	license: { stated: false, attribution: 'caDSR', lookedAt: 'https://example.invalid/', lookedOn: '2026-12-29' },
	own: { rule: 'related data elements', version: '1', note: 'Worked out by OncoSpec.' },
	noHierarchy: 'none is loaded',
	dataElement: { id: '1', version: '1' },
	total: 0,
	objectClass: component(),
	property: component(),
	valueDomain: domains(),
	...changed
});

const concept = (code: string, name?: string, primary = false): StructuredConcept => ({
	system: 'NCI Thesaurus',
	code,
	role: 'object class',
	primary,
	check: { stage: 'active' },
	...(name === undefined ? {} : { name })
});
const partsOf = (concepts: StructuredConcept[], domain: Partial<Schemas['ValueDomain']> = {}): Parts => ({
	objectClass: { id: '10', version: '1', concepts },
	property: { id: '20', version: '1', concepts: [concept('C50', 'Grade', true)] },
	valueDomain: {
		id: '830001',
		version: '1',
		longName: 'Colour List',
		type: 'Enumerated',
		valueCount: 7,
		conceptualDomain: { id: '840', version: '1', longName: 'Colours' },
		...domain
	}
});
// The qualifier first, as the export may order them.
const parts = partsOf([
	concept('C12468', 'Lung'),
	concept('C3262', 'Neoplasm', true),
	concept('C28', 'Stage'),
	{ system: 'MedDRA', code: '10000001', role: 'object class', name: 'Foreign' }
]);
const lungNeoplasm = partsOf([concept('C12468', 'Lung'), concept('C3262', 'Neoplasm', true), concept('C28', 'Stage')]);

const neoplasm = { code: 'C3262', name: 'Neoplasm' };
const lung = { code: 'C12468', name: 'Lung' };
const clinical = { code: 'C25', name: 'Clinical' };
const hierarchy = (code: string, name: string | undefined, count: number) => ({
	concept: { code, ...(name === undefined ? {} : { name }) },
	steps: 1,
	count
});

/** Every place of the object class filled; the numbers add up to the total. */
const full = answer({
	total: 407,
	objectClass: component({
		sameConcepts: 100,
		broader: {
			groups: [hierarchy('C2991', 'Disease or Disorder', 39), hierarchy('C7057', undefined, 10)],
			more: left(1, 2)
		},
		narrower: { groups: [hierarchy('C2926', 'Lung Carcinoma', 50)], more: left(34, 121) },
		samePrimary: {
			groups: [
				{ concepts: [lung, neoplasm], count: 60 },
				{ concepts: [lung, clinical, neoplasm], count: 20 },
				{ concepts: [neoplasm], count: 3 }
			],
			more: left()
		},
		otherwise: 2
	})
});
const at = (place: string, groups = full, shown = parts) =>
	entriesOf(groups, shown, 'object-class').filter((entry) => entry.place === place);
const told = (place: string, groups = full) => at(place, groups).map(({ name, count }) => [name, count]);

test('broader concepts stand above and narrower ones below, in the order of the read, each with its number', () => {
	expect(told('above')).toEqual([
		['Disease or Disorder', 39],
		['C7057', 10],
		['and 1 more', 2]
	]);
	expect(told('below')).toEqual([
		['Lung Carcinoma', 50],
		['and 34 more', 121]
	]);
});

test('the same concepts stand left and the same primary concept right, told by what differs', () => {
	expect(told('left')).toEqual([['Same concepts', 100]]);
	expect(told('right')).toEqual([
		['with Lung', 60],
		['with Lung and Clinical', 20],
		['Neoplasm alone', 3]
	]);
});

test.each([
	['all have names', lungNeoplasm, 'Neoplasm with Lung and Stage'],
	['one concept', partsOf([concept('C3262', 'Neoplasm', true)]), 'Neoplasm'],
	['one without a name', partsOf([concept('C12468'), concept('C3262', 'Neoplasm', true)]), 'Neoplasm with C12468']
])('the middle names the primary concept and then the others (%s)', (_, shown, name) => {
	const middle = at('middle', full, shown);

	expect(middle.map((entry) => [entry.name, entry.count, entry.choice])).toEqual([[name, undefined, undefined]]);
});

test('a concept that the element names twice stands in the middle once', () => {
	const twice = partsOf([concept('C12468', 'Lung'), concept('C3262', 'Neoplasm', true), concept('C3262', 'Neoplasm')]);

	expect(at('middle', full, twice)).toMatchObject([{ name: 'Neoplasm with Lung', leads: ['C3262', 'C12468'] }]);
});

test('concepts of one name are told apart by their codes, which stand first and are never cut', () => {
	const second = (code: string) => ({ concepts: [{ code, name: 'Second' }, neoplasm], count: 1 });
	const groups = answer({
		total: 4,
		objectClass: component({
			narrower: { groups: [hierarchy('C1', 'Tumour', 1), hierarchy('C2', 'Tumour', 1)], more: left() },
			samePrimary: { groups: [second('C25666'), second('C42535')], more: left() }
		})
	});

	expect(told('right', groups)).toEqual([
		['with C25666 Second', 1],
		['with C42535 Second', 1]
	]);
	expect(told('below', groups)).toEqual([
		['C1 Tumour', 1],
		['C2 Tumour', 1]
	]);
});

test('a concept of a group without a name is told by its code', () => {
	const groups = answer({
		total: 1,
		objectClass: component({
			samePrimary: { groups: [{ concepts: [{ code: 'C12468' }, { code: 'C3262' }], count: 1 }], more: left() }
		})
	});

	expect(told('right', groups)).toEqual([['with C12468', 1]]);
});

test('a side with nothing has nothing', () => {
	const groups = answer({ total: 4, objectClass: component({ sameConcepts: 4 }) });

	expect(entriesOf(groups, parts, 'object-class').map(({ place }) => place)).toEqual(['middle', 'left']);
});

test('a press on a group sets its choice, and "and n more" that of its whole side', () => {
	const by = 'object-class';

	expect(at('above').map(({ choice }) => choice)).toEqual([
		{ by, primary: 'C2991' },
		{ by, primary: 'C7057' },
		{ by, side: 'broader' }
	]);
	expect(at('below').map(({ choice }) => choice)).toEqual([
		{ by, primary: 'C2926' },
		{ by, side: 'narrower' }
	]);
	expect(at('left').map(({ choice }) => choice)).toEqual([{ by, side: 'same' }]);
	expect(at('right').map(({ choice }) => choice)).toEqual([
		{ by, concepts: 'C12468|C3262' },
		{ by, concepts: 'C12468|C25|C3262' },
		{ by, concepts: 'C3262' }
	]);
});

test('the groups left out with the same primary concept are one entry on the right', () => {
	const groups = answer({
		total: 9,
		property: component({ samePrimary: { groups: [], more: left(2, 9) } })
	});

	const found = entriesOf(groups, parts, 'property').filter(({ place }) => place === 'right');

	expect(found.map(({ name, count, choice }) => [name, count, choice])).toEqual([
		['and 2 more', 9, { by: 'property', side: 'same-primary' }]
	]);
});

test('a group of one concept leads to its page, and the middle to those of its NCIt concepts', () => {
	const leads = (place: string) => at(place).map((entry) => entry.leads ?? []);

	expect(leads('middle')).toEqual([['C3262', 'C12468', 'C28']]);
	expect(leads('above')).toEqual([['C2991'], ['C7057'], []]);
	expect(leads('below')).toEqual([['C2926'], []]);
	expect(leads('right')).toEqual([[], [], ['C3262']]);
	expect(leads('left')).toEqual([[]]);
});

test('the primary concept alone leads to no page where the release does not hold it', () => {
	const foreign = { ...concept('C0392680', undefined, true), check: { stage: 'absent' as const } };
	const groups = answer({
		total: 1,
		objectClass: component({ samePrimary: { groups: [{ concepts: [{ code: 'C0392680' }], count: 1 }], more: left() } })
	});

	expect(at('right', groups, partsOf([foreign]))).toMatchObject([{ name: 'C0392680 alone', leads: [] }]);
});

const domainGroup = (
	id: string,
	longName: string | undefined,
	count: number,
	changed: Partial<Domains['groups'][number]> = {}
): Domains['groups'][number] => ({
	valueDomain: { id, version: '1', ...(longName === undefined ? {} : { longName }) },
	word: 'part-of-meanings',
	meanings: { common: 5, together: 7 },
	count,
	...changed
});
const lists = answer({
	total: 293,
	valueDomain: domains({
		groups: [
			domainGroup('830002', 'Shade List', 4),
			domainGroup('830003', 'Tint List', 1, { word: 'some-in-common', meanings: { common: 1, together: 9 } })
		],
		more: left(1, 1),
		sameValueDomain: 1,
		otherwise: 286
	})
});
const domainEntries = (groups = lists, shown = parts) => entriesOf(groups, shown, 'value-domain');

test('the domain stands in the middle with the number of its values, below its conceptual domain', () => {
	const [middle] = domainEntries().filter(({ place }) => place === 'middle');
	const above = domainEntries().filter(({ place }) => place === 'above');

	expect(middle?.name).toBe('Colour List');
	expect(middle?.note).toContain('7 values');
	expect(middle?.choice).toBeUndefined();
	expect(above.map(({ name, count, choice }) => [name, count, choice])).toEqual([['Colours', undefined, undefined]]);
});

test('a domain of one value is said to have 1 value', () => {
	const [middle] = domainEntries(lists, partsOf([], { valueCount: 1 })).filter(({ place }) => place === 'middle');

	expect(middle?.note).toContain('1 value');
	expect(middle?.note).not.toContain('1 values');
});

test('the domains around it have their number, their word and what of the meanings is shared', () => {
	const around = domainEntries().filter(({ place, choice }) => place === 'around' && choice?.in !== undefined);

	expect(around.map(({ name, count, choice }) => [name, count, choice])).toEqual([
		['Shade List', 4, { by: 'value-domain', in: '830002@1' }],
		['Tint List', 1, { by: 'value-domain', in: '830003@1' }]
	]);
	expect(around.map(({ note }) => note)).toEqual(['part of these meanings: 5 of 7', 'some in common: 1 of 9']);
});

test('a word without shares, as between free entries, is told without numbers of meanings', () => {
	const group = domainGroup('830002', 'Shade List', 4, { word: 'same-kind-of-entry' });
	delete group.meanings;

	const entries = domainEntries(answer({ total: 4, valueDomain: domains({ groups: [group] }) }));

	const note = entries.find(({ name }) => name === 'Shade List')?.note;
	expect(note).toContain('same kind of entry');
	expect(note).not.toMatch(/\d of \d/);
});

test('the elements with the same value domain and the domains left out each have an entry', () => {
	const found = (name: string) => domainEntries().find((entry) => entry.name === name);

	expect(found('Same value domain')).toMatchObject({
		count: 1,
		choice: { by: 'value-domain', side: 'same-domain' }
	});
	expect(found('and 1 more')).toMatchObject({ count: 1, choice: { by: 'value-domain', side: 'domains' } });
});

test('with nobody of the same value domain and none left out, neither has an entry', () => {
	const groups = answer({ total: 4, valueDomain: domains({ groups: [domainGroup('830002', 'Shade List', 4)] }) });

	const names = domainEntries(groups).map(({ name }) => name);

	expect(names).toEqual(expect.arrayContaining(['Colour List', 'Colours', 'Shade List']));
	expect(names).toHaveLength(3);
});

test('value domains of one name are told apart by id and version, which stand first and are never cut', () => {
	const groups = answer({
		total: 4,
		valueDomain: domains({
			groups: [
				domainGroup('830002', 'Shade List', 1),
				domainGroup('830003', 'Shade List', 1),
				domainGroup('830004', 'Colour List', 1),
				domainGroup('830005', 'Tint List', 1)
			]
		})
	});

	const names = domainEntries(groups)
		.filter(({ place }) => place === 'around' || place === 'middle')
		.map(({ name }) => name);

	expect(names).toEqual([
		'830001@1 Colour List',
		'830002@1 Shade List',
		'830003@1 Shade List',
		'830004@1 Colour List',
		'Tint List'
	]);
});

test('a value domain without a name is told by id and version', () => {
	const groups = answer({ total: 1, valueDomain: domains({ groups: [domainGroup('830002', undefined, 1)] }) });

	expect(domainEntries(groups).map(({ name }) => name)).toContain('830002@1');
});

test.each([
	['object-class' as const, full],
	['value-domain' as const, lists]
])('the numbers of all groups of %s and the rest add up to the total', (by, groups) => {
	const shown = entriesOf(groups, parts, by).reduce((sum, { count = 0 }) => sum + count, 0);
	const rest = by === 'value-domain' ? groups.valueDomain.otherwise : groups.objectClass.otherwise;

	expect(shown + rest).toBe(groups.total);
});

test.each([
	['object-class' as const, 407, '407 related data elements, grouped by object class'],
	['property' as const, 1, '1 related data element, grouped by property'],
	['value-domain' as const, 1234, '1,234 related data elements, grouped by value domain']
])('the heading of %s with %i', (by, total, heading) => {
	expect(headingOf(answer({ total }), by)).toBe(heading);
});

const of = (total: number, otherwise: number, by: 'object-class' | 'property' | 'value-domain') =>
	remainderOf(
		answer({
			total,
			objectClass: component({ otherwise }),
			property: component({ otherwise }),
			valueDomain: domains({ otherwise })
		}),
		by
	);

test.each([
	[
		'object-class' as const,
		407,
		2,
		'405 of the 407 related data elements are in the groups shown here; 2 have an unrelated object class.'
	],
	[
		'object-class' as const,
		5,
		4,
		'1 of the 5 related data elements is in the groups shown here; 4 have an unrelated object class.'
	],
	[
		'property' as const,
		5,
		1,
		'4 of the 5 related data elements are in the groups shown here; 1 has an unrelated property.'
	],
	['object-class' as const, 407, 0, 'All 407 related data elements are in the groups shown here.'],
	[
		'value-domain' as const,
		293,
		286,
		'7 of the 293 related data elements are in the groups shown here. For 286, the value domain is not related, or only alike in its words.'
	],
	[
		'value-domain' as const,
		2,
		1,
		'1 of the 2 related data elements is in the groups shown here. For 1, the value domain is not related, or only alike in its words.'
	],
	['value-domain' as const, 7, 0, 'All 7 related data elements are in the groups shown here.']
])('of %s: %i in all, %i in no group', (by, total, otherwise, sentence) => {
	expect(of(total, otherwise, by)).toBe(sentence);
});

test('the one related element there is, in a group, is told in the singular', () => {
	expect(of(1, 0, 'property')).toMatch(/1 related data element is in the groups shown here\.$/);
});

test('those behind "and n more" count as shown', () => {
	expect(remainderOf(full, 'object-class')).toBe(
		'405 of the 407 related data elements are in the groups shown here; 2 have an unrelated object class.'
	);
});

const nothing = answer({
	total: 3,
	objectClass: component({ otherwise: 3 }),
	property: component({ otherwise: 3 }),
	valueDomain: domains({ otherwise: 3 })
});

test.each([
	['object-class' as const, 'No related data element shares a concept of the object class.'],
	['property' as const, 'No related data element shares a concept of the property.'],
	['value-domain' as const, 'No related data element has a value domain with something in common.']
])('every place of %s is empty', (by, sentence) => {
	expect(emptyOf(nothing, parts, by)).toBe(sentence);
});

const free = partsOf([], { type: 'Non-enumerated', valueCount: 0 });
const entered = (total: number, sameValueDomain: number, otherwise: number) => ({
	...answer({ valueDomain: domains({ sameValueDomain, otherwise }) }),
	total
});

test.each([
	[
		entered(1470, 3, 1113),
		'Of the 1,470 related data elements, 3 have the same value domain, 354 have another with the same kind of entry, and 1,113 have one that is not related.',
		[
			['Same value domain', 3, '&valueDomain=same-value-domain'],
			['Same kind of entry', 354, expect.stringContaining('%2Csame-kind-of-entry%2C')]
		]
	],
	[
		entered(2, 1, 1),
		'Of the 2 related data elements, 1 has the same value domain and 1 has one that is not related.',
		[['Same value domain', 1, '&valueDomain=same-value-domain']]
	],
	[entered(1, 0, 1), 'Of the 1 related data element, 1 has one that is not related.', []]
])('a free entry gets no picture for the value domain, and the read is told in full', (groups, said, pressed) => {
	expect(emptyOf(groups, free, 'value-domain')).toBe(
		`The value domain is a free entry, so there is no picture. ${said}`
	);
	expect(
		freeEntries(groups, free, 'value-domain').map(({ name, count, choice }) => [
			name,
			count,
			choice && groupFilters(choice)
		])
	).toEqual(pressed);
});

test.each([
	['HL7 FHIR Terminology|C213710', "The value domain's values are those of HL7 FHIR Terminology"],
	[undefined, "The value domain's values are kept elsewhere"]
])('a domain by reference (%s) gets no picture and is not called a free entry', (referenceTerminology, said) => {
	const kept = partsOf([], {
		type: 'Enumerated by Reference',
		valueCount: 0,
		...(referenceTerminology && { referenceTerminology })
	});

	expect(emptyOf(entered(1, 0, 1), kept, 'value-domain')).toBe(
		`${said}, so there is no picture. Of the 1 related data element, 1 has one that is not related.`
	);
});

test('a domain of no stated type and without values is not called a free entry', () => {
	const untyped = partsOf([], { valueCount: 0 });
	delete untyped.valueDomain?.type;

	expect(emptyOf(entered(1, 0, 1), untyped, 'value-domain')).toContain(
		'The value domain has no values in the export, so there is no picture.'
	);
});

test('only a free entry has such groups to press', () => {
	expect(freeEntries(entered(5, 2, 1), parts, 'value-domain')).toEqual([]);
	expect(freeEntries(entered(5, 2, 1), free, 'property')).toEqual([]);
});

test.each([
	['a list without values', 'value-domain' as const, lists, partsOf([], { valueCount: 0 })],
	['groups', 'object-class' as const, full, parts],
	[
		'only the same value domain',
		'value-domain' as const,
		answer({ valueDomain: domains({ sameValueDomain: 1 }) }),
		parts
	],
	[
		'only groups that are left out',
		'property' as const,
		answer({ property: component({ narrower: { groups: [], more: left(1, 1) } }) }),
		parts
	]
])('there is a picture with %s', (_, by, groups, shown) => {
	expect(emptyOf(groups, shown, by)).toBeUndefined();
});

const by = 'object-class' as const;

test.each([
	[{ by, primary: 'C2991' }, 'object class Disease or Disorder, broader'],
	[{ by, side: 'narrower' as const }, 'object class narrower'],
	[{ by, side: 'broader' as const }, 'object class broader']
])('%o', (choice, said) => {
	expect(chosenSaid(full, parts, choice)).toBe(said);
});

test.each([
	[{ by, primary: 'C2926' }, ['object class', 'Lung Carcinoma', 'narrower']],
	[{ by, primary: 'C7057' }, ['object class', 'C7057', 'broader']],
	[{ by, side: 'same' as const }, ['object class', 'same concepts']],
	[{ by, side: 'same-primary' as const }, ['object class', 'same primary']],
	[{ by, concepts: 'C12468|C25|C3262' }, ['object class', 'with Lung and Clinical']],
	[{ by, concepts: 'C3262' }, ['object class', 'Neoplasm alone']],
	// From a copied link: no group of the picture.
	[{ by, primary: 'C999' }, ['object class', 'C999']]
])('%o', (choice, words) => {
	const said = chosenSaid(full, parts, choice);

	for (const word of words) expect(said).toContain(word);
});

test.each([
	[{ by: 'value-domain' as const, in: '830002@1' }, ['value domain', 'Shade List']],
	[{ by: 'value-domain' as const, side: 'same-domain' as const }, ['same value domain']],
	[{ by: 'value-domain' as const, side: 'domains' as const }, ['value domain']]
])('%o', (choice, words) => {
	const said = chosenSaid(lists, parts, choice);

	for (const word of words) expect(said).toContain(word);
});

/** The filters as the service reads them, several words of one in order. */
const asked = (choice: GroupChoice) => {
	const written = groupFilters(choice);
	expect(written).toMatch(/^(&.*)?$/);
	return Object.fromEntries(
		[...new URLSearchParams(written)].map(([name, value]) => [name, value.split(',').sort().join(',')])
	);
};

test.each<[GroupChoice, Record<string, string>]>([
	[{ by: 'object-class' }, {}],
	[
		{ by: 'object-class', primary: 'C2991' },
		{ component: 'object-class', primary: 'C2991' }
	],
	// A code of another terminology holds what an address gives a meaning.
	[
		{ by: 'property', primary: 'A&B #1+2' },
		{ component: 'property', primary: 'A&B #1+2' }
	],
	[
		{ by: 'property', concepts: 'C12468|C3262' },
		{ component: 'property', concepts: 'C12468|C3262' }
	],
	[
		{ by: 'value-domain', in: '830002@1.5' },
		{ component: 'value-domain', domain: '830002@1.5' }
	],
	[{ by: 'object-class', side: 'same' }, { objectClass: 'same-concepts' }],
	[{ by: 'property', side: 'same-primary' }, { property: 'same-primary-concept' }],
	[{ by: 'object-class', side: 'narrower' }, { objectClass: 'narrower' }],
	[{ by: 'property', side: 'broader' }, { property: 'broader' }],
	[{ by: 'value-domain', side: 'same-domain' }, { valueDomain: 'same-value-domain' }],
	[
		{ by: 'value-domain', side: 'domains' },
		{
			valueDomain: 'all-meanings-and-more,half-or-more,part-of-meanings,same-kind-of-entry,same-meanings,some-in-common'
		}
	]
])('the list is asked for %o as %o', (choice, filters) => {
	expect(asked(choice)).toEqual(filters);
});

test('an element without a component, or with a conceptual domain without a name, has the groups all the same', () => {
	const none: Parts = { objectClass: undefined, property: undefined, valueDomain: undefined };

	expect(entriesOf(full, none, 'object-class').map(({ place }) => place)).not.toContain('middle');
	expect(entriesOf(lists, none, 'value-domain').map(({ place }) => place)).toEqual([
		'around',
		'around',
		'around',
		'around'
	]);
	expect(emptyOf(nothing, none, 'value-domain')).toBe(
		'No related data element has a value domain with something in common.'
	);
	const unnamed = partsOf([], { conceptualDomain: { id: '840', version: '1' } });
	expect(domainEntries(lists, unnamed).find(({ place }) => place === 'above')?.name).toBe('840@1');
});

test('a choice is told by its codes until the groups are there', () => {
	expect(chosenSaid(undefined, parts, { by, primary: 'C2991' })).toBe('object class C2991');
	expect(chosenSaid(undefined, parts, { by, concepts: 'C1|C2' })).toBe('object class C1, C2');
	expect(chosenSaid(undefined, parts, { by: 'value-domain', in: '830002@1' })).toBe('value domain 830002@1');
});
