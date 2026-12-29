<script lang="ts">
	import { onDestroy, setContext, untrack } from 'svelte';
	import { beforeNavigate, goto } from '$app/navigation';
	import { navigating, page } from '$app/state';
	import AbsentPage from '#lib/AbsentPage.svelte';
	import { conceptPath, readTableAddress, tableSearch, type TableAddress } from '#lib/address.ts';
	import { ARRANGEMENT, type Arrangement } from '#lib/arrangement.ts';
	import ConceptPage from '#lib/ConceptPage.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
	let path = $derived(conceptPath(data.release, data.code));
	// Read when the page of a concept opens; after that the table says what the address holds. After Back to an address the
	// table wrote, SvelteKit's `page.url` is the one it wrote over, and `page.shallow` holds the one in the browser.
	let opened = $derived({ path, params: untrack(() => new URLSearchParams((page.shallow?.url ?? page.url).search)) });
	let view = $derived(readTableAddress(opened.params));
	// `view=side` says what no `view` says: it is taken out of the address, also where nothing else changes.
	let spelledOut = $derived(opened.params.get('view') === 'side');
	let search = $derived(tableSearch(view));
	let address = $derived(new URL(path + search, page.url.origin).href);
	setContext<Arrangement>(ARRANGEMENT, () => readTableAddress(new URLSearchParams(search)).view);

	/** The least time between two writes of the address, in ms: WebKit refuses more than 100 in 10 s, and all links then. */
	const PAUSE = 250;
	let written = 0; // when it was last
	let timer: ReturnType<typeof setTimeout> | undefined;
	let waiting: { of: string; address: string } | undefined;

	/** The address follows the table, without a new step in the browser's history. */
	function follow(shown: TableAddress) {
		const next = tableSearch(shown);
		if (next === search && !spelledOut) return;
		spelledOut = false;
		search = next;
		waiting = { of: path, address: path + next };
		clearTimeout(timer);
		// A moment later: the router is not yet there while the first page is being made.
		timer = setTimeout(write, Math.max(0, written + PAUSE - performance.now()));
	}

	function write() {
		const now = waiting;
		waiting = undefined;
		written = performance.now();
		// Nothing during a move, which it would undo, nor at another concept.
		if (now?.of === path && navigating.to === null) void goto(now.address, { shallow: true, replace: true });
	}

	// The reader moves on. What waits is written into the entry that is left, for Back; past the router, which is busy
	// with the move. After the browser's own Back the entry is another one already.
	beforeNavigate(({ type, shallow }) => {
		if (shallow) return;
		if (waiting && type !== 'popstate') history.replaceState(history.state, '', waiting.address);
		waiting = undefined;
	});
	onDestroy(() => {
		clearTimeout(timer);
	});
</script>

{#key path}
	{#if data.kind === 'concept'}
		<ConceptPage {...data} {address} {view} onview={follow} />
	{:else}
		<AbsentPage {...data} {address} />
	{/if}
{/key}
