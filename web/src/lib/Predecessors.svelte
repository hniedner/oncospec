<script lang="ts">
	import { conceptPath, tableSearch, type Release } from './address';
	import { counted, type Predecessor } from './concept';
	import ConceptLink from './ConceptLink.svelte';
	import Marks from './Marks.svelte';
	import type { Uses } from './uses.svelte';

	interface Props {
		release: Release;
		/** The codes merged into the concept, as its history names them; nothing where the history did not come. */
		predecessors: Predecessor[] | undefined;
		/** The data elements that use a concept. Made by the page, which has the script for it anyway. */
		usesOf: (code: string) => Uses;
	}
	let { release, predecessors = [], usesOf }: Props = $props();

	/** Of more, no data elements are counted: each count is a request of its own (26.09d has at most 4). */
	const MOST_COUNTED = 5;
	const BETWEEN = ' ';
	const USES = tableSearch({ filter: '', order: '', page: 1, group: 'data-elements' });

	/** Each code once: one can have been merged on two days. */
	let merged = $derived([...new Map(predecessors.map((one) => [one.code, one])).values()]);
	let listed = $derived(
		merged.map((concept) => ({
			concept,
			uses: merged.length > MOST_COUNTED ? undefined : usesOf(concept.code)
		}))
	);
	// The page stands without the counts, which come when they come.
	$effect(() => {
		for (const { uses } of listed) void uses?.count();
	});
</script>

{#if listed.length}
	<p class="row">
		Took the place of:
		{#each listed as { concept, uses }, at (concept.code)}
			{const total = $derived(uses?.all?.page.total)}
			{#if at > 0}{BETWEEN}{/if}<span>
				<ConceptLink {release} {concept} />{#if concept.name}{BETWEEN}<code>
						{concept.code}
					</code>{/if}{#if concept.stage}{BETWEEN}<Marks {concept} />{:else}<span class="quiet">
						, not in this release
					</span>{/if}{#if total},
					<a href={conceptPath(release, concept.code) + USES}>
						{counted(total, 'data element still uses it', 'data elements still use it')}
					</a>{/if}{at < listed.length - 1 ? ';' : ''}
			</span>
		{/each}
	</p>
{/if}
