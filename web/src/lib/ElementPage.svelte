<script lang="ts">
	import type { Release } from './address';
	import type { Api } from './api.svelte';
	import { counted } from './concept';
	import CopyButtons from './CopyButtons.svelte';
	import { itemOf, questionsOf, type Choice, type DataElement, type Parts, type PartsRead } from './element';
	import ElementPart from './ElementPart.svelte';
	import PermissibleValues from './PermissibleValues.svelte';
	import { enteredWithout } from './related';
	import Requests from './Requests.svelte';

	interface Props {
		release: Release;
		element: DataElement;
		parts: PartsRead;
		exported: string;
		api: Api;
		asked: string[];
		address: string;
		choice: Choice;
		onchoice: (choice: Choice) => void;
	}
	let { release, element, parts: read, exported, api, asked, address, choice, onchoice }: Props = $props();

	let item = $derived(itemOf(element));
	let name = $derived(element.longName ?? item);
	let { workflowStatus, registrationStatus, context } = $derived(element);
	let questions = $derived(questionsOf(element));
	let parts: Parts = $derived({
		objectClass: read.objectClass.value?.objectClass,
		property: read.property.value?.property,
		valueDomain: read.valueDomain.value?.valueDomain
	});
	let { objectClass, property, valueDomain } = $derived(parts);

	const values = (domain: NonNullable<Parts['valueDomain']>) =>
		(domain.valueCount ? undefined : enteredWithout(domain)) ??
		counted(domain.valueCount, 'permissible value', 'permissible values');
	let entered = $derived(
		valueDomain &&
			[valueDomain.type, valueDomain.datatype, valueDomain.unitOfMeasure, values(valueDomain)]
				.filter(Boolean)
				.join(' · ')
	);

	// The table and the grid come after the element's own text, with their script and style.
	let related = $state(import('./RelatedSection.svelte'));
	let heading = $state<HTMLElement>();
	/** The reader's place while the button they press goes. */
	const settle = () => heading?.focus();
</script>

<svelte:head><title>{element.longName ? `${name} ${item}` : item} · OncoSpec</title></svelte:head>

<div class="row title">
	<h1 tabindex="-1">{name}</h1>
	{#if element.longName}<code>{item}</code>{/if}
	<CopyButtons named={element.longName ? `${item} ${name}` : item} {address} what="id" />
</div>
<p class="row">
	{#if workflowStatus}
		<span class={['tag', workflowStatus.startsWith('RETIRED') && 'retired']}>{workflowStatus}</span>
	{/if}
	{#if registrationStatus}<span class="tag">{registrationStatus}</span>{/if}
	{#if context?.name}<span class="tag">{context.name}</span>{/if}
	<span class="quiet">Data element of the caDSR export of {exported}</span>
</p>

{#if element.definition}<p class="text">{element.definition}</p>{/if}
{#each questions as question, at (at)}<p class="text"><span class="quiet">Question:</span> {question}</p>{/each}

<div class="parts">
	<ElementPart
		{release}
		title="Object class"
		read={read.objectClass}
		part={objectClass}
		concepts={objectClass?.concepts}
	/>
	<ElementPart {release} title="Property" read={read.property} part={property} concepts={property?.concepts} />
	<ElementPart
		{release}
		title="Value domain"
		read={read.valueDomain}
		part={valueDomain}
		concepts={valueDomain?.representation?.concepts}
	>
		<p class="quiet">{entered}</p>
	</ElementPart>
</div>

{#if element.valueDomain && valueDomain?.valueCount}
	<PermissibleValues {release} {item} {exported} domain={element.valueDomain} {api} />
{/if}

<section aria-labelledby="related">
	<h2 id="related" tabindex="-1" bind:this={heading}>Related data elements</h2>
	{#await related}
		<p class="quiet">Loading…</p>
	{:then { default: RelatedSection }}
		<RelatedSection
			{release}
			{item}
			{parts}
			came={{
				'object-class': read.objectClass.came,
				property: read.property.came,
				'value-domain': read.valueDomain.came
			}}
			{exported}
			inDomain={Boolean(element.valueDomain)}
			{api}
			{choice}
			{onchoice}
			{settle}
		/>
	{:catch}
		<p role="alert">This part of the page did not come.</p>
		<button
			type="button"
			class="plain"
			onclick={() => {
				settle();
				related = import('./RelatedSection.svelte');
			}}
		>
			Try again
		</button>
	{/await}
</section>
<Requests {asked} />
