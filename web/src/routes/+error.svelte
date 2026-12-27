<script lang="ts">
	import { page } from '$app/state';
	import { conceptPath, isCode, releaseName, startPath, type Release } from '#lib/address.ts';

	let releases = $derived((page.data as { releases?: Release[] }).releases ?? []);
	// The release an address names and the service does not hold, taken apart from the address's first part.
	let named = $derived.by(() => {
		const [terminology = '', version] = (page.error?.release ?? '').split('@');
		return version ? { terminology, version } : undefined;
	});
	let missing = $derived(page.status === 404);
	let heading = $derived(
		!missing
			? 'The service does not answer just now'
			: named
				? `${releaseName(named)} is not loaded`
				: 'No page at this address'
	);

	/** The same page in a release the service holds. */
	const inside = (release: Release) => {
		const { code } = page.params;
		return code && isCode(code) ? conceptPath(release, code) : startPath(release);
	};
</script>

<svelte:head><title>{heading} · OncoSpec</title></svelte:head>

<h1 tabindex="-1">{heading}</h1>
{#if !missing}
	<p>The content could not be read. It may be back in a moment.</p>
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
		{#each releases as release (release.version)}
			<li><a href={inside(release)}>{releaseName(release)}</a></li>
		{/each}
	</ul>
{:else}
	<p>Begin at the <a href="/">start page</a>, or open a code above.</p>
{/if}
