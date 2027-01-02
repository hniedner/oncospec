import { expect, test } from 'vitest';
import { Api } from './api.svelte';
import { Stated } from './stated.svelte';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const relation = (type: string, kind: string, code: string) => ({
	direction: 'outgoing',
	kind: { code: kind, type },
	concept: { code }
});

test('a role stated twice counts once, before the whole list is there and after', async () => {
	const twice = relation('role', 'R1', 'C9');
	const first = [
		twice,
		twice,
		...Array.from({ length: 98 }, (_, at) => relation('association', 'A1', `C${String(at)}`))
	];
	const pages: Record<string, object> = {
		'/own': { relationships: [relation('association', 'A1', 'C500')], total: 101, next: null }
	};
	const answers = (path: string) => {
		if (path.endsWith('direction=outgoing')) return { relationships: first, total: 101, next: '/own' };
		return pages[path] ?? { relationships: [], kinds: [], total: 0, next: null };
	};
	const stated = new Stated(
		new Api(((path: string) => Promise.resolve(Response.json(answers(path)))) as typeof fetch),
		release,
		'C1'
	);

	await stated.count();
	expect([stated.number('roles'), stated.number('associations')]).toEqual([1, 99]);
	await stated.open('roles');

	expect([stated.number('roles'), stated.number('associations')]).toEqual([1, 99]);
});
