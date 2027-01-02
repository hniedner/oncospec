<script lang="ts">
	import { tick } from 'svelte';
	import { goto } from '$app/navigation';
	import { searchPath, STAGES, type Release, type Stage, type Switches } from './address';
	import ConceptLink from './ConceptLink.svelte';
	import Marks from './Marks.svelte';
	import type { Hit, LeftOut } from './search.svelte';

	interface Props {
		release: Release;
		text: string;
		switches: Switches;
		/** Whether the search compares meaning too: then it is about more concepts than those the numbers count. */
		byMeaning: boolean;
		left: LeftOut;
		/** The concepts shown. */
		hits: readonly Hit[];
	}
	let { release, text, switches, byMeaning, left, hits }: Props = $props();

	/** The release's concepts that say what its statuses mean. */
	const STATUSES = [
		['Deprecated', 'C43635'],
		['Obsolete', 'C43634'],
		['Header, not for coding', 'C43637'],
		['Provisional', 'C43636']
	] as const;
	const codes = STATUSES.map(([, code]) => code);

	let chosen = $derived(STAGES.indexOf(switches.upto));
	// Few releases have a concept at this stage: a button that is known to bring nothing is not offered.
	let phasedOut = $derived(
		switches.upto === 'deprecated' ||
			left.failed ||
			!!left.numbers?.deprecated ||
			hits.some(({ stage }) => stage === 'deprecated')
	);
	let offered = $derived(STAGES.filter((stage) => stage !== 'deprecated' || phasedOut));
	const nameOf = (stage: Stage) => (stage === 'active' ? 'Active' : `+ ${stage}`);

	const listed = (words: string[]) => words.join(', ').replace(/, ([^,]*)$/, ' and $1');
	let line = $derived.by(() => {
		if (!left.stages.length) return 'Nothing is left out.';
		if (left.failed) return `Left out: ${listed([...left.stages])} concepts.`;
		if (!left.numbers) return 'Counting what is left out …';
		const some = Object.entries(left.numbers).filter(([, number]) => number > 0);
		if (!some.length) {
			return byMeaning
				? `Left out: ${listed([...left.stages])} concepts; none of them has one of the words.`
				: 'Nothing is left out.';
		}
		const one = some.length === 1 && some[0]?.[1] === 1;
		const told = listed(some.map(([stage, number]) => `${number.toLocaleString('en-US')} ${stage}`));
		const words = left.match === 'all' ? 'all of the words' : 'at least one of the words';
		return `Left out: ${told} ${one ? 'concept' : 'concepts'} with ${words}.`;
	});

	/** Searches the same text again, in the place of this search. */
	async function show(upto: Stage) {
		await goto(searchPath(release, text, { ...switches, upto }), { replace: true, reset: false });
		await tick();
		// The page was made anew, and its buttons with it.
		if (document.activeElement === document.body) document.getElementById(`upto-${upto}`)?.focus();
	}
</script>

<div class="row">
	<span id="stages">Show concepts</span>
	<div role="group" aria-labelledby="stages" class="arrangements steps">
		{#each offered as stage (stage)}
			<button
				type="button"
				id="upto-{stage}"
				class={[STAGES.indexOf(stage) < chosen && 'included']}
				aria-pressed={stage === switches.upto}
				onclick={() => show(stage)}
			>
				{nameOf(stage)}
			</button>
		{/each}
	</div>
	<span class="quiet" aria-live="polite">{line}</span>
</div>
{#each left.named as hit (hit.code)}
	<p>
		<ConceptLink {release} concept={hit} /> <code>{hit.code}</code>
		<Marks concept={hit} />
		<span class="quiet">shown because its name is what you typed</span>
	</p>
{/each}
<details
	ontoggle={({ currentTarget }) => {
		if (currentTarget.open) void left.readMeanings(codes);
	}}
>
	<summary>What do these words mean?</summary>
	{#if left.meaningsFailed}
		<p>
			The definitions did not come.
			<button type="button" class="plain" onclick={() => left.readMeanings(codes)}>Try again</button>
		</p>
	{:else if !left.meanings}
		<p class="quiet">Reading…</p>
	{:else}
		<dl class="quiet">
			{#each STATUSES as [word, code] (code)}
				{const meaning = $derived(left.meanings[code])}
				<dt>{word} <ConceptLink {release} concept={{ code }} /></dt>
				<dd>{meaning === undefined ? 'This release has no definition of it.' : `“${meaning}”`}</dd>
			{/each}
			<dt>Retired</dt>
			<dd>The release has withdrawn the concept. Its page names what took its place, where the history knows it.</dd>
		</dl>
		<p class="quiet">
			The quoted words are the release's own definitions of its statuses. That a concept goes from active to deprecated,
			obsolete and retired is OncoSpec's reading of them.
		</p>
	{/if}
</details>
