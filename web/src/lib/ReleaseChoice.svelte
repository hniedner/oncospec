<script lang="ts">
	import { goto } from '$app/navigation';
	import { conceptPath, releaseName, startPath, type Release } from './address';

	interface Props {
		releases: Release[];
		release: Release | undefined;
		code: string | undefined;
	}
	let { releases, release, code }: Props = $props();
	let chosen = $derived(release ? releases.indexOf(release) : -1);

	async function choose(event: Event & { currentTarget: HTMLSelectElement }) {
		const other = releases[event.currentTarget.selectedIndex];
		if (other) await goto(code ? conceptPath(other, code) : startPath(other));
	}
</script>

<div class="row">
	<label for="release">Release</label>
	<select id="release" value={chosen} onchange={choose}>
		{#each releases as one, at (at)}
			<option value={at}>{releaseName(one)}{one.current ? ' (current)' : ''}</option>
		{/each}
	</select>
</div>
