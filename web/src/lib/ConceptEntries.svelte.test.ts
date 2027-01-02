import { render, screen, within } from '@testing-library/svelte';
import { expect, test } from 'vitest';
import ConceptEntries from './ConceptEntries.svelte';
import type { ReferredConcept } from './element';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const words = (element: HTMLElement) => element.textContent.replace(/\s+/g, ' ').trim();

function entry(concept: ReferredConcept) {
	render(ConceptEntries, { release, concepts: [concept] });
	return screen.getByRole('listitem');
}

test('a concept labelled CTCAE has its link and stage, and says how caDSR labels it', () => {
	const shown = entry({
		code: 'C143205',
		system: 'CTCAE',
		check: { name: 'Sinusoidal Obstruction Syndrome, CTCAE', stage: 'retired', replacements: [] }
	});

	expect(within(shown).getByRole('link', { name: 'Sinusoidal Obstruction Syndrome, CTCAE' })).toBeTruthy();
	expect(words(shown)).toContain('Retired');
	expect(words(shown)).toContain('labelled CTCAE in caDSR');
});

test('a concept labelled CTCAE that the release lacks says both', () => {
	const shown = entry({ code: 'C999999', system: 'CTCAE', check: { stage: 'absent' } });

	expect(words(shown)).toContain('not in NCIt 26.09d');
	expect(words(shown)).toContain('labelled CTCAE in caDSR');
});

test('a concept labelled NCI Thesaurus says nothing of its label', () => {
	const shown = entry({ code: 'C3', system: 'NCI Thesaurus', check: { name: 'Tumour', stage: 'active' } });

	expect(words(shown)).not.toContain('labelled');
});

test('without a check the label stands as the system alone', () => {
	const shown = entry({ code: 'C3', system: 'CTCAE' });

	expect(words(shown)).toContain('CTCAE');
	expect(words(shown)).not.toContain('labelled');
});
