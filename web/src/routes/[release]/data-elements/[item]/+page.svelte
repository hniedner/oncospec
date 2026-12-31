<script lang="ts">
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { navigating, page } from '$app/state';
	import { elementPath, partsTold } from '#lib/address.ts';
	import { choiceSearch, readChoice, type Choice } from '#lib/element.ts';
	import ElementPage from '#lib/ElementPage.svelte';
	import Requests from '#lib/Requests.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
	let path = $derived(elementPath(data.release, data.item));
	// Read when the page opens, as on a concept's page; after that the grid says what the address holds.
	let opened = $derived({ path, params: untrack(() => new URLSearchParams((page.shallow?.url ?? page.url).search)) });
	let read = $derived(readChoice(opened.params));
	let choice = $derived<Choice>(read);
	let address = $derived(new URL(path + choiceSearch(choice), page.url.origin).href);

	let heading = $derived(data.kind === 'no element' ? `No data element ${data.item}` : 'No caDSR export is loaded');

	/** The address follows the grid, without a new step in the browser's history; not during a move, which it would undo. */
	function follow(chosen: Choice) {
		if (navigating.to !== null) return;
		choice = chosen;
		void goto(address, { shallow: true, replace: true });
	}
</script>

<svelte:head>
	{#if data.kind !== 'element'}<title>{heading} · OncoSpec</title>{/if}
</svelte:head>

{#key path}
	{#if data.kind === 'element'}
		<ElementPage {...data} {address} {choice} onchoice={follow} />
	{:else}
		<h1 tabindex="-1">{heading}</h1>
		{#if data.kind === 'no element'}
			<p>
				The caDSR export{data.exported ? ` of ${data.exported}` : ''} holds no data element with this id and version.
			</p>
		{:else}
			<p>This service holds no caDSR export, so it can show no data element.</p>
		{/if}
		<Requests asked={data.asked} />
	{/if}
{/key}
{#if read.unknown.length}
	<p class="quiet">
		The page does not know these parts of the address and shows itself without them: {partsTold(read.unknown)}.
	</p>
{/if}
