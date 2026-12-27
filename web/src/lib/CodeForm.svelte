<script lang="ts">
	import { goto } from '$app/navigation';
	import { conceptPath, typedCode, type Release } from './address';

	let { release }: { release: Release } = $props();
	let text = $state('');
	let refused = $state(false);

	async function open(event: SubmitEvent) {
		event.preventDefault();
		const code = typedCode(text);
		refused = code === undefined;
		if (code === undefined) return;
		text = '';
		await goto(conceptPath(release, code));
	}
</script>

<form class="row" onsubmit={open} novalidate>
	<label for="code">Open a code</label>
	<input id="code" bind:value={text} autocomplete="off" spellcheck="false" aria-describedby="refused" />
	<button>Open</button>
	<span id="refused" role="alert">{refused ? 'A code is a C and a number, such as C4817.' : ''}</span>
</form>
