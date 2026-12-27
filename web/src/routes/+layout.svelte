<script lang="ts">
	import { afterNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import '../app.css';
	import { namedRelease } from '#lib/address.ts';
	import CodeForm from '#lib/CodeForm.svelte';
	import ReleaseChoice from '#lib/ReleaseChoice.svelte';
	import type { LayoutProps } from './$types';

	let { data, children }: LayoutProps = $props();
	let named = $derived(page.params.release);
	let release = $derived(
		named === undefined ? data.releases.find(({ current }) => current) : namedRelease(data.releases, named)
	);
	// Whose content the page beside it shows.
	let { attribution } = $derived(page.data as { attribution?: string });
	let unknown = $derived([...new Set(page.url.searchParams.keys())]);

	// After a move the reader stands at the new page's heading; Back also returns to the place on the page.
	afterNavigate(({ type }) => {
		if (type === 'enter') return;
		document.querySelector<HTMLElement>('main h1')?.focus({ preventScroll: type === 'popstate' });
	});
</script>

<header>
	<a class="home" href="/" data-sveltekit-reload={data.away ? '' : 'off'}>OncoSpec</a>
	{#if release}<CodeForm {release} />{/if}
	{#if data.releases.length}<ReleaseChoice releases={data.releases} {release} code={page.params.code} />{/if}
</header>

<main>
	{@render children()}
	{#if unknown.length}
		<p class="quiet">
			The page does not know these parts of the address and shows itself without them: {unknown.join(', ')}.
		</p>
	{/if}
</main>

<footer>
	{#if attribution}
		<p>{attribution}. Licence: <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></p>
	{/if}
	<p>OncoSpec is an independent project. It is not a service of the National Cancer Institute.</p>
</footer>
