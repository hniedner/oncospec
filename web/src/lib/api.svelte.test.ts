import { expect, test } from 'vitest';
import { Api, ProblemError, unless } from './api.svelte';

const answering = (body: string, status = 200) => new Api(() => Promise.resolve(new Response(body, { status })));

test('an answer is read, and what was asked is remembered in order', async () => {
	const api = answering('{"total":1}');

	expect(await api.read('/a')).toEqual({ total: 1 });
	await api.read('/b');

	expect(api.asked).toEqual(['/a', '/b']);
});

test("the API's problem is told by its type and detail", async () => {
	const problem = { type: '/problems/unknown-concept', title: 'Unknown concept', status: 404, detail: 'no C9' };

	await expect(answering(JSON.stringify(problem), 404).read('/a')).rejects.toMatchObject({
		type: '/problems/unknown-concept',
		message: 'no C9'
	});
});

test.each([
	['an error that is no problem', answering('<html>', 502), '/a: HTTP 502'],
	['an answer cut off on its way', answering('{"total":'), '/a: no answer'],
	['no answer at all', new Api(() => Promise.reject(new TypeError('refused'))), 'refused']
])('%s has no type', async (_case, api, message) => {
	const failure = await api.read('/a').catch((error: unknown) => error);

	expect(failure).toBeInstanceOf(ProblemError);
	expect((failure as ProblemError).type).toBeUndefined();
	expect((failure as ProblemError).message).toContain(message);
});

test.each([
	[undefined, true],
	['/problems/store-unavailable', true],
	['/problems/unreadable-layout', false]
])('a problem of type %s may pass: %s', (type, passing) => {
	expect(new ProblemError('x', type).passing).toBe(passing);
});

test('only the named problem is taken for nothing', async () => {
	const absent = new ProblemError('gone', '/problems/unknown-concept');

	expect(await unless('/problems/unknown-concept', Promise.reject<number>(absent))).toBeUndefined();
	expect(await unless('/problems/unknown-concept', Promise.resolve(1))).toBe(1);
	await expect(unless('/problems/unknown-state', Promise.reject(absent))).rejects.toBe(absent);
	await expect(unless('/problems/unknown-state', Promise.reject(new Error('other')))).rejects.toThrow('other');
});
