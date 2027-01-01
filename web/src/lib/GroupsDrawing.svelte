<script lang="ts">
	import type { GraphView as View, LayoutFunction } from '@coding_doc/sveltekg';
	import type { Component } from './element';
	import type { Entry } from './groups';
	import { around, drawingOf, GROUPS_LABELS, GROUPS_STYLE, heightOf, type GroupNode } from './groups-drawing';

	interface Props {
		/** The package's component, which comes with the script that draws. */
		GraphView: typeof View;
		entries: Entry[];
		by: Component;
		chosen: (entry: Entry) => boolean;
		label: string;
		onpress: (entry: Entry) => void;
	}
	let { GraphView, entries, by, chosen, label, onpress }: Props = $props();

	let { nodes, edges } = $derived(drawingOf(entries, by));
	let selected = $derived(nodes.filter(({ data }) => chosen(data.entry)).map(({ id }) => id));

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
	const instead = 'The list above has the same groups.';
	const messages = {
		// The kinds are told by where a group stands; the list has them as headings.
		node: (name: string) => name,
		unsupported: `This browser cannot draw the picture. ${instead}`,
		failed: `The picture did not load. ${instead}`
	};
</script>

<div class="groups-drawing" {@attach framed}>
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
