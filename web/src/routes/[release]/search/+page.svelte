<script lang="ts">
	import SearchPage from '#lib/SearchPage.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
</script>

{#key data.search}
	<SearchPage release={data.release} text={data.text} search={data.search} view={data.view} />
{/key}
