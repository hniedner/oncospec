import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';
import type { TableAddress } from './address';
import { Api } from './api.svelte';
import RelationsSection from './RelationsSection.svelte';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const item = (code: string, name: string, childCount = 0) => ({ code, name, active: true, childCount, edges: [] });
const concept = (code: string, type: string) => ({
	key: code,
	outcome: 'found',
	concept: { code, properties: [{ type: 'Semantic_Type', value: type }] }
});
const batch = { results: [concept('C1', 'Virus'), concept('C2', 'Finding')] };

/** The section over a parent C1 and a child C2; `away` turns the service off. */
function section(view: Partial<TableAddress> = {}, next: string | null = null) {
	const service = { away: false };
	const api = new Api((path) => {
		if (service.away) return Promise.reject(new Error('away'));
		const page = { children: [], total: 1, next: null };
		return Promise.resolve(Response.json(path === '/more' ? page : batch));
	});
	const onview = vi.fn<(shown: TableAddress) => void>();
	const mount = () =>
		render(RelationsSection, {
			release,
			named: 'C9 Anatomy',
			parents: { items: [item('C1', 'Zeta', 1)], total: 1, next: null },
			children: { items: [item('C2', 'Alpha')], total: next ? 2 : 1, next },
			api,
			view: { filter: '', order: '', page: 1, unknown: [], ...view },
			onview
		});
	return { service, onview, mount };
}
const rows = () => screen.getAllByRole('row').slice(1);
const firstRow = () => rows()[0]?.textContent ?? '';
const header = (name: string) => screen.getByRole('button', { name });

test('an order by name or type is shown and told to the address', async () => {
	const { mount, onview } = section();
	mount();
	await waitFor(() => {
		expect(firstRow()).toContain('Virus');
	});

	await fireEvent.click(header('Concept'));
	expect(firstRow()).toContain('Alpha');
	await fireEvent.click(header('Semantic type'));

	expect(firstRow()).toContain('Finding');
	expect(onview).toHaveBeenLastCalledWith({ filter: '', order: 'type', page: 1 });
	await fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'zeta' } });
	await waitFor(() => {
		expect(rows()).toHaveLength(1);
	});
});

test('types that did not come are said so; a press on their order or "Try again" asks once more', async () => {
	const { service, mount } = section();
	service.away = true;
	mount();
	await waitFor(() => {
		expect(firstRow()).toContain('not loaded');
	});

	await fireEvent.click(header('Semantic type'));
	await waitFor(() => {
		expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
	});
	service.away = false;
	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

	await waitFor(() => {
		expect(firstRow()).toContain('Finding');
	});
	expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
});

test('a list read only in part is said so, and read again on request', async () => {
	const { service, mount } = section({ order: '-type' }, '/more');
	service.away = true;
	mount();
	await waitFor(() => {
		expect(document.body.textContent).toContain('1 of 2 children loaded');
		expect(firstRow()).toContain('not loaded');
	});
	service.away = false;

	await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

	await waitFor(() => {
		expect(firstRow()).toContain('Virus');
		expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
	});
});
