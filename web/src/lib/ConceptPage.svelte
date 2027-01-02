<script lang="ts">
	import { untrack } from 'svelte';
	import { conceptPath, type Release, type TableAddress } from './address';
	import type { Api } from './api.svelte';
	import {
		counted,
		definitionsOf,
		sourcesOf,
		synonymsOf,
		typesOf,
		type Concept,
		type Entry,
		type Item
	} from './concept';
	import CopyButtons from './CopyButtons.svelte';
	import { Divided } from './divided.svelte';
	import type { Growing, ListPage } from './growing.svelte';
	import Enlarge from './Enlarge.svelte';
	import { storedFold, storeFold } from './fold';
	import Grip from './Grip.svelte';
	import HierarchyTree from './HierarchyTree.svelte';
	import HistoryList from './HistoryList.svelte';
	import Merges from './Merges.svelte';
	import type MappedCodes from './MappedCodes.svelte';
	import Marks from './Marks.svelte';
	import ParentsLine from './ParentsLine.svelte';
	import type { History, Path } from './page';
	import type { Part } from './part.svelte';
	import PartLost from './PartLost.svelte';
	import RelationsSection from './RelationsSection.svelte';
	import Requests from './Requests.svelte';
	import { Tile } from './tile.svelte';
	import { Uses } from './uses.svelte';
	import { scrollPlace } from './way';

	interface Props {
		release: Release;
		concept: Concept;
		history: Part<History | undefined>;
		paths: Part<Growing<Path>>;
		parents: Part<ListPage<Item>>;
		children: Part<ListPage<Item>>;
		/** The script for the mapped codes, of a concept that has some. */
		maps?: Part<{ default: typeof MappedCodes }> | undefined;
		api: Api;
		asked: string[];
		address: string;
		view: TableAddress & { unknown: string[] };
		onview: (view: TableAddress) => void;
	}
	let { release, concept, history, paths, parents, children, maps, api, asked, address, view, onview }: Props =
		$props();

	let { code } = $derived(concept);
	let name = $derived(concept.name ?? code);
	let named = $derived(concept.name ? `${code} ${concept.name}` : code);
	let definitions = $derived(definitionsOf(concept));
	let synonyms = $derived(synonymsOf(concept));
	const id = $props.id();
	const tile = new Tile();
	const divided = new Divided();
	let folded = $state(storedFold());
	let chosen = $state.raw<readonly string[]>([]);
	const detailsPlace = scrollPlace(untrack(() => `${conceptPath(release, concept.code)} details`));
</script>

{#snippet above()}
	<div class="above" tabindex="-1">
		{#if parents.value}
			<ParentsLine {release} {concept} parents={parents.value.items} />
		{:else}
			<div class="row">
				<PartLost part={parents} what="The parents" />
			</div>
		{/if}
	</div>
{/snippet}

{#snippet lost()}
	{#each [{ part: parents, what: 'The parents' }, { part: children, what: 'The children' }] as one (one.what)}
		{#if !one.part.came}
			<div class="row">
				<PartLost {...one} />
			</div>
		{/if}
	{/each}
{/snippet}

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
	<button
		type="button"
		class="plain reset"
		onclick={() => {
			divided.reset();
		}}
	>
		Reset the panes
	</button>
</div>
{@render above()}
<p class="row">
	{#if concept.stage === 'active'}<span class="tag">Active</span>{/if}
	<Marks {concept} />
	{#each typesOf(concept) as type (type)}<span class="tag">{type}</span>{/each}
</p>
{#if history.value?.line}
	<history.value.line
		{release}
		predecessors={history.value.predecessors}
		usesOf={(from: string) => new Uses(api, release, from)}
	/>
{/if}

{#if concept.deprecated}
	<div role="note" class="notice" tabindex="-1">
		<p><strong>This code is retired.</strong></p>
		{#if history.came}
			<Merges {release} {code} events={history.value?.events} />
		{:else}
			<PartLost part={history} what="What took its place" />
		{/if}
	</div>
{/if}

<div class="panes">
	<div id="{id}-above" class={['pair', folded && 'folded']}>
		<!-- It scrolls: by keyboard too. -->
		<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
		<section
			{@attach detailsPlace}
			id="{id}-details"
			class={['pane', 'details', !folded && 'first']}
			tabindex="0"
			aria-label="Details"
		>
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
			{#if maps?.value}
				<maps.value.default {concept} />
			{:else if maps}
				<PartLost part={maps} what="The mapped codes" />
			{/if}
			<HistoryList {release} {code} {history} />
		</section>
		{#if !folded}
			<Grip {divided} edge="upper" label="Divide details and hierarchy" controls="{id}-details" />
		{/if}
		<section
			{@attach tile.attach}
			class={['pane', 'tile', 'hierarchy', tile.large && 'large']}
			role={tile.large ? 'dialog' : undefined}
			aria-modal={tile.large || undefined}
			aria-labelledby="hierarchy"
		>
			<h2 id="hierarchy" tabindex="-1">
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
						Hierarchy{folded && paths.value ? ` (${counted(paths.value.total, 'path', 'paths')})` : ''}
					</button>
				{/if}
			</h2>
			<Enlarge {tile} name="Hierarchy" />
			{#if tile.large}{@render above()}{/if}
			{#if paths.value}
				<HierarchyTree {release} {code} paths={paths.value} {api} {chosen} />
			{:else}
				<PartLost part={paths} what="The paths to the top" />
			{/if}
		</section>
	</div>
	<Grip {divided} edge="above" label="Divide above and below" controls="{id}-above" />
	<RelationsSection
		{release}
		{concept}
		{named}
		parents={parents.value}
		children={children.value}
		{lost}
		{api}
		{divided}
		{view}
		{onview}
		{above}
		bind:chosen
	/>
</div>
<Requests {asked} />
