<script lang="ts">
	import type { Release } from './address';
	import { counted, type Item } from './concept';
	import ConceptLink from './ConceptLink.svelte';

	interface Props {
		release: Release;
		items: Item[];
	}
	let { release, items }: Props = $props();
</script>

<ul class="items">
	{#each items as item (item.code)}
		<li>
			<ConceptLink {release} concept={item} />
			<span class="beside">
				<code>{item.code}</code>
				{#if item.stage === 'retired'}<span class="tag retired">Retired</span>{/if}
				{#if item.childCount !== undefined}
					<span class="quiet">{counted(item.childCount, 'child', 'children')}</span>
				{/if}
			</span>
		</li>
	{/each}
</ul>
