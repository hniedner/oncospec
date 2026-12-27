<script lang="ts" generics="T">
	import type { Growing } from './growing.svelte';

	interface Props {
		list: Growing<T>;
		one: string;
		many: string;
	}
	let { list, one, many }: Props = $props();
	let failed = $state(false);

	async function more() {
		failed = false;
		try {
			await list.more();
		} catch {
			failed = true;
		}
	}
</script>

{#if list.step > 0}
	<button type="button" class="plain" onclick={more}>Show {list.step} more {list.step === 1 ? one : many}</button>
{/if}
{#if failed}<p role="alert">The service did not answer. Try once more.</p>{/if}
