<script lang="ts">
	import '@coding_doc/sveltedt/styles.css';
	import { DataTable, type DataTableColumn } from '@coding_doc/sveltedt';
	import { tick } from 'svelte';
	import { releaseName, searchPath, STAGES, type Release, type Switches } from './address';
	import { ProblemError } from './api.svelte';
	import { counted, typeWords } from './concept';
	import ConceptLink from './ConceptLink.svelte';
	import Marks from './Marks.svelte';
	import NearbyConcepts from './NearbyConcepts.svelte';
	import Requests from './Requests.svelte';
	import Stages from './Stages.svelte';
	import { STEP, type Hit, type Search } from './search.svelte';

	interface Props {
		release: Release;
		text: string;
		search: Search;
		switches: Switches;
	}
	let { release, text, search, switches }: Props = $props();
	let nearby = $derived(switches.nearby);

	let found = $derived(search.found);
	let hits = $derived(found?.hits.shown ?? []);
	let total = $derived(found?.hits.total ?? 0);
	let step = $derived(Math.min(STEP, total - hits.length));
	let heading = $derived(text ? `Search for “${text}”` : 'Find a concept');
	/** Whether the words stand in no name at all, as far as the numbers say. */
	let nowhere = $derived(
		Object.values((search.found && search.left.numbers) ?? { retired: 1 }).every((number) => number === 0)
	);
	/** "No active concept", by the stages that are shown. */
	let none = $derived(
		switches.upto === 'retired'
			? 'No concept'
			: `No ${STAGES.slice(0, STAGES.indexOf(switches.upto) + 1).join(' or ')} concept`
	);
	let nothing = $derived(nowhere ? 'No name holds any of these words.' : `${none} has any of these words in a name.`);
	let all = $derived(!!search.found && search.left.match === 'all');
	let withSome = $derived(search.found ? search.more : undefined);
	let box = $state<HTMLElement>();
	let growing = $state(false);
	/** Why the next rows did not come: the service failed, or refuses the search, as after its index was made anew. */
	let failure = $state<'away' | 'refused'>();
	const number = (count: number) => count.toLocaleString('en-US');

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

	const HOW = { 'words-and-meaning': 'found by words and meaning', meaning: 'found by meaning' };
	const WHICH = { P108: 'the name', P90: 'the name', P97: 'the definition', P325: 'the definition' };
	/** A definition can be a page long; its beginning says what it is about. */
	const brief = (all: string) => (all.length > 160 ? `${all.slice(0, 160).trimEnd()} …` : all);

	const childrenOf = ({ row }: { row: Hit }) =>
		row.childCount === undefined ? '' : counted(row.childCount, 'child', 'children');

	const columns: DataTableColumn<Hit>[] = [
		{ id: 'name', label: 'Concept', cell: concept, rowHeader: true },
		{ id: 'status', label: 'Status', cell: standing },
		{ id: 'type', label: 'Semantic type', value: ({ row }) => typeWords(row) },
		{ id: 'children', label: 'Children', value: childrenOf }
	];
</script>

{#snippet concept({ row }: { row: Hit })}
	<ConceptLink {release} concept={row} />
	{#if row.name}<code>{row.code}</code>{/if}
	{#if row.found}
		<br /><span class="quiet">{HOW[row.found]}: {WHICH[row.matched]} “{brief(row.text ?? '')}”</span>
	{:else if row.matched === 'P90'}<br /><span class="quiet">found by another of its names</span>{/if}
{/snippet}

{#snippet typed()}
	<p class="quiet">
		Letter case and accents make no difference, and signs separate words, so “IL-2” is searched as “IL” and “2”.
	</p>
{/snippet}

{#snippet standing({ row }: { row: Hit })}{row.stage === 'active' ? 'Active' : ''}
	<Marks concept={row} />{/snippet}

<svelte:head><title>{heading} · OncoSpec</title></svelte:head>

<h1 tabindex="-1">{heading}</h1>
{#if search.found}
	<Stages {release} {text} {switches} byMeaning={!!search.meaning} left={search.left} {hits} />
	{#if search.byWords}
		<p role="status">
			The search by meaning did not answer just now, so only the words were searched.
			<button
				type="button"
				class="plain"
				onclick={() => {
					location.reload();
				}}
			>
				Try again
			</button>
		</p>
	{/if}
	{#if search.meaning}
		<p class="quiet">
			Best match first, by words and meaning together, in OncoSpec's order, not NCIt's. A concept need not have all of
			the words.
		</p>
		<details>
			<summary>How is this ordered?</summary>
			<p class="quiet">
				Every concept is more or less near to your text, so there is no number of matches: the 100 best can be read. The
				texts of the concepts ({search.meaning.texts}) are compared by their words and, for their meaning, by the model
				{search.meaning.model.name} ({search.meaning.model.revision}). The order is worked out by {search.ranking}.
			</p>
			{@render typed()}
		</details>
	{:else}
		{#if total === 0}<p><strong>{nothing}</strong></p>{/if}
		{#if search.lacking}<p><strong>{none} has all of these words in one name. These have some of them.</strong></p>{/if}
		<p class="quiet">
			Concepts with {all ? 'all' : 'any'} of these words in one of their names, best match first in OncoSpec's order, not
			NCIt's.
		</p>
		<details>
			<summary>How is this ordered?</summary>
			<p class="quiet">
				Words are compared as NCIt writes them: “neoplasm” does not find “neoplasms”. The order is worked out by {search.ranking}.
			</p>
			{@render typed()}
		</details>
	{/if}
{:else if search.reason === 'not built'}
	<p>
		The names of this release cannot be searched: the service has no search index of this release open. The code of a
		concept, typed above, opens it.
	</p>
{:else if search.reason === 'refused'}
	<p>This text cannot be searched: at most 200 characters and 64 words, and no control characters.</p>
{:else}
	<p>Type a name of a concept above, or a word of one, or its code, such as C4817.</p>
{/if}

{#if total > 0}
	{#if nearby && found?.nearby}
		<button type="button" class="plain jump" onclick={() => document.getElementById('nearby-heading')?.focus()}>
			Nearby concepts, below the results
		</button>
	{/if}
	<div class={['found', nearby && 'beside']}>
		<div>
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
					{#if search.found && search.meaning}
						{number(hits.length)} of the {number(total)} best
					{:else}
						{number(hits.length)} of {number(total)}
						{total === 1 ? 'concept' : 'concepts'} with {all ? 'all of the words' : 'at least one of the words'}
					{/if}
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
			{#if withSome && withSome.total !== total}
				<p>
					<a href={searchPath(release, text, { ...switches, some: true })}>
						Show also those with some of the words{withSome.total === undefined
							? ''
							: ` (${number(withSome.total)} concepts)`}
					</a>
				</p>
			{/if}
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
		</div>
		{#if nearby && found}<NearbyConcepts {release} {found} />{/if}
	</div>
{/if}
<Requests asked={search.asked} />
