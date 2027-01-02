import { fireEvent, render, screen } from '@testing-library/svelte';
import { createRawSnippet, tick } from 'svelte';
import { beforeAll, beforeEach, expect, test, vi } from 'vitest';
import { Divided } from './divided.svelte';
import Panes from './Panes.svelte';

const navigation = vi.hoisted(() => ({ moves: [] as ((move: { shallow: boolean }) => void)[] }));
vi.mock('$app/navigation', () => ({
	onNavigate: (heard: (move: { shallow: boolean }) => void) => navigation.moves.push(heard)
}));

// What a large tile looks like, and where the focus and the wheel go, is for the browser tests.

const snippet = (html: string) => createRawSnippet(() => ({ render: () => html }));
const button = () => screen.getByRole('button', { name: 'Table in the whole window' });
const isLarge = () => screen.queryByRole('dialog', { name: 'Table' }) !== null;
const inert = () => [...document.querySelectorAll<HTMLElement>('*')].filter((element) => element.inert);

beforeAll(() => {
	Element.prototype.scrollTo = vi.fn(); // jsdom scrolls nothing
});

let shown: ReturnType<typeof render>;
beforeEach(async () => {
	shown = render(Panes, {
		divided: new Divided(),
		heading: 'relations',
		table: snippet('<div><input type="search" aria-label="Filter"><input aria-label="Other"></div>'),
		graph: snippet('<p>graph</p>')
	});
	await fireEvent.click(button());
	await tick();
	expect(isLarge()).toBe(true);
	expect(inert().length).toBeGreaterThan(0);
});

test('a second press opens the page again', async () => {
	await fireEvent.click(button());
	await tick();

	expect([isLarge(), inert()]).toEqual([false, []]);
	expect(document.activeElement).toBe(button());
});

test('a page that goes with its large tile leaves nothing shut off, and no key that is heard', () => {
	const other = document.body.appendChild(document.createElement('p'));
	shown.unmount();

	expect(inert()).toEqual([]);
	expect(document.documentElement.className).toBe('');
	const escape = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true, bubbles: true });
	expect(other.dispatchEvent(escape)).toBe(true);
	other.remove();
});

test('a move to a page opens the rest at once; an address that a table writes does not', () => {
	const move = (shallow: boolean) => {
		for (const heard of navigation.moves) heard({ shallow });
	};

	move(true);
	expect(isLarge()).toBe(true);

	move(false);
	expect([isLarge(), inert()]).toEqual([false, []]);
});

test('Escape is first for the search field with text; then it leaves', async () => {
	const field = screen.getByRole<HTMLInputElement>('searchbox');
	const heard = vi.fn();
	field.addEventListener('input', heard);
	field.value = 'Sarcoma';

	await fireEvent.keyDown(field, { key: 'Escape' });
	await tick();
	expect([field.value, heard.mock.calls.length, isLarge()]).toEqual(['', 1, true]);

	await fireEvent.keyDown(field, { key: 'Escape' });
	await tick();
	expect(isLarge()).toBe(false);
});

test('Escape in another field leaves, whatever it holds', async () => {
	const field = screen.getByRole<HTMLInputElement>('textbox', { name: 'Other' });
	field.value = 'text';

	await fireEvent.keyDown(field, { key: 'Escape' });
	await tick();

	expect([field.value, isLarge()]).toEqual(['text', false]);
});

test('an Escape that something in the tile has used, or that ends an input method, does not leave; nor other keys', async () => {
	const field = screen.getByRole('searchbox');
	await fireEvent.keyDown(field, { key: 'Escape', isComposing: true });
	await fireEvent.keyDown(field, { key: 'a' });
	field.addEventListener('keydown', (event) => {
		event.preventDefault();
	});
	await fireEvent.keyDown(field, { key: 'Escape' });
	await tick();

	expect(isLarge()).toBe(true);
});
