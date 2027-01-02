<script lang="ts">
	import { untrack } from 'svelte';
	import type { Release } from './address';
	import { eventText } from './concept';
	import ConceptLink from './ConceptLink.svelte';
	import type { History } from './page';
	import type { Part } from './part.svelte';
	import PartLost from './PartLost.svelte';

	interface Props {
		release: Release;
		code: string;
		history: Part<History | undefined>;
		/** What the page cannot say without it. */
		so?: string;
		/** Where the reader stands as "Try again" goes; else at this section. */
		stand?: (() => HTMLElement | null) | undefined;
	}
	let { release, code, history, so, stand }: Props = $props();
	let events = $derived(history.value?.events);
	// The section takes the focus where its button goes, and stays able to.
	const lost = untrack(() => !history.came);
</script>

{#if !history.came || history.value}
	<!-- It takes the focus where its button goes. -->
	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<section aria-label="History" tabindex={lost ? -1 : undefined}>
		{#if !history.came}
			<h2>History</h2>
			<PartLost part={history} what="The history" {so} {stand} />
		{:else if events?.length === 0}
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
{/if}
