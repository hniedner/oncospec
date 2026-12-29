<script lang="ts">
	import { getContext } from 'svelte';
	import { conceptPath, type Release } from './address';
	import { ARRANGEMENT, type Arrangement } from './arrangement';

	interface Props {
		release: Release;
		concept: { code: string; name?: string | undefined };
	}
	let { release, concept }: Props = $props();
	const arrangement = getContext<Arrangement | undefined>(ARRANGEMENT);
</script>

<a href={conceptPath(release, concept.code, arrangement?.())}>{concept.name ?? concept.code}</a>
