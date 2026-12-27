<script lang="ts">
	import type { Release } from './address';
	import { mergesOf, type Event } from './concept';
	import ConceptLink from './ConceptLink.svelte';

	interface Props {
		release: Release;
		code: string;
		/** The code's history; nothing where the release was built without its history file. */
		events: Event[] | undefined;
	}
	let { release, code, events }: Props = $props();
	let merges = $derived(mergesOf(events ?? [], code));
</script>

{#each merges as { date, into } (into.code)}
	<p>
		On {date} it was merged into <ConceptLink {release} concept={into} /> <code>{into.code}</code>,
		{#if into.active === undefined}which this release does not hold.
		{:else}which is {into.active ? 'in use' : 'retired'}.{/if}
	</p>
{:else}
	{#if events}<p>The release names no concept in its place.</p>
	{:else}<p>The history of this release is not published, so it does not say what took its place.</p>{/if}
{/each}
