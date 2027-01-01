<script lang="ts">
	import { afterNavigate, beforeNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import '../app.css';
	import { namedRelease, nearbyAsked, partsTold, readTableAddress, searchedText } from '#lib/address.ts';
	import FindForm from '#lib/FindForm.svelte';
	import ReleaseChoice from '#lib/ReleaseChoice.svelte';
	import { way } from '#lib/way.ts';
	import type { LayoutProps } from './$types';

	let { data, children }: LayoutProps = $props();
	let named = $derived(page.params.release);
	let release = $derived(
		named === undefined ? data.releases.find(({ current }) => current) : namedRelease(data.releases, named)
	);
	// Whose content the page beside it shows.
	let { attribution, exportedBy } = $derived(page.data as { attribution?: string; exportedBy?: string });
	// The code in the address of a page that opened, if the release or its history knows it: "C3" is also a name.
	let open = $derived.by(() => {
		const { kind, history } = page.data as { kind?: string; history?: { events?: unknown } };
		return page.error || (kind === 'absent' && !history?.events) ? undefined : page.params.code;
	});
	// What the page of a search searches for, also where it failed.
	let searched = $derived(searchedText(page.url));
	// What a concept's address says of the arrangement, or that of a search, which carries it on; no other page has one.
	// `page.shallow` as on the concept's page.
	let arrangement = $derived(
		page.params.code || searched ? readTableAddress((page.shallow?.url ?? page.url).searchParams).view : 'side'
	);
	// The switch of the page of a search, as it stands in the address now.
	let nearby = $derived(searched !== '' && nearbyAsked(page.shallow?.url ?? page.url));
	// The pages of a concept and of a data element read their parameters themselves and say which they do not know. The page of a code that the release
	// does not hold and the page of a search keep a known `view`, to carry it on.
	let unknown = $derived.by(() => {
		const { kind } = page.data as { kind?: string };
		if (kind === 'concept' || page.params.item) return [];
		const searches = page.url.pathname.endsWith('/search');
		const known = searches ? ['q', ...(nearbyAsked(page.url) ? ['nearby'] : [])] : [];
		const names = [...new Set(page.url.searchParams.keys())].filter((name) => !known.includes(name));
		if ((kind !== 'absent' && !searches) || readTableAddress(page.url.searchParams).unknown.includes('view'))
			return names;
		return names.filter((name) => name !== 'view');
	});

	beforeNavigate(({ type }) => {
		way.back = type === 'popstate';
	});

	// After a move the reader stands at the new page's heading; Back also returns to the place on the page.
	afterNavigate(({ type, shallow }) => {
		// A shallow `goto` moves nowhere: it is a table that writes the address while the reader types.
		if (type === 'enter' || (type === 'goto' && shallow)) return;
		document.querySelector<HTMLElement>('main h1')?.focus({ preventScroll: type === 'popstate' });
	});
</script>

<header>
	<a class="home" href="/" data-sveltekit-reload={data.away ? '' : 'off'}>OncoSpec</a>
	{#if release}<FindForm {release} {open} {searched} {arrangement} {nearby} />{/if}
	{#if data.releases.length}<ReleaseChoice
			releases={data.releases}
			{release}
			code={page.params.code}
			item={page.params.item}
			{searched}
			{arrangement}
			{nearby}
		/>{/if}
</header>

<main>
	{@render children()}
	{#if unknown.length}
		<p class="quiet">
			The page does not know these parts of the address and shows itself without them: {partsTold(unknown)}.
		</p>
	{/if}
</main>

<footer>
	{#if exportedBy}<p>{exportedBy}. The export states no licence.</p>{/if}
	{#if attribution}
		<p>{attribution}. Licence: <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></p>
	{/if}
	<p>OncoSpec is an independent project. It is not a service of the National Cancer Institute.</p>
</footer>
