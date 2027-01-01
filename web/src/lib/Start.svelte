<script lang="ts">
	import type { Release } from './address';
	import { counted } from './concept';
	import ConceptLink from './ConceptLink.svelte';
	import Requests from './Requests.svelte';
	import type { loadStart } from './start';
	import TreeView from './TreeView.svelte';

	interface Props extends Pick<Awaited<ReturnType<typeof loadStart>>, 'tree' | 'count' | 'apart' | 'asked'> {
		release: Release;
	}
	let { release, tree, count, apart, asked }: Props = $props();
</script>

<svelte:head><title>OncoSpec</title></svelte:head>

<h1 tabindex="-1">Look up a concept of the NCI Thesaurus</h1>
<p>Type a name or a code above, or open the tree below.</p>

<section aria-labelledby="browse" class="browse">
	<h2 id="browse">Browse all concepts</h2>
	<p class="quiet">{counted(count, 'top concept', 'top concepts')}</p>
	<TreeView {release} {tree} heading="browse" />
	{#if apart}
		<p>
			Set apart: <ConceptLink {release} concept={apart} /> <code>{apart.code}</code>
			{counted(apart.childCount ?? 0, 'child', 'children')}, by year of retirement
		</p>
	{/if}
</section>
<Requests {asked} />
