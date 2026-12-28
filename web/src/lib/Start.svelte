<script lang="ts">
	import type { components } from './api-types';
	import type { Release } from './address';
	import ItemList from './ItemList.svelte';
	import Requests from './Requests.svelte';

	interface Props {
		release: Release;
		answer: components['schemas']['TopConceptList'];
		asked: string[];
	}
	let { release, answer, asked }: Props = $props();
</script>

<svelte:head><title>OncoSpec</title></svelte:head>

<h1 tabindex="-1">Look up a concept of the NCI Thesaurus</h1>
<p>Finding a concept by its name comes later. Until then, begin with a code or walk down from the top.</p>

<section aria-labelledby="top" class="cards">
	<h2 id="top">Top concepts</h2>
	<ItemList {release} items={answer.topConcepts} />
</section>
<Requests {asked} />
