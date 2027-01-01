<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { Release } from './address';
	import ConceptEntries from './ConceptEntries.svelte';
	import type { StructuredConcept } from './element';

	interface Props {
		release: Release;
		/** What the part is: "Object class". */
		title: string;
		/** The part; nothing where the data element has none. */
		part: { longName?: string; preferredName?: string } | undefined;
		concepts: readonly StructuredConcept[] | undefined;
		children?: Snippet;
	}
	let { release, title, part, concepts, children }: Props = $props();
	const id = $props.id();
</script>

<section class="part" aria-labelledby={id}>
	<h2 {id}>{title}</h2>
	{#if part}
		<p class="text"><strong>{part.longName ?? part.preferredName ?? 'without a name'}</strong></p>
		{@render children?.()}
		{#if concepts?.length}
			<ConceptEntries {release} {concepts} />
		{:else}
			<p class="quiet">The export names no concept.</p>
		{/if}
	{:else}
		<p class="quiet">The export names none.</p>
	{/if}
</section>
