<script lang="ts">
	import type { SignName } from './related';

	/** How close a component is, as a picture; the word beside it says it. */
	let { name }: { name: SignName } = $props();
	const SHAPES = { full: '', half: 'M8 1.5a6.5 6.5 0 0 0 0 13z', quarter: 'M8 8V1.5A6.5 6.5 0 0 1 14.5 8z' };
</script>

<svg class="sign" viewBox="0 0 16 16" aria-hidden="true">
	{#if name === 'none'}
		<path d="M3 8h10" />
	{:else}
		<circle cx="8" cy="8" r="6.5" class={name} />
		{#if name !== 'full'}<path d={SHAPES[name]} class="full" />{/if}
	{/if}
</svg>

<style>
	.sign {
		flex: none;
		width: 1em;
		height: 1em;
		fill: none;
		stroke: var(--accent);
		stroke-width: 1.5;
	}

	.full {
		fill: var(--accent);
	}
</style>
