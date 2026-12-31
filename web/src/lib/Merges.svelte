<script lang="ts">
	import type { Release } from './address';
	import { standing, successorsOf, type Event } from './concept';
	import ConceptLink from './ConceptLink.svelte';

	interface Props {
		release: Release;
		code: string;
		/** The code's history; nothing where the release was built without its history file. */
		events: Event[] | undefined;
	}
	let { release, code, events }: Props = $props();
</script>

{#each successorsOf(events ?? [], code) as { date, how, into }, at (at)}
	<p>
		On {date} it was {how}
		<ConceptLink {release} concept={into} /> <code>{into.code}</code>, {standing(into)}.
	</p>
{:else}
	{#if events}
		{const retired = $derived(events.findLast(({ action }) => action === 'retire'))}
		<p>{retired ? `It was retired on ${retired.date}. ` : ''}The release names no concept in its place.</p>
	{:else}<p>The history of this release is not published, so it does not say what took its place.</p>{/if}
{/each}
