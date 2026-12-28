<script lang="ts">
	import Start from '#lib/Start.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
</script>

<Start release={data.release} answer={data.answer} asked={data.asked} />
