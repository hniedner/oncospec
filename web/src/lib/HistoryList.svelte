<script lang="ts">
	import type { Release } from './address';
	import { eventText, type Event } from './concept';
	import ConceptLink from './ConceptLink.svelte';

	interface Props {
		release: Release;
		code: string;
		events: Event[] | undefined;
	}
	let { release, code, events }: Props = $props();
</script>

<section aria-label="History">
	{#if events?.length === 0}
		<h2>History</h2>
		<p class="quiet">The history file has no entry for this code.</p>
	{:else if events}
		<details>
			<summary><h2>History ({events.length})</h2></summary>
			<ul>
				{#each events as event, at (at)}
					{const { text, into } = $derived(eventText(event, code))}
					<li>
						{event.date}
						{text}
						{#if into}<ConceptLink {release} concept={into} /> <code>{into.code}</code>{/if}
					</li>
				{/each}
			</ul>
			<p class="quiet">Edits are not included.</p>
		</details>
	{:else}
		<h2>History</h2>
		<p class="quiet">The history of this release is not published.</p>
	{/if}
</section>
