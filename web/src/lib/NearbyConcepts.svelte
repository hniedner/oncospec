<script lang="ts">
	import { tick, untrack } from 'svelte';
	import type { Release } from './address';
	import ConceptLink from './ConceptLink.svelte';
	import type { Found, Near } from './search.svelte';

	interface Props {
		release: Release;
		found: Found;
	}
	let { release, found }: Props = $props();

	/** How many of a group stand there at first; the API gives up to ten. */
	const FIRST = 3;
	const GROUPS = [
		['parents', 'Parents', 'parent of'],
		['children', 'Children', 'child of'],
		['siblings', 'Siblings', 'sibling of']
	] as const;
	type Step = (typeof GROUPS)[number][0];

	$effect(() => {
		untrack(() => void found.readNearby());
	});

	let shown = $derived(new Set(found.hits.shown.map(({ code }) => code)));
	const whole = $state<Partial<Record<Step, boolean>>>({});
	const number = (count: number) => count.toLocaleString('en-US');
	/** A concept that is a result on the page stands there, with its place in the order, and not here again. */
	const others = (near: Near, step: Step) => near[step].concepts.filter(({ code }) => !shown.has(code));
	/** Shows the rest of a group; the reader stands at the first concept that came. */
	async function more(step: Step, button: HTMLElement) {
		const list = button.previousElementSibling;
		whole[step] = true;
		await tick();
		list?.querySelectorAll('a').item(FIRST).focus();
	}
	const nameOf = (code: string) => found.hits.shown.find((hit) => hit.code === code)?.name ?? code;
</script>

<section class="nearby" aria-labelledby="nearby-heading">
	<h2 id="nearby-heading" tabindex="-1">Nearby concepts</h2>
	<p class="quiet">One step from the three best results in NCIt's hierarchy, whether or not they hold your words.</p>
	{#if found.nearby}
		{#each GROUPS as [step, called, relation] (step)}
			{const { total, concepts } = $derived(found.nearby[step])}
			{const listed = $derived(others(found.nearby, step))}
			{const some = $derived(whole[step] ? listed : listed.slice(0, FIRST))}
			<h3 id="nearby-{step}">{called} <span class="quiet">{number(total)}</span></h3>
			<ul class="items" aria-labelledby="nearby-{step}">
				{#each some as concept (concept.code)}
					<li>
						<ConceptLink {release} {concept} />
						{#if concept.name}<code>{concept.code}</code>{/if}
						{#if concept.stage === 'retired'}<span class="tag retired">Retired</span>{/if}
						<br /><span class="quiet">{relation} {nameOf(concept.of)}</span>
					</li>
				{/each}
			</ul>
			{#if some.length < listed.length}
				<button
					type="button"
					class="plain"
					aria-describedby="nearby-{step}"
					onclick={({ currentTarget }) => more(step, currentTarget)}
				>
					Show {listed.length - some.length} more
				</button>
			{:else if total > concepts.length}
				<p class="quiet">Only {concepts.length} are read here. The pages of the best results lead to the rest.</p>
			{/if}
			{#if listed.length < concepts.length}
				<p class="quiet">{number(concepts.length - listed.length)} more among the results.</p>
			{/if}
		{/each}
	{:else if found.nearbyFailed}
		<p role="alert">The nearby concepts did not come.</p>
		<button type="button" class="plain" onclick={() => found.readNearby()}>Try again</button>
	{:else}
		<p class="quiet">Loading…</p>
	{/if}
</section>
