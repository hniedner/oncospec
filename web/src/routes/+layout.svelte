<script lang="ts">
	import { afterNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import '../app.css';
	import type { Release } from '#lib/address.ts';
	import CodeForm from '#lib/CodeForm.svelte';
	import ReleaseChoice from '#lib/ReleaseChoice.svelte';
	import type { LayoutProps } from './$types';

	let { data, children }: LayoutProps = $props();
	// What the page beside it loaded: its release, and whose content it shows.
	let shown = $derived(page.data as { release?: Release; attribution?: string });
	let release = $derived(shown.release ?? data.releases.find(({ current }) => current));

	// After a move the reader stands at the new page's heading, not at its top.
	afterNavigate(({ type }) => {
		if (type !== 'enter') document.querySelector<HTMLElement>('main h1')?.focus();
	});
</script>

<header>
	<a class="home" href="/">OncoSpec</a>
	{#if release}
		<CodeForm {release} />
		<ReleaseChoice releases={data.releases} {release} code={page.params.code} />
	{/if}
</header>

<main>{@render children()}</main>

<footer>
	{#if shown.attribution}
		<p>{shown.attribution}. Licence: <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></p>
	{/if}
	<p>OncoSpec is an independent project. It is not a service of the National Cancer Institute.</p>
</footer>
