<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { Release } from './address';
	import ConceptEntries from './ConceptEntries.svelte';
	import type { StructuredConcept } from './element';
	import type { Part } from './part.svelte';
	import PartLost from './PartLost.svelte';

	interface Props {
		release: Release;
		/** What the part is: "Object class". */
		title: string;
		/** The read of the part; where it did not come the part says so. */
		read: Part<unknown>;
		/** The part; nothing where the data element has none. */
		part: { longName?: string; preferredName?: string } | undefined;
		concepts: readonly StructuredConcept[] | undefined;
		children?: Snippet;
	}
	let { release, title, read, part, concepts, children }: Props = $props();
	const id = $props.id();
</script>

<section class="part" aria-labelledby={id}>
	<h2 {id} tabindex="-1">{title}</h2>
	{#if !read.came}
		<PartLost part={read} what="The {title.toLowerCase()}" />
	{:else if part}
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
