import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';
import { Api } from './api.svelte';
import { Divided } from './divided.svelte';
import { usesOf } from './uses.support';
import RelationsSection from './RelationsSection.svelte';

// The groups of relations beside a concept's parents and children, over a service whose answers a test can change.

const release = { terminology: 'ncit', version: '26.09d', current: true };
const list = '/terminology/ncit@26.09d/concepts/C9/relationships';
const own = `${list}?direction=outgoing`;
const others = `${list}?direction=incoming`;
const KINDS = '/terminology/ncit@26.09d/relationship-kinds';

const held = (code: string, name: string) => ({ code, name, stage: 'active' as const });
const stated = (code: string, concept: object, more = {}) => ({
	kind: { code, type: code.startsWith('R') ? 'role' : 'association' },
	concept,
	...more
});
const UNION = { nesting: [{ operator: 'intersectionOf' }, { operator: 'unionOf' }] };
const page = (relationships: object[], total = relationships.length, next: string | null = null) => ({
	relationships,
	total,
	next
});
const kinds = {
	kinds: [
		{ code: 'R1', type: 'role', label: 'Disease_Has_Finding', mark: 'ordinary' },
		{ code: 'R2', type: 'role', label: 'Disease_Excludes_Finding', mark: 'excluding' }
	]
};

/** An answer that comes when the test lets it. */
function later(answer: object) {
	const { promise, resolve } = Promise.withResolvers<object>();
	return {
		answer: promise,
		come: () => {
			resolve(answer);
		}
	};
}

/** The section of C9 over `answers`, by what is asked. What has no answer fails. */
function section(answers: Record<string, object | Promise<object>>, group?: 'roles' | 'associations' | 'others') {
	const onview = vi.fn();
	const fetcher = vi.fn(async (path: string) => {
		if (path.startsWith('/registry/data-elements?')) return Response.json(usesOf([]));
		const answer = await answers[path];
		if (!answer) throw new Error('away');
		return Response.json(answer);
	});
	const { unmount } = render(RelationsSection, {
		release,
		concept: { code: 'C9', name: 'Anatomy', stage: 'active' },
		named: 'C9 Anatomy',
		parents: { items: [], total: 0, next: null },
		children: { items: [], total: 0, next: null },
		api: new Api(fetcher as unknown as typeof fetch),
		divided: new Divided(),
		view: { group, filter: '', order: '', page: 1, unknown: [] },
		onview
	});
	return {
		onview,
		unmount,
		asked: () => fetcher.mock.calls.flatMap(([path]) => (path.startsWith('/registry/') ? [] : [path]))
	};
}
const rows = () =>
	screen
		.getAllByRole<HTMLTableRowElement>('row')
		.slice(1)
		.map((row) => Array.from(row.cells, (cell) => cell.textContent.replaceAll(/\s+/g, ' ').trim()).join(' '));
const groupNames = () =>
	within(screen.getByRole('group', { name: 'Relations shown' }))
		.getAllByRole('button')
		.map((button) => button.textContent.trim())
		.join(' ');

test('each group tells its number, and one without a relation cannot be opened', async () => {
	const answers = {
		[own]: page([stated('R1', held('C1', 'Pain')), stated('R1', held('C1', 'Pain')), stated('A1', held('C2', 'Set'))]),
		[others]: page([])
	};
	const { onview } = section(answers);

	await waitFor(() => {
		expect(groupNames()).toBe(
			'Parents and children (0) Roles (1) Associations (1) Stated by other concepts (0) Data elements (0)'
		);
	});
	await fireEvent.click(screen.getByRole('button', { name: /Stated by other/ }));

	expect(onview).toHaveBeenLastCalledWith(expect.objectContaining({ group: undefined }));
	expect(screen.queryByRole('table')).toBeNull();
});

test('numbers are told from the first page where it shows them, and left out where it does not', async () => {
	const role = stated('R1', held('C1', 'Pain'));
	const { unmount } = section({
		[own]: page([role, stated('A1', held('C2', 'Set'))], 1500, '/more'),
		[others]: page([role], 33183, '/more')
	});
	await waitFor(() => {
		expect(groupNames()).toBe(
			'Parents and children (0) Roles (1) Associations (1,499) Stated by other concepts (33,183) Data elements (0)'
		);
	});
	unmount();

	section({ [own]: page([role], 1500, '/more') });
	await waitFor(() => {
		expect(groupNames()).toBe('Parents and children (0) Roles Associations Stated by other concepts Data elements (0)');
	});
});

test('roles are told in words; what is excluded, an alternative, no longer active or not held is said', async () => {
	const relations = [
		stated('R1', held('C1', 'Pain'), UNION),
		stated('R1', held('C2', 'Cough'), UNION),
		stated('R1', held('C2', 'Cough')),
		stated('R2', { ...held('C3', 'Fever'), stage: 'retired', deprecated: true }),
		stated('R3', { code: 'C4' }),
		stated('R4', { ...held('C6', 'Ache'), stage: 'obsolete' }),
		stated('R5', { ...held('C7', 'Itch'), stage: 'deprecated' }),
		stated('A1', held('C5', 'Set'))
	];
	const { onview } = section({ [own]: page(relations), [others]: page([]), [KINDS]: kinds });
	await waitFor(() => {
		expect(groupNames()).toContain('Roles (6)');
	});

	await fireEvent.click(screen.getByRole('button', { name: 'Roles (6)' }));

	await waitFor(() => {
		expect(rows()).toEqual([
			'has finding one of several alternatives Pain C1',
			'has finding Cough C2',
			'Excludes finding Fever C3 Retired',
			'R3 C4 not in this release',
			'R4 Ache C6 Obsolete',
			'R5 Itch C7 Deprecated'
		]);
	});
	expect(screen.getAllByTitle('Disease_Has_Finding')).toHaveLength(2);
	await waitFor(() => {
		expect(document.querySelector('[aria-live="polite"]')?.textContent).toMatch(/of 6 rows$/); // for a screen reader
	});
	expect(onview).toHaveBeenLastCalledWith(expect.objectContaining({ group: 'roles' }));
});

test('while a page has not come, a role of a union stays an alternative, unless it is stated by itself', async () => {
	const inMember = (member: number) => ({ direction: 'outgoing', nesting: [{ operator: 'unionOf', member }] });
	const pain = held('C1', 'Pain');
	const cough = stated('R1', held('C2', 'Cough'));
	// Pain stands in both members read; whether it stands in the third as well, the page that did not come says.
	const answers: Record<string, object> = {
		[own]: page([stated('R1', pain, inMember(0)), stated('R1', pain, inMember(1)), cough], 4, '/more'),
		[others]: page([]),
		[KINDS]: kinds
	};
	section(answers, 'roles');
	await waitFor(() => {
		expect(screen.getByRole('alert').textContent).toContain('Not all relations came.');
	});

	expect(rows().toSorted()).toEqual(['has finding Cough C2', 'has finding one of several alternatives Pain C1']);

	answers['/more'] = page([stated('R1', pain, inMember(2))], 4);
	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
	await waitFor(() => {
		expect(rows().toSorted()).toEqual(['has finding Cough C2', 'has finding Pain C1']);
	});
});

test('a group still being read says so, whatever ends beside it, and nothing is asked for twice', async () => {
	const names = later(kinds);
	const more = later(page([stated('R1', held('C2', 'Cough'))], 2));
	const answers = {
		[own]: page([stated('R1', held('C1', 'Pain'))]),
		[others]: page([stated('R1', held('C1', 'Pain'))], 2, '/more'),
		[KINDS]: names.answer,
		'/more': more.answer
	};
	const { asked } = section(answers, 'roles');
	await waitFor(() => {
		expect(asked()).toContain(KINDS);
	});
	await fireEvent.click(screen.getByRole('button', { name: /Stated by other/ }));
	await waitFor(() => {
		expect(asked()).toContain('/more');
	});

	names.come();
	await new Promise((resolve) => setTimeout(resolve));

	expect(document.body.textContent).toContain('Loading the relations…');
	expect(document.body.textContent).not.toContain('Only 1 of 2');
	more.come();
	await waitFor(() => {
		expect(rows()).toEqual(['Pain C1 has finding', 'Cough C2 has finding']);
	});
	expect(asked().toSorted()).toEqual(['/more', KINDS, own, others].toSorted());
});

test('a group opened before the numbers came asks for no page twice and ends with all rows', async () => {
	const first = later(page([stated('R1', held('C1', 'Pain'))], 2, '/more'));
	const answers = {
		[own]: first.answer,
		[others]: page([]),
		[KINDS]: kinds,
		'/more': page([stated('R1', held('C2', 'Cough'))], 2)
	};
	const { asked } = section(answers, 'roles');
	await waitFor(() => {
		expect(asked()).toContain(KINDS); // the table is there, and the first page is still awaited
	});

	first.come();

	await waitFor(() => {
		expect(rows()).toEqual(['has finding Pain C1', 'has finding Cough C2']);
	});
	expect(asked().toSorted()).toEqual(['/more', KINDS, own, others].toSorted());
});

test('the pages of a table are offered only once all of it is read', async () => {
	const many = Array.from({ length: 60 }, (_, at) =>
		stated('R1', held(`C${String(100 + at)}`, `Finding ${String(at)}`))
	);
	const last = later(page([stated('R1', held('C2', 'Cough'))], 61));
	const answers = { [own]: page(many, 61, '/more'), [others]: page([]), [KINDS]: kinds, '/more': last.answer };
	const { asked } = section(answers, 'roles');
	const pager = () => screen.queryByRole('navigation', { name: 'Pages of relations' });
	await waitFor(() => {
		expect(asked()).toContain('/more');
	});
	await new Promise((resolve) => setTimeout(resolve));
	expect(pager()).toBeNull();

	last.come();

	await waitFor(() => {
		expect(pager()).not.toBeNull();
	});
});

test('where no relation came, no number is told, and "Try again" leaves the focus on the heading', async () => {
	const answers: Record<string, object> = { [others]: page([]), [KINDS]: kinds };
	section(answers, 'roles');
	await waitFor(() => {
		expect(screen.getByRole('alert').textContent.trim()).toBe('The relations did not come.');
	});
	expect(document.body.textContent).not.toMatch(/0 of 0|No rows/);
	answers[own] = page([stated('R1', held('C1', 'Pain'))]);

	const again = screen.getByRole('button', { name: 'Try again' });
	again.focus();
	await fireEvent.click(again);

	await waitFor(() => {
		expect(rows()).toEqual(['has finding Pain C1']);
	});
	expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Relations' }));
});

test('a page and the names that did not come are said so, and "Try again" reads only them', async () => {
	const first = stated('R2', held('C1', 'Pain'));
	const answers: Record<string, object> = { [own]: page([]), [others]: page([first], 2, '/more') };
	const { asked } = section(answers, 'others');
	await waitFor(() => {
		expect(screen.getByRole('alert').textContent).toContain('The names of the relations did not come.');
	});
	expect(screen.getByRole('alert').textContent).toContain('Not all relations came.');
	expect(rows()).toEqual(['Pain C1 R2']);
	expect(document.body.textContent).toContain('Only 1 of 2 relations are loaded and searched.');
	answers[KINDS] = kinds;

	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
	await waitFor(() => {
		expect(screen.getByRole('alert').textContent.trim()).toBe('Not all relations came.');
	});
	expect(rows()).toEqual(['Pain C1 Excludes finding']);
	answers['/more'] = page([stated('R1', held('C2', 'Cough'))], 2);
	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

	await waitFor(() => {
		expect(rows()).toEqual(['Pain C1 Excludes finding', 'Cough C2 has finding']);
	});
	expect(screen.queryByRole('alert')).toBeNull();
	expect(asked().filter((path) => path === others)).toHaveLength(1);
});

test('the rows are ordered by one column and filtered by the words of the relation', async () => {
	const relations = [stated('R1', held('C1', 'Pain')), stated('R2', held('C2', 'Cough'))];
	section({ [own]: page(relations), [others]: page([]), [KINDS]: kinds }, 'roles');
	await waitFor(() => {
		expect(rows()).toHaveLength(2);
	});

	await fireEvent.click(screen.getByRole('button', { name: 'Concept' }));
	expect(rows()[0]).toContain('Cough');
	await fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'excludes' } });

	await waitFor(() => {
		expect(rows()).toEqual(['Excludes finding Cough C2']);
	});
});

test('a second column takes the place of the first in the order, also with the Shift key held', async () => {
	const relations = [stated('R2', held('C1', 'Pain')), stated('R1', held('C2', 'Cough'))];
	section({ [own]: page(relations), [others]: page([]), [KINDS]: kinds }, 'roles');
	await waitFor(() => {
		expect(rows()).toHaveLength(2);
	});
	const order = (name: string) => screen.getByRole('columnheader', { name }).getAttribute('aria-sort');

	await fireEvent.click(screen.getByRole('button', { name: 'Concept' }));
	expect(order('Concept')).toBe('ascending');
	await fireEvent.click(screen.getByRole('button', { name: 'Relation' }), { shiftKey: true });

	expect(order('Relation')).toBe('ascending');
	expect(order('Concept')).not.toBe('ascending');
});

test('a move to another concept stops the reading', async () => {
	const role = stated('R1', held('C1', 'Pain'));
	const second = later(page([role], 3, '/3'));
	const { asked, unmount } = section({ [own]: page([role], 3, '/2'), '/2': second.answer }, 'roles');
	await waitFor(() => {
		expect(asked()).toContain('/2');
	});

	unmount();
	second.come();
	await new Promise((resolve) => setTimeout(resolve));

	expect(asked()).not.toContain('/3');
});
