<script lang="ts">
	import { releaseName, type Release } from './address';
	import CopyButtons from './CopyButtons.svelte';
	import HistoryList from './HistoryList.svelte';
	import Merges from './Merges.svelte';
	import type { History } from './page';
	import type { Part } from './part.svelte';
	import Requests from './Requests.svelte';

	interface Props {
		release: Release;
		code: string;
		/** What the release's history file knows of the code, if it does. */
		history: Part<History | undefined>;
		asked: string[];
		address: string;
	}
	let { release, code, history, asked, address }: Props = $props();
	let events = $derived(history.value?.events);
	let heading = $derived(events ? code : `No concept ${code}`);
	let title = $state<HTMLHeadingElement>();
</script>

<svelte:head><title>{heading} · OncoSpec</title></svelte:head>

<div class="row title">
	<h1 tabindex="-1" bind:this={title}>{heading}</h1>
	{#if events}<CopyButtons named={code} {address} />{/if}
</div>
{#if events}
	<div role="note" class="notice">
		<p>
			<strong>{releaseName(release)} holds no concept with this code.</strong> Its history file knows the code.
		</p>
		<Merges {release} {code} {events} />
	</div>
{:else}
	<p>{releaseName(release)} holds no concept with this code.</p>
	{#if history.value}
		<p>The history of this release is not published, so it cannot say whether the code was ever used.</p>
	{/if}
{/if}
{#if events !== undefined || !history.came}
	<!-- What the history brings changes the heading: there the reader stands. -->
	<HistoryList
		{release}
		{code}
		{history}
		so="so this page cannot say whether the code was ever used"
		stand={() => title ?? null}
	/>
{/if}
<Requests {asked} />
