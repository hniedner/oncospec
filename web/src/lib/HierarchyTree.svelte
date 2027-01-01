<script lang="ts">
	import { getContext, onDestroy, tick, untrack } from 'svelte';
	import { conceptPath, startPath, type Release } from './address';
	import type { Api } from './api.svelte';
	import { ARRANGEMENT, type Arrangement } from './arrangement';
	import { counted } from './concept';
	import type { Growing } from './growing.svelte';
	import type { Path } from './page';
	import { childrenFrom, nameOf, target, Tree, type Place, type TreeRow } from './tree.svelte';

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
	const arrangement = getContext<Arrangement | undefined>(ARRANGEMENT);
	// The page is made anew for another concept, so what it was given is read once.
	const tree = untrack(() => {
		const made = new Tree(code, childrenFrom(api, release));
		made.join(paths.shown);
		return made;
	});
	onDestroy(() => {
		tree.leave();
	});

	let box = $state<HTMLElement>();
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

	async function focus(row: Pick<TreeRow, 'place' | 'rest'>) {
		tree.stand = row;
		await tick();
		const element = box?.querySelector<HTMLElement>('[tabindex="0"]');
		element?.focus({ preventScroll: true });
		element?.scrollIntoView({ block: 'nearest' });
	}

	/** Whether the focus went with the row or the button that had it, or is in the tree: nobody uses anything else. */
	const free = () => document.activeElement === document.body || (box?.contains(document.activeElement) ?? false);

	/** Opens a place, and reads its children where none is there, or closes it; what is open below it stays so. */
	function toggle(place: Place) {
		place.open = !place.open;
		if (place.open && place.below.length === 0) void readOn(place);
	}

	/** Reads on; the reader who stands at the row for the rest then stands at the first child it brought. */
	async function readOn(place: Place) {
		const first = await tree.read(place);
		await tick();
		const stands = tree.stand?.place === place && tree.stand.rest;
		if (first && stands && free()) await focus({ place: first, rest: false });
	}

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
		if (first && !button.isConnected && free()) await focus({ place: first, rest: false });
	}

	/** Set through the CSSOM: the content-security policy has no inline styles. */
	const levelled = (level: number) => (line: HTMLElement) => {
		line.style.setProperty('--level', String(level));
	};

	/** One listener for the arrows and the rows for the rest; the names are links. */
	function press(event: MouseEvent) {
		const pressed = event.target as Element;
		const line = pressed.closest<HTMLElement>('[data-row]');
		const row = tree.rows.find(({ id }) => id === line?.dataset.row);
		if (!row) return;
		if (row.rest) {
			void focus(row);
			void readOn(row.place);
		} else if (pressed.closest('.arrow')) {
			void focus(row);
			toggle(row.place);
		}
	}

	/** What a key does at a row itself; whether it does something there. */
	function acts(name: string, { place, rest }: TreeRow, element: HTMLElement): boolean {
		if (!rest && place.opens && name === (place.open ? 'ArrowLeft' : 'ArrowRight')) toggle(place);
		else if (name === ' ' || (name === 'Enter' && rest)) element.click();
		else return false;
		return true;
	}

	function key(event: KeyboardEvent) {
		const row = tree.current;
		if (!row || event.ctrlKey || event.metaKey || event.altKey) return;
		if (!acts(event.key, row, event.target as HTMLElement)) {
			const next = target(tree.rows, tree.rows.indexOf(row), event.key);
			if (!next) return;
			void focus(next);
		}
		event.preventDefault();
	}
</script>

{#snippet rest({ place }: TreeRow)}
	{#if place.reading}
		Reading…
	{:else if place.failed}
		<span class="failed">The children of {nameOf(place.concept)} did not come.</span> <u>Try again</u>
	{:else}
		{const left = $derived(place.left.toLocaleString('en-US'))}
		<span aria-hidden="true">+{left} more</span><span class="sr-only">{left} more under {nameOf(place.concept)}</span>
	{/if}
{/snippet}

{#snippet notes({ place, level }: TreeRow)}
	{const concept = $derived(place.concept)}
	{const own = $derived(concept.code === code)}
	{const words = $derived([
		...(own ? ['this concept'] : []),
		...(own && level === 1 && !concept.deprecated ? ['a top concept'] : []),
		...(place.open || concept.childCount === undefined ? [] : [counted(concept.childCount, 'child', 'children')])
	])}
	{#if concept.deprecated}<span class="tag retired">Retired</span>{/if}
	<span class="quiet">{words.join(' · ')}</span>
	{#if chosen.includes(concept.code)}<span class="sr-only">chosen</span>{/if}
{/snippet}

<p class="row">
	<span class="quiet">{told}</span>
	<a href={startPath(release)}>All top concepts</a>
</p>
<div role="tree" tabindex="-1" aria-labelledby="hierarchy" class="tree" bind:this={box} onclick={press} onkeydown={key}>
	{#each tree.rows as row (row.id)}
		{const place = $derived(row.place)}
		{const own = $derived(!row.rest && place.concept.code === code)}
		{const item = $derived({
			role: 'treeitem',
			tabindex: row === tree.current ? 0 : -1,
			'aria-level': row.level,
			'aria-posinset': row.position,
			'aria-setsize': row.size
		} as const)}
		<div
			role="none"
			data-row={row.id}
			class={['line', own && 'own', !row.rest && chosen.includes(place.concept.code) && 'chosen']}
			{@attach levelled(row.level)}
			onfocusin={() => {
				tree.stand = row;
			}}
		>
			{#if row.rest}
				<div {...item} class="rest">{@render rest(row)}</div>
			{:else}
				{#if place.opens}
					<span class={['arrow', place.open && 'open']} data-testid="arrow" aria-hidden="true"></span>
				{/if}
				<a
					{...item}
					href={conceptPath(release, place.concept.code, arrangement?.())}
					aria-expanded={place.opens ? place.open : undefined}
					aria-current={row === tree.marked[0] ? 'true' : undefined}
				>
					<span class="name">{nameOf(place.concept)}</span>
					{@render notes(row)}
				</a>
			{/if}
		</div>
	{/each}
</div>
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
<p class="sr-only" aria-live="polite">{tree.said}</p>
