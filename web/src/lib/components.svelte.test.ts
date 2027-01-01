import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, expect, test, vi } from 'vitest';
import AbsentPage from './AbsentPage.svelte';
import { Api } from './api.svelte';
import type { Concept, Event } from './concept';
import ConceptPage from './ConceptPage.svelte';
import CopyButtons from './CopyButtons.svelte';
import { Growing } from './growing.svelte';
import HistoryList from './HistoryList.svelte';
import ItemList from './ItemList.svelte';
import Merges from './Merges.svelte';
import Start from './Start.svelte';

const release = { terminology: 'ncit', version: '26.09d', current: true };
const all = <T>(items: T[]) =>
	new Growing({ items, total: items.length, next: null }, 2, () => Promise.reject(new Error()));
const none = { items: [], total: 0, next: null };
const shown = () => document.body.textContent.replace(/\s+/g, ' ').trim();
const merge: Event = {
	action: 'merge',
	date: '2026-08-31',
	reference: { code: 'C14', name: 'Sarcoma', stage: 'active' as const }
};

afterEach(() => {
	vi.unstubAllGlobals();
});

function concept(changed: Partial<Concept>, events: Event[] | undefined = []) {
	const names = ['Disorder', 'Neoplasm', 'Tumor'];
	render(ConceptPage, {
		release,
		concept: { code: 'C15', stage: 'active', ...changed },
		history: { events, attribution: undefined },
		paths: all(names.map((name, at) => [{ code: `C${String(at + 1)}`, name }, { code: 'C15' }])),
		parents: none,
		children: none,
		api: new Api(() => Promise.reject(new Error())),
		view: { view: 'side', filter: '', order: '', page: 1, unknown: [] },
		onview: () => undefined,
		asked: ['/terminology'],
		address: 'http://localhost/'
	});
}

test('a concept with nothing but its code says what the release does not hold', () => {
	concept({});

	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('C15');
	expect(document.title).toBe('C15 · OncoSpec');
	for (const text of ['no definition.', 'no synonym.', 'no parents', 'no children', 'no entry for this code']) {
		expect(shown()).toContain(text);
	}
	expect(screen.queryByRole('note')).toBeNull();
});

test('a semantic type or status that a release states twice stands once, and the page with it', () => {
	const semanticTypes = ['Neoplastic Process', 'Neoplastic Process'];
	concept({ name: 'Sarcoma', status: ['Header_Concept', 'Header_Concept'], semanticTypes });

	expect(shown()).toContain('All top concepts Active Header, not for coding Neoplastic Process Definition');
});

test('a full concept shows its types and its synonyms', () => {
	const semanticTypes = ['Neoplastic Process'];
	const synonyms = [{ code: 'P90', type: 'FULL_SYN', value: 'ES' }];
	concept({ name: 'Sarcoma', status: ['Header_Concept'], semanticTypes, synonyms });

	expect(shown()).toContain('All top concepts Active Header, not for coding Neoplastic Process');
	expect(shown()).toContain('Synonyms ES');
});

test("definitions that are not NCI's do not pass for it", () => {
	concept({ name: 'Sarcoma', definitions: [{ code: 'P325', type: 'ALT_DEFINITION', value: 'A cancer.' }] });

	expect(shown()).toContain('The release holds no definition of NCI. 1 other definition A cancer.');
	expect(document.title).toBe('Sarcoma C15 · OncoSpec');
});

test('a retired concept has a note that says where it went', () => {
	concept({ deprecated: true }, [merge]);

	expect(screen.getByRole('note').textContent).toContain('This code is retired.');
	expect(screen.getByRole('note').textContent).toContain('which is active');
});

test('a retired concept that no other replaces says when it was retired', () => {
	// A retire names the old superconcept, which replaces nothing.
	const retire: Event = {
		action: 'retire',
		date: '2005-01-10',
		reference: { code: 'C13', name: 'Old', stage: 'active' as const }
	};
	const before: Event = { ...retire, date: '2004-02-03' }; // C2145 has two
	concept({ deprecated: true }, [{ action: 'create', date: '2003-08-12' }, before, retire]);

	const note = screen.getByRole('note').textContent.replace(/\s+/g, ' ');
	expect(note).toMatch(/retired on 2005-01-10/i);
	expect(note).toContain('The release names no concept in its place.');
});

test.each([
	[[merge], 'On 2026-08-31 it was merged into Sarcoma C14, which is active.'],
	[[], 'The release names no concept in its place.'],
	[[{ action: 'create', date: '2003-08-12' } as const], 'The release names no concept in its place.'],
	[undefined, 'The history of this release is not published, so it does not say what took its place.']
])('what took the place of a code, by the events %o', (events, told) => {
	render(Merges, { props: { release, code: 'C21', events } });

	expect(shown()).toBe(told);
});

test.each([
	[[merge], '2026-08-31 Merged into Sarcoma C14'],
	[[], 'The history file has no entry for this code.'],
	[undefined, 'The history of this release is not published.']
])('the history, by the events %o', (events, told) => {
	render(HistoryList, { props: { release, code: 'C21', events } });

	expect(shown()).toContain(told);
});

test.each([
	[undefined, 'No concept C22', 'NCIt 26.09d holds no concept with this code. Show'],
	[{ events: undefined, attribution: undefined }, 'No concept C22', 'cannot say whether the code was ever used'],
	[{ events: [merge], attribution: 'NCIt' }, 'C22', 'Its history file knows the code.']
])('a code the release does not hold, with the history %o', (history, heading, told) => {
	render(AbsentPage, { release, code: 'C22', history, asked: [], address: 'http://localhost/' });

	expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(heading);
	expect(shown()).toContain(told);
});

test('a neighbour is told by its name or code, its children, and whether it is retired', () => {
	const items = [
		{ code: 'C1', name: 'One', stage: 'retired' as const, childCount: 0 },
		{ code: 'C2', edges: [] }
	];
	render(ItemList, { release, items });

	expect(screen.getAllByRole('listitem').map(({ textContent }) => textContent.replace(/\s+/g, ' ').trim())).toEqual([
		'One C1 Retired no children',
		'C2 C2'
	]);
});

test('the start page lists the top concepts', () => {
	const answer = { topConcepts: [{ code: 'C9', name: 'Anatomy', stage: 'active' as const, childCount: 1 }] };
	render(Start, { release, answer: answer as never, asked: [] });

	expect(screen.getByRole('link', { name: 'Anatomy' }).getAttribute('href')).toBe('/ncit@26.09d/concepts/C9');
});

test.each([
	[() => Promise.resolve(), 'Copied'],
	[() => Promise.reject(new Error('refused')), 'The browser did not allow copying']
])('the reader is told what became of a copy', async (writeText, told) => {
	vi.stubGlobal('navigator', { clipboard: { writeText } });
	render(CopyButtons, { named: 'C15 Ewing Sarcoma', address: 'http://localhost/' });

	for (const name of ['Copy code and name', 'Copy link']) {
		await fireEvent.click(screen.getByRole('button', { name }));
		await waitFor(() => {
			expect(screen.getByRole('status').textContent).toBe(told);
		});
	}
});
