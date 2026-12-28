import { expect, test, vi } from 'vitest';
import { Api } from './api.svelte';
import { Relations } from './relations.svelte';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const item = (code: string) => ({ code, edges: [] });
const parents = { items: [item('C1')], total: 1, next: null };
const children = { items: [item('C2')], total: 2, next: '/more' };
const more = { children: [item('C3')], total: 2, next: null };
const types = { results: ['C1', 'C2', 'C3'].map((key) => ({ key, outcome: 'not-found' })) };

/** The API, whose further page or batch read fails while `away` names it. */
function api() {
	const away = new Set<string>();
	const read = new Api(async (path) => {
		if (path === '/more') await new Promise((resolve) => setTimeout(resolve, 20)); // after any batch
		const what = path === '/more' ? 'page' : 'batch';
		if (away.has(what)) throw new Error('away');
		return Response.json(what === 'page' ? more : types);
	});
	return { read, away };
}

test('lists that are whole are shown at once', () => {
	const relations = new Relations(api().read, release, parents, { ...children, next: null });

	expect([relations.reading, relations.rows.length, relations.parents, relations.children]).toEqual([false, 2, 1, 1]);
});

test('the rest is read before any row is shown; a page that fails leaves the rows held, until read again', async () => {
	const { read, away } = api();
	away.add('page');
	const relations = new Relations(read, release, parents, children);
	expect([relations.reading, relations.rows.length]).toEqual([true, 0]);

	await vi.waitFor(() => {
		expect(relations.reading).toBe(false);
	});
	expect([relations.failed, relations.children, relations.rows.length]).toEqual([true, 1, 2]);
	away.clear();
	await relations.read(true);

	expect([relations.failed, relations.children, relations.types.has(relations.codes)]).toEqual([false, 2, true]);
});

test('an order by type is given once every row has its type, and only the latest one asked', async () => {
	const relations = new Relations(api().read, release, parents, children);
	const apply = vi.fn();
	const first = { sort: [], offset: 50 };
	const second = { sort: [], offset: 0 };

	await Promise.all([relations.orderByType(first, apply), relations.orderByType(second, apply)]);

	expect(apply.mock.calls).toEqual([[second]]);
	expect(relations.wanted).toBeUndefined();
});

test('an order by type asked for while a failed list is read again waits for its new rows', async () => {
	const { read, away } = api();
	away.add('page');
	const relations = new Relations(read, release, parents, children);
	await vi.waitFor(() => {
		expect(relations.failed).toBe(true);
	});
	away.clear();
	let held = 0;

	void relations.read(false);
	await relations.orderByType({ sort: [], offset: 0 }, () => (held = relations.rows.length));

	expect(held).toBe(3);
	expect(relations.types.has(['C1', 'C2', 'C3'])).toBe(true);
});

test('an order whose types do not come waits, and says no longer that it is loading', async () => {
	const { read, away } = api();
	away.add('batch');
	const relations = new Relations(read, release, parents, children);
	const apply = vi.fn();

	await relations.orderByType({ sort: [], offset: 0 }, apply);

	expect([relations.ordering, relations.wanted !== undefined, apply.mock.calls.length]).toEqual([false, true, 0]);
});

test('a page that was left is changed by no late answer', async () => {
	const relations = new Relations(api().read, release, parents, children);
	const apply = vi.fn();
	const ordering = relations.orderByType({ sort: [], offset: 0 }, apply);

	relations.leave();
	await ordering;

	expect([relations.rows.length, apply.mock.calls.length]).toEqual([0, 0]);
});
