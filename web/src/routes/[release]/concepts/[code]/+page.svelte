<script lang="ts">
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { navigating, page } from '$app/state';
	import AbsentPage from '#lib/AbsentPage.svelte';
	import { conceptPath, readTableAddress, tableSearch, type TableAddress } from '#lib/address.ts';
	import ConceptPage from '#lib/ConceptPage.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
	let path = $derived(conceptPath(data.release, data.code));
	// Read when the page of a concept opens; after that the table says what the address holds. After Back to an address the
	// table wrote, SvelteKit's `page.url` is the one it wrote over, and `page.shallow` holds the one in the browser.
	let view = $derived({
		path,
		...untrack(() => readTableAddress(new URLSearchParams((page.shallow?.url ?? page.url).search)))
	});
	let search = $derived(tableSearch(view));
	let address = $derived(new URL(path + search, page.url.origin).href);

	/** The address follows the table, without a new step in the browser's history. */
	function follow(shown: TableAddress) {
		const written = tableSearch(shown);
		if (written === search) return;
		search = written;
		const of = path;
		// A moment later: the router is not yet there while the first page is being made. Nothing is written once the reader
		// moves on: it would undo the move, or stand at another concept.
		setTimeout(() => {
			if (navigating.to === null && of === path) void goto(of + written, { shallow: true, replace: true });
		});
	}
</script>

{#key path}
	{#if data.kind === 'concept'}
		<ConceptPage {...data} {address} {view} onview={follow} />
	{:else}
		<AbsentPage {...data} />
	{/if}
{/key}
