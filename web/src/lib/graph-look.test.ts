import { expect, test } from 'vitest';
import { GRAPH_STYLE, TYPE_LABELS } from './graph-look';

const looks = Object.values(GRAPH_STYLE.nodeTypes);

/** WCAG 2.2: relative luminance and the contrast of two colours. */
function luminance(hex: string): number {
	const [r = 0, g = 0, b = 0] = [1, 3, 5].map((at) => {
		const part = parseInt(hex.slice(at, at + 2), 16) / 255;
		return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
	});
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const contrast = (one: string, other: string) => {
	const [high = 0, low = 0] = [luminance(one), luminance(other)].sort((a, b) => b - a);
	return (high + 0.05) / (low + 0.05);
};

test('the four looks differ in shape and in colour, and each has its words', () => {
	expect(Object.keys(GRAPH_STYLE.nodeTypes)).toEqual(['this', 'parent', 'branch', 'leaf']);
	expect(new Set(looks.map(({ shape }) => shape)).size).toBe(4);
	expect(new Set(looks.map(({ color }) => color)).size).toBe(4);
	expect(Object.values(TYPE_LABELS.node)).toEqual(['This concept', 'Parent', 'Has children', 'No children']);
});

test("every node's colour stands out by 3:1 on the light and on the dark surface", () => {
	// --surface of app.css
	for (const { color } of looks) {
		expect(contrast(color, '#ffffff')).toBeGreaterThanOrEqual(3);
		expect(contrast(color, '#1d1d1d')).toBeGreaterThanOrEqual(3);
	}
});

test('the mark of a chosen node stands out by 3:1 on both surfaces, and from no mark of a type', () => {
	const { borderColor } = GRAPH_STYLE.states.node.selected;
	expect(contrast(borderColor, '#ffffff')).toBeGreaterThanOrEqual(3);
	expect(contrast(borderColor, '#1d1d1d')).toBeGreaterThanOrEqual(3);
	expect(looks.map(({ color }) => color)).not.toContain(borderColor);
});
