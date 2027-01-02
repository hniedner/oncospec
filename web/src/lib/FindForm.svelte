<script lang="ts">
	import { tick } from 'svelte';
	import { afterNavigate, goto } from '$app/navigation';
	import { sameSearch, searchPath, spaced, type Release, type Switches } from './address';

	interface Props {
		release: Release;
		/** The code of the concept that is open, where one is. */
		open: string | undefined;
		/** What the open page has searched for, where it is that of a search. */
		searched: string;
		/** How the switches of the open search stand. */
		switches: Switches;
	}
	let { release, open, searched, switches }: Props = $props();
	let without = $derived(!release.meaning);
	let text = $state('');
	let refusal = $state('');

	afterNavigate(({ from, to, type, shallow }) => {
		// The table wrote the address, or a switch or a stage searched the same text: what is being typed stays.
		if (type === 'goto' && (shallow || (from?.url && to?.url && sameSearch(from.url, to.url)))) return;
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
			// Which words a concept has to have is chosen for one text, not for the next.
			await goto(searchPath(release, wanted, { ...switches, some: false }));
		}
	}

	const turned = (change: Partial<Switches>) => searchPath(release, searched, { ...switches, ...change });

	/** Writes the switch into the address; what is searched stays, and so does what is being typed. */
	async function turnNearby() {
		await goto(turned({ nearby: !switches.nearby }), { shallow: true, replace: true });
	}

	/** Searches the same text the other way, in the place of this search; the reader stays at the switch. */
	async function turnMeaning() {
		await goto(turned({ meaning: !switches.meaning }), { replace: true, reset: false });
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
		<label class={['switch', without && 'without']}>
			<input
				type="checkbox"
				role="switch"
				checked={switches.meaning && !without}
				disabled={without}
				aria-describedby={without ? 'without' : undefined}
				onchange={turnMeaning}
			/>
			By meaning
			<span class="quiet" aria-hidden="true">{without ? 'not available' : switches.meaning ? 'on' : 'off'}</span>
		</label>
		<label class="switch">
			<input type="checkbox" role="switch" checked={switches.nearby} onchange={turnNearby} />
			Nearby concepts <span class="quiet" aria-hidden="true">{switches.nearby ? 'on' : 'off'}</span>
		</label>
	{/if}
	<span id="refusal" role="alert">{refusal}</span>
	{#if searched && without}
		<span id="without" class="quiet">
			By meaning is not available: this release has no index for it. Words are searched.
		</span>
	{/if}
</form>
