import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';
import { Api } from './api.svelte';
import RelationsSection from './RelationsSection.svelte';

// The groups of relations beside a concept's parents and children, over a service whose answers a test can change.

const release = { terminology: 'ncit', version: '26.09d', current: true };
const list = '/terminology/ncit@26.09d/concepts/C9/relationships';
const own = `${list}?direction=outgoing`;
const others = `${list}?direction=incoming`;
const KINDS = '/terminology/ncit@26.09d/relationship-kinds';

const held = (code: string, name: string) => ({ code, name, active: true });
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

/** The section of C9 over `answers`, by what is asked. What has no answer fails. */
function section(answers: Record<string, object>, group?: 'roles' | 'associations' | 'others') {
	const onview = vi.fn();
	const fetcher = vi.fn((path: string) => {
		const answer = answers[path];
		return answer ? Promise.resolve(Response.json(answer)) : Promise.reject(new Error('away'));
	});
	const { unmount } = render(RelationsSection, {
		release,
		concept: { code: 'C9', name: 'Anatomy' },
		named: 'C9 Anatomy',
		parents: { items: [], total: 0, next: null },
		children: { items: [], total: 0, next: null },
		api: new Api(fetcher as unknown as typeof fetch),
		view: { view: 'side', group, filter: '', order: '', page: 1, unknown: [] },
		onview
	});
	return { onview, unmount, asked: () => fetcher.mock.calls.map(([path]) => path) };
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
		expect(groupNames()).toBe('Parents and children (0) Roles (1) Associations (1) Stated by other concepts (0)');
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
			'Parents and children (0) Roles (1) Associations (1,499) Stated by other concepts (33,183)'
		);
	});
	unmount();

	section({ [own]: page([role], 1500, '/more') });
	await waitFor(() => {
		expect(groupNames()).toBe('Parents and children (0) Roles Associations Stated by other concepts');
	});
});

test('roles are told in words; what is excluded, an alternative, retired or not held is said', async () => {
	const relations = [
		stated('R1', held('C1', 'Pain'), UNION),
		stated('R1', held('C2', 'Cough'), UNION),
		stated('R1', held('C2', 'Cough')),
		stated('R2', { ...held('C3', 'Fever'), deprecated: true }),
		stated('R3', { code: 'C4' }),
		stated('A1', held('C5', 'Set'))
	];
	const { onview } = section({ [own]: page(relations), [others]: page([]), [KINDS]: kinds });
	await waitFor(() => {
		expect(groupNames()).toContain('Roles (4)');
	});

	await fireEvent.click(screen.getByRole('button', { name: 'Roles (4)' }));

	await waitFor(() => {
		expect(rows()).toEqual([
			'has finding one of several alternatives Pain C1',
			'has finding Cough C2',
			'Excludes finding Fever C3 Retired',
			'R3 C4 not in this release'
		]);
	});
	expect(screen.getAllByTitle('Disease_Has_Finding')).toHaveLength(2);
	expect(onview).toHaveBeenLastCalledWith(expect.objectContaining({ group: 'roles' }));
});

test('a page and the names that did not come are said so, and "Try again" reads only them', async () => {
	const first = stated('R2', held('C1', 'Pain'));
	const answers: Record<string, object> = { [own]: page([]), [others]: page([first], 2, '/more') };
	const { asked } = section(answers, 'others');
	await waitFor(() => {
		expect(screen.getByRole('alert').textContent).toContain('The names of the relations did not come.');
	});
	expect(rows()).toEqual(['Pain C1 R2']);
	expect(document.body.textContent).toContain('Only 1 of 2 relations are loaded and searched.');
	answers[KINDS] = kinds;

	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
	await waitFor(() => {
		expect(screen.getByRole('alert').textContent).toContain('Not all relations came.');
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

test('a move to another concept stops the reading', async () => {
	const role = stated('R1', held('C1', 'Pain'));
	const { asked, unmount } = section({ [own]: page([role], 3, '/2'), '/2': page([role], 3, '/3') }, 'roles');
	unmount();
	await new Promise((resolve) => setTimeout(resolve));

	expect(asked()).not.toContain('/2');
});
