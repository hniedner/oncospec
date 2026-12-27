import { expect, test } from 'vitest';
import { conceptPath, namedRelease, releaseName, releasesOf, startPath, typedCode, type Release } from './address';

const earlier: Release = { terminology: 'ncit', version: '26.08e', current: false };
const now: Release = { terminology: 'ncit', version: '26.09d', current: true };

test('only terminology states are releases, the current one first, then the later before the earlier', () => {
	const state = { layout: 4, manifestSha256: 'a'.repeat(64), current: true };
	const past = { ...state, kind: 'terminology' as const, source: 'ncit', current: false };
	const states = [
		{ ...past, version: '26.08e' },
		{ ...past, version: '26.11e' },
		{ ...state, kind: 'terminology' as const, source: 'ncit', version: '26.09d' },
		{ ...state, kind: 'registry' as const, source: 'cadsr', version: '2026-07-01' }
	];

	expect(releasesOf({ states }).map(({ version }) => version)).toEqual(['26.09d', '26.11e', '26.08e']);
	expect(releasesOf({ states })[0]).toEqual(now);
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
	['C4817', 'C4817'],
	[' c4817\n', 'C4817'],
	['C123456789', 'C123456789'],
	['C1234567890', undefined],
	['C0', undefined],
	['4817', undefined],
	['C48 17', undefined],
	['', undefined]
])('typed as a code, "%s" is %s', (text, code) => {
	expect(typedCode(text)).toBe(code);
});
