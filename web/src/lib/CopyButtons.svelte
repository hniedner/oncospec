<script lang="ts">
	interface Props {
		/** The code, with the name where there is one. */
		named: string;
		address: string;
	}
	let { named, address }: Props = $props();
	let said = $state('');

	async function copy(text: string) {
		said = ''; // so that a second copy is told again
		try {
			await navigator.clipboard.writeText(text);
			said = 'Copied';
		} catch {
			said = 'The browser did not allow copying';
		}
	}
</script>

<div class="row">
	<button type="button" class="plain" onclick={() => copy(named)}>
		{named.includes(' ') ? 'Copy code and name' : 'Copy code'}
	</button>
	<button type="button" class="plain" onclick={() => copy(address)}>Copy link</button>
	<span role="status">{said}</span>
</div>
