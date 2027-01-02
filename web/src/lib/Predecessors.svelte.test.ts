// The line "Took the place of" on a concept's page. Every name and code is invented.
import { render, screen, waitFor } from '@testing-library/svelte';
import { expect, test } from 'vitest';
import { Api } from './api.svelte';
import Predecessors from './Predecessors.svelte';
import { Uses } from './uses.svelte';
import { use, usesOf } from './uses.support';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const merged = (code: string, date = '2006-02-24', more: object = {}) => ({
	code,
	action: 'merge' as const,
	date,
	...more
});
const RETIRED = merged('C5', '2006-02-24', { name: 'Old Care', stage: 'retired' });
const page = (total: number) => Response.json({ ...usesOf([use(1, ['property'])]), total });

/** The line of `predecessors`; `answer` answers what is asked of the data elements of a code. */
function line(
	predecessors: ReturnType<typeof merged>[] | undefined,
	answer: (code: string) => Response | Promise<Response> = () => page(0)
) {
	const asked: string[] = [];
	const fetcher = (path: string) => {
		const code = /concept=(C\d+)/.exec(path)?.[1] ?? '';
		asked.push(code);
		return Promise.resolve(answer(code));
	};
	const api = new Api(fetcher as unknown as typeof fetch);
	const { container } = render(Predecessors, {
		release,
		predecessors,
		usesOf: (code: string) => new Uses(api, release, code)
	});
	const told = () => container.textContent.replace(/\s+/g, ' ').trim();
	return { asked, told };
}
const link = (name: string | RegExp) => screen.getByRole('link', { name }).getAttribute('href');

test('each code the concept took the place of is named once, with its mark and a link to it', () => {
	const { told } = line([merged('C7', '2001-01-01'), RETIRED, merged('C7', '2009-09-09')]);

	expect(told()).toBe('Took the place of: C7, not in this release; Old Care C5 Retired');
	expect(link('Old Care')).toBe('/ncit@26.09d/concepts/C5');
	expect(link('C7')).toBe('/ncit@26.09d/concepts/C7');
});

test.each([
	[500, '500 data elements still use it'],
	[1, '1 data element still uses it']
])('where data elements still use it, their number (%i) leads to the list of them', async (total, words) => {
	const { asked } = line([RETIRED], () => page(total));

	await waitFor(() => {
		expect(link(words)).toBe('/ncit@26.09d/concepts/C5?group=data-elements');
	});
	expect(asked).toEqual(['C5']);
});

test.each([
	['none uses it', () => page(0)],
	['no export is loaded', () => Response.json({ type: '/problems/unknown-state' }, { status: 404 })],
	['the count fails', () => Response.json({ type: '/problems/store-unavailable' }, { status: 503 })],
	['the count is still on its way', () => Promise.race<Response>([])]
])('the line stands without a number where %s', async (_, answer) => {
	const { asked, told } = line([RETIRED], answer);

	await waitFor(() => {
		expect(asked).toEqual(['C5']);
	});
	await new Promise((done) => setTimeout(done, 0));
	expect(told()).toBe('Took the place of: Old Care C5 Retired');
});

test.each([
	[5, 5],
	[6, 0]
])('of %i predecessors, %i are asked for their data elements', async (number, counted) => {
	const { asked } = line(Array.from({ length: number }, (_, at) => merged(`C${String(at + 10)}`)));

	await new Promise((done) => setTimeout(done, 0));
	expect(asked).toHaveLength(counted);
});

test.each([
	['there is none', []],
	['the history did not come', undefined]
])('nothing is said where %s', (_, predecessors) => {
	const { asked, told } = line(predecessors);

	expect(told()).toBe('');
	expect(asked).toEqual([]);
});
