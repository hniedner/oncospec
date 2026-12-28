<script lang="ts">
	import '@coding_doc/sveltedt/styles.css';
	import { DataTable, Pagination, type DataTableColumn, type DataTableSortEntry } from '@coding_doc/sveltedt';
	import { createLocalSource } from '@coding_doc/sveltedt/local';
	import { onDestroy, untrack } from 'svelte';
	import type { TableAddress, Release } from './address';
	import type { Api } from './api.svelte';
	import Arrangements from './Arrangements.svelte';
	import { counted, statusWords, type Item } from './concept';
	import ConceptLink from './ConceptLink.svelte';
	import type { ListPage } from './growing.svelte';
	import Panes from './Panes.svelte';
	import { Relations, type Wanted } from './relations.svelte';
	import { orderOf, rowKey, sortOf, type Row } from './relations';

	interface Props {
		release: Release;
		named: string;
		parents: ListPage<Item>;
		children: ListPage<Item>;
		api: Api;
		view: TableAddress & { unknown: string[] };
		onview: (view: TableAddress) => void;
	}
	let { release, named, parents, children, api, view, onview }: Props = $props();

	const LIMIT = 50;
	// The page is made anew for another concept, so what it was given is read once.
	const initial = untrack(() => ({ view, relations: new Relations(api, release, parents, children) }));
	const relations = initial.relations;
	let arrangement = $state(initial.view.view);
	const { types } = relations;
	onDestroy(() => {
		relations.leave();
	});

	const typeText = (code: string) => types.held.get(code)?.join(', ') ?? '';
	const statusText = (row: Row) => (row.active === undefined ? '' : statusWords(row).join(', '));
	const childText = ({ childCount }: Row) => (childCount === undefined ? '' : counted(childCount, 'child', 'children'));

	const byType = sortOf(initial.view.order).some(({ id }) => id === 'type');
	const source = createLocalSource<Row>({
		rows: () => relations.rows,
		columns: {
			relation: { searchable: false },
			name: { value: ({ row }) => row.name ?? row.code },
			code: {},
			type: { value: ({ row }) => typeText(row.code), searchable: false },
			children: { type: 'number', value: ({ row }) => row.childCount, searchable: false }
		},
		locale: 'en',
		query: {
			limit: LIMIT,
			offset: (initial.view.page - 1) * LIMIT,
			search: initial.view.filter,
			sort: byType ? [] : sortOf(initial.view.order)
		}
	});
	const apply = ({ sort, offset }: Wanted) => {
		source.query = { ...source.query, sort, offset };
	};
	if (byType) void relations.orderByType({ sort: sortOf(initial.view.order), offset: source.query.offset }, apply);

	/** One column orders the table, as an address says it. An order by type waits for the types of all rows. */
	function sort(next: DataTableSortEntry[]) {
		const only = next.slice(-1);
		if (only[0]?.id === 'type') types.forgetFailures(); // the press asks again
		const waits = only[0]?.id === 'type' && (relations.reading || !types.has(relations.codes));
		if (waits) void relations.orderByType({ sort: only, offset: 0 }, apply);
		else {
			relations.wanted = undefined;
			source.table.onsort(only);
		}
	}

	function search(text: string) {
		if (relations.wanted) void relations.orderByType({ ...relations.wanted, offset: 0 }, apply);
		source.table.onsearch(text);
	}

	let loading = $derived(relations.reading || relations.ordering);
	const readShown = (rows: readonly Row[]) => types.read(rows.map(({ code }) => code));
	// The types of the rows in sight
	$effect(() => {
		const rows = source.table.rows;
		untrack(() => {
			void readShown(rows);
		});
	});

	$effect(() => {
		const waiting = relations.ordering ? relations.wanted : undefined;
		const { search: filter, sort: sorted, offset } = source.query;
		const shown = {
			view: arrangement,
			filter,
			order: orderOf(waiting?.sort ?? sorted),
			page: Math.floor((waiting?.offset ?? offset) / LIMIT) + 1
		};
		untrack(() => {
			onview(shown);
		});
	});

	let heading = $state<HTMLHeadingElement>();
	async function retry() {
		heading?.focus(); // the button goes
		types.forgetFailures();
		if (relations.failed) await relations.read(source.query.sort[0]?.id === 'type');
		if (relations.wanted) await relations.orderByType(relations.wanted, apply);
		else await readShown(source.table.rows);
	}

	const columns: DataTableColumn<Row>[] = [
		{ id: 'relation', label: 'Relation', value: ({ row }) => row.relation, sortable: ['asc', 'desc'] },
		{ id: 'name', label: 'Concept', cell: concept, sortable: ['asc', 'desc'], rowHeader: true },
		{ id: 'status', label: 'Status', value: ({ row }) => statusText(row) },
		{ id: 'type', label: 'Semantic type', cell: type, sortable: ['asc', 'desc'] },
		{ id: 'children', label: 'Children', value: ({ row }) => childText(row), sortable: ['asc', 'desc'] }
	];
	let words = $derived({
		searchLabel: 'Filter by name or code',
		loading: relations.reading ? 'Loading the parents and children…' : 'Loading the semantic types…',
		// The package's words also tell how to order by several columns, which this page does not offer.
		sortDescription: ({ direction }: { direction: 'asc' | 'desc' | null }) =>
			direction === null ? '' : `sorted ${direction === 'asc' ? 'ascending' : 'descending'}`
	});
	let total = $derived(parents.total + children.total);
	/** What was not read of each list, in words. */
	let partly = $derived(
		relations.reading
			? []
			: [
					{ held: relations.parents, total: parents.total, one: 'parent', many: 'parents' },
					{ held: relations.children, total: children.total, one: 'child', many: 'children' }
				]
					.filter(({ held, total }) => held < total)
					.map(({ held, total, one, many }) => `${held.toLocaleString('en-US')} of ${counted(total, one, many)} loaded`)
	);
	let failed = $derived(!relations.reading && (relations.failed || types.failed.size > 0));
</script>

{#snippet concept({ row }: { row: Row })}
	<ConceptLink {release} concept={row} />
	{#if row.name}<code>{row.code}</code>{/if}
{/snippet}

{#snippet type({ row }: { row: Row })}
	{const held = $derived(types.held.get(row.code))}
	{#if held}
		{held.length ? held.join(', ') : 'none'}
	{:else if types.failed.has(row.code)}
		not loaded
	{:else}
		<span aria-hidden="true">…</span><span class="sr-only">being read</span>
	{/if}
{/snippet}

{#snippet notes()}
	{#each partly as told (told)}<span class="quiet">{told}</span>{/each}
	{#if failed}<button type="button" class="plain" onclick={retry}>Try again</button>{/if}
{/snippet}

<section aria-labelledby="relations" class="relations">
	<div class="row">
		<h2 id="relations" tabindex="-1" bind:this={heading}>Parents and children</h2>
		<span class="quiet">
			{counted(parents.total, 'parent', 'parents')}, {counted(children.total, 'child', 'children')}
		</span>
		{#if total > 0}<Arrangements bind:chosen={arrangement} />{/if}
	</div>
	{#if view.unknown.length}
		<p class="quiet">The address holds a part this page does not know: {view.unknown.join(', ')}.</p>
	{/if}
	{#if total > 0}
		<Panes view={arrangement}>
			{#snippet table()}
				<DataTable
					{...source.table}
					{columns}
					getRowId={({ row }) => rowKey(row)}
					caption="Parents and children of {named}"
					regionLabel="Table of parents and children"
					messages={words}
					maxLength={200}
					status={loading ? 'loading' : source.table.status}
					onsort={sort}
					onsearch={search}
					onreset={undefined}
					actions={notes}
				/>
				{#if !loading && source.pager}
					<Pagination {...source.pager} label="Pages of parents and children" />
				{/if}
			{/snippet}
			{#snippet graph()}
				<p class="quiet">The graph of the parents and children is not built yet. The table holds them all.</p>
			{/snippet}
		</Panes>
	{/if}
</section>
