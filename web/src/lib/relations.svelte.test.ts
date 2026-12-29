import { expect, test, vi } from 'vitest';
import { Api } from './api.svelte';
import { Relations } from './relations.svelte';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const item = (code: string) => ({ code, edges: [], semanticTypes: [`Type of ${code}`] });
const parents = { items: [item('C1')], total: 1, next: null };
const children = { items: [item('C2')], total: 2, next: '/more' };
const more = { children: [item('C3')], total: 2, next: null };

/** The API, which answers the further page of children, or fails while `away`; `asked` holds what was asked of it. */
function api() {
	const service = { away: false, asked: [] as string[] };
	const read = new Api((path) => {
		service.asked.push(path as string);
		return service.away ? Promise.reject(new Error('away')) : Promise.resolve(Response.json(more));
	});
	return { read, service };
}

test('lists that are whole are shown at once', () => {
	const relations = new Relations(api().read, release, parents, { ...children, next: null });

	expect([relations.reading, relations.rows.length, relations.parents, relations.children]).toEqual([false, 2, 1, 1]);
});

test('the rest is read before any row is shown, each row with the types its page states, and no batch', async () => {
	const { read, service } = api();
	const relations = new Relations(read, release, parents, children);
	expect([relations.reading, relations.rows.length]).toEqual([true, 0]);

	await vi.waitFor(() => {
		expect(relations.reading).toBe(false);
	});

	expect(relations.rows).toMatchObject(['C1', 'C2', 'C3'].map((code) => ({ semanticTypes: [`Type of ${code}`] })));
	expect(service.asked).toEqual(['/more']);
});

test('a page of a list that fails leaves the rows held', async () => {
	const { read, service } = api();
	service.away = true;
	const relations = new Relations(read, release, parents, children);

	await vi.waitFor(() => {
		expect(relations.reading).toBe(false);
	});

	expect([relations.failed, relations.children, relations.rows.length]).toEqual([true, 1, 2]);
});

test('a page that was left is changed by no late answer', async () => {
	const answered = Promise.withResolvers<Response>();
	const relations = new Relations(new Api(() => answered.promise), release, parents, children);
	const late = Response.json(more);

	relations.leave();
	answered.resolve(late);
	await vi.waitFor(() => {
		expect(late.bodyUsed).toBe(true);
	});
	await new Promise((resolve) => setTimeout(resolve));

	expect(relations.rows).toHaveLength(0);
});
