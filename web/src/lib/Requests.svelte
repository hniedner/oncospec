<script lang="ts">
	let { asked }: { asked: string[] } = $props();
</script>

<details class="requests">
	<summary>Show the API requests</summary>
	<ul>
		{#each asked as path, at (at)}
			<li>
				{#if path.startsWith('POST ')}
					<code>{path}</code>
				{:else}
					<a href={path} data-sveltekit-reload><code>GET {path}</code></a>
				{/if}
			</li>
		{/each}
	</ul>
</details>
