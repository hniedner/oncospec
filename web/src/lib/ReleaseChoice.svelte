<script lang="ts">
	import { goto } from '$app/navigation';
	import { conceptPath, isCode, releaseName, startPath, type Release } from './address';

	interface Props {
		releases: Release[];
		/** The release of the page; nothing where the address names none that is loaded. */
		release: Release | undefined;
		code: string | undefined;
	}
	let { releases, release, code }: Props = $props();
	// Written to by the reader's choice, and set again when the page's release changes.
	let chosen = $derived(release ? releases.indexOf(release) : -1);

	async function change(event: SubmitEvent) {
		event.preventDefault();
		const other = releases[chosen];
		if (other) await goto(code && isCode(code) ? conceptPath(other, code) : startPath(other));
	}
</script>

<form class="row" onsubmit={change}>
	<label for="release">Release</label>
	<select id="release" bind:value={chosen}>
		{#each releases as one, at (at)}
			<option value={at}>{releaseName(one)}{one.current ? ' (current)' : ''}</option>
		{/each}
	</select>
	<button class="plain">Change</button>
</form>
