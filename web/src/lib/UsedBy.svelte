<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { conceptPath, elementPath, type Release } from './address';
	import { outdated } from './api.svelte';
	import { archivedIn, Choice, type Role, type Use, type UseBelow } from './choice.svelte';
	import { counted } from './concept';
	import { itemOf } from './element';
	import type { Growing } from './growing.svelte';
	import { matchedIn, ROLES } from './matched';
	import Outdated from './Outdated.svelte';
	import type { Uses } from './uses.svelte';

	interface Props {
		release: Release;
		/** The concept, with its name. */
		named: string;
		uses: Uses;
		/** Whether the concept has concepts below it, whose data elements can be listed too. */
		narrower: boolean;
		/** Called as "Try again" is pressed, whose button goes. */
		onretry: () => void;
	}
	let { release, named, uses, narrower, onretry }: Props = $props();

	const number = (count: number) => count.toLocaleString('en-US');

	// What was chosen and shown is held with `uses`, so that it is there again after Back.
	const choice = untrack(() => (uses.choice ??= new Choice(uses)));
	untrack(() => {
		if (!choice.shown) void choice.choose();
		if (narrower) void choice.countBelow();
	});
	/** The list that grows, and the one whose next page did not come. */
	let growing = $state.raw<Growing<Use | UseBelow>>();
	let lost = $state.raw<{ list: Growing<Use | UseBelow>; outdated: boolean }>();
	let body = $state<HTMLElement>();

	async function grow(list: Growing<Use | UseBelow>) {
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
		void choice.choose();
		void uses.count(); // for the number on the button, from the same read
		if (narrower) void choice.countBelow();
	}
</script>

{#if choice.shown}
	{const { page, day, list, total } = $derived(choice.shown)}
	{const all = $derived(choice.shown.narrower)}
	{const left = $derived(total - list.shown.length)}
	<p class="quiet">
		Data elements of the caDSR export of {day} that name this concept{all
			? ' or one below it'
			: ', not those below it'}.
	</p>
	{#if page.otherwiseLabelled && page.state.version === day}
		<p>
			{page.total ? 'Another ' : ''}{counted(page.otherwiseLabelled, 'data element writes', 'data elements write')} the code
			{page.concept.code} without saying that it is NCI Thesaurus’s, so {page.otherwiseLabelled === 1
				? 'it is'
				: 'they are'}
			not listed here.
		</p>
	{/if}
	{#if total > 0 || narrower || choice.role !== undefined || choice.current}
		<div class="row groups" role="group" aria-label="Used as">
			<button
				type="button"
				class="plain"
				aria-pressed={choice.role === undefined}
				onclick={() => {
					void choice.choose({ role: undefined });
				}}
			>
				All
			</button>
			{#each Object.entries(page.byRole) as [name, count] (name)}
				<button
					type="button"
					class="plain"
					aria-pressed={choice.role === name}
					aria-disabled={(!all && count === 0) || undefined}
					onclick={() => {
						if (all || count) void choice.choose({ role: name as Role });
					}}
				>
					{ROLES[name as Role]}{all ? '' : ` (${number(count)})`}
				</button>
			{/each}
			<label>
				<input
					type="checkbox"
					checked={choice.current}
					onchange={({ currentTarget }) => {
						void choice.choose({ current: currentTarget.checked });
					}}
				/>
				Hide what caDSR has retired and archived{all ? '' : ` (${number(archivedIn(page))})`}
			</label>
			{#if narrower}
				<label>
					<input
						type="checkbox"
						checked={choice.narrower}
						onchange={({ currentTarget }) => {
							void choice.choose({ narrower: currentTarget.checked });
						}}
					/>
					Include narrower concepts{choice.below === undefined ? '' : ` (${number(choice.below)})`}
				</label>
			{/if}
		</div>
		<p class="quiet" role="status">
			{#if choice.reading}
				Loading the data elements…
			{:else}
				{left ? `${number(list.shown.length)} of ` : ''}{counted(total, 'data element', 'data elements')}
			{/if}
		</p>
		{#if choice.failed}
			<p class="row">
				<span role="alert">
					The data elements of this choice did not come. The list of the choice before stands below.
				</span>
				<button type="button" class="plain" onclick={again}>Try again</button>
			</p>
		{/if}
		<div class="uses">
			<table>
				<caption class="sr-only">Data elements that use {named}{all ? ' or a narrower concept' : ''}</caption>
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
							<td>
								{#if 'roles' in use}
									{use.roles.map((one) => ROLES[one]).join(', ')}
								{:else}
									<ul class="items">
										{#each matchedIn(use) as { concept, exact, as } (concept.code)}
											<li>
												{#if exact}This concept{:else}<a href={conceptPath(release, concept.code)}>
														{concept.name ?? concept.code}
													</a>{/if}: {as.join(', ')}
											</li>
										{/each}
										{#if use.usesTotal > use.uses.length}
											<li class="quiet">
												and {counted(use.usesTotal - use.uses.length, 'more use', 'more uses')}; the data element’s page
												lists all its concepts
											</li>
										{/if}
									</ul>
								{/if}
							</td>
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
{:else if choice.failed}
	<p role="alert">The data elements did not come.</p>
	<button type="button" class="plain" onclick={again}>Try again</button>
{:else}
	<p class="quiet" role="status">Loading the data elements…</p>
{/if}
