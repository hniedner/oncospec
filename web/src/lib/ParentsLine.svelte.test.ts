import { render, screen } from '@testing-library/svelte';
import { expect, test } from 'vitest';
import ParentsLine from './ParentsLine.svelte';

test('a parent that is no longer for new use says so beside its name; an active one says nothing', () => {
	render(ParentsLine, {
		release: { terminology: 'ncit', version: '26.09d', current: true },
		concept: { code: 'C3', stage: 'active' },
		parents: [
			{ code: 'C1', name: 'Shape', stage: 'active', childCount: 0 },
			{ code: 'C2', name: 'Old Shape', stage: 'obsolete', childCount: 0 }
		]
	});

	const told = screen.getAllByRole('listitem').map((item) => item.textContent.replace(/\s+/g, ' ').trim());
	expect(told).toEqual(['Shape C1', 'Old Shape C2 Obsolete']);
});
