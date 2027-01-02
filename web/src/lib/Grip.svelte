<script lang="ts">
	import { HIGHEST, LOWEST, type Divided, type Edge } from './divided.svelte';

	interface Props {
		divided: Divided;
		edge: Edge;
		label: string;
		/** The id of the left or upper pane. */
		controls: string;
	}
	let { divided, edge, label, controls }: Props = $props();

	let share = $derived(divided.share(edge));
	let upright = $derived(edge !== 'above');

	function key(event: KeyboardEvent) {
		if (event.altKey || event.ctrlKey || event.metaKey) return;
		const [less, more] = upright ? ['ArrowLeft', 'ArrowRight'] : ['ArrowUp', 'ArrowDown'];
		const to = { [less]: share - 2, [more]: share + 2, Home: LOWEST, End: HIGHEST }[event.key];
		if (to === undefined) return;
		event.preventDefault(); // or the page scrolls too
		divided.move(edge, to);
	}

	/** Where a press on the grip began, the share then, and whether it has become a drag. */
	let drag: { x: number; y: number; from: number; dragged: boolean } | undefined;

	function down(event: PointerEvent & { currentTarget: HTMLElement }) {
		if (event.button !== 0) return;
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
		divided.move(edge, drag.from + ((upright ? x : y) / room) * 100);
	}

	function up() {
		if (drag && !drag.dragged) divided.step(edge);
		drag = undefined;
	}

	// Set through the CSSOM: the content-security policy has no inline styles.
	const shared = (grip: HTMLElement) => {
		grip.parentElement?.style.setProperty(upright ? '--left' : '--above', String(share / 100));
	};
</script>

<!-- A separator that can be focused and moved is a control (WAI-ARIA, window splitter). -->
<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
<div
	{@attach shared}
	class={['grip', upright && 'upright']}
	role="separator"
	tabindex="0"
	aria-label={label}
	aria-orientation={upright ? 'vertical' : 'horizontal'}
	aria-valuenow={share}
	aria-valuemin={LOWEST}
	aria-valuemax={HIGHEST}
	aria-controls={controls}
	title="Drag it, press it, or use the arrow keys."
	onkeydown={key}
	onpointerdown={down}
	onpointermove={follow}
	onpointerup={up}
	onlostpointercapture={() => (drag = undefined)}
></div>
