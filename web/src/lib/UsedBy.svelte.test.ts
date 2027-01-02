import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';
import { Api } from './api.svelte';
import { Divided } from './divided.svelte';
import RelationsSection from './RelationsSection.svelte';
import { way } from './way';
import { belowOf, match, use, usesOf } from './uses.support';

const FIRST = '/registry/data-elements?concept=C9&terminology=ncit@26.09d';
const ALL = [
	use(1, ['object class', 'value meaning']),
	use(2, ['value meaning'], { workflowStatus: 'RETIRED ARCHIVED' }),
	{ id: '3', version: '2.1', roles: ['value meaning' as const], primaryRoles: [] },
	...Array.from({ length: 120 }, (_, at) => use(at + 4, ['property']))
];
const problem = (type: string, status: number) => Response.json({ type: `/problems/${type}` }, { status });

/** The section of C9 with `narrower` children, the group of its data elements open; `answer` answers what is asked of
 *  them. */
function section(answer: (path: string) => Response | Promise<Response>, narrower = 0) {
	const asked: string[] = [];
	const fetcher = (path: string) => {
		if (!/^\/(registry|semantic)\//.test(path))
			return Promise.resolve(Response.json({ relationships: [], total: 0, next: null }));
		asked.push(path);
		return Promise.resolve(answer(path));
	};
	render(RelationsSection, {
		release: { terminology: 'ncit', version: '26.09d', current: true },
		concept: { code: 'C9', name: 'Anatomy', stage: 'active' },
		named: 'C9 Anatomy',
		parents: { items: [], total: 0, next: null },
		children: { items: [], total: narrower, next: null },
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
	// The list without the retired: every other status is named, and the data element without one is asked for too.
	if (path === `${FIRST}&workflowStatus=RELEASED&workflowStatus=none`)
		return Response.json({ ...usesOf(ALL, [...ALL.slice(0, 1), ...ALL.slice(2, 4)]), total: 3 });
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

test('where caDSR has retired every data element, hiding them leaves none, with a role or without', async () => {
	const all = [1, 2].map((id) => use(id, ['property'], { workflowStatus: 'RETIRED ARCHIVED' }));
	const asked = section((path) =>
		Response.json(path.includes('&workflowStatus=none') ? { ...usesOf(all, []), total: 0 } : usesOf(all))
	);
	await screen.findByText('Widget 1');

	await fireEvent.click(screen.getByRole('checkbox', { name: 'Hide what caDSR has retired and archived (2)' }));
	await screen.findByText('no data elements');
	expect(rows()).toEqual([]);
	await fireEvent.click(button('Property (2)'));
	await waitFor(() => {
		expect(pressed('Property (2)')).toBe('true');
	});

	expect(rows()).toEqual([]);
	expect(asked).toEqual([FIRST, `${FIRST}&workflowStatus=none`, `${FIRST}&role=property&workflowStatus=none`]);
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

/** A service that answers the first list at once and every other one when the test says. */
function held() {
	const waiting: ((answer: Response) => void)[] = [];
	const asked = section((path) =>
		path === FIRST ? served(path) : new Promise<Response>((resolve) => waiting.push(resolve))
	);
	return { asked, answer: (at: number, answer: Response) => waiting[at]?.(answer) };
}
const pressed = (name: string) => button(name).getAttribute('aria-pressed');
const values = () => Response.json({ ...usesOf(ALL, ALL.slice(0, 3)), total: 3 });
const objects = () => Response.json({ ...usesOf(ALL, ALL.slice(0, 1)), total: 1 });

test('until the list of a choice is there the one before stands, and the focus stays on the pressed button', async () => {
	const { answer } = held();
	await screen.findByText('Widget 1');
	const value = button('Value (3)');
	value.focus();

	await fireEvent.click(value);

	expect(document.activeElement).toBe(value);
	expect(value.isConnected).toBe(true);
	expect(pressed('Value (3)')).toBe('true');
	expect(rows()).toHaveLength(100);
	expect(screen.getByText('Loading the data elements…')).toBeTruthy();

	answer(0, values());
	await waitFor(() => {
		expect(rows()).toHaveLength(3);
	});
	expect(document.activeElement).toBe(value);
	expect(screen.queryByText('Loading the data elements…')).toBeNull();
});

test('a choice that does not come is said in place, can be tried again, and another one can be taken', async () => {
	let away = true;
	section((path) => (away && path !== FIRST ? problem('store-unavailable', 503) : served(path)));
	await screen.findByText('Widget 1');

	await fireEvent.click(button('Value (3)'));

	expect((await screen.findByRole('alert')).textContent).toContain('did not come');
	expect(rows()).toHaveLength(100);
	await fireEvent.click(button('All'));
	await waitFor(() => {
		expect(screen.queryByRole('alert')).toBeNull();
	});
	expect(pressed('All')).toBe('true');

	await fireEvent.click(button('Value (3)'));
	await screen.findByRole('alert');
	away = false;
	await fireEvent.click(button('Try again'));

	await waitFor(() => {
		expect(rows()).toHaveLength(3);
	});
	expect(screen.queryByRole('alert')).toBeNull();
	expect(document.activeElement?.textContent).toBe('Relations');
});

test.each([
	['its rows', values],
	['a problem', () => problem('store-unavailable', 503)]
])('an answer with %s that a newer choice has overtaken is let go', async (_, late) => {
	const { answer } = held();
	await screen.findByText('Widget 1');

	await fireEvent.click(button('Value (3)'));
	await fireEvent.click(button('Object class (1)'));
	answer(1, objects());
	await waitFor(() => {
		expect(rows()).toHaveLength(1);
	});
	answer(0, late());
	await new Promise((resolve) => setTimeout(resolve));

	expect(rows()).toHaveLength(1);
	expect(screen.queryByRole('alert')).toBeNull();
});

test('Back brings the list back with its role, switch and added rows; a link followed begins fresh', async () => {
	const switched = ALL.filter(({ id }) => id !== '2');
	const answer = (path: string) =>
		path.startsWith(`${FIRST}&role=property&workflowStatus=`)
			? Response.json(usesOf(switched, switched.slice(0, 100), '/registry/more'))
			: path === '/registry/more'
				? Response.json(usesOf(switched, switched.slice(100)))
				: served(path);
	const leave = async () => {
		cleanup();
		await new Promise((resolve) => setTimeout(resolve));
	};
	section(answer);
	await screen.findByText('Widget 1');
	await fireEvent.click(button('Property (120)'));
	await fireEvent.click(screen.getByRole('checkbox'));
	await screen.findByRole('button', { name: 'Show 22 more' });
	await fireEvent.click(button('Show 22 more'));
	await waitFor(() => {
		expect(rows()).toHaveLength(122);
	});
	await leave();

	way.back = true;
	const asked = section(answer);
	await screen.findByRole('group', { name: 'Used as' });

	expect(rows()).toHaveLength(122);
	expect(pressed('Property (120)')).toBe('true');
	expect(screen.getByRole<HTMLInputElement>('checkbox').checked).toBe(true);
	expect(asked).toEqual([]);
	await leave();

	way.back = false;
	section(answer);
	await screen.findByText('Widget 1');
	expect(rows()).toHaveLength(100);
	expect(pressed('All')).toBe('true');
	expect(screen.getByRole<HTMLInputElement>('checkbox').checked).toBe(false);
});

test.each([
	[
		63,
		[],
		'63 data elements write the code C9 without saying that it is NCI Thesaurus’s, so they are not listed here.'
	],
	[
		1,
		[use(1, ['property'])],
		'Another 1 data element writes the code C9 without saying that it is NCI Thesaurus’s, so it is not listed here.'
	]
])(
	'data elements that name the code without the label are told (%i), also where none is listed',
	async (number, all, told) => {
		section(() => Response.json({ ...usesOf(all), otherwiseLabelled: number }));

		await waitFor(() => {
			expect(words(document.body)).toContain(told);
		});
		expect(screen.queryAllByRole('table')).toHaveLength(all.length);
		const group = button(`Data elements (${String(all.length)})`);
		expect(group.getAttribute('aria-disabled')).toBeNull();
		await fireEvent.click(button(/^Parents and children/));
		await fireEvent.click(group);
		expect(group.getAttribute('aria-pressed')).toBe('true');
	}
);

test('the last press of "Show more" goes on at the first data element it brought', async () => {
	section(served);
	const more = await screen.findByRole('button', { name: 'Show 23 more' });
	more.focus();

	await fireEvent.click(more);

	await waitFor(() => {
		expect(document.activeElement?.textContent).toBe('Widget 101');
	});
});

test('a next page that the changed export refuses is said to be that', async () => {
	section((path) => (path === '/registry/next' ? problem('invalid-request', 400) : served(path)));

	await fireEvent.click(await screen.findByRole('button', { name: 'Show 23 more' }));

	expect((await screen.findByRole('alert')).textContent).toBe('caDSR’s export has changed since this list was read.');
	expect(button('Load the page again')).toBeTruthy();
});

const BELOW = '/semantic/usage?concept=C9&terminology=ncit@26.09d&includeDescendants=true';
const SWITCH = /^Include narrower concepts/;
const element = (id: number) => ({ id: String(id), version: '1', longName: `Widget ${String(id)}` });
const MORE = {
	...element(2),
	usesTotal: 1230,
	uses: [match('C31', 'Limb', 'property')],
	allUses: '/semantic/usage/2@1'
};
const MATCHED = [
	{
		...element(1),
		workflowStatus: 'RELEASED',
		usesTotal: 4,
		uses: [
			match('C9', 'Anatomy', 'object class'),
			match('C31', 'Limb', 'property'),
			match('C31', 'Limb', 'value meaning', 'arm'),
			match('C32', undefined, 'value meaning', 'leg')
		],
		allUses: null
	},
	MORE
];
const below = (path: string) => {
	if (path === BELOW) return Response.json(belowOf(MATCHED, 1500, '/semantic/next'));
	if (path === '/semantic/next') return Response.json(belowOf([{ ...MORE, ...element(3) }], 1500));
	if (path === '/registry/workflow-statuses')
		return Response.json({
			workflowStatuses: [
				{ value: 'DRAFT NEW', count: 1 },
				{ value: 'RETIRED ARCHIVED', count: 1 }
			]
		});
	return path.startsWith(BELOW) ? Response.json(belowOf(MATCHED.slice(0, 1))) : served(path);
};

test('with narrower concepts each row says which concept matched, as what, and by which value', async () => {
	const asked = section(below, 2);
	const narrower = await screen.findByRole('checkbox', { name: 'Include narrower concepts (1,500)' });
	expect(rows()).toHaveLength(100);

	await fireEvent.click(narrower);

	await waitFor(() => {
		expect(rows()).toEqual([
			'Widget 1 1@1 RELEASED This concept: Object classLimb: Property, Value “arm”C32: Value “leg”',
			'Widget 2 2@1 Limb: Property and 1,229 more uses; the data element’s page lists all its concepts'
		]);
	});
	expect(screen.getAllByRole('link', { name: 'Limb' })[0]?.getAttribute('href')).toBe('/ncit@26.09d/concepts/C31');
	expect(screen.getByText('2 of 1,500 data elements')).toBeTruthy();
	expect(document.body.textContent).toContain('name this concept or one below it.');
	expect(asked).toEqual([FIRST, BELOW]); // the number and the list are one read

	await fireEvent.click(button('Show 100 more'));
	expect(await screen.findByText('Widget 3')).toBeTruthy();
	await fireEvent.click(narrower);
	await waitFor(() => {
		expect(rows()).toHaveLength(100);
	});
	expect(asked).toEqual([FIRST, BELOW, '/semantic/next']);
});

test('with narrower concepts a role and the switch for the retired still narrow the list, without numbers', async () => {
	const asked = section(below, 2);
	await fireEvent.click(await screen.findByRole('checkbox', { name: SWITCH }));
	await screen.findByText('2 of 1,500 data elements');
	const roles = within(screen.getByRole('group', { name: 'Used as' }));
	expect(roles.getAllByRole('button').map(words)).toEqual([
		'All',
		'Object class',
		'Property',
		'Representation',
		'Value'
	]);

	await fireEvent.click(button('Representation'));
	await screen.findByText('1 data element');
	await fireEvent.click(screen.getByRole('checkbox', { name: 'Hide what caDSR has retired and archived' }));
	await waitFor(() => {
		expect(asked.at(-1)).toBe(`${BELOW}&roles=representation&workflowStatus=DRAFT%20NEW&workflowStatus=none`);
	});
});

test('a concept that no data element names itself still opens its list, for those of narrower ones', async () => {
	section((path) => (path === FIRST ? Response.json(usesOf([])) : below(path)), 2);
	const group = await screen.findByRole('button', { name: 'Data elements (0)' });
	expect(group.getAttribute('aria-disabled')).toBeNull();

	await fireEvent.click(await screen.findByRole('checkbox', { name: SWITCH }));

	expect(await screen.findByText('Widget 2')).toBeTruthy();
});

test('where the number does not come the switch stands without one, and the list can be tried again', async () => {
	let away = true;
	section((path) => (away && path === BELOW ? problem('store-unavailable', 503) : below(path)), 2);
	const narrower = await screen.findByRole('checkbox', { name: 'Include narrower concepts' });

	await fireEvent.click(narrower);
	expect((await screen.findByRole('alert')).textContent).toContain('did not come');
	away = false;
	await fireEvent.click(button('Try again'));

	expect(await screen.findByText('2 of 1,500 data elements')).toBeTruthy();
	expect(await screen.findByRole('checkbox', { name: 'Include narrower concepts (1,500)' })).toBeTruthy();
});

test('a concept without narrower ones has no switch for them, and nothing is asked', async () => {
	const asked = section(below);
	await screen.findByText('Widget 1');

	expect(screen.queryByRole('checkbox', { name: SWITCH })).toBeNull();
	expect(asked).toEqual([FIRST]);
});

test('the day told is that of the export the list came from, also where a new one came in between', async () => {
	const later = { ...belowOf(MATCHED), state: { registry: 'cadsr', version: '2026-08-01' } };
	const first = { ...usesOf(ALL), otherwiseLabelled: 7 };
	section((path) => Response.json(path === BELOW ? later : first), 2);
	await screen.findByText(/caDSR export of 2026-07-01/);
	expect(words(document.body)).toContain('7 data elements write');

	await fireEvent.click(await screen.findByRole('checkbox', { name: SWITCH }));

	expect(await screen.findByText(/caDSR export of 2026-08-01/)).toBeTruthy();
	expect(words(document.body)).not.toContain('7 data elements write');
	expect(screen.getByRole('table', { name: 'Data elements that use C9 Anatomy or a narrower concept' })).toBeTruthy();
});
