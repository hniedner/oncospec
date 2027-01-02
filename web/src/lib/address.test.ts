import { expect, test } from 'vitest';
import {
	conceptPath,
	searchPath,
	searchKnows,
	switchesOf,
	namedRelease,
	partsTold,
	isCode,
	readTableAddress,
	releaseName,
	releasesOf,
	sameSearch,
	startPath,
	searchedText,
	tableSearch,
	type Release
} from './address';

const earlier: Release = { terminology: 'ncit', version: '26.08e', current: false, meaning: false };
const now: Release = { terminology: 'ncit', version: '26.09d', current: true, meaning: true };

test('only terminology states are releases, the current one first, then the later before the earlier', () => {
	const state = { layout: 4, addressable: true, manifestSha256: 'a'.repeat(64), current: true };
	const past = { ...state, kind: 'terminology' as const, source: 'ncit', current: false };
	const states = [
		{ ...past, version: '26.08e' },
		{ ...past, version: '26.11e' },
		{
			...state,
			kind: 'terminology' as const,
			source: 'ncit',
			version: '26.09d',
			searches: ['words' as const, 'meaning' as const]
		},
		{ ...state, kind: 'registry' as const, source: 'cadsr', version: '2026-07-01' }
	];

	expect(releasesOf({ states, retention: 'not-stated' }).map(({ version }) => version)).toEqual([
		'26.09d',
		'26.11e',
		'26.08e'
	]);
	expect(releasesOf({ states, retention: 'not-stated' })[0]).toEqual(now);
});

test.each([
	['ncit@26.08e', earlier],
	['ncit@26.09d', now],
	['ncit@current', now],
	['ncit@26.07a', undefined],
	['cadsr@26.09d', undefined],
	['ncit', undefined]
])('the first part %s of an address names its release', (part, release) => {
	expect(namedRelease([earlier, now], part)).toEqual(release);
});

test('a concept keeps its release in the address; the start page only where it is not the current one', () => {
	expect(conceptPath(now, 'C4817')).toBe('/ncit@26.09d/concepts/C4817');
	expect(startPath(now)).toBe('/');
	expect(startPath(earlier)).toBe('/ncit@26.08e');
});

test('a terminology without a name of its own is called by its id', () => {
	expect(releaseName(now)).toBe('NCIt 26.09d');
	expect(releaseName({ ...now, terminology: 'mged' })).toBe('mged 26.09d');
});

test.each([
	['/ncit@26.09d/search?q=%20ewing%09%20sarcoma%0A', 'ewing sarcoma'],
	['/ncit@26.09d/search?q=5-FU+%26+c%2B', '5-FU & c+'],
	['/ncit@26.09d/search', ''],
	['/ncit@26.09d/concepts/C1?q=kin', ''],
	['/search?q=kin', '']
])('the address %s searches for "%s"', (address, text) => {
	expect(searchedText(new URL(address, 'http://localhost'))).toBe(text);
});

test.each([
	['C4817', true],
	['C123456789', true],
	['C1234567890', false],
	['C0', false],
	['c4817', false],
	['4817', false],
	['C4817Ewing', false],
	['', false]
])('that "%s" has the form of a code is %s', (text, is) => {
	expect(isCode(text)).toBe(is);
});

const DEFAULTS = { filter: '', order: '', page: 1 } as const;
const read = (search: string) => readTableAddress(new URLSearchParams(search));

test.each([
	['', {}],
	['filter=soft+tissue', { filter: 'soft tissue' }],
	[`filter=${'a'.repeat(200)}`, { filter: 'a'.repeat(200) }],
	['order=relation', { order: 'relation' }],
	['order=-children', { order: '-children' }],
	['order=name&page=3', { order: 'name', page: 3 }],
	['order=-type', { order: '-type' }],
	['view=side', {}],
	['view=graph-table', {}],
	['view=table-graph', {}],
	['view=table&filter=bone', { filter: 'bone' }],
	['view=graph', {}]
])('"%s" of an address is followed', (search, part) => {
	expect(read(search)).toEqual({ ...DEFAULTS, ...part, unknown: [] });
});

test.each([
	['order=status', 'order'],
	['order=--name', 'order'],
	['order=-', 'order'],
	['order=constructor', 'order'],
	['page=0', 'page'],
	['page=-1', 'page'],
	['page=1.5', 'page'],
	['page=1e3', 'page'],
	['page=two', 'page'],
	['page=', 'page'],
	[`filter=${'a'.repeat(201)}`, 'filter'],
	['view=grid', 'view'],
	['view=Table', 'view'],
	['view=', 'view'],
	['__proto__=1', '__proto__']
])('"%s" of an address is not followed, and is named', (search, name) => {
	const { unknown, ...state } = read(search);

	expect(state).toEqual(DEFAULTS);
	expect(unknown).toHaveLength(1);
	expect(unknown[0]).toContain(name);
});

test('what is not followed leaves the rest of the address followed', () => {
	expect(read('order=size&filter=bone')).toMatchObject({ filter: 'bone', order: '' });
});

test('only what differs from the default is written, and reads back as it was', () => {
	expect(tableSearch(DEFAULTS)).toBe('');
	expect(tableSearch({ ...DEFAULTS, page: 2 })).toBe('?page=2');
	const state = { filter: 'a&b = #c+d', order: '-name', page: 4 } as const;
	expect(read(tableSearch(state).slice(1))).toEqual({ ...state, unknown: [] });
});

test('an unknown part of an address is named where its name is a word, and never quoted at length', () => {
	expect(partsTold(['sort', 'Page_2'])).toBe('sort, Page_2');
	expect(partsTold(['NOTICE: C4817 is retired', 'x', 'a'.repeat(31)])).toBe('…, x, …');
});

test.each([
	['', { meaning: true, nearby: false, upto: 'active' as const, some: false }, ['q']],
	['&meaning=off', { meaning: false, nearby: false, upto: 'active' as const, some: false }, ['q', 'meaning']],
	['&nearby=on', { meaning: true, nearby: true, upto: 'active' as const, some: false }, ['q', 'nearby']],
	[
		'&meaning=off&nearby=on',
		{ meaning: false, nearby: true, upto: 'active' as const, some: false },
		['q', 'meaning', 'nearby']
	],
	[
		'&nearby=on&upto=retired',
		{ meaning: true, nearby: true, upto: 'retired' as const, some: false },
		['q', 'nearby', 'upto']
	],
	['&meaning=on&nearby=yes&upto=gone', { meaning: true, nearby: false, upto: 'active' as const, some: false }, ['q']],
	['&view=table', { meaning: true, nearby: false, upto: 'active' as const, some: false }, ['q', 'view']],
	['&upto=obsolete', { meaning: true, nearby: false, upto: 'obsolete' as const, some: false }, ['q', 'upto']],
	['&words=some', { meaning: true, nearby: false, upto: 'active' as const, some: true }, ['q', 'words']],
	['&words=all', { meaning: true, nearby: false, upto: 'active' as const, some: false }, ['q']]
])('the switches of a search stand in its address: %s', (written, switches, known) => {
	const url = new URL(`http://localhost/ncit@26.09d/search?q=kin${written}`);

	expect(switchesOf(url)).toEqual(switches);
	expect(searchKnows(url)).toEqual(known);
	if (known.length === written.split('&').length && !known.includes('view')) {
		expect(searchPath(now, 'kin', switches)).toBe(`/ncit@26.09d/search?q=kin${written}`);
	}
});

test.each([
	['/ncit@26.09d/search?q=kin', '/ncit@26.09d/search?q=%20kin&upto=retired', true],
	['/ncit@26.09d/search?q=kin', '/ncit@26.09d/search?q=skin', false],
	['/ncit@26.09d/search?q=kin', '/ncit@26.08e/search?q=kin', false],
	['/ncit@26.09d/search?q=', '/ncit@26.09d/search?q=', false],
	['/ncit@26.09d/concepts/C4817', '/ncit@26.09d/concepts/C4817', false]
])('whether %s and %s search one release for one text: %s', (one, other, same) => {
	expect(sameSearch(new URL(one, 'http://localhost'), new URL(other, 'http://localhost'))).toBe(same);
});
