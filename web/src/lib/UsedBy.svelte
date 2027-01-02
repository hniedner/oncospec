<script lang="ts">
	import { untrack } from 'svelte';
	import { elementPath, type Release } from './address';
	import { counted } from './concept';
	import { itemOf } from './element';
	import type { Role, Uses } from './uses.svelte';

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

	let role = $state<Role>();
	let current = $state(false);
	const read = () => untrack(() => uses.read({ role, current }));
	let listed = $state(read());
	let growing = $state(false);
	let failed = $state(false);

	function narrow(change: { role?: Role | undefined; current?: boolean }) {
		if ('role' in change) role = change.role;
		current = change.current ?? current;
		failed = false;
		listed = read();
	}

	async function grow(more: () => Promise<void>) {
		if (growing) return;
		growing = true;
		failed = false;
		try {
			await more();
		} catch {
			failed = true;
		} finally {
			growing = false;
		}
	}
</script>

{#await listed}
	<p class="quiet" role="status">Loading the data elements…</p>
{:then { page, list }}
	{const left = $derived(page.total - list.shown.length)}
	<p class="quiet">
		Data elements of the caDSR export of {page.state.version} that name this concept, not those below it.
	</p>
	<div class="row groups" role="group" aria-label="Used as">
		<button
			type="button"
			class="plain"
			aria-pressed={role === undefined}
			onclick={() => {
				narrow({ role: undefined });
			}}
		>
			All
		</button>
		{#each Object.entries(page.byRole) as [name, count] (name)}
			<button
				type="button"
				class="plain"
				aria-pressed={role === name}
				aria-disabled={count === 0 || undefined}
				onclick={() => {
					if (count) narrow({ role: name as Role });
				}}
			>
				{ROLES[name as Role]} ({number(count)})
			</button>
		{/each}
		<label>
			<input
				type="checkbox"
				checked={current}
				onchange={({ currentTarget }) => {
					narrow({ current: currentTarget.checked });
				}}
			/>
			Hide what caDSR has retired and archived{current ? '' : ` (${number(page.retiredArchived)})`}
		</label>
	</div>
	<p class="quiet" role="status">
		{left ? `${number(list.shown.length)} of ` : ''}{counted(page.total, 'data element', 'data elements')}
	</p>
	<div class="uses">
		<table>
			<caption class="sr-only">Data elements that use {named}</caption>
			<thead>
				<tr><th scope="col">Data element</th><th scope="col">Status</th><th scope="col">Uses it as</th></tr>
			</thead>
			<tbody>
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
				<button
					type="button"
					class="plain"
					aria-disabled={growing || undefined}
					onclick={() => grow(() => list.more(100))}
				>
					{growing ? 'Reading…' : `Show ${number(Math.min(100, left))} more`}
				</button>
				{#if failed}<span role="alert">The service did not answer. Try once more.</span>{/if}
			</p>
		{/if}
	</div>
{:catch}
	<p role="alert">The data elements did not come.</p>
	<button
		type="button"
		class="plain"
		onclick={() => {
			onretry();
			listed = read();
			void uses.count(); // for the number on the button, from the same read
		}}
	>
		Try again
	</button>
{/await}
