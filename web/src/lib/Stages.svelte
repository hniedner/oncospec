<script lang="ts">
	import { tick } from 'svelte';
	import { goto } from '$app/navigation';
	import { searchPath, STAGES, type Release, type Stage, type Switches, type View } from './address';
	import ConceptLink from './ConceptLink.svelte';
	import Marks from './Marks.svelte';
	import type { Hit, LeftOut } from './search.svelte';

	interface Props {
		release: Release;
		text: string;
		view: View;
		switches: Switches;
		left: LeftOut;
		/** The concepts shown. */
		hits: readonly Hit[];
	}
	let { release, text, view, switches, left, hits }: Props = $props();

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
		if (!some.length) return 'Nothing is left out.';
		const one = some.length === 1 && some[0]?.[1] === 1;
		const told = listed(some.map(([stage, number]) => `${number.toLocaleString('en-US')} ${stage}`));
		return `Left out: ${told} ${one ? 'concept' : 'concepts'} with at least one of the words.`;
	});

	/** Searches the same text again, in the place of this search. */
	async function show(upto: Stage) {
		await goto(searchPath(release, text, view, { ...switches, upto }), { replace: true, reset: false });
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
<details>
	<summary>What do these words mean?</summary>
	<dl class="quiet">
		<dt>Deprecated</dt>
		<dd>“Concept is being phased out, but is still used with a reasonably clear meaning.”</dd>
		<dt>Obsolete</dt>
		<dd>
			“Concept is no longer considered correct, and should not be used except as encountered in mappings and old data.”
		</dd>
		<dt>Retired</dt>
		<dd>The release has withdrawn the concept. Its page names what took its place, where the history knows it.</dd>
		<dt>Header, not for coding</dt>
		<dd>“Indicates something about the concepts grouped under it, but … is not intended for coding.”</dd>
		<dt>Provisional</dt>
		<dd>“May or may not pass the test of time, and is particularly open to change, requiring caution in its use.”</dd>
	</dl>
	<p class="quiet">
		The quoted words are NCIt's own definitions of its statuses (C43634 to C43637). That a concept goes from active to
		deprecated, obsolete and retired is OncoSpec's reading of them.
	</p>
</details>
