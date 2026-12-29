import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { beforeAll, expect, test, vi } from 'vitest';
import { Api } from './api.svelte';
import { Growing, type ListPage } from './growing.svelte';
import HierarchyTree from './HierarchyTree.svelte';
import type { Path } from './page';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const top = { code: 'C1', name: 'Top', childCount: 200 };
const own = { code: 'C999', name: 'Own', childCount: 0 };
/** The `at`th path: from the top through a concept of its own. */
const path = (at: number): Path => [top, { code: `C${String(at + 2)}`, name: `Way ${String(at)}`, childCount: 1 }, own];

function show(
	total: number,
	shown = 3,
	pageAt?: () => Promise<ListPage<Path>>,
	fetcher: typeof fetch = () => Promise.reject(new Error('away'))
) {
	const items = Array.from({ length: pageAt ? shown : total }, (_, at) => path(at));
	const paths = new Growing(
		{ items, total, next: pageAt ? '/next' : null },
		shown,
		pageAt ?? (() => Promise.reject(new Error()))
	);
	const api = new Api(fetcher);
	render(HierarchyTree, { release, code: 'C999', paths, api, chosen: [] });
}

beforeAll(() => {
	Element.prototype.scrollIntoView = vi.fn(); // jsdom lays nothing out
});

const buttons = () => screen.queryAllByRole('button').map(({ textContent }) => textContent.trim());

test.each([
	[1, '1 path', []],
	[3, '3 paths', []],
	[4, '4 paths, 3 shown', ['Show 1 more path']],
	[6, '6 paths, 3 shown', ['Show 3 more paths']],
	[7, '7 paths, 3 shown', ['Show 3 more paths', 'Show all 7 paths']],
	[100, '100 paths, 3 shown', ['Show 3 more paths', 'Show all 100 paths']],
	[101, '101 paths, 3 shown', ['Show 3 more paths', 'Show the first 100']]
])('of %i paths the first view tells the number and offers the steps that differ', (total, told, offered) => {
	show(total);

	expect(screen.getByText(told)).toBeTruthy();
	expect(buttons()).toEqual(offered);
});

test('all paths are offered in one step where there are at most 100', async () => {
	show(7);

	await fireEvent.click(screen.getByRole('button', { name: 'Show all 7 paths' }));

	await screen.findByText('7 paths');
	expect(screen.getAllByRole('treeitem', { name: /this concept/ })).toHaveLength(7);
	expect(buttons()).toEqual([]);
});

test('the number of paths shown follows the rows in sight when one is closed', async () => {
	show(3);

	const [, second] = screen.getAllByTestId('arrow');
	if (!second) throw new Error('no second arrow');
	await fireEvent.click(second);

	await screen.findByText('3 paths, 2 shown');
	expect(screen.getAllByRole('treeitem', { name: /this concept/ })).toHaveLength(2);
});

test('paths that do not come are said so, and the next press clears it', async () => {
	let away = true;
	show(4, 3, () =>
		away ? Promise.reject(new Error('away')) : Promise.resolve({ items: [path(3)], total: 4, next: null })
	);
	const button = screen.getByRole('button', { name: 'Show 1 more path' });

	await fireEvent.click(button);
	await screen.findByRole('alert');
	expect(button.getAttribute('aria-disabled')).toBeNull();
	away = false;
	await fireEvent.click(button);

	await waitFor(() => {
		expect(screen.queryByRole('alert')).toBeNull();
		expect(buttons()).toEqual([]);
	});
});

test('the keys move through the tree, open, close and read, and other keys are left to the browser', async () => {
	show(3);
	const press = async (name: string, more = {}) =>
		fireEvent.keyDown(document.activeElement ?? document.body, { key: name, ...more });
	const here = () => document.activeElement?.textContent.replace(/\s+/g, ' ').trim();
	screen.getAllByRole('treeitem', { name: /this concept/ })[0]?.focus();

	await press('Home');
	await waitFor(() => {
		expect(here()).toBe('Top');
	});
	expect(await press('ArrowLeft')).toBe(false);
	await waitFor(() => {
		expect(here()).toBe('Top 200 children');
	});
	expect(screen.getAllByRole('treeitem')).toHaveLength(1);
	await press('ArrowRight');
	expect(screen.getAllByRole('treeitem')).toHaveLength(8);
	await press('End');
	await waitFor(() => {
		expect(here()).toContain('197 more under Top');
	});
	await press('Enter');
	await waitFor(() => {
		expect(here()).toBe('The children of Top did not come. Try again');
	});
	expect(await press('q')).toBe(true);
	expect(await press('Home', { metaKey: true })).toBe(true);
	expect(here()).toContain('Try again');
});

test('further paths are told by the places they add, not by those the reader had opened already', async () => {
	const children = (path: string) => (path.includes('/C1/') ? [{ code: 'C5', name: 'Way 3', childCount: 1 }] : [own]);
	const fetcher = (path: string) => Promise.resolve(Response.json({ children: children(path), total: 1, next: null }));
	show(5, 3, undefined, fetcher as typeof fetch);
	await fireEvent.click(screen.getByRole('treeitem', { name: /more under Top/ }));
	const line = (await screen.findByRole('treeitem', { name: /^Way 3/ })).parentElement;
	const arrow = line?.querySelector('[data-testid="arrow"]');
	if (!arrow) throw new Error('no arrow');
	await fireEvent.click(arrow);
	await screen.findByText('5 paths, 4 shown');

	await fireEvent.click(screen.getByRole('button', { name: 'Show 2 more paths' }));

	await screen.findByText('5 paths');
	expect(screen.getByText(/in the tree/).textContent).toBe('1 more path is in the tree.');
});
