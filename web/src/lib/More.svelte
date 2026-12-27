<script lang="ts" generics="T">
	import { tick } from 'svelte';
	import type { Growing } from './growing.svelte';

	interface Props {
		list: Growing<T>;
		one: string;
		many: string;
	}
	let { list, one, many }: Props = $props();
	let failed = $state(false);

	/** The next step; then the reader stands at the first entry it added, for the button may be gone. */
	async function more({ currentTarget }: { currentTarget: HTMLButtonElement }) {
		const section = currentTarget.closest('section');
		const before = list.shown.length;
		failed = false;
		try {
			await list.more();
		} catch {
			failed = true;
			return;
		}
		await tick();
		section?.querySelectorAll('li')[before]?.querySelector('a')?.focus();
	}
</script>

{#if list.step > 0}
	<button type="button" class="plain" onclick={more}>Show {list.step} more {list.step === 1 ? one : many}</button>
{/if}
{#if failed}<p role="alert">The service did not answer. Try once more.</p>{/if}
