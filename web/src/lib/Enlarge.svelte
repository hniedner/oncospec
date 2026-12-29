<script lang="ts">
	import { onNavigate } from '$app/navigation';
	import type { Tile } from './tile.svelte';

	let { tile, name }: { tile: Tile; name: string } = $props();

	onNavigate(({ shallow }) => {
		if (!shallow) tile.leave(); // a shallow one is the table, which writes its address
	});
</script>

<button
	bind:this={tile.button}
	type="button"
	class="plain enlarge"
	aria-label="{name} in the whole window"
	title={tile.large ? 'Back to the page (Escape)' : 'Fill the window'}
	aria-pressed={tile.large}
	onclick={() => tile.toggle()}
>
	<svg viewBox="0 0 16 16" aria-hidden="true">
		<path
			d={tile.large
				? 'M14 2L9.5 6.5M9.5 3v3.5H13M2 14l4.5-4.5M3 9.5h3.5V13'
				: 'M9.5 6.5L14 2M10.5 2H14v3.5M6.5 9.5L2 14M2 10.5V14h3.5'}
		/>
	</svg>
</button>
