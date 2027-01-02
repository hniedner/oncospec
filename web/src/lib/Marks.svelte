<script lang="ts">
	import { marksOf, type Standing } from './concept';

	let { concept }: { concept: Standing } = $props();
	const BETWEEN = ' ';
</script>

{#each marksOf(concept) as { stage, word }, at (word)}
	{#if at > 0}{BETWEEN}{/if}<span class={['tag', stage]}>{word}</span>
{/each}
