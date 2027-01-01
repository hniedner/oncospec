<script lang="ts">
	import type { Release, TableAddress } from './address';
	import type { Api } from './api.svelte';
	import {
		counted,
		definitionsOf,
		sourcesOf,
		statusWords,
		synonymsOf,
		typesOf,
		type Concept,
		type Entry,
		type Item
	} from './concept';
	import CopyButtons from './CopyButtons.svelte';
	import type { Growing, ListPage } from './growing.svelte';
	import Enlarge from './Enlarge.svelte';
	import { storedFold, storeFold } from './fold';
	import HierarchyTree from './HierarchyTree.svelte';
	import HistoryList from './HistoryList.svelte';
	import Merges from './Merges.svelte';
	import ParentsLine from './ParentsLine.svelte';
	import type { History, Path } from './page';
	import RelationsSection from './RelationsSection.svelte';
	import Requests from './Requests.svelte';
	import { Tile } from './tile.svelte';

	interface Props {
		release: Release;
		concept: Concept;
		history: History | undefined;
		paths: Growing<Path>;
		parents: ListPage<Item>;
		children: ListPage<Item>;
		api: Api;
		asked: string[];
		address: string;
		view: TableAddress & { unknown: string[] };
		onview: (view: TableAddress) => void;
	}
	let { release, concept, history, paths, parents, children, api, asked, address, view, onview }: Props = $props();

	let { code } = $derived(concept);
	let name = $derived(concept.name ?? code);
	let named = $derived(concept.name ? `${code} ${concept.name}` : code);
	let definitions = $derived(definitionsOf(concept));
	let synonyms = $derived(synonymsOf(concept));
	let words = $derived(statusWords(concept));
	const tile = new Tile();
	let folded = $state(storedFold());
	let chosen = $state.raw<readonly string[]>([]);
</script>

{#snippet above()}<ParentsLine {release} {concept} parents={parents.items} />{/snippet}

{#snippet definition(entry: Entry)}
	{const sources = $derived(sourcesOf(entry))}
	<p class="text">
		{entry.value}
		{#if sources.length}<span class="quiet">({sources.join(', ')})</span>{/if}
	</p>
{/snippet}

<svelte:head><title>{concept.name ? `${name} ${code}` : code} · OncoSpec</title></svelte:head>

<div class="row title">
	<h1 tabindex="-1">{name}</h1>
	{#if concept.name}<code>{code}</code>{/if}
	<CopyButtons {named} {address} />
</div>
{@render above()}
<p class="row">
	{#each words as word (word)}<span class={['tag', concept.deprecated && 'retired']}>{word}</span>{/each}
	{#each typesOf(concept) as type (type)}<span class="tag">{type}</span>{/each}
</p>

{#if concept.deprecated}
	<div role="note" class="notice">
		<p><strong>This code is retired.</strong></p>
		<Merges {release} {code} events={history?.events} />
	</div>
{/if}

<div class={['halves', folded && 'folded']}>
	<div>
		<section aria-labelledby="definition">
			<h2 id="definition">Definition</h2>
			{#each definitions.own as entry, at (at)}
				{@render definition(entry)}
			{:else}
				<p class="quiet">The release holds no definition{definitions.others.length ? ' of NCI' : ''}.</p>
			{/each}
			{#if definitions.others.length}
				<details>
					<summary>{counted(definitions.others.length, 'other definition', 'other definitions')}</summary>
					{#each definitions.others as entry, at (at)}{@render definition(entry)}{/each}
				</details>
			{/if}
		</section>
		<section aria-labelledby="synonyms">
			<h2 id="synonyms">Synonyms</h2>
			{#if synonyms.length}
				<ul class="inline">
					{#each synonyms as synonym (synonym)}<li>{synonym}</li>{/each}
				</ul>
			{:else}
				<p class="quiet">The release holds no synonym.</p>
			{/if}
		</section>
		{#if history}<HistoryList {release} {code} events={history.events} />{/if}
	</div>
	<section
		{@attach tile.attach}
		class={['tile', 'hierarchy', tile.large && 'large']}
		role={tile.large ? 'dialog' : undefined}
		aria-modal={tile.large || undefined}
		aria-labelledby="hierarchy"
	>
		<h2 id="hierarchy">
			{#if tile.large}
				Hierarchy
			{:else}
				<button
					type="button"
					class="fold"
					aria-expanded={!folded}
					onclick={() => {
						folded = !folded;
						storeFold(folded);
					}}
				>
					Hierarchy{folded ? ` (${counted(paths.total, 'path', 'paths')})` : ''}
				</button>
			{/if}
		</h2>
		<Enlarge {tile} name="Hierarchy" />
		{#if tile.large}{@render above()}{/if}
		<HierarchyTree {release} {code} {paths} {api} {chosen} />
	</section>
</div>

<RelationsSection {release} {concept} {named} {parents} {children} {api} {view} {onview} {above} bind:chosen />
<Requests {asked} />
