<script lang="ts">
	import { tick } from 'svelte';
	import { afterNavigate, goto } from '$app/navigation';
	import { conceptPath, typedCode, type Release } from './address';

	let { release }: { release: Release } = $props();
	let text = $state('');
	let refusal = $state('');

	afterNavigate(() => {
		text = refusal = '';
	});

	async function open(event: SubmitEvent) {
		event.preventDefault();
		const code = typedCode(text);
		if (code) {
			await goto(conceptPath(release, code));
			return;
		}
		refusal = ''; // so that the same refusal is told again
		await tick();
		refusal = 'A code is a C and a number, such as C4817.';
	}
</script>

<form class="row" onsubmit={open} novalidate>
	<label for="code">Open a code</label>
	<input id="code" bind:value={text} autocomplete="off" spellcheck="false" aria-describedby="refusal" />
	<button>Open</button>
	<span id="refusal" role="alert">{refusal}</span>
</form>
