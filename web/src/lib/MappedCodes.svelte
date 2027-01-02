<script lang="ts">
	import { counted, type Concept } from './concept';
	import { mapsOf } from './maps';

	let { concept }: { concept: Concept } = $props();

	/** So many fields of one value are named at once. */
	const FEW = 8;
	let { gdc, icdo, earlier, others } = $derived(mapsOf(concept));
	let related = $derived([...gdc, ...icdo].some(({ relation }) => relation === 'Related To'));
	// A code stands there once for each of its terms.
	let codes = $derived(new Set(icdo.map(({ code }) => code)).size);
	let sums = $derived([
		...(gdc.length ? [counted(gdc.length, 'GDC value', 'GDC values')] : []),
		...(codes ? [counted(codes, 'code of ICD-O-3.2', 'codes of ICD-O-3.2')] : [])
	]);
	let left = $derived([
		...(earlier ? [`${counted(earlier, 'entry', 'entries')} of the earlier ICD-O-3.1`] : []),
		...(others ? [`${counted(others, 'entry', 'entries')} of other terminologies`] : [])
	]);
</script>

{#snippet named(fields: string[])}
	{#each fields as field, at (field)}{at ? ', ' : ''}<code>{field}</code>{/each}
{/snippet}

{#if sums.length || left.length}
	<section aria-labelledby="mapped">
		<details>
			<summary><h2 id="mapped">Mapped codes{sums.length ? `: ${sums.join(', ')}` : ''}</h2></summary>
			{#if gdc.length}
				<h3>GDC</h3>
				<ul class="items">
					{#each gdc as { value, relation, fields } (`${relation} ${value}`)}
						<li>
							<strong>{value}</strong> <span class="quiet">{relation}</span>,
							{fields.length === 1 ? 'field' : 'fields'}
							{@render named(fields.slice(0, FEW))}
							{#if fields.length > FEW}
								<details>
									<summary>{fields.length - FEW} more fields</summary>
									{@render named(fields.slice(FEW))}
								</details>
							{/if}
						</li>
					{/each}
				</ul>
			{/if}
			{#if icdo.length}
				<h3>ICD-O-3.2</h3>
				<ul class="items">
					{#each icdo as { code, term, relation, termType }, at (at)}
						<li>
							<code>{code}</code> <strong>{term}</strong>
							<span class="quiet">{[relation, termType].filter(Boolean).join(', ')}</span>
						</li>
					{/each}
				</ul>
			{/if}
			<p class="quiet">
				As the release itself maps the concept.
				{#if related}“Related To” does not say that the code means the same as the concept.{/if}
				{#if left.length}Not shown: {left.join(' and ')}.{/if}
			</p>
		</details>
	</section>
{/if}
