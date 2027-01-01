<script lang="ts">
	// Here and not with the script that draws: a style sheet that comes later moves a page that already stands.
	import '@coding_doc/sveltekg/styles.css';
	import { MediaQuery } from 'svelte/reactivity';
	import type { Release } from './address';
	import type { Choice, GroupChoice, Parts } from './element';
	import {
		emptyOf,
		entriesOf,
		freeEntries,
		headingOf,
		remainderOf,
		sameChoice,
		type Entry,
		type Groups
	} from './groups';
	import GroupsDrawing from './GroupsDrawing.svelte';
	import GroupsList from './GroupsList.svelte';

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

	/**
	 * In a narrower window the groups stand in the list alone, and the script that draws is not loaded: there would be a
	 * third row, and a line that runs behind the groups before it looks as if it came from one of them.
	 */
	const wide = new MediaQuery('(width >= 1100px)');
	const drawing = () => import('./drawings');

	/** What the places of the picture mean, for those that hold something. */
	const WHERE: [Entry['place'], string][] = [
		['above', 'Above: broader concepts, the nearest first'],
		['right', 'Right: the same primary concept, with others or alone'],
		['below', 'Below: narrower concepts, the most used first'],
		['left', 'Left: the same concepts']
	];
	const WHERE_DOMAIN: [Entry['place'], string][] = [
		['around', 'Left and right: value domains with something in common, the closest first'],
		['above', 'Above: the conceptual domain']
	];
	let where = $derived(
		(by === 'value-domain' ? WHERE_DOMAIN : WHERE)
			.filter(([place]) => entries.some((entry) => entry.place === place))
			.map(([, said]) => said)
			.join(' · ')
	);

	const chosen = (entry: Entry) => entry.choice !== undefined && sameChoice(entry.choice, choice);
	const press = ({ choice: pressed }: Entry) => {
		if (pressed) onchoice({ picture: sameChoice(pressed, choice) ? { by } : pressed });
	};
</script>

{#snippet list(entries: Entry[])}
	<GroupsList {entries} {parts} {release} {choice} onpress={press} />
{/snippet}

<section aria-labelledby="groups">
	<h3 id="groups">{headingOf(groups, by)}</h3>
	{#if empty}
		<p>{empty}</p>
		{@render list(freeEntries(groups, parts, by))}
	{:else}
		{#if wide.current}
			<p class="quiet">{where}</p>
			<!-- Before the picture, which comes later and then grows: a click on the list would meet what moved there. -->
			<details>
				<summary>The groups as a list, with the pages of their concepts</summary>
				{@render list(entries)}
			</details>
			{#await drawing()}
				<p class="quiet">Loading the picture…</p>
			{:then { GraphView }}
				<GroupsDrawing {GraphView} {entries} {by} {chosen} label={headingOf(groups, by)} onpress={press} />
			{:catch}
				<p role="status">The picture did not load. The list has the same groups.</p>
			{/await}
		{:else}
			{@render list(entries)}
		{/if}
		<p>{remainderOf(groups, by)}</p>
	{/if}
</section>
