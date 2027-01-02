import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';
import { Api } from './api.svelte';
import { Divided } from './divided.svelte';
import RelationsSection from './RelationsSection.svelte';
import { use, usesOf } from './uses.support';

const FIRST = '/registry/data-elements?concept=C9&terminology=ncit@26.09d';
const ALL = [
	use(1, ['object class', 'value meaning']),
	use(2, ['value meaning'], { workflowStatus: 'RETIRED ARCHIVED' }),
	{ id: '3', version: '2.1', roles: ['value meaning' as const] },
	...Array.from({ length: 120 }, (_, at) => use(at + 4, ['property']))
];
const problem = (type: string, status: number) => Response.json({ type: `/problems/${type}` }, { status });

/** The section of C9, with the group of its data elements open; `answer` answers what is asked of them. */
function section(answer: (path: string) => Response) {
	const asked: string[] = [];
	const fetcher = (path: string) => {
		if (!path.startsWith('/registry/'))
			return Promise.resolve(Response.json({ relationships: [], total: 0, next: null }));
		asked.push(path);
		return Promise.resolve(answer(path));
	};
	render(RelationsSection, {
		release: { terminology: 'ncit', version: '26.09d', current: true },
		concept: { code: 'C9', name: 'Anatomy' },
		named: 'C9 Anatomy',
		parents: { items: [], total: 0, next: null },
		children: { items: [], total: 0, next: null },
		api: new Api(fetcher as unknown as typeof fetch),
		divided: new Divided(),
		view: { group: 'data-elements', filter: '', order: '', page: 1, unknown: [] },
		onview: vi.fn()
	});
	return asked;
}
const words = (element: Element) => element.textContent.replace(/\s+/g, ' ').trim();
const rows = () =>
	screen
		.getAllByRole<HTMLTableRowElement>('row')
		.slice(1)
		.map((row) => Array.from(row.cells, words).filter(Boolean).join(' '));
const button = (name: string | RegExp) => screen.getByRole('button', { name });
const served = (path: string) => {
	if (path === '/registry/next') return Response.json(usesOf(ALL, ALL.slice(100)));
	if (path === `${FIRST}&role=value%20meaning`) return Response.json({ ...usesOf(ALL, ALL.slice(0, 3)), total: 3 });
	if (path === `${FIRST}&retired=exclude`) return Response.json(usesOf([...ALL.slice(0, 1), ...ALL.slice(2, 4)]));
	return Response.json(usesOf(ALL, ALL.slice(0, 100), '/registry/next'));
};

test('the data elements that use the concept are links, with their statuses and roles, 100 at first', async () => {
	const asked = section(served);

	await waitFor(() => {
		expect(rows()).toHaveLength(100);
	});
	expect(rows().slice(0, 3)).toEqual([
		'Widget 1 1@1 RELEASED Qualified Object class, Value',
		'Widget 2 2@1 RETIRED ARCHIVED Qualified Value',
		'3@2.1 Value'
	]);
	expect(screen.getByRole('link', { name: 'Widget 1' }).getAttribute('href')).toBe('/ncit@26.09d/data-elements/1@1');
	expect(words(button(/^Data elements/))).toBe('Data elements (123)');
	expect(document.body.textContent).toContain('caDSR export of 2026-07-01');
	expect(screen.getByText('100 of 123 data elements')).toBeTruthy();
	expect(asked).toEqual([FIRST]);

	await fireEvent.click(button('Show 23 more'));

	await waitFor(() => {
		expect(rows()).toHaveLength(123);
	});
	expect(screen.queryByRole('button', { name: /^Show/ })).toBeNull();
});

test('a role narrows the list, a role that none has does not; what caDSR has retired can be hidden', async () => {
	const asked = section(served);
	await screen.findByText('Widget 1');
	const roles = within(screen.getByRole('group', { name: 'Used as' }));
	expect(roles.getAllByRole('button').map(words)).toEqual([
		'All',
		'Object class (1)',
		'Property (120)',
		'Representation (0)',
		'Value (3)'
	]);

	await fireEvent.click(roles.getByRole('button', { name: 'Representation (0)' }));
	expect(asked).toHaveLength(1);
	await fireEvent.click(roles.getByRole('button', { name: 'Value (3)' }));
	await waitFor(() => {
		expect(rows()).toHaveLength(3);
	});
	expect(button('Value (3)').getAttribute('aria-pressed')).toBe('true');

	await fireEvent.click(button('All'));
	await fireEvent.click(await screen.findByRole('checkbox', { name: 'Hide what caDSR has retired and archived (1)' }));

	await waitFor(() => {
		expect(rows().map((row) => row.split(' RELEASED')[0])).toEqual(['Widget 1 1@1', '3@2.1 Value', 'Widget 4 4@1']);
	});
	expect(words(button(/^Data elements/))).toBe('Data elements (123)'); // the button counts all
});

test('without a loaded export the part says so; where the service fails it can be tried again', async () => {
	section(() => problem('unknown-state', 404));
	expect(await screen.findByText(/^No export of caDSR is loaded/)).toBeTruthy();
	document.body.replaceChildren();

	let away = true;
	section((path) => (away ? problem('store-unavailable', 503) : served(path)));
	expect(await screen.findByText('The data elements did not come.')).toBeTruthy();
	expect(words(button(/^Data elements/))).toBe('Data elements (not counted)');
	away = false;
	await fireEvent.click(button('Try again'));
	expect(await screen.findByText('Widget 1')).toBeTruthy();
	expect(words(button(/^Data elements/))).toBe('Data elements (123)');
	expect(document.activeElement?.textContent).toBe('Relations');
});
