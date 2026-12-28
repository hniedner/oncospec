// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest';
import { clamp, stepped, storedShares, storeShare } from './divider';

afterEach(() => {
	vi.restoreAllMocks();
	localStorage.clear();
});

test.each([
	[29, 30],
	[30, 30],
	[44.6, 45],
	[71, 70]
])('a share of %s is held as %s', (share, held) => {
	expect(clamp(share)).toBe(held);
});

test.each([
	[30, 50],
	[50, 70],
	[55, 70],
	[70, 30]
])('a press takes %s on to %s', (share, next) => {
	expect(stepped(share)).toBe(next);
});

test.each([
	['{"side":30,"graph-table":70,"table":50}', { side: 30, 'graph-table': 70 }],
	['{"side":29,"graph-table":71,"table-graph":"60"}', {}],
	['null', {}],
	['not JSON', {}]
])('stored %s is read as %o', (held, shares) => {
	localStorage.setItem('oncospec.divider', held);

	expect(storedShares()).toEqual(shares);
});

test('a share is stored beside those of the other arrangements', () => {
	storeShare('side', 60);
	storeShare('table-graph', 40);

	expect(localStorage.getItem('oncospec.divider')).toBe('{"side":60,"table-graph":40}');
});

test('a browser that refuses to write remembers nothing and fails nothing', () => {
	vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
		throw new DOMException('refused', 'SecurityError');
	});

	storeShare('side', 60);

	expect(storedShares()).toEqual({});
});
