import { expect, test } from 'vitest';
import { loadConcept } from './page';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const AT = '/terminology/ncit@26.09d/concepts/C15';
const license = { attribution: 'NCIt' };
const pages = { total: 0, next: null };
const HELD = {
	[`${AT}?view=full`]: { license, concept: { code: 'C15' } },
	[`${AT}/history`]: {
		license: { attribution: 'NCIt; history' },
		events: [{ action: 'create', date: '2003-08-12' }],
		predecessors: []
	},
	[`${AT}/paths`]: {
		...pages,
		total: 1,
		paths: [{ codes: ['C15', 'C14', 'C10'] }],
		concepts: [{ code: 'C10', name: 'Disorder' }, { code: 'C15' }]
	},
	[`${AT}/parents`]: { ...pages, parents: [] },
	[`${AT}/children`]: { ...pages, children: [] }
};

/** The API answering from `answers`, a text being the type of a problem. */
function api(answers: Record<string, unknown>) {
	const fetcher = (path: string) => {
		const answer = answers[path];
		const failed = typeof answer === 'string';
		return Promise.resolve(Response.json(failed ? { type: answer } : answer, { status: failed ? 404 : 200 }));
	};
	return fetcher as typeof fetch;
}

test('a concept is read with its history, whose file the attribution names, and each path from the top down', async () => {
	const page = await loadConcept(api(HELD), release, 'C15');

	if (page.kind !== 'concept') throw new Error(page.kind);
	expect(page.credit()).toBe('NCIt; history');
	expect(page.history.value?.events).toHaveLength(1);
	expect(page.paths.value?.shown).toEqual([[{ code: 'C10', name: 'Disorder' }, { code: 'C14' }, { code: 'C15' }]]);
	expect(page.asked).toEqual(Object.keys(HELD));
});

test('the concept and its history are asked for together, and the lists once it is known that there is one', async () => {
	const asked: string[] = [];
	const { promise: waits, resolve: answer } = Promise.withResolvers<undefined>();
	const held = api(HELD) as (path: string) => Promise<Response>;
	const loading = loadConcept(
		(async (path: string) => {
			asked.push(path);
			await waits;
			return held(path);
		}) as typeof fetch,
		release,
		'C15'
	);

	await Promise.resolve();
	expect(asked).toEqual([`${AT}?view=full`, `${AT}/history`]);
	answer(undefined);
	await expect(loading).resolves.toMatchObject({ kind: 'concept' });
});

test("a release without its history file gives the concept, no events and the concept's attribution", async () => {
	const answers = { ...HELD, [`${AT}/history`]: '/problems/history-not-published' };
	const page = await loadConcept(api(answers), release, 'C15');

	expect(page).toMatchObject({ kind: 'concept', history: { came: true, value: { events: undefined } } });
	expect(page.credit()).toBe('NCIt');
});

test('a code only the history knows is absent, with its history', async () => {
	const answers = { ...HELD, [`${AT}?view=full`]: '/problems/unknown-concept' };
	const page = await loadConcept(api(answers), release, 'C15');

	expect(page).toMatchObject({ kind: 'absent', history: { value: { events: [{ action: 'create' }] } } });
	expect(page.asked).toEqual([`${AT}?view=full`, `${AT}/history`]);
});

test('a code nobody knows is absent, without one', async () => {
	const unknown = '/problems/unknown-concept';
	const page = await loadConcept(api({ [`${AT}?view=full`]: unknown, [`${AT}/history`]: unknown }), release, 'C15');

	expect(page).toMatchObject({ kind: 'absent', history: { came: true, value: undefined } });
	expect(page.credit()).toBeUndefined();
});

test('any other problem of the concept is a failure and not an absence', async () => {
	const answers = { ...HELD, [`${AT}?view=full`]: '/problems/store-unavailable' };

	await expect(loadConcept(api(answers), release, 'C15')).rejects.toMatchObject({
		type: '/problems/store-unavailable'
	});
});

test.each(['history', 'paths', 'parents', 'children'] as const)(
	'a problem of the %s costs that part alone',
	async (part) => {
		const answers = { ...HELD, [`${AT}/${part}`]: '/problems/store-unavailable' };
		const page = await loadConcept(api(answers), release, 'C15');

		if (page.kind !== 'concept') throw new Error(page.kind);
		const came = (['history', 'paths', 'parents', 'children'] as const).filter((one) => page[one].came);
		expect(came).toHaveLength(3);
		expect(page[part].came).toBe(false);
	}
);

test('a fault that is no problem of the API is not taken for a part that did not come', async () => {
	const answers = { ...HELD, [`${AT}/paths`]: { concepts: null } };

	await expect(loadConcept(api(answers), release, 'C15')).rejects.toBeInstanceOf(TypeError);
});
