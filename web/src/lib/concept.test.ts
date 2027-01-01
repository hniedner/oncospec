import { expect, test } from 'vitest';
import {
	counted,
	definitionsOf,
	eventText,
	sourcesOf,
	standing,
	statusWords,
	successorsOf,
	synonymsOf,
	typeWords,
	type Concept,
	type Event
} from './concept';

const entry = (type: string, value: string) => ({ code: 'P1', type, value });
const sarcoma = { code: 'C14', name: 'Sarcoma', stage: 'active' as const };

const header = 'Header, not for coding';

test.each([
	['no word of the release', { stage: 'active' as const }, ['Active']],
	['the status Deprecated', { stage: 'deprecated' as const, status: ['Deprecated_Concept' as const] }, ['Deprecated']],
	['the status Obsolete', { stage: 'obsolete' as const, status: ['Obsolete_Concept' as const] }, ['Obsolete']],
	['the mark deprecated', { stage: 'retired' as const, deprecated: true as const }, ['Retired']],
	['a header', { stage: 'active' as const, status: ['Header_Concept' as const] }, ['Active', header]],
	[
		'a provisional header',
		{ stage: 'active' as const, status: ['Header_Concept' as const, 'Provisional_Concept' as const] },
		['Active', header, 'Provisional']
	],
	[
		'an approval pending',
		{ stage: 'active' as const, status: ['Concept_Pending_Approval' as const] },
		['Active', 'Pending Approval']
	],
	[
		'an obsolete header',
		{ stage: 'obsolete' as const, status: ['Obsolete_Concept' as const, 'Header_Concept' as const] },
		['Obsolete', header]
	],
	[
		'a retired header',
		{ stage: 'retired' as const, deprecated: true as const, status: ['Header_Concept' as const] },
		['Retired', header]
	]
])(
	'the stage of a concept with %s is its first word, and a second mark follows',
	(_case, concept: Pick<Concept, 'stage' | 'status' | 'deprecated'>, words) => {
		expect(statusWords(concept)).toEqual(words);
	}
);

test("NCI's definitions stand apart from the others, and each names its sources", () => {
	const own = {
		...entry('DEFINITION', 'A tumor.'),
		axioms: [[{ code: 'P378', type: 'Definition Source', value: 'NCI' }]]
	};
	const other = entry('ALT_DEFINITION', 'A cancer.');

	expect(definitionsOf({ code: 'C15', stage: 'active', definitions: [other, own] })).toEqual({
		own: [own],
		others: [other]
	});
	expect(definitionsOf({ code: 'C15', stage: 'active' })).toEqual({ own: [], others: [] });
	expect(sourcesOf(own)).toEqual(['NCI']);
	expect(sourcesOf(other)).toEqual([]);
});

test('a synonym the release repeats for each source is given once, in the order of the alphabet', () => {
	const synonyms = ['tumor', 'Sarcoma', 'ES', 'Sarcoma'].map((value) => entry('FULL_SYN', value));

	expect(synonymsOf({ code: 'C15', stage: 'active', synonyms })).toEqual(['ES', 'Sarcoma', 'tumor']);
	expect(synonymsOf({ code: 'C15', stage: 'active' })).toEqual([]);
});

test('the semantic types of a list are told once each, "none" only of a concept the release holds', () => {
	const word = 'Neoplastic Process';

	expect(typeWords({ stage: 'active' as const, semanticTypes: [word, 'Finding', word] })).toBe(
		'Neoplastic Process, Finding'
	);
	expect(typeWords({ stage: 'retired' as const })).toBe('none');
	expect(typeWords({})).toBe('not in this release');
});

const event = (action: Event['action'], reference?: Event['reference']): Event => ({
	action,
	date: '2026-08-31',
	...(reference && { reference })
});

test("merges and splits into others replace a code: not its own row, nor a retire's old superconcept", () => {
	const events = [
		event('create'),
		event('merge', { code: 'C21' }),
		event('merge', sarcoma),
		event('split', sarcoma),
		event('retire', sarcoma)
	];

	expect(successorsOf(events, 'C21')).toEqual([
		{ date: '2026-08-31', how: 'merged into', into: sarcoma },
		{ date: '2026-08-31', how: 'split into', into: sarcoma }
	]);
});

test.each([
	[{ stage: 'active' as const }, 'which is active'],
	[{ stage: 'retired' as const, deprecated: true as const, status: ['Retired_Concept' as const] }, 'which is retired'],
	[{ stage: 'active' as const, status: ['Obsolete_Concept' as const] }, 'which the release has marked Obsolete'],
	[
		{ stage: 'active' as const, status: ['Header_Concept' as const, 'Provisional_Concept' as const] },
		'which the release has marked Header and Provisional'
	],
	[{}, 'which this release does not hold']
])('a concept that is %o is one %s', (concept, told) => {
	expect(standing({ code: 'C14', ...concept })).toBe(told);
});

test.each([
	['create', undefined, { text: 'Created' }],
	['retire', sarcoma, { text: 'Retired' }],
	['merge', sarcoma, { text: 'Merged into', into: sarcoma }],
	['merge', { code: 'C21' }, { text: 'Another concept was merged into this one' }],
	['split', sarcoma, { text: 'Split into', into: sarcoma }],
	['split', { code: 'C21' }, { text: 'Split; a part keeps this code' }],
	['merge', undefined, { text: 'Merged' }],
	['split', undefined, { text: 'Split' }]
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
