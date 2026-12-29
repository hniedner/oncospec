<script lang="ts">
	import '@coding_doc/sveltedt/styles.css';
	import { DataTable, type DataTableColumn } from '@coding_doc/sveltedt';
	import { setContext, tick, untrack } from 'svelte';
	import { releaseName, type Release, type View } from './address';
	import { ProblemError } from './api.svelte';
	import { ARRANGEMENT, type Arrangement } from './arrangement';
	import { counted, statusWords } from './concept';
	import ConceptLink from './ConceptLink.svelte';
	import Requests from './Requests.svelte';
	import { STEP, type Hit, type Search } from './search.svelte';

	interface Props {
		release: Release;
		text: string;
		search: Search;
		view: View;
	}
	let { release, text, search, view }: Props = $props();
	setContext<Arrangement>(ARRANGEMENT, () => view);

	let found = $derived(search.found);
	let hits = $derived(found?.hits.shown ?? []);
	let total = $derived(found?.hits.total ?? 0);
	let step = $derived(Math.min(STEP, total - hits.length));
	let heading = $derived(text ? `Search for “${text}”` : 'Find a concept');
	let box = $state<HTMLElement>();
	let growing = $state(false);
	/** Why the next rows did not come: the service failed, or refuses the search, as after its index was made anew. */
	let failure = $state<'away' | 'refused'>();
	let retrying = $state(false);
	let title = $state<HTMLHeadingElement>();
	const number = (count: number) => count.toLocaleString('en-US');

	// The types of the rows in sight
	$effect(() => {
		const codes = hits.map(({ code }) => code);
		untrack(() => {
			void found?.types.read(codes);
		});
	});

	async function more(button: HTMLButtonElement) {
		if (growing || !found) return;
		const before = hits.length;
		failure = undefined;
		growing = true;
		try {
			await found.hits.more(STEP);
		} catch (error) {
			failure = error instanceof ProblemError && error.type === '/problems/invalid-request' ? 'refused' : 'away';
			return;
		} finally {
			growing = false;
		}
		const free = document.activeElement === button || document.activeElement === document.body;
		await tick();
		if (free) box?.querySelectorAll<HTMLElement>('tbody a')[before]?.focus();
	}

	async function retry() {
		if (!found || retrying) return;
		retrying = true; // the button stays as long, and with it the reader's place
		found.types.forgetFailures();
		const all = await found.types.read(hits.map(({ code }) => code));
		if (all) title?.focus();
		retrying = false;
	}

	const columns: DataTableColumn<Hit>[] = [
		{ id: 'name', label: 'Concept', cell: concept, rowHeader: true },
		{ id: 'status', label: 'Status', value: ({ row }) => statusWords(row).join(', ') },
		{ id: 'type', label: 'Semantic type', cell: type },
		{ id: 'children', label: 'Children', value: ({ row }) => counted(row.childCount ?? 0, 'child', 'children') }
	];
</script>

{#snippet concept({ row }: { row: Hit })}
	<ConceptLink {release} concept={row} />
	{#if row.name}<code>{row.code}</code>{/if}
	{#if row.matched === 'P90'}<br /><span class="quiet">found by another of its names</span>{/if}
{/snippet}

{#snippet type({ row }: { row: Hit })}
	{const held = $derived(found?.types.held.get(row.code))}
	{#if held}
		{held.length ? held.join(', ') : 'none'}
	{:else if found?.types.failed.has(row.code)}
		not loaded
	{:else}
		<span aria-hidden="true">…</span><span class="sr-only">being read</span>
	{/if}
{/snippet}

<svelte:head><title>{heading} · OncoSpec</title></svelte:head>

<h1 tabindex="-1" bind:this={title}>{heading}</h1>
{#if search.found}
	{#if total === 0}<p><strong>No name holds any of these words.</strong></p>{/if}
	<p class="quiet">
		Concepts with any of these words in one of their names, the best match first. Words are compared as NCIt writes
		them: “neoplasm” does not find “neoplasms”.
	</p>
{:else if search.reason === 'not built'}
	<p>
		The names of this release cannot be searched: it has no search index. The code of a concept, typed above, opens it.
	</p>
{:else if search.reason === 'refused'}
	<p>This text cannot be searched: at most 200 characters and 64 words, and no control characters.</p>
{:else}
	<p>Type a name of a concept above, or a word of one, or its code, such as C4817.</p>
{/if}

{#if total > 0}
	<div class="results" bind:this={box}>
		<DataTable
			rows={hits}
			{columns}
			getRowId={({ row }: { row: Hit }) => row.code}
			caption="Concepts of {releaseName(release)} found for “{text}”"
			regionLabel="Table of the concepts found"
			messages={{ rowCount: (count) => `${number(count)} of ${number(total)} concepts are in the table.` }}
		/>
	</div>
	<p class="row">
		<span class="quiet">
			{number(hits.length)} of {number(total)}
			{total === 1 ? 'concept' : 'concepts'} with at least one of the words
		</span>
		{#if step > 0}
			<button
				type="button"
				class="plain"
				aria-disabled={growing || undefined}
				onclick={({ currentTarget }) => more(currentTarget)}
			>
				Show {step} more
			</button>
		{/if}
	</p>
	<p class="row">
		<span role="status">{found?.types.failed.size ? 'Some semantic types did not come.' : ''}</span>
		{#if retrying || found?.types.failed.size}
			<button type="button" class="plain" aria-disabled={retrying || undefined} onclick={retry}>Try again</button>
		{/if}
	</p>
	{#if failure === 'away'}
		<p role="alert">The next concepts did not come. Try once more.</p>
	{:else if failure}
		<p role="alert">These results cannot be read on: the search has changed since it was made.</p>
		<button
			type="button"
			class="plain"
			onclick={() => {
				location.reload();
			}}
		>
			Search again
		</button>
	{/if}
{/if}
<Requests asked={search.asked} />
