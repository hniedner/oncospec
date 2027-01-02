<script lang="ts">
	import { onDestroy, onMount, tick, untrack } from 'svelte';
	import { startPath, type Release } from './address';
	import type { Api } from './api.svelte';
	import { counted } from './concept';
	import type { Growing } from './growing.svelte';
	import type { Path } from './page';
	import { childrenFrom, Tree, type TreeStand } from './tree.svelte';
	import TreeView from './TreeView.svelte';

	interface Props {
		release: Release;
		code: string;
		paths: Growing<Path>;
		api: Api;
		/** The codes chosen in the table and the graph. */
		chosen: readonly string[];
	}
	let { release, code, paths, api, chosen }: Props = $props();

	const FEW = 3;
	const MANY = 100;
	// The page is made anew for another concept, so what it was given is read once.
	const tree = untrack(() => {
		const made = new Tree(code, childrenFrom(api, release));
		made.join(paths.shown);
		return made;
	});
	onDestroy(() => {
		tree.leave();
	});

	let view = $state<TreeStand>();
	onMount(async () => {
		await tick(); // the panes have their heights once the whole page stands
		view?.reveal();
	});
	let failed = $state(false);
	let growing = $state(false);
	let left = $derived(paths.total - paths.shown.length);
	/** What the buttons under the tree add, and their words. */
	let steps = $derived.by(() => {
		const held = paths.shown.length;
		const next = (most: number) => {
			const step = Math.min(most, left);
			return { step, words: `Show ${String(step)} more ${step === 1 ? 'path' : 'paths'}` };
		};
		if (left === 0) return [];
		if (held >= MANY) return [next(MANY)];
		if (left <= FEW) return [next(FEW)];
		const words = paths.total <= MANY ? `Show all ${String(paths.total)} paths` : `Show the first ${String(MANY)}`;
		return [next(FEW), { step: Math.min(MANY, paths.total) - held, words }];
	});
	let told = $derived.by(() => {
		const all = counted(paths.total, 'path', 'paths');
		const inSight = tree.marked.length;
		return inSight === paths.total ? all : `${all}, ${inSight.toLocaleString('en-US')} shown`;
	});

	async function more({ step }: { step: number }, button: HTMLButtonElement) {
		if (growing) return;
		const before = paths.shown.length;
		failed = false;
		growing = true;
		try {
			await paths.more(step);
		} catch {
			failed = true;
			return;
		} finally {
			growing = false;
		}
		const places = tree.marked.length; // the reader may have opened some of the paths already
		const [first] = tree.join(paths.shown.slice(before));
		tree.said = `${counted(tree.marked.length - places, 'more path is', 'more paths are')} in the tree.`;
		await tick();
		if (first && !button.isConnected && view?.free()) await view.focus({ place: first, rest: false });
	}
</script>

<p class="row">
	<span class="quiet">{told}</span>
	<a href={startPath(release)}>All top concepts</a>
</p>
<TreeView {release} {tree} heading="hierarchy" {code} {chosen} bind:this={view} />
<p class="row">
	{#each steps as step, at (at)}
		<button
			type="button"
			class="plain"
			aria-disabled={growing || undefined}
			onclick={({ currentTarget }) => more(step, currentTarget)}
		>
			{step.words}
		</button>
	{/each}
</p>
{#if failed}<p role="alert">The service did not answer. Try once more.</p>{/if}
