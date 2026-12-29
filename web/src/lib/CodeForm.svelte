<script lang="ts">
	import { tick } from 'svelte';
	import { afterNavigate, goto } from '$app/navigation';
	import { conceptPath, typedCode, type Release, type View } from './address';

	interface Props {
		release: Release;
		/** The code of the concept that is open, where one is. */
		open: string | undefined;
		arrangement: View;
	}
	let { release, open, arrangement }: Props = $props();
	let text = $state('');
	let refusal = $state('');

	afterNavigate(({ type, shallow }) => {
		if (type === 'goto' && shallow) return; // the table wrote the address: what is being typed stays
		text = refusal = '';
	});

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		const code = typedCode(text);
		if (code && code === open) {
			// Going there would lose the table's filter, order and page.
			text = refusal = '';
			document.querySelector<HTMLElement>('main h1')?.focus();
			return;
		}
		if (code) {
			await goto(conceptPath(release, code, arrangement));
			return;
		}
		refusal = ''; // so that the same refusal is told again
		await tick();
		refusal = 'A code is a C and a number, such as C4817.';
	}
</script>

<form class="row" onsubmit={submit} novalidate>
	<label for="code">Open a code</label>
	<input
		id="code"
		bind:value={text}
		autocomplete="off"
		spellcheck="false"
		aria-describedby="refusal"
		aria-invalid={refusal !== ''}
	/>
	<button>Open</button>
	<span id="refusal" role="alert">{refusal}</span>
</form>
