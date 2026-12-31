<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { Release } from './address';
	import ConceptLink from './ConceptLink.svelte';
	import { primaryFirst, type StructuredConcept } from './element';
	import { releaseName } from './address';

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
			<ul class="items">
				{#each primaryFirst(concepts) as concept, at (at)}
					{const { code, name, check, primary, system } = $derived(concept)}
					<li>
						{#if check && check.status !== 'absent'}
							<ConceptLink {release} concept={{ code: code.trim(), name }} />
						{:else}
							{name ?? code}
						{/if}
						{#if name}<code>{code}</code>{/if}
						{#if primary}<span class="quiet">primary</span>{/if}
						{#if check?.status === 'retired'}<span class="tag retired">Retired</span>{/if}
						{#if check?.status === 'absent'}
							<span class="quiet">not in {releaseName(release)}</span>
						{:else if !check}
							<span class="quiet">{system === 'unknown' ? 'terminology not stated' : system}</span>
						{/if}
					</li>
				{/each}
			</ul>
		{:else}
			<p class="quiet">The export names no concept.</p>
		{/if}
	{:else}
		<p class="quiet">The export names none.</p>
	{/if}
</section>
