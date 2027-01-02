<script lang="ts">
	import '@coding_doc/sveltedt/styles.css';
	import { DataTable, type DataTableColumn } from '@coding_doc/sveltedt';
	import { tick, untrack } from 'svelte';
	import { elementPath, type Release } from './address';
	import type { Api } from './api.svelte';
	import ConceptLink from './ConceptLink.svelte';
	import { itemOf, type Choice, type Component, type Parts } from './element';
	import { chosenSaid, groupFilters } from './groups';
	import GroupsPicture from './GroupsPicture.svelte';
	import Marks from './Marks.svelte';
	import Outdated from './Outdated.svelte';
	import RelatedGrid from './RelatedGrid.svelte';
	import {
		choiceSaid,
		COMPONENT_SAID,
		differingInDomain,
		DOMAIN_SAID,
		domainDetail,
		filters,
		tieOf,
		type RelatedElement,
		type SignName
	} from './related';
	import { Related } from './related.svelte';
	import { kept } from './way';
	import Sign from './Sign.svelte';

	interface Props {
		release: Release;
		item: string;
		/** The element's own components, for the middle of a picture. */
		parts: Parts;
		/** Whether each of them came; without it a picture has no middle. */
		came: Record<Component, boolean>;
		/** The day of the export the page shows: what is kept of another is not taken. */
		exported: string;
		/** Whether the element has a value domain, from which another's can differ. */
		inDomain: boolean;
		api: Api;
		choice: Choice;
		onchoice: (choice: Choice) => void;
		/** Called as a button is pressed that goes: takes the focus to the heading. */
		settle: () => void;
	}
	let { release, item, parts, came, exported, inDomain, api, choice, onchoice, settle }: Props = $props();

	// The page is made anew for another element. Its switch and rows are there again after Back.
	const related = untrack(() =>
		kept(`${elementPath(release, item)} ${exported} related`, () => new Related(api, release, item))
	);
	untrack(() => {
		related.asking.by(api);
	});
	void related.count();
	let query = $derived(choice.picture ? groupFilters(choice.picture) : filters(choice));
	let chosen = $derived(choice.picture ? chosenSaid(related.groups, parts, choice.picture) : choiceSaid(choice));
	$effect(() => {
		const wanted = { query, retired: related.withRetired }; // the switch asks for the list anew
		// What the read writes, and "Show the API requests" with it, asks for no second one.
		untrack(() => {
			void related.choose(wanted.query);
		});
	});

	const number = (count: number) => count.toLocaleString('en-US');
	let all = $derived(related.all);
	let apart = $derived(inDomain && related.counts && differingInDomain(related.counts));
	let filtered = $derived(query !== '');
	let hiddenSaid = $derived.by(() => {
		if (related.hidden !== undefined) return ` (${number(related.hidden)})`;
		return related.hiddenFailed ? ' (not counted)' : '';
	});
	$effect(() => {
		const pictured = choice.picture && { retired: related.withRetired };
		if (pictured) untrack(() => void related.group());
	});
	let shown = $derived(
		filtered && related.total !== undefined && !related.reading
			? `${number(related.total)} of ${all === undefined ? 'the related data elements' : number(all)} shown: ${chosen}`
			: ''
	);
	let box = $state<HTMLElement>();

	function again(read: () => Promise<void>) {
		settle();
		void read();
	}

	async function more(button: HTMLButtonElement) {
		const before = related.entries.length;
		await related.more();
		const free = document.activeElement === button || document.activeElement === document.body;
		await tick();
		if (free && !related.failed) box?.querySelectorAll<HTMLElement>('tbody th a')[before]?.focus();
	}

	const SWITCH: [Component | undefined, string][] = [
		[undefined, 'All'],
		['object-class', 'Object class'],
		['property', 'Property'],
		['value-domain', 'Value domain']
	];

	const NAMED: Record<Component, string> = {
		'object-class': 'object class',
		property: 'property',
		'value-domain': 'value domain'
	};

	const columns: DataTableColumn<RelatedElement>[] = [
		{ id: 'element', label: 'Data element', cell: element, rowHeader: true },
		{ id: 'class', label: 'Object class', cell: objectClass },
		{ id: 'property', label: 'Property', cell: property },
		{ id: 'domain', label: 'Value domain', cell: domain }
	];
</script>

{#snippet said({ words, sign }: { words: string; sign: SignName }, below: string | undefined)}
	<span class="word"><Sign name={sign} /> {words}</span>
	{#if below}<span class="below quiet">{below}</span>{/if}
{/snippet}

{#snippet element({ row }: { row: RelatedElement })}
	{const tie = $derived(tieOf(row))}
	{const retired = $derived(row.workflowStatus?.startsWith('RETIRED'))}
	<a href={elementPath(release, itemOf(row))}>{row.longName ?? row.id}</a>
	{#if tie}<span class="tag">{tie}</span>{/if}
	<span class="below quiet">
		{itemOf(row)}
		{#if row.workflowStatus}· <span class={[retired && 'tag retired']}>{row.workflowStatus}</span>{/if}
		{#if row.registrationStatus}· {row.registrationStatus}{/if}
	</span>
{/snippet}
<!-- The concepts that are no longer for new use stand out beside the component's name (D47). -->
{#snippet past({ concepts = [] }: RelatedElement['objectClass'])}
	{#each concepts as { code, name, check }, at (at)}
		{#if check && check.stage !== 'active' && check.stage !== 'absent'}
			<span class="below">
				<Marks concept={{ stage: check.stage }} />
				<ConceptLink {release} concept={{ code: code.trim(), name: name ?? check.name }} />
			</span>
		{/if}
	{/each}
{/snippet}
{#snippet objectClass({ row }: { row: RelatedElement })}
	{@render said(COMPONENT_SAID[row.objectClass.word], row.objectClass.longName)}
	{@render past(row.objectClass)}
{/snippet}
{#snippet property({ row }: { row: RelatedElement })}
	{@render said(COMPONENT_SAID[row.property.word], row.property.longName)}
	{@render past(row.property)}
{/snippet}
{#snippet domain({ row }: { row: RelatedElement })}
	{@render said(DOMAIN_SAID[row.valueDomain.word], domainDetail(row.valueDomain))}
{/snippet}

{#if all === 0}
	{#if related.hidden === 0 || related.withRetired}
		<p>No related data element.</p>
	{:else if related.hidden !== undefined || related.hiddenFailed || related.countsFailed}
		<p>No related data element that is not retired and archived.</p>
	{/if}
	{#if related.countsFailed}
		<div>
			<p role="alert">The number of the retired and archived ones did not come.</p>
			<button
				type="button"
				class="plain"
				onclick={() => {
					again(() => related.count());
				}}
			>
				Try again
			</button>
		</div>
	{/if}
{:else if all !== undefined}
	<p>
		<strong>{number(all)} related data {all === 1 ? 'element' : 'elements'}</strong>, the closest first.
		{#if apart}
			<strong>{number(apart)}</strong> of them {apart === 1 ? 'differs' : 'differ'} only in the value domain.
		{/if}
	</p>
{/if}
<p class="quiet">
	Worked out by OncoSpec from the concepts{related.counts ? ` (rule ${related.counts.own.version})` : ''}, not stated by
	caDSR.
	{#if related.counts?.noHierarchy}Without an NCIt release nothing is told narrower or broader.{/if}
</p>
{#if all !== 0 || related.hidden !== 0}
	<p>
		<label>
			<input
				type="checkbox"
				checked={!related.withRetired}
				onchange={({ currentTarget }) => {
					related.withRetired = !currentTarget.checked;
					void related.count();
				}}
			/>
			Hide what caDSR has retired and archived{hiddenSaid}
		</label>
	</p>
{/if}

{#if all !== 0}
	<div class="groups" role="group" aria-label="Related data elements by">
		{#each SWITCH as [by, name] (name)}
			<button
				type="button"
				class="plain"
				aria-pressed={choice.picture?.by === by}
				onclick={() => {
					if (choice.picture?.by !== by) onchoice(by ? { picture: { by } } : {});
				}}
			>
				{name}
			</button>
		{/each}
	</div>
	{#if choice.picture}
		{#if !came[choice.picture.by]}
			<p>The {NAMED[choice.picture.by]} of this data element did not come, so there is no picture.</p>
		{:else if related.groups}
			<GroupsPicture groups={related.groups} {parts} {release} choice={choice.picture} {onchoice} />
		{:else if related.groupsFailed}
			<div>
				<p role="alert">The groups did not come.</p>
				<button
					type="button"
					class="plain"
					onclick={() => {
						again(() => related.group());
					}}
				>
					Try again
				</button>
			</div>
		{:else}
			<p class="quiet">Loading the groups…</p>
		{/if}
	{/if}
	<div class={['related', { alone: choice.picture }]}>
		<div>
			<p class="row">
				<span role="status">{shown}</span>
				{#if filtered}
					<button
						type="button"
						class="plain"
						onclick={() => {
							settle();
							onchoice(choice.picture ? { picture: { by: choice.picture.by } } : {});
						}}
					>
						Show all
					</button>
				{/if}
			</p>
			{#if related.failed && !related.entries.length}
				<p role="alert">The related data elements did not come.</p>
				<button
					type="button"
					class="plain"
					onclick={() => {
						again(() => related.choose(query));
					}}
				>
					Try again
				</button>
			{:else}
				<p class="quiet sideways">The table scrolls sideways: object class, property, value domain.</p>
				<div class="list" bind:this={box}>
					<DataTable
						rows={related.entries}
						{columns}
						getRowId={({ row }: { row: RelatedElement }) => itemOf(row)}
						caption="Data elements related to {item}"
						regionLabel="Table of related data elements"
						busy={related.reading}
						status={related.reading && !related.entries.length ? 'loading' : 'ready'}
						messages={{
							loading: 'Loading the related data elements…',
							empty: 'No data element for this choice.',
							rowCount: (count) =>
								`${number(count)} of ${number(related.total ?? count)} data elements are in the table.`
						}}
					/>
				</div>
				<p class="row">
					{#if related.total}
						<span class="quiet">{number(related.entries.length)} of {number(related.total)}</span>
					{/if}
					{#if related.next !== null}
						<button
							type="button"
							class="plain"
							aria-disabled={related.reading || undefined}
							onclick={({ currentTarget }) => more(currentTarget)}
						>
							Show {number(Math.min(100, (related.total ?? 0) - related.entries.length))} more
						</button>
					{/if}
				</p>
				{#if related.outdated}
					<p class="row"><Outdated /></p>
				{:else if related.failed}
					<p role="alert">The next data elements did not come. Try once more.</p>
				{/if}
			{/if}
		</div>
		{#if choice.picture}
			<!-- The picture stands above the table. -->
		{:else if related.counts}
			<RelatedGrid counts={related.counts} {choice} {onchoice} />
		{:else if related.countsFailed}
			<div>
				<p role="alert">The overview did not come.</p>
				<button
					type="button"
					class="plain"
					onclick={() => {
						again(() => related.count());
					}}
				>
					Try again
				</button>
			</div>
		{/if}
	</div>
{/if}

<style>
	.related {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 1rem 1.5rem;
		align-items: start;
	}

	/* Beside the table only where its four columns have room. */
	@media (width >= 1200px) {
		.related:not(.alone) {
			grid-template-columns: minmax(0, 1fr) minmax(0, 27rem);
		}
	}

	/* About ten rows are seen; the table scrolls in its own box, whose edge shows that it is one. */
	.list :global(.sdt-region) {
		max-height: 44rem;
		border: 1px solid var(--line);
	}

	/* The line above the table that tells of its state has no room of its own until it says something. */
	.list :global(.sdt-status) {
		min-block-size: 0;
		padding: 0;
	}

	/* From here on the four columns share the width there is, and long words wrap: none is cut off. */
	@media (width >= 700px) {
		.sideways {
			display: none;
		}

		.list :global(table) {
			table-layout: fixed;
		}

		.list :global(th:nth-child(1)) {
			width: 30%;
		}

		.list :global(th:nth-child(3)) {
			width: 20%;
		}
	}

	.word {
		display: inline-flex;
		gap: 0.4rem;
		align-items: center;
	}

	/* A tag goes to the next line whole. */
	.tag {
		display: inline-block;
	}

	.below {
		display: block;
	}
</style>
