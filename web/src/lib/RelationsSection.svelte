<script lang="ts">
	import '@coding_doc/sveltedt/styles.css';
	// Here and not with the graph's script: in WebKit a style sheet that comes as the rows are laid out raises an error.
	import '@coding_doc/sveltekg/styles.css';
	import {
		DataTable,
		Pagination,
		type DataTableColumn,
		type DataTableSelection,
		type DataTableSortEntry
	} from '@coding_doc/sveltedt';
	import { createLocalSource } from '@coding_doc/sveltedt/local';
	import { onDestroy, onMount, untrack, type Snippet } from 'svelte';
	import { conceptPath, partsTold, type Group, type TableAddress, type Release } from './address';
	import type { Api } from './api.svelte';
	import { counted, statusWords, typesOf, typeWords, type Concept, type Item } from './concept';
	import ConceptLink from './ConceptLink.svelte';
	import type { Divided } from './divided.svelte';
	import GraphPane from './GraphPane.svelte';
	import { GraphState, neighboursFrom } from './graph.svelte';
	import type { ListPage } from './growing.svelte';
	import Panes from './Panes.svelte';
	import { Relations } from './relations.svelte';
	import { orderOf, rowKey, sortOf, type Row } from './relations';
	import { Stated } from './stated.svelte';
	import { Uses } from './uses.svelte';
	import { kept, scrollPlace } from './way';

	interface Props {
		release: Release;
		concept: Pick<Concept, 'code' | 'name' | 'stage' | 'deprecated'>;
		named: string;
		/** Nothing where the list did not come; `lost` then says so. */
		parents: ListPage<Item> | undefined;
		children: ListPage<Item> | undefined;
		lost?: Snippet;
		api: Api;
		divided: Divided;
		view: TableAddress & { unknown: string[] };
		onview: (view: TableAddress) => void;
		/** What stands over the table or the graph that fills the window. */
		above?: Snippet;
		/** The codes chosen in the table and the graph, for the page. */
		chosen?: readonly string[];
	}
	let {
		release,
		concept: of,
		named,
		parents,
		children,
		lost,
		api,
		divided,
		view,
		onview,
		above,
		chosen = $bindable()
	}: Props = $props();

	const LIMIT = 50;
	const NONE: ListPage<Item> = { items: [], total: 0, next: null };
	// The page is made anew for another concept, so what it was given is read once.
	const initial = untrack(() => ({ view, relations: new Relations(api, parents ?? NONE, children ?? NONE) }));
	const relations = initial.relations;
	$effect(() => {
		const came = [parents ?? NONE, children ?? NONE] as const;
		untrack(() => {
			relations.take(...came);
		});
	});
	let both = $derived(parents !== undefined && children !== undefined);
	let group = $state(initial.view.group);
	const stated = untrack(() => new Stated(api, release, of.code));
	// With what was chosen and read of the data elements, and the table's place, as they were left, after Back.
	const here = untrack(() => conceptPath(release, of.code));
	const uses = untrack(() => kept(`${here} uses`, () => new Uses(api, release, of.code)));
	untrack(() => {
		uses.asking.by(api);
	});
	const place = scrollPlace(`${here} table`);
	onMount(() => {
		void stated.count();
		void uses.count();
	});
	const linked = untrack(
		() =>
			new GraphState(
				{
					code: of.code,
					name: of.name,
					stage: of.stage,
					deprecated: of.deprecated,
					get childCount() {
						return children?.total;
					}
				},
				() => relations.rows,
				neighboursFrom(api, release)
			)
	);
	onDestroy(() => {
		relations.leave();
		stated.leave();
		linked.leave();
	});

	$effect(() => {
		chosen = linked.chosen;
	});

	let pointedRow = $derived.by(() => {
		const row = source.table.rows.find(({ code }) => code === linked.nodePointed);
		return row ? rowKey(row) : null;
	});
	const selection: DataTableSelection<Row> = {
		isSelected: ({ row }) => linked.chosen.includes(row.code),
		name: ({ row }) => `Mark ${row.name ?? row.code} in the graph`
	};
	const rowOfId = (id: string | number) => relations.rows.find((row) => rowKey(row) === id);

	const statusText = (row: Row) => (row.stage === undefined ? '' : statusWords(row).join(', '));
	const childText = ({ childCount }: Row) => (childCount === undefined ? '' : counted(childCount, 'child', 'children'));

	const source = createLocalSource<Row>({
		rows: () => relations.rows,
		columns: {
			relation: { searchable: false },
			name: { value: ({ row }) => row.name ?? row.code },
			code: {},
			type: { value: ({ row }) => typesOf(row).join(', '), searchable: false },
			children: { type: 'number', value: ({ row }) => row.childCount, searchable: false }
		},
		locale: 'en',
		query: {
			limit: LIMIT,
			offset: (initial.view.page - 1) * LIMIT,
			search: initial.view.filter,
			sort: sortOf(initial.view.order)
		}
	});
	/** One column orders the table, as an address says it. */
	const sort = (next: DataTableSortEntry[]) => {
		source.table.onsort(next.slice(-1));
	};

	$effect(() => {
		const { search: filter, sort: sorted, offset } = source.query;
		const shown = {
			group,
			filter,
			order: orderOf(sorted),
			page: Math.floor(offset / LIMIT) + 1
		};
		untrack(() => {
			onview(shown);
		});
	});

	let heading = $state<HTMLHeadingElement>();
	async function retry() {
		heading?.focus(); // the button goes
		await relations.read();
	}

	const columns: DataTableColumn<Row>[] = [
		{ id: 'relation', label: 'Relation', value: ({ row }) => row.relation, sortable: ['asc', 'desc'] },
		{ id: 'name', label: 'Concept', cell: concept, sortable: ['asc', 'desc'], rowHeader: true },
		{ id: 'status', label: 'Status', value: ({ row }) => statusText(row) },
		{ id: 'type', label: 'Semantic type', value: ({ row }) => typeWords(row), sortable: ['asc', 'desc'] },
		{ id: 'children', label: 'Children', value: ({ row }) => childText(row), sortable: ['asc', 'desc'] }
	];
	let total = $derived((parents?.total ?? 0) + (children?.total ?? 0));
	let listed = $derived(
		[
			parents && counted(parents.total, 'parent', 'parents'),
			children && counted(children.total, 'child', 'children')
		].filter(Boolean)
	);
	const groups: { of: Group | undefined; name: string }[] = [
		{ of: undefined, name: 'Parents and children' },
		{ of: 'roles', name: 'Roles' },
		{ of: 'associations', name: 'Associations' },
		{ of: 'others', name: 'Stated by other concepts' },
		{ of: 'data-elements', name: 'Data elements' }
	];
	const numberOf = (one: Group | undefined) => {
		if (!one) return both ? total : undefined;
		return one === 'data-elements' ? uses.all?.total : stated.number(one);
	};
	/** What was not read of each list, in words. */
	let partly = $derived(
		relations.reading
			? []
			: [
					{ held: relations.parents, total: parents?.total ?? 0, one: 'parent', many: 'parents' },
					{ held: relations.children, total: children?.total ?? 0, one: 'child', many: 'children' }
				]
					.filter(({ held, total }) => held < total)
					.map(({ held, total, one, many }) => `${held.toLocaleString('en-US')} of ${counted(total, one, many)}`)
	);
	/** What a table without a row has to add where not all is held: it must never read as if there were none. */
	let searched = $derived(
		partly.length
			? ` Only ${partly.join(' and ')} are loaded and searched.`
			: both
				? ''
				: ' Only what came is searched.'
	);
	let words = $derived({
		searchLabel: 'Filter by name or code',
		selectPage: 'Mark all rows of this page in the graph',
		noMatch: `No matching rows.${searched}`,
		empty: `No rows.${searched}`,
		loading: 'Loading the parents and children…',
		// The package's words also tell how to order by several columns, which this page does not offer.
		sortDescription: ({ direction }: { direction: 'asc' | 'desc' | null }) =>
			direction === null ? '' : `sorted ${direction === 'asc' ? 'ascending' : 'descending'}`
	});
</script>

{#snippet concept({ row }: { row: Row })}
	<ConceptLink {release} concept={row} />
	{#if row.name}<code>{row.code}</code>{/if}
{/snippet}

{#snippet notes()}
	{#each partly as told (told)}<span class="quiet">{told} loaded</span>{/each}
	{#if relations.failed && !relations.reading}<button type="button" class="plain" onclick={retry}>
			Try again
		</button>{/if}
{/snippet}

{#snippet table()}
	<div class="row">
		<h2 id="relations" tabindex="-1" bind:this={heading}>Relations</h2>
		{#if !group && listed.length}
			<span class="quiet">{listed.join(', ')}</span>
		{/if}
		<div role="group" aria-label="Relations shown" class="row groups">
			{#each groups as one (one.name)}
				{const number = $derived(numberOf(one.of))}
				{const more = $derived(
					one.of === 'data-elements' && (uses.all?.otherwiseLabelled ?? 0) + (children?.total ?? 0) > 0
				)}
				{const empty = $derived(number === 0 && !more)}
				<button
					type="button"
					class="plain"
					aria-pressed={one.of === group}
					aria-disabled={empty || undefined}
					onclick={() => {
						if (!empty) group = one.of;
					}}
				>
					{one.name}{number === undefined ? '' : ` (${number.toLocaleString('en-US')})`}{one.of === 'data-elements' &&
					uses.lack === 'failed'
						? ' (not counted)'
						: ''}
				</button>
			{/each}
		</div>
	</div>
	{#if !group}{@render lost?.()}{/if}
	{#if view.unknown.length}
		<p class="quiet">The address holds a part this page does not know: {partsTold(view.unknown)}.</p>
	{/if}
	{#if group === 'data-elements'}
		{#if uses.lack === 'no export'}
			<p>No export of caDSR is loaded, so this page cannot say which data elements use the concept.</p>
		{:else}
			{#await import('./UsedBy.svelte')}
				<p role="status">Loading the data elements…</p>
			{:then { default: UsedBy }}
				<UsedBy {release} {named} {uses} narrower={(children?.total ?? 0) > 0} onretry={() => heading?.focus()} />
			{:catch}
				<p role="alert">This part of the page did not come. Load the page again.</p>
			{/await}
		{/if}
	{:else if group}
		{#key group}
			{#await import('./StatedTable.svelte')}
				<p role="status">Loading the relations…</p>
			{:then { default: StatedTable }}
				<StatedTable {release} {named} {group} {stated} onretry={() => heading?.focus()} />
			{:catch}
				<p role="alert">This part of the page did not come. Load the page again.</p>
			{/await}
		{/key}
	{:else if total > 0}
		<DataTable
			{...source.table}
			{columns}
			getRowId={({ row }) => rowKey(row)}
			caption="Parents and children of {named}"
			regionLabel="Table of parents and children"
			messages={words}
			maxLength={200}
			status={relations.reading ? 'loading' : source.table.status}
			onsort={sort}
			onreset={undefined}
			actions={notes}
			{selection}
			onselectrow={({ rowId, selected }) => {
				const row = rowOfId(rowId);
				if (row) linked.mark([row], selected);
			}}
			onselectpage={(selected) => {
				linked.mark(source.table.rows, selected);
			}}
			onpointrow={(id) => (linked.rowPointed = id === null ? undefined : rowOfId(id)?.code)}
			{pointedRow}
		/>
		{#if !relations.reading && source.pager}
			<Pagination {...source.pager} label="Pages of parents and children" />
		{/if}
	{/if}
{/snippet}

{#snippet graph(large: boolean)}
	<GraphPane
		wanted={relations.rows.length > 0}
		graph={linked}
		{release}
		{named}
		total={children?.total ?? 0}
		filtered={source.query.search !== ''}
		rows={relations.rows}
		{large}
		onfind={source.table.onsearch}
	/>
{/snippet}

<Panes {divided} heading="relations" {place} {table} graph={!group && both && total > 0 ? graph : undefined} {above} />
