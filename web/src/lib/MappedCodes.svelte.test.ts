import { render, screen } from '@testing-library/svelte';
import { expect, test } from 'vitest';
import MappedCodes from './MappedCodes.svelte';

const qualifiers = (terminology: string, code: string, version: string, termType = 'PT') => [
	{ code: 'P393', type: 'Relationship_to_Target', value: 'Related To' },
	{ code: 'P394', type: 'Target_Term_Type', value: termType },
	{ code: 'P395', type: 'Target_Code', value: code },
	{ code: 'P396', type: 'Target_Terminology', value: terminology },
	{ code: 'P397', type: 'Target_Terminology_Version', value: version }
];
const concept = (...axioms: ReturnType<typeof qualifiers>[]) => ({
	code: 'C1',
	stage: 'active' as const,
	properties: [{ code: 'P375', type: 'Maps_To', value: 'Widget', axioms }]
});
const words = (element: Element | null | undefined) => (element?.textContent ?? '').replace(/\s+/g, ' ').trim();

test('the codes stand with their terminology, field, relation and kind of term; what is left out is counted', () => {
	const fields = Array.from({ length: 10 }, (_, at) => qualifiers('GDC', `field_${String(at)}`, ''));
	render(MappedCodes, {
		concept: concept(
			...fields,
			qualifiers('ICDO3', '0000/2', '3.2', 'SY'),
			qualifiers('ICDO3', '0000/2', '3.2'),
			qualifiers('ICDO3', '0000/1', '3.1')
		)
	});

	expect(words(screen.getByRole('heading', { level: 2, hidden: true }))).toBe(
		'Mapped codes: 1 GDC value, 1 code of ICD-O-3.2'
	);
	const [gdc, icdo, again] = screen.getAllByRole('listitem', { hidden: true }).map(words);
	expect(gdc).toBe(
		'Widget Related To, fields field_0, field_1, field_2, field_3, field_4, field_5, field_6, field_7 ' +
			'2 more fields field_8, field_9'
	);
	expect(icdo).toBe('0000/2 Widget Related To, SY');
	expect(again).toBe('0000/2 Widget Related To, PT'); // another term of the same code, which counts once
	expect(words(document.body)).toContain('does not say that the code means the same');
	expect(words(document.body)).toContain('Not shown: 1 entry of the earlier ICD-O-3.1.');
});

test('where no code is only related, nothing is said of that', () => {
	const same = qualifiers('GDC', 'site', '').map((one) =>
		one.code === 'P393' ? { ...one, value: 'Has Synonym' } : one
	);
	render(MappedCodes, { concept: concept(same) });

	expect(words(document.body)).toContain('As the release itself maps the concept.');
	expect(words(document.body)).not.toContain('Related To');
});

test('a concept that the release maps to nothing has no such part', () => {
	render(MappedCodes, { concept: { code: 'C1', stage: 'active' } });

	expect(screen.queryByRole('region')).toBeNull();
});
