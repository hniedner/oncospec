<script lang="ts">
	import { GraphLegend, GraphView } from '@coding_doc/sveltekg';
	import { tick, untrack } from 'svelte';
	import { conceptPath, type Release, type View } from './address';
	import { counted } from './concept';
	import ConceptLink from './ConceptLink.svelte';
	import { childrenDrawn, MOST, type Edge, type Node } from './graph';
	import { GRAPH_STYLE, TYPE_LABELS } from './graph-look';
	import type { GraphState } from './graph.svelte';
	import { Regrown } from './regrown';
	import type { Row } from './relations';

	interface Props {
		graph: GraphState;
		release: Release;
		named: string;
		view: View;
		/** How many children the page's concept has. */
		total: number;
		filtered: boolean;
		/** What the table holds. */
		rows: readonly Row[];
		/** Whether its tile takes the whole window: then the table is behind it. */
		large: boolean;
		onfind: (code: string) => void;
	}
	let { graph, release, named, view, total, filtered, rows, large, onfind }: Props = $props();

	let drawing = $state<GraphView<Node, Edge>>();
	let root = $state<HTMLDivElement>();
	let layoutOptions = $derived({ center: graph.middle });

	let [page] = $derived(graph.picture.nodes);
	let nodes = $derived(new Map(graph.picture.nodes.map((node) => [node.id, node])));
	let chosen = $derived(graph.chosen.length === 1 ? nodes.get(graph.chosen[0] ?? '') : undefined);
	let reading = $derived(chosen !== undefined && graph.reading === chosen.id);
	let inTable = $derived(view !== 'graph' && !large && rows.some(({ code }) => code === chosen?.id));
	let drawn = $derived(childrenDrawn(graph.picture, page?.id ?? ''));
	/** An opened concept of which not all children are drawn, with how many there are. */
	let partly = $derived.by(() => {
		if (!chosen || chosen === page || !graph.opened.includes(chosen.id)) return undefined;
		const shown = childrenDrawn(graph.picture, chosen.id);
		const all = chosen.data.childCount ?? 0;
		return shown < all ? { shown, all } : undefined;
	});

	// A graph that has grown would get another picture, with fewer names in some cases
	const regrown = new Regrown(() => {
		if (!graph.grown) drawing?.relayout();
	});
	function showAll() {
		regrown.moved = false;
		drawing?.fit();
	}
	function zoom(by: 'zoomIn' | 'zoomOut') {
		regrown.moved = true;
		drawing?.[by]();
	}

	const nameOf = (code: string) => nodes.get(code)?.data.name ?? rows.find((row) => row.code === code)?.name ?? code;
	const written = (count: number) => count.toLocaleString('en-US');

	async function open(code: string) {
		if (await graph.open(code)) showAll();
	}
	/** For a button that goes with its own press: the focus stays in the graph. */
	function pressed(act: () => void) {
		root?.focus({ preventScroll: true });
		act();
	}

	// The graph is laid out anew for the shape its pane has in another arrangement, or as the whole window, whatever the
	// reader has moved in it.
	let shape = $derived(large ? 'window' : view);
	let laid = untrack(() => shape);
	$effect(() => {
		if (shape === laid) return;
		laid = shape;
		regrown.moved = false;
		if (view !== 'table') void tick().then(() => drawing?.relayout());
	});
</script>

{#snippet pageOf(code: string)}
	<a href={conceptPath(release, code, view)}>Open the page of {nameOf(code)}</a>
{/snippet}

<div bind:this={root} class="concept-graph" tabindex="-1">
	<div class="drawing" {@attach regrown.attach}>
		<GraphView
			bind:this={drawing}
			nodes={graph.picture.nodes}
			edges={graph.picture.edges}
			label="Graph of the parents and children of {named}"
			layout="radial"
			{layoutOptions}
			graphStyle={GRAPH_STYLE}
			typeLabels={TYPE_LABELS}
			gestures="shared"
			controls={false}
			selected={graph.chosen}
			pointedNode={graph.rowPointed}
			onnodepoint={(node) => (graph.nodePointed = node?.id)}
			onnodeclick={({ id }, { additive }) => {
				graph.choose(id, additive);
			}}
			onnodedblclick={({ id }, { additive }) => {
				// Two quick clicks that add and take away are no opening
				if (!additive) void open(id);
			}}
			onbackgroundclick={() => {
				graph.chooseNone();
			}}
		/>
	</div>
	<div class="legend"><GraphLegend graphStyle={GRAPH_STYLE} typeLabels={TYPE_LABELS} edgeTypes={[]} /></div>

	<!-- What comes and goes here has its room kept: else a choice would resize the drawing, and move the node clicked. -->
	<div class="told">
		<!-- The package's own lie over the drawing, and there over names. -->
		<div role="group" aria-label="View of the graph" class="row zoom">
			<button
				type="button"
				class="plain"
				aria-label="Zoom in"
				title="Zoom in"
				onclick={() => {
					zoom('zoomIn');
				}}
			>
				+
			</button>
			<button
				type="button"
				class="plain"
				aria-label="Zoom out"
				title="Zoom out"
				onclick={() => {
					zoom('zoomOut');
				}}
			>
				−
			</button>
			<button type="button" class="plain" onclick={showAll}>Show all</button>
		</div>
		{#if chosen}
			<p class="row chosen">
				<ConceptLink {release} concept={{ code: chosen.id, name: chosen.data.name }} />
				{#if chosen.data.name}<code>{chosen.id}</code>{/if}
				{#if chosen.data.childCount !== undefined}
					<span class="quiet">{counted(chosen.data.childCount, 'child', 'children')}</span>
				{/if}
				{#if chosen.type === 'parent' && page}<span class="quiet">parent of {page.data.name ?? page.id}</span>{/if}
				<button type="button" class="plain" aria-disabled={graph.reading !== undefined} onclick={() => open(chosen.id)}>
					{reading ? 'Reading its parents and children…' : 'Open its parents and children'}
				</button>
				{#if inTable}
					<button
						type="button"
						class="plain"
						onclick={() => {
							onfind(chosen.id);
						}}
					>
						Show in the table
					</button>
				{/if}
				{#if partly}
					<span class="quiet">{written(partly.shown)} of {written(partly.all)} children drawn</span>
					{@render pageOf(chosen.id)}
				{/if}
			</p>
		{:else if graph.chosen.length > 1}
			<p class="row chosen">
				<span>{written(graph.chosen.length)} concepts chosen</span>
				<button
					type="button"
					class="plain"
					onclick={() => {
						pressed(() => {
							graph.chooseNone();
						});
					}}
				>
					Choose none
				</button>
			</p>
		{/if}

		<p class="sr-only" aria-live="polite">{graph.said}</p>
		<div role="status">
			{#if graph.full}
				<p class="row">
					<span>The graph is full ({MOST} concepts)</span>
					{#if graph.full.code}{@render pageOf(graph.full.code)}{/if}
				</p>
			{/if}
			{#if graph.failed}
				{const code = $derived(graph.failed)}
				<p class="row">
					<span>The parents and children of {nameOf(code)} did not come</span>
					<button
						type="button"
						class="plain"
						onclick={() => {
							pressed(() => void open(code));
						}}
					>
						Try again
					</button>
				</p>
			{/if}
			{#if drawn < total}
				<p class="quiet">{written(drawn)} of {written(total)} children drawn; choose others in the table</p>
			{/if}
			{#if filtered}<p class="quiet">The filter narrows the table, not the graph.</p>{/if}
			{#if graph.opened.length}
				<p class="row">
					<span class="quiet">What is opened here is not part of the address</span>
					<button
						type="button"
						class="plain"
						onclick={() => {
							pressed(() => {
								graph.restart();
								showAll();
							});
						}}
					>
						Start again
					</button>
				</p>
			{/if}
		</div>
	</div>
</div>
