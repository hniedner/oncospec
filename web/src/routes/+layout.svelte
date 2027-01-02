<script lang="ts">
	import { flushSync } from 'svelte';
	import { afterNavigate, beforeNavigate } from '$app/navigation';
	import { navigating, page } from '$app/state';
	import '../app.css';
	import {
		hasOldView,
		namedRelease,
		partsTold,
		sameSearch,
		searchedText,
		searchKnows,
		switchesOf
	} from '#lib/address.ts';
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
	let shows = $derived(page.data as { attribution?: string; credit?: () => string | undefined; exportedBy?: string });
	// A part that comes later can bring its licence with it: a page with parts is asked for it each time.
	let attribution = $derived(shows.credit ? shows.credit() : shows.attribution);
	let exportedBy = $derived(shows.exportedBy);
	// The code in the address of a page that opened, if the release or its history knows it: "C3" is also a name.
	let open = $derived.by(() => {
		const { kind, history } = page.data as { kind?: string; history?: { value?: { events?: unknown } } };
		return page.error || (kind === 'absent' && !history?.value?.events) ? undefined : page.params.code;
	});
	// What the page of a search searches for, also where it failed.
	let searched = $derived(searchedText(page.url));
	// The switches of the page of a search, as they stand in the address now: `page.shallow` as on the concept's page.
	let switches = $derived(switchesOf(page.shallow?.url ?? page.url));
	// A search that is on its way for longer than most says so; the page before it stays until then. Not on the way back:
	// the browser returns to a place on the page, and there is none while the page is hidden.
	let awaited = $state<{ text: string; meaning: boolean }>();
	$effect(() => {
		const to = navigating.to?.url;
		const text = to ? searchedText(to) : '';
		if (!to || !text || navigating.type === 'popstate') return;
		const timer = setTimeout(
			() => (awaited = { text, meaning: release?.meaning === true && switchesOf(to).meaning }),
			300
		);
		return () => {
			clearTimeout(timer);
			awaited = undefined;
		};
	});
	// The pages of a concept and of a data element read their parameters themselves and say which they do not know. The
	// page of a code that the release does not hold and the page of a search pass over an old `view`.
	let unknown = $derived.by(() => {
		const { kind } = page.data as { kind?: string };
		if (kind === 'concept' || page.params.item) return [];
		const known = page.url.pathname.endsWith('/search')
			? searchKnows(page.url)
			: kind === 'absent' && hasOldView(page.url.searchParams)
				? ['view']
				: [];
		return [...new Set(page.url.searchParams.keys())].filter((name) => !known.includes(name));
	});

	beforeNavigate(({ type }) => {
		way.back = type === 'popstate';
	});

	// After a move the reader stands at the new page's heading; Back also returns to the place on the page.
	afterNavigate(({ type, shallow, from, to }) => {
		awaited = undefined;
		flushSync(); // a heading that is still hidden takes no focus
		// A shallow `goto` moves nowhere: it is a table that writes the address while the reader types.
		if (type === 'enter' || (type === 'goto' && shallow)) return;
		// The same text searched the other way: the reader stays at the switch.
		if (type === 'goto' && from && to && sameSearch(from.url, to.url)) return;
		document.querySelector<HTMLElement>('main h1')?.focus({ preventScroll: type === 'popstate' });
	});
</script>

<header>
	<a class="home" href="/" data-sveltekit-reload={data.away ? '' : 'off'}>OncoSpec</a>
	{#if release}<FindForm {release} {open} {searched} {switches} />{/if}
	{#if data.releases.length}<ReleaseChoice
			releases={data.releases}
			{release}
			code={page.params.code}
			item={page.params.item}
			{searched}
			{switches}
		/>{/if}
</header>

{#if awaited}
	<div class="awaited" role="status">
		<p class="as-heading">Search for “{awaited.text}”</p>
		<p>{awaited.meaning ? 'Searching by words and meaning …' : 'Searching by words …'}</p>
	</div>
{/if}
<main hidden={awaited !== undefined}>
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
