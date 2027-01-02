<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { elementPath, type Release } from './address';
	import { Asking, outdated, type Api } from './api.svelte';
	import ConceptEntries from './ConceptEntries.svelte';
	import { loadValues, type DataElement, type PermissibleValue } from './element';
	import type { Growing } from './growing.svelte';
	import Outdated from './Outdated.svelte';
	import { kept } from './way';

	interface Props {
		release: Release;
		item: string;
		/** The day of the export the page shows: what is kept of another is not taken. */
		exported: string;
		domain: NonNullable<DataElement['valueDomain']>;
		api: Api;
	}
	let { release, item, exported, domain, api }: Props = $props();

	// The values as they were opened, which stand at once after Back.
	const held = untrack(() =>
		kept(
			`${elementPath(release, item)} ${exported} values`,
			(): { asking: Asking; values?: Growing<PermissibleValue> } => ({
				asking: new Asking(api)
			})
		)
	);
	untrack(() => {
		held.asking.by(api);
	});
	const read = () => untrack(async () => (held.values = await loadValues(held.asking, release, domain)));
	let list = $state.raw(held.values ?? read());
	let heading = $state<HTMLElement>();
	let growing = $state(false);
	let failed = $state<'away' | 'outdated'>();
	let body = $state<HTMLElement>();

	const number = (count: number) => count.toLocaleString('en-US');
	/** What the meaning says beyond its name and the value itself. */
	const more = ({ value, meaning: { name, description } }: PermissibleValue) =>
		description !== undefined && description !== name && description !== value ? description : undefined;

	async function grow(values: Growing<PermissibleValue>) {
		if (growing) return;
		const before = values.shown.length;
		growing = true;
		failed = undefined;
		try {
			await values.more(100);
		} catch (error) {
			failed = outdated(error) ? 'outdated' : 'away';
		} finally {
			growing = false;
		}
		await tick();
		// The last press takes the button away: the reader goes on at the first row it brought.
		if (document.activeElement === document.body) body?.querySelectorAll<HTMLElement>('th')[before]?.focus();
	}
</script>

<section aria-labelledby="values" class="values">
	<h2 id="values" tabindex="-1" bind:this={heading}>Permissible values</h2>
	{#await list}
		<p class="quiet">Loading the values…</p>
	{:then values}
		{const left = $derived(values.total - values.shown.length)}
		<p class="quiet">
			{left ? `${number(values.shown.length)} of ${number(values.total)}` : number(values.total)}, in the order of the
			export, each with the concepts of its meaning
		</p>
		<table>
			<thead>
				<tr><th scope="col">Value</th><th scope="col">Meaning</th><th scope="col">Concepts</th></tr>
			</thead>
			<tbody bind:this={body}>
				{#each values.shown as one, at (at)}
					{const { name, concepts } = $derived(one.meaning)}
					<tr>
						<th scope="row" tabindex="-1">
							{one.value}
							{#if one.endDate}<span class="quiet">until {one.endDate}</span>{/if}
						</th>
						<td>
							{name ?? ''}
							{#if more(one)}<p class="quiet">{more(one)}</p>{/if}
						</td>
						<td>
							{#if concepts}
								<ConceptEntries {release} {concepts} />
							{:else}
								<span class="quiet">none named</span>
							{/if}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
		{#if left}
			<p class="row">
				<button type="button" class="plain" aria-disabled={growing || undefined} onclick={() => grow(values)}>
					{growing ? 'Reading…' : `Show ${number(Math.min(100, left))} more`}
				</button>
				{#if failed === 'outdated'}
					<Outdated />
				{:else if failed}
					<span role="alert">The service did not answer. Try once more.</span>
				{/if}
			</p>
		{/if}
	{:catch}
		<p role="alert">The values did not come.</p>
		<button
			type="button"
			class="plain"
			onclick={() => {
				heading?.focus();
				list = read();
			}}
		>
			Try again
		</button>
	{/await}
</section>
