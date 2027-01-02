<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { Divided } from './divided.svelte';
	import Enlarge from './Enlarge.svelte';
	import Grip from './Grip.svelte';
	import { Tile } from './tile.svelte';

	interface Props {
		divided: Divided;
		/** The id of the heading within the table's pane. */
		heading: string;
		/** Keeps the scroll place of the table's pane. */
		place?: (pane: HTMLElement) => () => void;
		table: Snippet;
		/** Where there is none the table has the whole width. */
		graph?: Snippet<[boolean]> | undefined;
		/** What stands over a pane that fills the window. */
		above?: Snippet | undefined;
	}
	let { divided, heading, place, table, graph, above }: Props = $props();

	const id = $props.id();
	const tableTile = new Tile();
	const graphTile = new Tile();
	let title = $state<HTMLHeadingElement>();
</script>

<div class="pair">
	<section
		{@attach tableTile.attach}
		{@attach place}
		id="{id}-table"
		class={['pane', 'tile', 'table', graph && 'first', tableTile.large && 'large']}
		role={tableTile.large ? 'dialog' : undefined}
		aria-modal={tableTile.large || undefined}
		aria-label={tableTile.large ? 'Table' : undefined}
		aria-labelledby={tableTile.large ? undefined : heading}
	>
		{#if graph && !tableTile.large}
			<!-- A page of the table has a hundred Tab stops. -->
			<button type="button" class="plain skip" onclick={() => title?.focus()}>Skip the table</button>
		{/if}
		<Enlarge tile={tableTile} name="Table" />
		{#if tableTile.large}{@render above?.()}{/if}
		{@render table()}
	</section>
	{#if graph}
		<Grip {divided} edge="lower" label="Divide table and graph" controls="{id}-table" />
		<section
			{@attach graphTile.attach}
			class={['pane', 'tile', 'graph', graphTile.large && 'large']}
			role={graphTile.large ? 'dialog' : undefined}
			aria-modal={graphTile.large || undefined}
			aria-labelledby="{id}-title"
		>
			<h3 bind:this={title} id="{id}-title" tabindex="-1">Graph</h3>
			<Enlarge tile={graphTile} name="Graph" />
			{#if graphTile.large}{@render above?.()}{/if}
			{@render graph(graphTile.large)}
		</section>
	{/if}
</div>
