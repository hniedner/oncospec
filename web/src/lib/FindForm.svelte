<script lang="ts">
	import { tick } from 'svelte';
	import { afterNavigate, goto } from '$app/navigation';
	import { searchPath, spaced, type Release, type View } from './address';

	interface Props {
		release: Release;
		/** The code of the concept that is open, where one is. */
		open: string | undefined;
		/** What the open page has searched for, where it is that of a search. */
		searched: string;
		arrangement: View;
		/** Whether the search open on the page shows the nearby concepts too. */
		nearby: boolean;
	}
	let { release, open, searched, arrangement, nearby }: Props = $props();
	let text = $state('');
	let refusal = $state('');

	afterNavigate(({ type, shallow }) => {
		if (type === 'goto' && shallow) return; // the table wrote the address: what is being typed stays
		text = searched;
		refusal = '';
	});

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		refusal = '';
		const wanted = spaced(text);
		if (!wanted) {
			await tick(); // so that the same refusal is told again
			refusal = 'Type a name or a code.';
		} else if (open && wanted.toUpperCase() === open) {
			// Going there would lose the table's filter, order and page.
			text = '';
			document.querySelector<HTMLElement>('main h1')?.focus();
		} else {
			// The page of the search leads on to a concept where the text is the code of one.
			await goto(searchPath(release, wanted, arrangement, nearby));
		}
	}

	/** Writes the switch into the address; what is searched stays, and so does what is being typed. */
	async function turn() {
		await goto(searchPath(release, searched, arrangement, !nearby), { shallow: true, replace: true });
	}
</script>

<form class="row" onsubmit={submit} novalidate>
	<label for="find">Find a name or a code</label>
	<input
		id="find"
		class="find"
		bind:value={text}
		maxlength="200"
		autocomplete="off"
		spellcheck="false"
		aria-describedby="refusal"
		aria-invalid={refusal !== ''}
	/>
	<button>Find</button>
	{#if searched}
		<label class="switch">
			<input type="checkbox" role="switch" checked={nearby} onchange={turn} />
			Nearby concepts <span class="quiet" aria-hidden="true">{nearby ? 'on' : 'off'}</span>
		</label>
	{/if}
	<span id="refusal" role="alert">{refusal}</span>
</form>
