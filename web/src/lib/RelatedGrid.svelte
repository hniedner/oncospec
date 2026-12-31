<script lang="ts">
	import type { components } from './api-types';
	import { NEARNESS, SHARING, type Choice, type Nearness, type Sharing } from './element';
	import { fieldsOf, NEARNESS_SAID, SHARING_SAID, type Field } from './related';

	interface Props {
		counts: components['schemas']['RelatedElementCounts'];
		choice: Choice;
		onchoice: (choice: Choice) => void;
	}
	let { counts, choice, onchoice }: Props = $props();

	const NEAR = Object.keys(NEARNESS) as Nearness[];
	const SHARED = Object.keys(SHARING) as Sharing[];
	let fields = $derived(fieldsOf(counts));
	const number = (count: number) => count.toLocaleString('en-US');
	const alike = ({ shared }: Field) => shared.same + shared.overlap + shared.some;
	const isChosen = (objectClass: Nearness, property: Nearness) =>
		choice.field?.objectClass === objectClass && choice.field.property === property;

	/** What a field says as a whole, for a screen reader. */
	const told = (field: Field, objectClass: Nearness, property: Nearness) =>
		`${number(field.count)} data ${field.count === 1 ? 'element' : 'elements'}: object class ${NEARNESS_SAID[objectClass]}, ` +
		`property ${NEARNESS_SAID[property]}` +
		(alike(field) ? `; ${number(alike(field))} of them alike in the value domain` : '');

	function choose(objectClass: Nearness, property: Nearness) {
		const { domain } = choice;
		onchoice({
			...(!isChosen(objectClass, property) && { field: { objectClass, property } }),
			...(domain && { domain })
		});
	}
	/** Gives a part of a bar its share of the width. */
	const share = (count: number) => (part: HTMLElement) => {
		part.style.flexGrow = String(count);
	};
	function choosePart(domain: Sharing) {
		const { field } = choice;
		onchoice({ ...(field && { field }), ...(choice.domain !== domain && { domain }) });
	}
</script>

<div class="grid">
	<table>
		<caption>How many are related, by object class and property</caption>
		<thead>
			<tr>
				<td></td>
				<th colspan="5" scope="colgroup">The property of the other element is</th>
			</tr>
			<tr>
				<th scope="col" class="corner">Its object class is</th>
				{#each NEAR as property (property)}<th scope="col">{NEARNESS_SAID[property]}</th>{/each}
			</tr>
		</thead>
		<tbody>
			{#each NEAR as objectClass (objectClass)}
				<tr>
					<th scope="row">{NEARNESS_SAID[objectClass]}</th>
					{#each NEAR as property (property)}
						{const field = $derived(fields.get(`${objectClass} ${property}`))}
						<td>
							{#if field}
								<button
									type="button"
									aria-pressed={isChosen(objectClass, property)}
									aria-label={told(field, objectClass, property)}
									onclick={() => {
										choose(objectClass, property);
									}}
								>
									<strong>{number(field.count)}</strong>
									<span class="bar">
										{#each SHARED.filter((name) => field.shared[name]) as name (name)}
											<span class="share {name}" {@attach share(field.shared[name])}></span>
										{/each}
									</span>
									<span class="alike">{alike(field) ? `${number(alike(field))} alike` : ''}</span>
								</button>
							{/if}
						</td>
					{/each}
				</tr>
			{/each}
		</tbody>
	</table>
	<p class="quiet" id="groups">The bar in each field, and the number under it: their value domains</p>
	<div class="row" role="group" aria-labelledby="groups">
		{#each SHARED as name (name)}
			<button
				type="button"
				class="group"
				aria-pressed={choice.domain === name}
				onclick={() => {
					choosePart(name);
				}}
			>
				<span class="share {name}"></span>
				{SHARING_SAID[name]}
			</button>
		{/each}
	</div>
</div>

<style>
	.grid {
		padding: 0.75rem;
		border: 1px solid var(--line);
		border-radius: 0.5rem;
		background: var(--surface);
		overflow-x: auto;
	}

	table {
		width: 100%;
		border-spacing: 0.25rem;
		table-layout: fixed;
	}

	caption {
		padding-bottom: 0.25rem;
		color: var(--quiet);
		font-size: 0.9rem;
		text-align: start;
	}

	th {
		font-size: 0.85rem;
		font-weight: 400;
		overflow-wrap: normal;
	}

	th[scope='row'] {
		text-align: start;
	}

	.corner,
	th[scope='colgroup'] {
		color: var(--quiet);
	}

	.corner {
		text-align: start;
		vertical-align: bottom;
	}

	tbody td {
		height: 4.25rem;
		padding: 0;
		border-radius: 0.3rem;
		background: var(--page);
	}

	tbody button {
		display: flex;
		flex-direction: column;
		gap: 0.15rem;
		justify-content: center;
		width: 100%;
		height: 100%;
		padding: 0.2rem 0.3rem;
		border-color: var(--edge);
		background: var(--surface);
		color: var(--text);
		line-height: 1.2;
	}

	button[aria-pressed='true'] {
		border-color: var(--accent);
		box-shadow: 0 0 0 2px var(--accent);
	}

	.alike {
		min-height: 1.2em;
		font-size: 0.75rem;
	}

	.bar {
		display: flex;
		height: 0.8rem;
		border: 1px solid var(--edge);
	}

	.share {
		flex: 0 1 0;
		min-width: 3px;
	}

	/* An edge between two parts, whatever their colours are. */
	.bar .share + .share {
		border-inline-start: 1px solid var(--edge);
	}

	.share.same {
		background: var(--accent);
	}

	.share.overlap {
		background: color-mix(in srgb, var(--accent) 60%, var(--surface));
	}

	.share.some {
		background: color-mix(in srgb, var(--accent) 25%, var(--surface));
	}

	.share.words {
		background: repeating-linear-gradient(45deg, var(--edge) 0 1px, var(--surface) 1px 4px);
	}

	.group {
		display: inline-flex;
		gap: 0.4rem;
		align-items: center;
		min-height: 2rem;
		padding: 0.1rem 0.5rem;
		border-color: var(--line);
		background: var(--surface);
		color: var(--text);
		font-size: 0.85rem;
	}

	.group .share {
		flex: none;
		width: 1rem;
		height: 1rem;
		border: 1px solid var(--edge);
	}

	/* In a narrow window the words stay whole. */
	@media (width < 600px) {
		.grid {
			padding: 0.4rem;
		}

		table {
			border-spacing: 0.1rem;
		}

		th {
			font-size: 0.72rem;
		}

		tbody button {
			padding-inline: 0.1rem;
		}
	}

	/* On the narrowest screens too: "narrower" beside "broader", and a number of four digits. */
	@media (width < 360px) {
		th {
			font-size: 0.65rem;
		}

		tbody strong {
			font-size: 0.85rem;
			white-space: nowrap;
		}
	}

	@media (forced-colors: active) {
		.share {
			forced-color-adjust: none;
		}

		button[aria-pressed='true']:not(:focus-visible) {
			outline: 2px solid Highlight;
		}
	}
</style>
