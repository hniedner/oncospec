<script lang="ts">
	import { tick, type Snippet } from 'svelte';
	import type { View } from './address';
	import Enlarge from './Enlarge.svelte';
	import { Tile } from './tile.svelte';
	import { clamp, HIGHEST, LOWEST, START, stepped, storedShares, storeShare, type Divided } from './divider';

	interface Props {
		view: View;
		table: Snippet;
		graph: Snippet<[boolean]>;
		/** What stands over a pane that fills the window. */
		above?: Snippet | undefined;
	}
	let { view, table, graph, above }: Props = $props();

	const id = $props.id();
	const tableTile = new Tile();
	const graphTile = new Tile();
	let divided = $derived<Divided | undefined>(view === 'table' || view === 'graph' ? undefined : view);
	// Held here too, so that a browser that refuses the storage still keeps them while the page is open.
	const shares = $state(storedShares());
	let share = $derived(divided ? (shares[divided] ?? START[divided]) : undefined);
	// The left or upper pane
	let first = $derived(divided && (divided === 'graph-table' ? 'graph' : 'table'));
	let upright = $derived(divided === 'side');

	function move(to: number) {
		if (!divided) return;
		shares[divided] = clamp(to);
		storeShare(divided, shares[divided]);
	}

	function key(event: KeyboardEvent) {
		if (share === undefined || event.altKey || event.ctrlKey || event.metaKey) return;
		const [less, more] = upright ? ['ArrowLeft', 'ArrowRight'] : ['ArrowUp', 'ArrowDown'];
		const to = { [less]: share - 2, [more]: share + 2, Home: LOWEST, End: HIGHEST }[event.key];
		if (to === undefined) return;
		event.preventDefault(); // or the page scrolls too
		move(to);
	}

	/** Where a press on the divider began, the share then, and whether it has become a drag. */
	let drag: { x: number; y: number; from: number; dragged: boolean } | undefined;

	function down(event: PointerEvent & { currentTarget: HTMLElement }) {
		if (share === undefined || event.button !== 0) return;
		event.preventDefault(); // or the drag selects text in Safari; it also keeps the focus away, so that is given here
		event.currentTarget.focus({ preventScroll: true });
		event.currentTarget.setPointerCapture(event.pointerId);
		drag = { x: event.clientX, y: event.clientY, from: share, dragged: false };
	}

	function follow({ clientX, clientY, currentTarget }: PointerEvent & { currentTarget: HTMLElement }) {
		if (!drag) return;
		const x = clientX - drag.x;
		const y = clientY - drag.y;
		drag.dragged ||= Math.hypot(x, y) > 4;
		const block = currentTarget.parentElement;
		if (!drag.dragged || !block) return;
		const room = upright
			? block.clientWidth - currentTarget.offsetWidth
			: block.clientHeight - currentTarget.offsetHeight;
		move(drag.from + ((upright ? x : y) / room) * 100);
	}

	function up() {
		if (drag && !drag.dragged) move(stepped(drag.from));
		drag = undefined;
	}

	let title = $state<HTMLHeadingElement>();

	// Not every engine keeps the place a box is scrolled to while it is not shown.
	let tablePane = $state<HTMLDivElement>();
	let place = { left: 0, top: 0 };
	$effect.pre(() => {
		const hides = view === 'graph'; // read here, so that this runs before each change of the arrangement
		const box = tablePane?.querySelector('.sdt-region');
		if (!box) return;
		if (box.getClientRects().length) place = { left: box.scrollLeft, top: box.scrollTop };
		if (hides) return;
		void tick().then(() => {
			box.scrollLeft = place.left;
			box.scrollTop = place.top;
		});
	});

	// Set through the CSSOM: the content-security policy has no inline styles.
	let block = $state<HTMLDivElement>();
	$effect(() => {
		if (share !== undefined) block?.style.setProperty('--first', String(share / 100));
	});
</script>

<div bind:this={block} class="panes" data-view={view}>
	<div
		bind:this={tablePane}
		{@attach tableTile.attach}
		id="{id}-table"
		class={['pane', 'tile', 'table', first === 'table' && 'first', tableTile.large && 'large']}
		role={tableTile.large ? 'dialog' : undefined}
		aria-modal={tableTile.large || undefined}
		aria-label={tableTile.large ? 'Table' : undefined}
	>
		{#if divided && !tableTile.large}
			<!-- A page of the table has a hundred Tab stops. -->
			<button type="button" class="plain skip" onclick={() => title?.focus()}>Skip the table</button>
		{/if}
		<Enlarge tile={tableTile} name="Table" />
		{#if tableTile.large}{@render above?.()}{/if}
		{@render table()}
	</div>
	{#if divided}
		<!-- A separator that can be focused and moved is a control (WAI-ARIA, window splitter). -->
		<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
		<div
			class="divider"
			role="separator"
			tabindex="0"
			aria-label="Divide table and graph"
			aria-orientation={upright ? 'vertical' : 'horizontal'}
			aria-valuenow={share}
			aria-valuemin={LOWEST}
			aria-valuemax={HIGHEST}
			aria-controls="{id}-{first}"
			title="Drag it, press it, or use the arrow keys."
			onkeydown={key}
			onpointerdown={down}
			onpointermove={follow}
			onpointerup={up}
			onlostpointercapture={() => (drag = undefined)}
		></div>
	{/if}
	<section
		{@attach graphTile.attach}
		id="{id}-graph"
		class={['pane', 'tile', 'graph', first === 'graph' && 'first', graphTile.large && 'large']}
		role={graphTile.large ? 'dialog' : undefined}
		aria-modal={graphTile.large || undefined}
		aria-labelledby="{id}-title"
	>
		<h3 bind:this={title} id="{id}-title" tabindex="-1">Graph</h3>
		<Enlarge tile={graphTile} name="Graph" />
		{#if graphTile.large}{@render above?.()}{/if}
		{@render graph(graphTile.large)}
	</section>
</div>
