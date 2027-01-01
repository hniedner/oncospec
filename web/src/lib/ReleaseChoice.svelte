<script lang="ts">
	import { goto } from '$app/navigation';
	import {
		conceptPath,
		elementPath,
		isCode,
		isItem,
		releaseName,
		searchPath,
		startPath,
		type Release,
		type Switches,
		type View
	} from './address';

	interface Props {
		releases: Release[];
		/** The release of the page; nothing where the address names none that is loaded. */
		release: Release | undefined;
		code: string | undefined;
		/** The data element of the page, by id and version. */
		item?: string | undefined;
		/** What the page has searched for, where it is that of a search. */
		searched: string;
		arrangement: View;
		switches: Switches;
	}
	let { releases, release, code, item, searched, arrangement, switches }: Props = $props();
	// Written to by the reader's choice, and set again when the page's release changes.
	let chosen = $derived(release ? releases.indexOf(release) : -1);

	async function change(event: SubmitEvent) {
		event.preventDefault();
		const other = releases[chosen];
		if (!other) return;
		if (item && isItem(item)) await goto(elementPath(other, item));
		else if (searched) await goto(searchPath(other, searched, arrangement, switches));
		else await goto(code && isCode(code) ? conceptPath(other, code, arrangement) : startPath(other));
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
