import { expect, test } from 'vitest';
import { Api } from './api.svelte';
import { Related } from './related.svelte';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const page = (id: string) => ({ related: [{ id, version: '1' }], total: 1, next: null });

/** A service whose answers the test gives, one for each request, in the order it likes. */
function answers() {
	const waiting: { url: string; give: (body: object) => void; fail: () => void }[] = [];
	const api = new Api(
		(url) =>
			new Promise((resolve, reject) => {
				waiting.push({
					url: url as string,
					give: (body) => {
						resolve(Response.json(body));
					},
					fail: () => {
						reject(new TypeError('away'));
					}
				});
			})
	);
	return { related: new Related(api, release, '1@1'), waiting };
}

test('a choice that fails after a newer one was answered takes nothing of the newer one away', async () => {
	const { related, waiting } = answers();
	const first = related.choose('&property=broader');
	const second = related.choose('&property=narrower');

	waiting[1]?.give(page('2'));
	await second;
	waiting[0]?.fail();
	await first;

	expect(waiting.map(({ url }) => url.split('&')[1])).toEqual(['property=broader', 'property=narrower']);
	expect(related.failed).toBe(false);
	expect(related.entries.map(({ id }) => id)).toEqual(['2']);
	expect(related.reading).toBe(false);
});

test('a choice answered after a newer one is let go', async () => {
	const { related, waiting } = answers();
	const first = related.choose('&property=broader');
	const second = related.choose('&property=narrower');

	waiting[1]?.give(page('2'));
	await second;
	waiting[0]?.give(page('1'));
	await first;

	expect(related.entries.map(({ id }) => id)).toEqual(['2']);
});

test('further elements that do not come leave those that stand, and can be asked for again', async () => {
	const { related, waiting } = answers();
	const first = related.choose('');
	waiting[0]?.give({ ...page('1'), total: 2, next: '/more' });
	await first;

	const lost = related.more();
	waiting[1]?.fail();
	await lost;

	expect(related.failed).toBe(true);
	expect(related.entries.map(({ id }) => id)).toEqual(['1']);
	expect(related.next).toBe('/more');

	const again = related.more();
	waiting[2]?.give(page('2'));
	await again;

	expect(related.failed).toBe(false);
	expect(related.entries.map(({ id }) => id)).toEqual(['1', '2']);
});
