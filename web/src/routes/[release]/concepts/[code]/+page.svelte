<script lang="ts">
	import { page } from '$app/state';
	import AbsentPage from '#lib/AbsentPage.svelte';
	import { conceptPath } from '#lib/address.ts';
	import ConceptPage from '#lib/ConceptPage.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
	let address = $derived(new URL(conceptPath(data.release, data.code), page.url.origin).href);
</script>

{#key address}
	{#if data.kind === 'concept'}
		<ConceptPage {...data} {address} />
	{:else}
		<AbsentPage {...data} />
	{/if}
{/key}
