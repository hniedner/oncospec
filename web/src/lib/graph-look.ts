import type { GraphStyle, GraphTypeLabels } from '@coding_doc/sveltekg';

// Constants: another object is another look to the package, which costs work.

/** Each look by shape and by colour. The colours stand out by 3:1 on the light and on the dark surface. */
export const GRAPH_STYLE = {
	nodeTypes: {
		this: { shape: 'square', color: '#c2410c', size: 11 },
		// Larger, so that its name has a place before those of the children
		parent: { shape: 'triangle', color: '#8b5cf6', size: 15 },
		branch: { shape: 'circle', color: '#0a7fc2' },
		leaf: { shape: 'diamond', color: '#5f8a2f' }
	},
	// The package's own orange has too little contrast on the light surface
	states: { node: { selected: { borderColor: '#d97706' } } }
} as const satisfies GraphStyle;

export const TYPE_LABELS = {
	node: { this: 'This concept', parent: 'Parent', branch: 'Has children', leaf: 'No children' },
	edge: { is_a: 'child of' }
} as const satisfies GraphTypeLabels;
