<script lang="ts">
	import { page } from '$app/state';
	import {
		conceptPath,
		elementPath,
		isItem,
		isCode,
		releaseName,
		searchedText,
		searchPath,
		startPath,
		switchesOf,
		type Release
	} from '#lib/address.ts';

	let releases = $derived((page.data as { releases?: Release[] }).releases ?? []);
	// The release an address names and the service does not hold, taken apart from the address's first part.
	let named = $derived.by(() => {
		const [terminology = '', version] = (page.error?.release ?? '').split('@');
		return version ? { terminology, version } : undefined;
	});
	const FAILURES = {
		away: ['The service does not answer just now', 'The content could not be read. It may be back in a moment.'],
		refused: ['The service cannot give this content', ''],
		fault: ['This page failed', 'The fault is in the page, not in the content. Trying again may not help.']
	} as const;
	let failure = $derived(page.error?.failure);
	let missing = $derived(
		named ? `${releaseName(named)} is not loaded` : releases.length ? 'No page at this address' : 'No release is loaded'
	);
	let heading = $derived(failure ? FAILURES[failure][0] : missing);

	/** The same page in a release the service holds. */
	const inside = (release: Release) => {
		const { code, item } = page.params;
		const text = searchedText(page.url);
		if (item && isItem(item)) return elementPath(release, item);
		if (text) return searchPath(release, text, 'side', switchesOf(page.url));
		return code && isCode(code) ? conceptPath(release, code) : startPath(release);
	};
</script>

<svelte:head><title>{heading} · OncoSpec</title></svelte:head>

<h1 tabindex="-1">{heading}</h1>
{#if failure}
	<p>{FAILURES[failure][1] || page.error?.message}</p>
	{#if failure === 'away' && searchedText(page.url)}<p>A search for fewer or rarer words takes less time.</p>{/if}
	<button
		type="button"
		onclick={() => {
			location.reload();
		}}
	>
		Try again
	</button>
{:else if named}
	<p>The releases this service holds:</p>
	<ul>
		{#each releases as release (`${release.terminology}@${release.version}`)}
			<li><a href={inside(release)}>{releaseName(release)}</a></li>
		{/each}
	</ul>
{:else}
	<p>Begin at the <a href="/">start page</a>, or find a name or a code above.</p>
{/if}
