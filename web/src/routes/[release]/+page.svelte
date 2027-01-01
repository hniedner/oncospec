<script lang="ts">
	import Start from '#lib/Start.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
</script>

<!-- Made anew for another release, as a tree is the release's own. -->
{#key data.tree}
	<Start release={data.release} tree={data.tree} count={data.count} apart={data.apart} asked={data.asked} />
{/key}
