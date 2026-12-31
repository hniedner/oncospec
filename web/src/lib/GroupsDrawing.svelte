<script lang="ts">
	import '@coding_doc/sveltekg/styles.css';
	import { GraphView, type LayoutFunction } from '@coding_doc/sveltekg';
	import type { GroupChoice } from './element';
	import { sameChoice, type Entry } from './groups';
	import { around, drawingOf, GROUPS_LABELS, GROUPS_STYLE, heightOf, type GroupNode } from './groups-drawing';

	interface Props {
		entries: Entry[];
		choice: GroupChoice;
		label: string;
		onpress: (entry: Entry) => void;
	}
	let { entries, choice, label, onpress }: Props = $props();

	let { nodes, edges } = $derived(drawingOf(entries, choice.by));
	let selected = $derived(
		nodes.filter(({ data }) => data.entry.choice && sameChoice(data.entry.choice, choice)).map(({ id }) => id)
	);

	/** What the view keeps free at each side of the graph. */
	const FREE = 30;
	let height = $state(400);
	const layout: LayoutFunction<GroupNode> = async (graph, options, room) => {
		const places = await around(graph, options, room);
		height = Math.ceil(heightOf(places, room.sizeOf)) + 2 * FREE;
		return places;
	};
	const framed = (frame: HTMLElement) => {
		frame.style.setProperty('--skg-height', `${String(height)}px`);
	};
	/** The kinds are told by where a group stands; the list has them as headings. */
	const messages = { node: (name: string) => name };
</script>

<div class="drawing" {@attach framed}>
	<GraphView
		{nodes}
		{edges}
		{label}
		{layout}
		{selected}
		{messages}
		graphStyle={GROUPS_STYLE}
		typeLabels={GROUPS_LABELS}
		gestures="shared"
		controls="below"
		draggable={false}
		onnodeclick={({ data }: GroupNode) => {
			onpress(data.entry);
		}}
	/>
</div>

<style>
	.drawing {
		font-size: 0.875rem;
	}

	/* The picture as text is the page's own list, which also leads to the concepts. */
	.drawing :global(details) {
		display: none;
	}
</style>
