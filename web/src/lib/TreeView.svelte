<script lang="ts">
	import { tick } from 'svelte';
	import { conceptPath, type Release } from './address';
	import { counted } from './concept';
	import Marks from './Marks.svelte';
	import { nameOf, target, type Place, type Tree, type TreeRow } from './tree.svelte';

	interface Props {
		release: Release;
		tree: Tree;
		/** The id of the heading that names the tree. */
		heading: string;
		/** The concept of the page; without one each row says its code. */
		code?: string;
		/** The codes chosen in the table and the graph. */
		chosen?: readonly string[];
	}
	let { release, tree, heading, code, chosen = [] }: Props = $props();

	let box = $state<HTMLElement>();

	export async function focus(row: Pick<TreeRow, 'place' | 'rest'>) {
		tree.stand = row;
		await tick();
		const element = box?.querySelector<HTMLElement>('[tabindex="0"]');
		element?.focus({ preventScroll: true });
		element?.scrollIntoView({ block: 'nearest' });
	}

	/** Brings the concept's own line into sight within the tree's box; the page does not move. */
	export function reveal() {
		const line = box?.querySelector('[aria-current]')?.getBoundingClientRect();
		const around = box?.getBoundingClientRect();
		if (!box || !line || !around || line.bottom <= around.bottom) return;
		box.scrollTop += line.top + line.height / 2 - (around.top + around.height / 2);
	}

	/** Whether the focus went with the row or the button that had it, or is in the tree: nobody uses anything else. */
	export const free = () =>
		document.activeElement === document.body || (box?.contains(document.activeElement) ?? false);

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
	<Marks {concept} />
	<span class="quiet">{words.join(' · ')}</span>
	{#if chosen.includes(concept.code)}<span class="sr-only">chosen</span>{/if}
{/snippet}

<div role="tree" tabindex="-1" aria-labelledby={heading} class="tree" bind:this={box} onclick={press} onkeydown={key}>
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
					href={conceptPath(release, place.concept.code)}
					aria-expanded={place.opens ? place.open : undefined}
					aria-current={row === tree.marked[0] ? 'true' : undefined}
				>
					<span class="name">{nameOf(place.concept)}</span>
					{#if code === undefined}<code>{place.concept.code}</code>{/if}
					{@render notes(row)}
				</a>
			{/if}
		</div>
	{/each}
</div>
<p class="sr-only" aria-live="polite">{tree.said}</p>
