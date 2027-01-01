<script lang="ts">
	import { conceptPath, type Release } from './address';

	interface Props {
		release: Release;
		concept: { code: string; name?: string | undefined };
	}
	let { release, concept }: Props = $props();
</script>

<a href={conceptPath(release, concept.code)}>{concept.name ?? concept.code}</a>
