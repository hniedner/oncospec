import { expect, test } from 'vitest';
import { choiceSearch, loadElement, primaryFirst, readChoice, type GroupChoice } from './element';

const release = { terminology: 'ncit', version: '26.09d', current: true };

test('a data element whose record names no parts is shown without them, and none is asked for', async () => {
	const asked: string[] = [];
	const answer = {
		dataElement: { id: '1', version: '1' },
		license: { attribution: 'caDSR' },
		state: { registry: 'cadsr', version: '2026-07-01' }
	};

	const shown = await loadElement(
		(url) => {
			asked.push(url as string);
			return Promise.resolve(Response.json(answer));
		},
		release,
		'1@1'
	);

	expect(shown).toMatchObject({
		kind: 'element',
		exported: '2026-07-01',
		parts: { objectClass: { came: true }, property: { came: true }, valueDomain: { came: true } }
	});
	expect(shown.kind === 'element' && [shown.parts.objectClass.value, shown.credit()]).toEqual([undefined, undefined]);
	expect(asked).toEqual(['/registry/data-elements/1@1?view=full']);
});

test('the primary concept comes first, and those the export does not mark keep their order', () => {
	const concept = (code: string, primary?: boolean) => ({
		system: 'NCI Thesaurus',
		code,
		role: 'property' as const,
		...(primary === undefined ? {} : { primary })
	});

	const order = primaryFirst([concept('C1'), concept('C2', false), concept('C3', true), concept('C4')]);

	expect(order.map(({ code }) => code)).toEqual(['C3', 'C1', 'C2', 'C4']);
	expect(primaryFirst()).toEqual([]);
});

const read = (query: string) => readChoice(new URLSearchParams(query));

test.each<[string, GroupChoice]>([
	['by=object-class', { by: 'object-class' }],
	['by=property&primary=C2991', { by: 'property', primary: 'C2991' }],
	['by=object-class&concepts=C12468%7CC3262', { by: 'object-class', concepts: 'C12468|C3262' }],
	['by=value-domain&in=830002%401.5', { by: 'value-domain', in: '830002@1.5' }],
	['by=object-class&side=same', { by: 'object-class', side: 'same' }],
	['by=property&side=same-primary', { by: 'property', side: 'same-primary' }],
	['by=object-class&side=narrower', { by: 'object-class', side: 'narrower' }],
	['by=property&side=broader', { by: 'property', side: 'broader' }],
	['by=value-domain&side=same-domain', { by: 'value-domain', side: 'same-domain' }],
	['by=value-domain&side=domains', { by: 'value-domain', side: 'domains' }]
])('the address "%s" holds a picture and its choice, and is written for it', (query, picture) => {
	expect(read(query)).toEqual({ picture, unknown: [] });

	const written = choiceSearch({ picture });

	expect(written.startsWith('?')).toBe(true);
	expect(Object.fromEntries(new URLSearchParams(written))).toEqual(Object.fromEntries(new URLSearchParams(query)));
});

test.each<[string, GroupChoice | undefined, string[]]>([
	['by=colour', undefined, ['by']],
	['by=toString', undefined, ['by']],
	['by=colour&primary=C1', undefined, ['by', 'primary']],
	['primary=C1', undefined, ['primary']],
	['concepts=C1', undefined, ['concepts']],
	['in=830002@1', undefined, ['in']],
	['side=narrower', undefined, ['side']],
	['by=object-class&side=sideways', { by: 'object-class' }, ['side']],
	['by=object-class&side=domains', { by: 'object-class' }, ['side']],
	['by=value-domain&side=narrower', { by: 'value-domain' }, ['side']],
	['by=value-domain&primary=C1', { by: 'value-domain' }, ['primary']],
	['by=value-domain&concepts=C1', { by: 'value-domain' }, ['concepts']],
	['by=property&in=830002@1', { by: 'property' }, ['in']],
	['by=value-domain&in=830002', { by: 'value-domain' }, ['in']],
	['by=property&primary=', { by: 'property' }, ['primary']],
	['by=property&primary=C1%7CC2', { by: 'property' }, ['primary']],
	['by=property&concepts=C1%7C%7CC2', { by: 'property' }, ['concepts']],
	['by=object-class&primary=C1&side=broader', { by: 'object-class' }, ['primary', 'side']]
])('the address "%s" is not followed where it says something else, and that is named', (query, picture, unknown) => {
	const found = read(query);

	expect(found.picture).toEqual(picture);
	expect(found.unknown.toSorted()).toEqual(unknown);
});
