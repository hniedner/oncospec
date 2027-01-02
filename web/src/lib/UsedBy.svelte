<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { elementPath, type Release } from './address';
	import { outdated } from './api.svelte';
	import { counted } from './concept';
	import { itemOf } from './element';
	import type { Growing } from './growing.svelte';
	import Outdated from './Outdated.svelte';
	import type { Role, Use, Uses } from './uses.svelte';

	interface Props {
		release: Release;
		/** The concept, with its name. */
		named: string;
		uses: Uses;
		/** Called as "Try again" is pressed, whose button goes. */
		onretry: () => void;
	}
	let { release, named, uses, onretry }: Props = $props();

	const ROLES: Record<Role, string> = {
		'object class': 'Object class',
		property: 'Property',
		representation: 'Representation',
		'value meaning': 'Value'
	};
	const number = (count: number) => count.toLocaleString('en-US');

	// What was chosen and shown is held with `uses`, so that it is there again after Back.
	untrack(() => {
		if (!uses.shown) void uses.choose();
	});
	/** The list that grows, and the one whose next page did not come. */
	let growing = $state.raw<Growing<Use>>();
	let lost = $state.raw<{ list: Growing<Use>; outdated: boolean }>();
	let body = $state<HTMLElement>();

	async function grow(list: Growing<Use>) {
		if (growing === list) return;
		const before = list.shown.length;
		growing = list;
		lost = undefined;
		try {
			await list.more(100);
		} catch (error) {
			lost = { list, outdated: outdated(error) };
		} finally {
			if (growing === list) growing = undefined;
		}
		await tick();
		// The last press takes the button away: the reader goes on at the first row it brought.
		if (document.activeElement === document.body) body?.querySelectorAll<HTMLElement>('th a')[before]?.focus();
	}

	/** The button that is pressed goes. */
	function again() {
		onretry();
		void uses.choose();
		void uses.count(); // for the number on the button, from the same read
	}
</script>

{#if uses.shown}
	{const { page, list } = $derived(uses.shown)}
	{const left = $derived(page.total - list.shown.length)}
	<p class="quiet">
		Data elements of the caDSR export of {page.state.version} that name this concept, not those below it.
	</p>
	{#if page.otherwiseLabelled}
		<p>
			{page.total ? 'Another ' : ''}{counted(page.otherwiseLabelled, 'data element writes', 'data elements write')} the code
			{page.concept.code} without saying that it is NCI Thesaurus’s, so {page.otherwiseLabelled === 1
				? 'it is'
				: 'they are'}
			not listed here.
		</p>
	{/if}
	{#if page.total > 0 || uses.role !== undefined || uses.current}
		<div class="row groups" role="group" aria-label="Used as">
			<button
				type="button"
				class="plain"
				aria-pressed={uses.role === undefined}
				onclick={() => {
					void uses.choose({ role: undefined });
				}}
			>
				All
			</button>
			{#each Object.entries(page.byRole) as [name, count] (name)}
				<button
					type="button"
					class="plain"
					aria-pressed={uses.role === name}
					aria-disabled={count === 0 || undefined}
					onclick={() => {
						if (count) void uses.choose({ role: name as Role });
					}}
				>
					{ROLES[name as Role]} ({number(count)})
				</button>
			{/each}
			<label>
				<input
					type="checkbox"
					checked={uses.current}
					onchange={({ currentTarget }) => {
						void uses.choose({ current: currentTarget.checked });
					}}
				/>
				Hide what caDSR has retired and archived{uses.current ? '' : ` (${number(page.retiredArchived)})`}
			</label>
		</div>
		<p class="quiet" role="status">
			{#if uses.reading}
				Loading the data elements…
			{:else}
				{left ? `${number(list.shown.length)} of ` : ''}{counted(page.total, 'data element', 'data elements')}
			{/if}
		</p>
		{#if uses.failed}
			<p class="row">
				<span role="alert">
					The data elements of this choice did not come. The list of the choice before stands below.
				</span>
				<button type="button" class="plain" onclick={again}>Try again</button>
			</p>
		{/if}
		<div class="uses">
			<table>
				<caption class="sr-only">Data elements that use {named}</caption>
				<thead>
					<tr><th scope="col">Data element</th><th scope="col">Status</th><th scope="col">Uses it as</th></tr>
				</thead>
				<tbody bind:this={body}>
					{#each list.shown as use (itemOf(use))}
						{const retired = $derived(use.workflowStatus?.startsWith('RETIRED'))}
						<tr>
							<th scope="row">
								<a href={elementPath(release, itemOf(use))}>{use.longName ?? itemOf(use)}</a>
								{#if use.longName}<code>{itemOf(use)}</code>{/if}
							</th>
							<td>
								{#if use.workflowStatus}<span class={[retired && 'tag retired']}>{use.workflowStatus}</span>{/if}
								{#if use.registrationStatus}<span class="quiet">{use.registrationStatus}</span>{/if}
							</td>
							<td>{use.roles.map((one) => ROLES[one]).join(', ')}</td>
						</tr>
					{/each}
				</tbody>
			</table>
			{#if left}
				<p class="row">
					<button type="button" class="plain" aria-disabled={growing === list || undefined} onclick={() => grow(list)}>
						{growing === list ? 'Reading…' : `Show ${number(Math.min(100, left))} more`}
					</button>
					{#if lost?.list === list}
						{#if lost.outdated}
							<Outdated />
						{:else}
							<span role="alert">The service did not answer. Try once more.</span>
						{/if}
					{/if}
				</p>
			{/if}
		</div>
	{/if}
{:else if uses.failed}
	<p role="alert">The data elements did not come.</p>
	<button type="button" class="plain" onclick={again}>Try again</button>
{:else}
	<p class="quiet" role="status">Loading the data elements…</p>
{/if}
