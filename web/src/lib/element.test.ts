import { expect, test } from 'vitest';
import { loadElement, primaryFirst } from './element';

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
		parts: { objectClass: undefined, property: undefined, valueDomain: undefined },
		attribution: undefined
	});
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
