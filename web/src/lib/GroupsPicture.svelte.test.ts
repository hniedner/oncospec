import { render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import type { GroupChoice } from './element';
import type { Groups } from './groups';
import GroupsPicture from './GroupsPicture.svelte';

// The browser tests hold what is drawn. Here, what the package is given and told: a stand-in records it.

interface Given {
	nodes: { id: string; label: string }[];
	selected: string[];
	messages: Record<string, string>;
	onnodeclick: (node: { id: string; label: string }) => void;
	layout: (graph: object, options: object, room: object) => Promise<unknown>;
}
const drawing = vi.hoisted((): { props: unknown } => ({ props: undefined }));
vi.mock('@coding_doc/sveltekg', () => ({
	GraphView: (_anchor: Comment, props: unknown) => {
		drawing.props = props;
		return {};
	}
}));
const given = () => drawing.props as Given;

const none = { groups: [], more: { groups: 0, elements: 0 } };
const component = {
	sameConcepts: 2,
	broader: { ...none, groups: [{ concept: { code: 'C7', name: 'Finding' }, steps: 1, count: 3 }] },
	narrower: none,
	samePrimary: none,
	otherwise: 1
};
const groups = {
	total: 6,
	objectClass: component,
	property: component,
	valueDomain: { ...none, sameValueDomain: 0, otherwise: 6 }
} as unknown as Groups;
const parts = {
	objectClass: {
		id: '10',
		version: '1',
		concepts: [
			{
				system: 'NCI Thesaurus',
				code: 'C3',
				name: 'Tumour',
				role: 'object class',
				primary: true,
				check: { status: 'active' }
			}
		]
	}
};
const release = { terminology: 'ncit', version: '26.09d', current: true };

function shown(width: number, choice: GroupChoice = { by: 'object-class' }, held = parts, all = groups) {
	const answer = { addEventListener: () => undefined, removeEventListener: () => undefined };
	// The one form of question that the page asks: "(width >= 700px)"
	vi.stubGlobal('matchMedia', (query: string) => ({
		...answer,
		matches: width >= Number(/>= (\d+)px/.exec(query)?.[1])
	}));
	const onchoice = vi.fn();
	render(GroupsPicture, { groups: all, parts: held as never, release, choice, onchoice });
	return onchoice;
}
const broader = { by: 'object-class', primary: 'C7' } as const;

beforeEach(() => {
	Object.assign(drawing, { props: undefined });
});
afterEach(() => {
	vi.unstubAllGlobals();
});

test('a wide page draws the groups and says what their places mean', async () => {
	shown(1280);

	await vi.waitFor(() => {
		expect(
			given()
				.nodes.map(({ label }) => label)
				.toSorted()
		).toEqual(['Finding', 'Same concepts', 'Tumour']);
	});
	expect(screen.getByText('Above: broader concepts, the nearest first · Left: the same concepts')).toBeTruthy();
});

test('a press on a drawn group chooses it, a second one takes it away, and the middle does nothing', async () => {
	const pressed = async (choice: GroupChoice, label: string) => {
		drawing.props = undefined;
		const onchoice = shown(1280, choice);
		await vi.waitFor(() => {
			expect(drawing.props).toBeDefined();
		});
		const node = given().nodes.find((one) => one.label === label);
		if (node) given().onnodeclick(node);
		return { asked: onchoice.mock.calls, marked: given().selected.includes(node?.id ?? '') };
	};

	expect(await pressed({ by: 'object-class' }, 'Finding')).toEqual({ asked: [[{ picture: broader }]], marked: false });
	expect(await pressed(broader, 'Finding')).toEqual({ asked: [[{ picture: { by: 'object-class' } }]], marked: true });
	expect(await pressed(broader, 'Tumour')).toEqual({ asked: [], marked: false });
});

test('the frame gets the height of what stands in it', async () => {
	shown(1280);
	await vi.waitFor(() => {
		expect(drawing.props).toBeDefined();
	});
	const { nodes, layout } = given();

	const sizeOf = () => ({ width: 100, height: 50 });
	await layout({ nodes, edges: [] }, {}, { sizeOf, view: { width: 1000, height: 400 } });

	// The middle and what is above it, 44 px apart, and 30 px free on each side
	await vi.waitFor(() => {
		expect(document.querySelector<HTMLElement>('.groups-drawing')?.style.getPropertyValue('--skg-height')).toBe(
			'204px'
		);
	});
});

test('on a phone the list stands alone and nothing that draws is loaded', async () => {
	const onchoice = shown(390);

	screen.getByRole('button', { name: 'Finding' }).click();

	expect(onchoice).toHaveBeenCalledWith({ picture: broader });
	await new Promise((done) => setTimeout(done));
	expect(drawing.props).toBeUndefined();
	expect(screen.queryByText(/^Above/)).toBeNull();
});

test('a concept that the element names twice breaks nothing', () => {
	const { objectClass } = parts;
	const [own] = objectClass.concepts;
	const twice = { objectClass: { ...objectClass, concepts: [...objectClass.concepts, { ...own, primary: false }] } };

	shown(390, { by: 'object-class' }, twice as typeof parts);

	expect(screen.getByRole('button', { name: 'Finding' })).toBeTruthy();
});

test('a browser that cannot draw is sent to the list', async () => {
	shown(1280);

	await vi.waitFor(() => {
		expect([given().messages.unsupported, given().messages.failed].every((said) => said?.includes('list'))).toBe(true);
	});
});

test('value domains, whose words take more room, are drawn in a wider window only', () => {
	const domain = { valueDomain: { id: '5', version: '1' }, word: 'some-in-common', count: 1 };
	const some = { ...groups, valueDomain: { ...none, groups: [domain], sameValueDomain: 0, otherwise: 5 } };

	shown(900, { by: 'value-domain' }, parts, some as unknown as Groups);
	expect(screen.queryByText(/^Left and right/)).toBeNull();
	shown(900);
	expect(screen.getByText(/^Above/)).toBeTruthy();
});

test('for value domains the page names only the sides that hold something', () => {
	const domain = { valueDomain: { id: '5', version: '1' }, word: 'some-in-common', count: 1 };
	const some = { ...groups, valueDomain: { ...none, groups: [domain], sameValueDomain: 0, otherwise: 5 } };
	const own = { ...parts, valueDomain: { id: '4', version: '1', longName: 'List', type: 'Enumerated', valueCount: 2 } };

	shown(1280, { by: 'value-domain' }, own, some as unknown as Groups);

	expect(screen.getByText('Left and right: value domains with something in common, the closest first')).toBeTruthy();
});
