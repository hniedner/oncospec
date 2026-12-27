import { expect, test } from 'vitest';
import {
	counted,
	definitionsOf,
	eventText,
	mergesOf,
	semanticTypes,
	sourcesOf,
	statusWords,
	synonymsOf,
	type Event
} from './concept';

const entry = (type: string, value: string) => ({ code: 'P1', type, value });
const sarcoma = { code: 'C14', name: 'Sarcoma', active: true };

test.each([
	['no word of the release', {}, ['In use']],
	['its words', { status: ['Obsolete_Concept' as const] }, ['Obsolete']],
	[
		'each of its words',
		{ status: ['Header_Concept' as const, 'Provisional_Concept' as const] },
		['Header', 'Provisional']
	],
	['a word written the other way round', { status: ['Concept_Pending_Approval' as const] }, ['Pending Approval']],
	['deprecated without a word', { deprecated: true as const }, ['Retired']],
	['deprecated with other words', { deprecated: true as const, status: ['Header_Concept' as const] }, ['Retired']]
])('the standing of a concept with %s', (_case, concept, words) => {
	expect(statusWords(concept)).toEqual(words);
});

test("NCI's definitions stand apart from the others, and each names its sources", () => {
	const own = {
		...entry('DEFINITION', 'A tumor.'),
		axioms: [[{ code: 'P378', type: 'Definition Source', value: 'NCI' }]]
	};
	const other = entry('ALT_DEFINITION', 'A cancer.');

	expect(definitionsOf({ code: 'C15', definitions: [other, own] })).toEqual({ own: [own], others: [other] });
	expect(definitionsOf({ code: 'C15' })).toEqual({ own: [], others: [] });
	expect(sourcesOf(own)).toEqual(['NCI']);
	expect(sourcesOf(other)).toEqual([]);
});

test('a synonym the release repeats for each source is given once, in the order of the alphabet', () => {
	const synonyms = ['tumor', 'Sarcoma', 'ES', 'Sarcoma'].map((value) => entry('FULL_SYN', value));

	expect(synonymsOf({ code: 'C15', synonyms })).toEqual(['ES', 'Sarcoma', 'tumor']);
	expect(synonymsOf({ code: 'C15' })).toEqual([]);
});

test('semantic types are the properties of that name', () => {
	const properties = [entry('Semantic_Type', 'Neoplastic Process'), entry('UMLS_CUI', 'C0553580')];

	expect(semanticTypes({ code: 'C15', properties })).toEqual(['Neoplastic Process']);
	expect(semanticTypes({ code: 'C15' })).toEqual([]);
});

const event = (action: Event['action'], reference?: Event['reference']): Event => ({
	action,
	date: '2026-08-31',
	...(reference && { reference })
});

test("only a merge into another concept replaces a code: not its own row, nor a retire's old superconcept", () => {
	const events = [event('create'), event('merge', { code: 'C21' }), event('merge', sarcoma), event('retire', sarcoma)];

	expect(mergesOf(events, 'C21')).toEqual([{ date: '2026-08-31', into: sarcoma }]);
});

test.each([
	['create', undefined, { text: 'Created' }],
	['retire', sarcoma, { text: 'Retired' }],
	['merge', sarcoma, { text: 'Merged into', into: sarcoma }],
	['merge', { code: 'C21' }, { text: 'Another concept was merged into this one' }],
	['split', sarcoma, { text: 'Split into', into: sarcoma }],
	['split', { code: 'C21' }, { text: 'Split; a part keeps this code' }]
] as const)('a %s row naming %o is told', (action, reference, told) => {
	expect(eventText(event(action, reference), 'C21')).toEqual(told);
});

test.each([
	[0, 'no children'],
	[1, '1 child'],
	[3234, '3,234 children']
])('%i children are written "%s"', (count, text) => {
	expect(counted(count, 'child', 'children')).toBe(text);
});
