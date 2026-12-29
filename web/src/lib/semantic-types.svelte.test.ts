import { expect, test } from 'vitest';
import { ProblemError } from './api.svelte';
import { SemanticTypes } from './semantic-types.svelte';

const codes = (count: number) => Array.from({ length: count }, (_, at) => `C${String(at + 1)}`);

/** An answer that holds the type "Virus" for every code but C2, which it does not hold. */
const answer = (asked: string[]) =>
	Promise.resolve({
		results: asked.map((key) =>
			key === 'C2'
				? { key, outcome: 'not-found' }
				: { key, outcome: 'found', concept: { code: key, properties: [{ type: 'Semantic_Type', value: 'Virus' }] } }
		)
	} as never);

function types(read = answer, wanted = () => true) {
	const batches: string[][] = [];
	const held = new SemanticTypes((asked) => {
		batches.push(asked);
		return read(asked);
	}, wanted);
	return { held, batches };
}

test('types are read in batches of at most 100, each code once', async () => {
	const { held, batches } = types();

	const [first, all] = await Promise.all([held.read(codes(2)), held.read(codes(205))]);

	expect([first, all]).toEqual([true, true]);
	expect(batches.map((batch) => batch.length)).toEqual([2, 100, 100, 3]);
	expect(new Set(batches.flat()).size).toBe(205);
	expect(held.held.get('C1')).toEqual(['Virus']);
	expect(held.held.get('C2')).toEqual([]);
});

test('after a batch that fails, its codes and the rest are not asked again until the failures are forgotten', async () => {
	let away = true;
	const { held, batches } = types((asked) => (away ? Promise.reject(new ProblemError('away')) : answer(asked)));

	expect(await held.read(codes(150))).toBe(false);
	expect(await held.read(codes(150))).toBe(false);
	expect([batches.length, held.failed.size]).toEqual([1, 150]);
	away = false;
	held.forgetFailures();

	expect(await held.read(codes(150))).toBe(true);
	expect(held.has(codes(150))).toBe(true);
});

test('a fault that is no problem of the API is not hidden', async () => {
	const { held } = types(() => Promise.reject(new TypeError('undefined')));

	await expect(held.read(['C1'])).rejects.toThrow(TypeError);
});

test('no further batch is asked once nobody wants the types', async () => {
	let wanted = true;
	const { held, batches } = types(
		(asked) => {
			wanted = false;
			return answer(asked);
		},
		() => wanted
	);

	expect(await held.read(codes(150))).toBe(false);
	expect(batches).toHaveLength(1);
});
