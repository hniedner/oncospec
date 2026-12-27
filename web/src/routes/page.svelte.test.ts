import { render, screen } from '@testing-library/svelte';
import { expect, test } from 'vitest';
import Page from './+page.svelte';

test('the start page says that OncoSpec is no NCI service', () => {
	render(Page);

	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('OncoSpec');
	expect(screen.getByRole('main').textContent).toContain('not a service of the National Cancer Institute');
});
