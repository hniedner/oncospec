<script lang="ts">
	interface Props {
		/** The part that did not come. */
		part: { reading: boolean; read: () => Promise<unknown> };
		/** What did not come: "The parents". */
		what: string;
		/** What to add to that. */
		so?: string | undefined;
		/** Where the reader stands as the button goes, if not at the part's own box or its heading. */
		stand?: (() => HTMLElement | null | undefined) | undefined;
	}
	let { part, what, so, stand }: Props = $props();

	/** The button goes with its own press: the box takes the focus where it can, else its heading. */
	function again({ currentTarget }: { currentTarget: HTMLElement }) {
		const box = currentTarget.closest<HTMLElement>('.above, .notice, section');
		const place = stand ? stand() : box?.matches('[tabindex]') ? box : box?.querySelector<HTMLElement>('h2');
		place?.focus();
		void part.read();
	}
</script>

{#if part.reading}
	<p class="quiet" role="status">Reading…</p>
{:else}
	<p role="alert">{what} did not come{so ? `, ${so}` : ''}.</p>
	<button type="button" class="plain" onclick={again}>Try again</button>
{/if}
