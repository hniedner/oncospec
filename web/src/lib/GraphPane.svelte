<script lang="ts">
	import { untrack, type ComponentProps } from 'svelte';
	import type ConceptGraph from './ConceptGraph.svelte';

	/** `wanted` once a graph is to be seen and the table's lists are read: then, and only then, its script is loaded. */
	let { wanted, ...props }: ComponentProps<typeof ConceptGraph> & { wanted: boolean } = $props();

	let Drawn = $state.raw<typeof ConceptGraph>();
	let failed = $state(false);
	let asked = false;

	/** The button goes with its own press: the focus moves to the pane's heading. */
	function again({ currentTarget }: { currentTarget: HTMLElement }) {
		currentTarget.closest('section')?.querySelector<HTMLElement>('h3')?.focus();
		void load();
	}

	async function load() {
		failed = false;
		try {
			({ default: Drawn } = await import('./ConceptGraph.svelte'));
		} catch {
			failed = true;
		}
	}

	$effect(() => {
		if (!wanted || asked) return;
		asked = true;
		untrack(() => void load());
	});
</script>

{#if Drawn}
	<Drawn {...props} />
{:else if failed}
	<p class="row" role="status">
		<span>The graph did not load</span>
		<button type="button" class="plain" onclick={again}>Try again</button>
	</p>
{:else}
	<p class="quiet">Loading the graph…</p>
{/if}
