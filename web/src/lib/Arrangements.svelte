<script lang="ts">
	import type { View } from './address';

	let { chosen = $bindable() }: { chosen: View } = $props();

	// The five small drawings of the approved look, each within the same frame.
	const choices: { view: View; name: string; lines: string; dots: [number, number][] }[] = [
		{ view: 'side', name: 'Side by side', lines: 'M12 1v16M3.5 5h6M3.5 9h6M3.5 13h6', dots: [[17.5, 9]] },
		{ view: 'graph-table', name: 'Graph above table', lines: 'M1 10h22M4 13.5h16', dots: [[12, 5.5]] },
		{ view: 'table-graph', name: 'Table above graph', lines: 'M1 8h22M4 4.5h16', dots: [[12, 12.5]] },
		{ view: 'table', name: 'Table only', lines: 'M4 5h16M4 9h16M4 13h16', dots: [] },
		{
			view: 'graph',
			name: 'Graph only',
			lines: 'M9 8l6-2.5M9 10l6 2.5',
			dots: [
				[7, 9],
				[17, 5],
				[17, 13]
			]
		}
	];
</script>

<div role="group" aria-label="Arrangement" class="arrangements">
	{#each choices as { view, name, lines, dots } (view)}
		<button
			type="button"
			aria-label={name}
			title={name}
			aria-pressed={view === chosen}
			onclick={() => {
				chosen = view;
			}}
		>
			<svg viewBox="0 0 24 18" aria-hidden="true">
				<rect x="1" y="1" width="22" height="16" rx="2" />
				<path d={lines} />
				{#each dots as [x, y] (100 * x + y)}<circle cx={x} cy={y} r={dots.length > 1 ? 2 : 2.5} />{/each}
			</svg>
		</button>
	{/each}
</div>
