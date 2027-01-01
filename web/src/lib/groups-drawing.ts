import type { GraphEdge, GraphNode, GraphStyle, GraphTypeLabels, LayoutFunction } from '@coding_doc/sveltekg';
import type { Component } from './element';
import type { Entry } from './groups';

// Which group stands where in the picture, and its look. The package draws the boxes and says how large each one is.

export interface GroupNode extends GraphNode {
	readonly type: 'this' | 'same' | 'near' | 'far' | 'more';
	readonly data: { readonly entry: Entry; readonly note?: string };
}

const LOOK: Record<Entry['place'], GroupNode['type']> = {
	middle: 'this',
	left: 'same',
	right: 'near',
	around: 'near',
	above: 'far',
	below: 'far'
};
const number = (count: number) => count.toLocaleString('en-US');

export function drawingOf(entries: readonly Entry[], by: Component): { nodes: GroupNode[]; edges: GraphEdge[] } {
	const nodes = entries.map((entry, at): GroupNode => {
		const { place, name, count, note, choice } = entry;
		const told = [count === undefined ? '' : number(count), note ?? ''].filter(Boolean).join(' · ');
		const side = choice?.side;
		const type = side === undefined ? LOOK[place] : side === 'same' || side === 'same-domain' ? 'same' : 'more';
		// No id is the same in two pictures: each is laid out as a whole.
		return { id: `${by} ${String(at)}`, label: name, type, data: { entry, ...(told && { note: told }) } };
	});
	const middle = nodes.find(({ type }) => type === 'this');
	const edges = middle
		? nodes
				.filter((node) => node !== middle)
				.map(({ id, data }) => ({ source: middle.id, target: id, type: data.entry.place }))
		: [];
	return { nodes, edges };
}

/** The room between two boxes of a column, of a row, and between the middle's part and the rows above and below it. */
const BETWEEN = 10;
const BESIDE = 24;
const APART = 44;
const WIDEST = 180;

interface Place {
	x: number;
	y: number;
}
interface Box {
	id: string;
	width: number;
	height: number;
}

/** Boxes one below the other beside the middle. Their edges to it are in line, so that no line runs through a neighbour. */
function column(boxes: readonly Box[], way: 1 | -1, width: number, places: Map<string, Place>): number {
	const widest = Math.max(0, ...boxes.map((box) => box.width));
	const edge = Math.max(width / 2 - widest, 150);
	const height = boxes.reduce((sum, box) => sum + box.height + BETWEEN, -BETWEEN);
	let y = height / 2;
	for (const box of boxes) {
		places.set(box.id, { x: way * (edge + box.width / 2), y: y - box.height / 2 });
		y -= box.height + BETWEEN;
	}
	return Math.max(0, height);
}

/** Boxes in rows, away from the middle. The lines to a second row lead through the gaps of the first. */
function rows(boxes: readonly Box[], from: number, way: 1 | -1, width: number, places: Map<string, Place>): number {
	const most = Math.max(1, Math.min(5, Math.floor((width + BESIDE) / (WIDEST + BESIDE))));
	// As far apart as there is room: a line to the second row needs a wide gap to pass at a slant.
	const pitch = Math.min(WIDEST + 60, (width - WIDEST) / Math.max(1, most - 1));
	let edge = from;
	let first: { y: number; count: number } | undefined;
	for (let at = 0, line = 0; at < boxes.length; line += 1) {
		// One less in every second row: its boxes then stand behind the gaps of the row before it.
		const row = boxes.slice(at, at + Math.max(1, most - (line % 2)));
		at += row.length;
		const high = Math.max(...row.map(({ height }) => height));
		const y = edge + high / 2;
		// Of the same parity the boxes would stand behind those of the first row, not behind its gaps. Where there is no
		// room to move them, they stay behind.
		const between = (steps: number) => (width - WIDEST) / Math.max(1, steps);
		const aside = first !== undefined && row.length % 2 === first.count % 2 && between(row.length) >= WIDEST + BESIDE;
		const shift = aside ? 0.5 : 0;
		const step = first ? Math.min(between(row.length - 1 + 2 * shift), (pitch * y) / first.y) : pitch;
		row.forEach(({ id }, one) => places.set(id, { x: (one - (row.length - 1) / 2 + shift) * step, y: way * y }));
		first ??= { y, count: row.length };
		edge += high + BESIDE;
	}
	return edge;
}

/** Around the middle in as wide a picture as there is room; places are pixels, `y` grows upwards. */
export const around: LayoutFunction<GroupNode> = ({ nodes }, _options, { sizeOf, view }) => {
	const places = new Map<string, Place>();
	const of = (...wanted: Entry['place'][]): Box[] =>
		nodes.filter(({ data }) => wanted.includes(data.entry.place)).map(({ id }) => ({ id, ...sizeOf(id) }));
	const beside = of('around');
	const half = Math.ceil(beside.length / 2);
	const left = [...of('left'), ...beside.slice(0, half)];
	const right = [...of('right'), ...beside.slice(half)];
	const [middle] = of('middle');

	if (middle) places.set(middle.id, { x: 0, y: 0 });
	const high = Math.max(
		middle?.height ?? 0,
		column(left, -1, view.width, places),
		column(right, 1, view.width, places)
	);
	rows(of('above'), high / 2 + APART, 1, view.width, places);
	rows(of('below'), high / 2 + APART, -1, view.width, places);
	return places;
};

/** How high a picture is, for the frame around it. */
export function heightOf(places: ReadonlyMap<string, Place>, sizeOf: (id: string) => { height: number }): number {
	const all = [...places].map(([id, { y }]) => ({ y, half: sizeOf(id).height / 2 }));
	return Math.max(0, ...all.map(({ y, half }) => y + half)) - Math.min(0, ...all.map(({ y, half }) => y - half));
}

const box = { maxWidth: WIDEST, noteBy: 'note' };
const pair = (light: string, dark: string) => ({ light, dark });
/** The page's own colours (app.css), as pairs: the drawing reads no CSS variable. */
export const GROUPS_STYLE = {
	nodeTypes: {
		this: { color: pair('#006a9e', '#6fc0ea'), borderWidth: 0, box: { ...box, maxWidth: 220 } },
		same: { color: pair('#cfe5f1', '#17384a'), borderColor: pair('#006a9e', '#6fc0ea'), borderWidth: 1.5, box },
		near: { color: pair('#eef6fa', '#162731'), borderColor: pair('#5b9dbd', '#4a8099'), borderWidth: 1.5, box },
		far: { color: pair('#ffffff', '#1d1d1d'), borderColor: pair('#6b7075', '#8a8a8a'), borderWidth: 1.5, box },
		more: { color: pair('#f7f8f9', '#121212'), borderColor: pair('#d3d7db', '#3a3a3a'), borderWidth: 1.5, box }
	},
	edge: { color: pair('#9aa3ad', '#6b7280'), width: 1.5 },
	states: { node: { selected: { borderColor: pair('#c2410c', '#fb923c'), borderWidth: 3 } } }
} as const satisfies GraphStyle;

export const GROUPS_LABELS = {
	node: { this: 'This data element', same: 'The same', near: 'Near', far: 'Concept', more: 'Not drawn' },
	edge: {
		left: 'same concepts',
		right: 'same primary concept',
		above: 'above',
		below: 'narrower',
		around: 'something in common'
	}
} as const satisfies GraphTypeLabels;
