import { expect, test } from 'vitest';
import { mapsOf } from './maps';

// Every term and code is invented.
const axiom = (terminology: string, code: string, version?: string, relation = 'Has Synonym', termType = 'PT') => [
	{ code: 'P393', type: 'Relationship_to_Target', value: relation },
	{ code: 'P394', type: 'Target_Term_Type', value: termType },
	{ code: 'P395', type: 'Target_Code', value: code },
	{ code: 'P396', type: 'Target_Terminology', value: terminology },
	...(version ? [{ code: 'P397', type: 'Target_Terminology_Version', value: version }] : [])
];
const entry = (value: string, ...axioms: ReturnType<typeof axiom>[]) => ({
	code: 'P375',
	type: 'Maps_To',
	value,
	axioms
});

test('one value of GDC in several fields is one entry, and another relation is another', () => {
	const { gdc } = mapsOf({
		properties: [
			entry('Widget', axiom('GDC', 'site'), axiom('GDC', 'origin'), axiom('GDC', 'site')),
			entry('Widget, NOS', axiom('GDC', 'site', undefined, 'Related To')),
			entry('Widget', axiom('GDC', 'biopsy'), axiom('GDC', 'site', undefined, 'Related To'))
		]
	});

	expect(gdc).toEqual([
		{ value: 'Widget', relation: 'Has Synonym', fields: ['site', 'origin', 'biopsy'] },
		{ value: 'Widget, NOS', relation: 'Related To', fields: ['site'] },
		{ value: 'Widget', relation: 'Related To', fields: ['site'] }
	]);
});

test('of ICD-O-3 the codes of version 3.2 are kept, those of 3.1 and other terminologies are counted', () => {
	const maps = mapsOf({
		properties: [
			entry('Widgetoma', axiom('ICDO3', '0000/1', '3.1'), axiom('ICDO3', '0000/2', '3.2', 'Related To', 'SY')),
			entry('Widget', axiom('MedDRA', '1', '28.0'), axiom('ICD10CM', 'X0', '2017')),
			{ code: 'P90', type: 'FULL_SYN', value: 'Widget', axioms: [axiom('GDC', 'site')] },
			{ code: 'P375', type: 'Maps_To', value: 'without a qualifier' }
		]
	});

	expect(maps).toEqual({
		gdc: [],
		icdo: [{ code: '0000/2', term: 'Widgetoma', relation: 'Related To', termType: 'SY' }],
		earlier: 1,
		others: 2
	});
	expect(mapsOf({})).toEqual({ gdc: [], icdo: [], earlier: 0, others: 0 });
});
