<script lang="ts">
	import { releaseName, type Release } from './address';
	import { STAGE_WORDS } from './concept';
	import ConceptLink from './ConceptLink.svelte';
	import Marks from './Marks.svelte';
	import type { ReferredConcept } from './element';

	interface Props {
		release: Release;
		/** All concepts that a record of the registry names, in the order it names them; none is ever left out (D47). */
		concepts: readonly ReferredConcept[];
	}
	let { release, concepts }: Props = $props();
</script>

<ul class="items">
	{#each concepts as concept, at (at)}
		{const { code, check, primary, system } = $derived(concept)}
		{const name = $derived(concept.name ?? check?.name)}
		<!-- The registry can call a concept otherwise than the release does: "Therapy" is "Treatment" there. -->
		{const other = $derived(
			check?.name && concept.name?.trim().toLowerCase() !== check.name.toLowerCase() && concept.name
				? check.name
				: undefined
		)}
		{const stage = $derived(check?.stage === 'absent' ? undefined : check?.stage)}
		{const past = $derived(stage !== undefined && stage !== 'active')}
		<li class={past ? ['past', stage] : undefined}>
			{#if stage && past}<strong class="stage">{STAGE_WORDS[stage]}</strong>{/if}
			<span>
				{#if stage}
					<ConceptLink {release} concept={{ code: code.trim(), name }} />
				{:else}
					{name ?? code}
				{/if}
				{#if name}<code>{code}</code>{/if}
				{#if other}<span class="quiet">in {releaseName(release)}: {other}</span>{/if}
				{#if primary}<span class="quiet">primary</span>{/if}
				{#if check?.stage === 'absent'}
					<span class="quiet">not in {releaseName(release)}</span>
				{:else if !check}
					<span class="quiet">{system === 'unknown' ? 'terminology not stated' : system}</span>
				{/if}
				{#if check && system === 'CTCAE'}<span class="quiet">labelled CTCAE in caDSR</span>{/if}
			</span>
			{#if past}
				<span class="next">
					{#each check?.replacements ?? [] as after, place (place)}
						{place ? 'and' : 'Replaced by'}
						<ConceptLink {release} concept={after} /> <code>{after.code}</code>
						<Marks concept={after} />
					{:else}
						{stage === 'retired' && !check?.replacements
							? 'The history of this release is not published, so it does not say what took its place.'
							: 'The release names no concept in its place.'}
					{/each}
				</span>
			{/if}
		</li>
	{/each}
</ul>
