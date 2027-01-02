<script lang="ts">
	import { DataTable, Pagination, type DataTableColumn } from '@coding_doc/sveltedt';
	import { createLocalSource } from '@coding_doc/sveltedt/local';
	import { untrack } from 'svelte';
	import type { StatedGroup, Release } from './address';
	import ConceptLink from './ConceptLink.svelte';
	import { alternatives, distinct, within } from './relations';
	import type { Stated } from './stated.svelte';
	import { relationWords } from './words';
	import Marks from './Marks.svelte';

	interface Props {
		release: Release;
		/** The concept, with its name. */
		named: string;
		group: StatedGroup;
		stated: Stated;
		/** Called as "Try again" is pressed, whose button goes. */
		onretry: () => void;
	}
	let { release, named, group, stated, onretry }: Props = $props();

	const CAPTIONS = {
		roles: 'Roles of',
		associations: 'Associations of',
		others: 'Relations of other concepts that name'
	} as const;
	// The table is made anew for another group.
	const shown = untrack(() => group);
	void untrack(() => stated.open(shown));

	let list = $derived(stated.list(shown));
	let reading = $derived(stated.reading(shown));
	let isAlternative = $derived(alternatives(list?.items ?? [], list?.next === null));
	let rows = $derived(
		distinct((list?.items ?? []).filter(within(shown))).map((one) => {
			const { code, type } = one.kind;
			const { label, mark = 'ordinary' } = stated.kinds?.get(code) ?? {};
			return {
				...one,
				label,
				alternative: isAlternative(one),
				...relationWords({ code, type, mark, ...(label && { label }) })
			};
		})
	);
	type Row = (typeof rows)[number];
	const spoken = ({ tag, words }: Row) => (tag ? `${tag} ${words}` : words);

	const source = createLocalSource<Row>({
		rows: () => rows,
		columns: {
			relation: { value: ({ row }) => spoken(row) },
			name: { value: ({ row }) => row.concept.name ?? row.concept.code },
			code: { value: ({ row }) => row.concept.code }
		},
		locale: 'en',
		query: { limit: 50, offset: 0, search: '', sort: [] }
	});
	const other: DataTableColumn<Row> = {
		id: 'name',
		label: 'Concept',
		cell: concept,
		sortable: ['asc', 'desc'],
		rowHeader: true
	};
	const relation: DataTableColumn<Row> = {
		id: 'relation',
		label: shown === 'others' ? 'What it states of this concept' : 'Relation',
		cell: words,
		sortable: ['asc', 'desc']
	};
	const columns = shown === 'others' ? [other, relation] : [relation, other];

	const NONE = 'The relations did not come.';
	const number = (count: number) => count.toLocaleString('en-US');
	/** What did not come, in words. */
	let missing = $derived(
		reading
			? []
			: [
					...(list ? (list.failed ? ['Not all relations came.'] : []) : [NONE]),
					...(stated.kindsFailed
						? ['The names of the relations did not come. A code may stand for one that excludes the concept.']
						: [])
				]
	);
	let partly = $derived(
		!reading && list && list.next !== null
			? `Only ${number(list.items.length)} of ${number(list.total)} relations are loaded and searched.`
			: ''
	);
</script>

{#snippet words({ row }: { row: Row })}
	{#if row.tag}<span class="tag excludes">{row.tag}</span>{/if}
	<span title={row.label}>{row.words}</span>
	{#if row.alternative}<span class="quiet">one of several alternatives</span>{/if}
{/snippet}

{#snippet concept({ row }: { row: Row })}
	{const held = $derived(row.concept.stage !== undefined)}
	{#if held}
		<ConceptLink {release} concept={row.concept} />
		{#if row.concept.name}<code>{row.concept.code}</code>{/if}
		<Marks concept={row.concept} />
	{:else}
		<code>{row.concept.code}</code> <span class="quiet">not in this release</span>
	{/if}
{/snippet}

{#snippet notes()}
	{#if partly}<span class="quiet">{partly}</span>{/if}
	{#if missing.length}
		<span role="alert">{missing.join(' ')}</span>
		<button
			type="button"
			class="plain"
			onclick={() => {
				onretry();
				void stated.open(shown);
			}}
		>
			Try again
		</button>
	{/if}
{/snippet}

{#if shown === 'roles'}
	<p class="quiet">
		What NCIt states about this concept itself. What it states about the concepts above it is on their pages.
	</p>
{:else if shown === 'others'}
	<p class="quiet">Relations of other concepts that name this one.</p>
{/if}
<div class="stated">
	<DataTable
		{...source.table}
		{columns}
		getRowId={({ row }: { row: Row }) => `${row.kind.code} ${row.concept.code}`}
		caption="{CAPTIONS[shown]} {named}"
		regionLabel="Table of relations"
		messages={{
			searchLabel: 'Filter by name or code',
			noMatch: `No matching rows. ${partly}`,
			empty: list ? `No rows. ${partly}` : NONE,
			loading: 'Loading the relations…',
			sortDescription: ({ direction }: { direction: 'asc' | 'desc' | null }) =>
				direction === null ? '' : `sorted ${direction === 'asc' ? 'ascending' : 'descending'}`
		}}
		maxLength={200}
		status={reading ? 'loading' : source.table.status}
		onsort={(next) => {
			source.table.onsort(next.slice(-1));
		}}
		onreset={undefined}
		actions={notes}
	/>
	{#if !reading && list && source.pager}<Pagination {...source.pager} label="Pages of relations" />{/if}
</div>
