<script lang="ts">
	let { asked }: { asked: string[] } = $props();
</script>

<details class="requests">
	<summary>Show the API requests</summary>
	<ul>
		{#each asked as path, at (at)}
			<li><a href={path} data-sveltekit-reload><code>GET {path}</code></a></li>
		{/each}
	</ul>
</details>
