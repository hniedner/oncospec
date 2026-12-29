import { describe, expect, it } from 'vitest';
import { relationWords } from './words';

type Kind = Parameters<typeof relationWords>[0];

const role = (label?: string, mark = 'ordinary'): Kind => ({
	code: 'R900',
	type: 'role',
	mark,
	...(label === undefined ? {} : { label })
});

const association = (label: string, mark = 'ordinary'): Kind => ({ code: 'A900', type: 'association', label, mark });

describe('relationWords', () => {
	it.each([
		['Disease_Has_Finding', 'has finding'],
		['Gene_Product_Malfunction_Associated_With_Disease', 'malfunction associated with disease'],
		['Conceptual_Part_Of', 'conceptual part of']
	])('says the role %s as "%s"', (label, words) => {
		expect(relationWords(role(label))).toEqual({ words });
	});

	it.each([
		'Disease',
		'Gene_Product_Sequence_Variation',
		'Gene_Product',
		'Gene_Mutant',
		'Gene',
		'Allele',
		'Chemical_Or_Drug',
		'Anatomic_Structure',
		'Biological_Process',
		'Chemotherapy_Regimen',
		'Regimen',
		'Procedure',
		'Cytogenetic_Abnormality',
		'Molecular_Abnormality',
		'EO_Disease'
	])('leaves away the leading kind of subject %s of a role, whole', (subject) => {
		expect(relationWords(role(`${subject}_Has_Target`))).toEqual({ words: 'has target' });
	});

	it('shows a role whole that only begins like a kind of subject, not with its whole words', () => {
		expect(relationWords(role('Genetic_Marker_Of'))).toEqual({ words: 'genetic marker of' });
	});

	it('leaves a kind of subject that does not lead the role where it stands', () => {
		expect(relationWords(role('Chromosome_Of_Gene'))).toEqual({ words: 'chromosome of gene' });
	});

	it.each([
		['Concept_In_Subset', 'concept in subset'],
		['Gene_Is_Biomarker_Of', 'gene is biomarker of'],
		['Has_CTCAE_5_Parent', 'has CTCAE 5 parent'],
		['Has_PRO-CTCAE_Parent', 'has PRO-CTCAE parent']
	])('keeps the association %s whole, as "%s"', (label, words) => {
		expect(relationWords(association(label))).toEqual({ words });
	});

	it('says "Excludes" as a tag before the rest of an excluding kind', () => {
		expect(relationWords(role('Disease_Excludes_Finding', 'excluding'))).toEqual({
			tag: 'Excludes',
			words: 'finding'
		});
	});

	it('tags an excluding kind whose label does not say Excludes "Does not hold"', () => {
		expect(relationWords(role('Allele_Absent_From_Location', 'excluding'))).toEqual({
			tag: 'Does not hold',
			words: 'absent from location'
		});
	});

	it('shows the code of a kind without a label', () => {
		expect(relationWords(role())).toEqual({ words: 'R900' });
	});

	it('never lets an excluding kind without a label read as if it held', () => {
		expect(relationWords(role(undefined, 'excluding'))).toEqual({ tag: 'Does not hold', words: 'R900' });
	});
});
