<script lang="ts">
	import { page } from '$app/state';
	import { switchesOf } from '#lib/address.ts';
	import SearchPage from '#lib/SearchPage.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
	// The switch for the nearby concepts writes the address alone: `page.shallow` as on the concept's page.
	let switches = $derived(switchesOf(page.shallow?.url ?? page.url));
</script>

{#key data.search}
	<SearchPage release={data.release} text={data.text} search={data.search} view={data.view} {switches} />
{/key}
