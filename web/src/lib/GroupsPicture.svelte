<script lang="ts">
	import type { Release } from './address';
	import ConceptLink from './ConceptLink.svelte';
	import type { Choice, GroupChoice, Parts } from './element';
	import { emptyOf, entriesOf, headingOf, remainderOf, sameChoice, type Entry, type Groups } from './groups';

	interface Props {
		groups: Groups;
		parts: Parts;
		release: Release;
		choice: GroupChoice;
		onchoice: (choice: Choice) => void;
	}
	let { groups, parts, release, choice, onchoice }: Props = $props();

	let by = $derived(choice.by);
	let empty = $derived(emptyOf(groups, parts, by));
	let entries = $derived(entriesOf(groups, parts, by));
	let isDomain = $derived(by === 'value-domain');
	const number = (count: number) => count.toLocaleString('en-US');

	/** The places in the order they are read, each with its heading. */
	let places = $derived(
		(
			[
				['middle', isDomain ? 'This value domain' : 'This data element'],
				['left', 'The same'],
				['above', isDomain ? 'Conceptual domain' : 'Broader concepts, the nearest first'],
				['right', 'The same primary concept, with others or alone'],
				['below', 'Narrower concepts, the most used first'],
				['around', 'Value domains with something in common, the closest first']
			] satisfies [Entry['place'], string][]
		)
			.map(([place, heading]) => ({ place, heading, held: entries.filter((entry) => entry.place === place) }))
			.filter(({ held }) => held.length)
	);

	const press = (entry: Entry) => {
		onchoice({ picture: sameChoice(entry.choice, choice) ? { by } : (entry.choice ?? { by }) });
	};
	/** The names of the element's own concepts, for the links of the middle. */
	let own = $derived(
		new Map(
			[...(parts.objectClass?.concepts ?? []), ...(parts.property?.concepts ?? [])].map(({ code, name }) => [
				code.trim(),
				name
			])
		)
	);
</script>

<section aria-labelledby="groups">
	<h3 id="groups">{headingOf(groups, by)}</h3>
	{#if empty}
		<p>{empty}</p>
	{:else}
		{#each places as { place, heading, held } (place)}
			<h4>{heading}</h4>
			<ul class="items">
				{#each held as entry (entry.name)}
					<li>
						{#if entry.choice}
							<button
								type="button"
								class="plain"
								aria-pressed={sameChoice(entry.choice, choice)}
								onclick={() => {
									press(entry);
								}}
							>
								{entry.name}
							</button>
						{:else}
							<strong>{entry.name}</strong>
						{/if}
						{#if entry.count}<span>{number(entry.count)}</span>{/if}
						{#if entry.note}<span class="quiet">{entry.note}</span>{/if}
						{#each entry.leads as code (code)}
							{const name = $derived(entry.choice ? entry.name.replace(/ alone$/, '') : own.get(code))}
							<span class="quiet">page of <ConceptLink {release} concept={{ code, name }} /></span>
						{/each}
					</li>
				{/each}
			</ul>
		{/each}
		<p>{remainderOf(groups, by)}</p>
	{/if}
</section>

<style>
	li {
		display: flex;
		flex-wrap: wrap;
		gap: 0.25rem 0.5rem;
		align-items: baseline;
		margin-block: 0.25rem;
	}

	h4 {
		margin-block: 0.75rem 0.25rem;
	}
</style>
