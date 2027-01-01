<script lang="ts">
	import { getContext, tick } from 'svelte';
	import { conceptPath, startPath, type Release } from './address';
	import { ARRANGEMENT, type Arrangement } from './arrangement';
	import type { Concept, Item } from './concept';

	interface Props {
		release: Release;
		concept: Concept;
		/** All parents, by code number. */
		parents: readonly Item[];
	}
	let { release, concept, parents }: Props = $props();

	const FEW = 5;
	const arrangement = getContext<Arrangement | undefined>(ARRANGEMENT);
	let all = $state(false);
	// One more than the few stands there too: the button would take its place.
	let shown = $derived(all || parents.length <= FEW + 1 ? parents : parents.slice(0, FEW));
	let list = $state<HTMLUListElement>();

	async function more() {
		const before = shown.length;
		all = true;
		await tick();
		list?.querySelectorAll('a')[before]?.focus();
	}
</script>

<nav aria-label="Parents" class="parents">
	{#if parents.length}
		<span>{parents.length === 1 ? 'Parent:' : 'Parents:'}</span>
		<ul class="inline" bind:this={list}>
			{#each shown as parent (parent.code)}
				<li>
					<a href={conceptPath(release, parent.code, arrangement?.())}>{parent.name ?? parent.code}</a>
					{#if parent.name}<code>{parent.code}</code>{/if}
				</li>
			{/each}
		</ul>
		{#if shown.length < parents.length}
			<button type="button" class="plain" onclick={more}>+{parents.length - shown.length} more</button>
		{/if}
	{:else}
		<span>Parents: none{concept.deprecated ? '' : ', a top concept'}.</span>
		<a href={startPath(release)}>All top concepts</a>
	{/if}
</nav>
