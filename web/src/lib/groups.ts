import type { components } from './api-types';
import {
	itemOf,
	primaryFirst,
	SHARING,
	type Component,
	type GroupChoice,
	type Parts,
	type Side,
	type StructuredConcept
} from './element';
import { COMPONENT_SAID, DOMAIN_SAID, enteredWithout, listOf } from './related';

type Schemas = components['schemas'];
export type Groups = Schemas['RelatedElementGroups'];
type Concept = Schemas['GroupConcept'];
type Left = Schemas['LeftOut'];

/** One group of the picture, or what stands in its middle or above a value domain. */
export interface Entry {
	place: 'middle' | 'above' | 'below' | 'left' | 'right' | 'around';
	name: string;
	/** How many related data elements are in it. */
	count?: number;
	note?: string;
	/** What a press filters the table by. */
	choice?: GroupChoice;
	/** The codes of the concepts whose pages it leads to. */
	leads?: string[];
}

export const COMPONENT_NAMED: Record<Component, string> = {
	'object-class': 'object class',
	property: 'property',
	'value-domain': 'value domain'
};
const number = (count: number) => count.toLocaleString('en-US');
const elements = (count: number) => `related data ${count === 1 ? 'element' : 'elements'}`;
const listed = new Intl.ListFormat('en');
/** Names the concepts of a picture: two of one name by their codes too, which stand first, as the end of a long name is cut. */
function namesOf(all: readonly Concept[]): (concept: Concept) => string {
	const codes = new Map<string | undefined, Set<string>>();
	for (const { code, name } of all) codes.set(name, (codes.get(name) ?? new Set()).add(code.trim()));
	return ({ code, name }) => {
		if (name === undefined) return code;
		return (codes.get(name)?.size ?? 0) > 1 ? `${code.trim()} ${name}` : name;
	};
}
/** Whether the release holds an element's concept, so that it has a page. */
const isHeld = ({ check }: StructuredConcept) => check !== undefined && check.stage !== 'absent';

const componentOf = (groups: Groups, by: 'object-class' | 'property') =>
	by === 'property' ? groups.property : groups.objectClass;
const partOf = (parts: Parts, by: 'object-class' | 'property') =>
	by === 'property' ? parts.property : parts.objectClass;

/** The groups that the read left out at a place, as one entry; none where it left out none. */
const andMore = (place: Entry['place'], left: Left, choice: GroupChoice): Entry[] =>
	left.groups ? [{ place, name: `and ${number(left.groups)} more`, count: left.elements, choice }] : [];

/** The groups of a component's picture, each place in the order of the read. */
export function entriesOf(groups: Groups, parts: Parts, by: Component): Entry[] {
	return by === 'value-domain' ? domainEntries(groups.valueDomain, parts) : conceptEntries(groups, parts, by);
}

function conceptEntries(groups: Groups, parts: Parts, by: 'object-class' | 'property'): Entry[] {
	const { sameConcepts, broader, narrower, samePrimary } = componentOf(groups, by);
	// An element may name one concept twice.
	const own = primaryFirst(partOf(parts, by)?.concepts).filter(
		({ code }, at, all) => all.findIndex((one) => one.code.trim() === code.trim()) === at
	);
	const [primary, ...others] = own;
	const nameOf = namesOf([
		...own,
		...[...broader.groups, ...narrower.groups].map(({ concept }) => concept),
		...samePrimary.groups.flatMap(({ concepts }) => concepts)
	]);
	const along = (place: 'above' | 'below', side: 'broader' | 'narrower', { groups, more }: typeof broader): Entry[] => [
		...groups.map(({ concept, count }) => ({
			place,
			name: nameOf(concept),
			count,
			choice: { by, primary: concept.code },
			leads: [concept.code]
		})),
		...andMore(place, more, { by, side })
	];
	const middle: Entry[] = primary
		? [
				{
					place: 'middle',
					name: nameOf(primary) + (others.length ? ` with ${listed.format(others.map(nameOf))}` : ''),
					leads: [primary, ...others].filter(isHeld).map(({ code }) => code.trim())
				}
			]
		: [];
	const same: Entry[] = sameConcepts
		? [{ place: 'left', name: 'Same concepts', count: sameConcepts, choice: { by, side: 'same' } }]
		: [];
	const beside: Entry[] = samePrimary.groups.map(({ concepts, count }) => {
		const differing = concepts.filter(({ code }) => code !== primary?.code.trim());
		const alone = differing.length === 0;
		return {
			place: 'right',
			name: alone ? `${concepts.map(nameOf).join()} alone` : `with ${listed.format(differing.map(nameOf))}`,
			count,
			choice: { by, concepts: concepts.map(({ code }) => code).join('|') },
			...(alone && { leads: primary && isHeld(primary) ? [primary.code.trim()] : [] })
		};
	});
	return [
		...middle,
		...along('above', 'broader', broader),
		...along('below', 'narrower', narrower),
		...same,
		...beside,
		...andMore('right', samePrimary.more, { by, side: 'same-primary' })
	];
}

function domainEntries(
	{ groups, more, sameValueDomain }: Schemas['DomainGroups'],
	{ valueDomain: own }: Parts
): Entry[] {
	const by = 'value-domain';
	const domains = [...(own ? [own] : []), ...groups.map(({ valueDomain }) => valueDomain)];
	/** Two of one name are told apart by id and version, which stand first, as the end of a long name is cut. */
	const named = (domain: Schemas['ItemReference']) => {
		const item = itemOf(domain);
		const { longName } = domain;
		if (longName === undefined) return item;
		return domains.filter((other) => other.longName === longName).length > 1 ? `${item} ${longName}` : longName;
	};
	const above = own?.conceptualDomain;
	return [
		...(own ? [{ place: 'middle' as const, name: named(own), note: listOf(own.valueCount) }] : []),
		...(above ? [{ place: 'above' as const, name: above.longName ?? itemOf(above) }] : []),
		...(sameValueDomain
			? [
					{
						place: 'around' as const,
						name: 'Same value domain',
						count: sameValueDomain,
						choice: { by, side: 'same-domain' as const } satisfies GroupChoice
					}
				]
			: []),
		...groups.map(({ valueDomain, word, meanings, count }) => ({
			place: 'around' as const,
			name: named(valueDomain),
			count,
			note: DOMAIN_SAID[word].words + (meanings ? `: ${number(meanings.common)} of ${number(meanings.together)}` : ''),
			choice: { by, in: itemOf(valueDomain) } satisfies GroupChoice
		})),
		...andMore('around', more, { by, side: 'domains' })
	];
}

export const headingOf = ({ total }: Groups, by: Component) =>
	`${number(total)} ${elements(total)}, grouped by ${COMPONENT_NAMED[by]}`;

/** How many of the related stand in a group, and what is with the others. */
export function remainderOf(groups: Groups, by: Component): string {
	const { total } = groups;
	const { otherwise } = by === 'value-domain' ? groups.valueDomain : componentOf(groups, by);
	if (!otherwise)
		return total === 1
			? 'The 1 related data element is in the groups shown here.'
			: `All ${number(total)} ${elements(total)} are in the groups shown here.`;
	const inside = total - otherwise;
	const stand = `${number(inside)} of the ${number(total)} ${elements(total)} ${inside === 1 ? 'is' : 'are'} in the groups shown here`;
	// A domain alike in its words can share a meaning or two: the read counts it here all the same.
	return by === 'value-domain'
		? `${stand}. For ${number(otherwise)}, the value domain is not related, or only alike in its words.`
		: `${stand}; ${number(otherwise)} ${otherwise === 1 ? 'has' : 'have'} an unrelated ${COMPONENT_NAMED[by]}.`;
}

/** How many related data elements have another value domain with something in common. */
const inDomains = ({ total, valueDomain: { sameValueDomain, otherwise } }: Groups) =>
	total - sameValueDomain - otherwise;

/** In the place of a picture where the element's own value domain has no values: how many others are alike. */
function freeEntrySaid(groups: Groups, domain: NonNullable<Parts['valueDomain']>): string {
	const { total, valueDomain } = groups;
	const counted: [number, string][] = [
		[valueDomain.sameValueDomain, 'the same value domain'],
		[inDomains(groups), 'another with the same kind of entry'],
		[valueDomain.otherwise, 'one that is not related']
	];
	const parts = counted
		.filter(([count]) => count)
		.map(([count, what]) => `${number(count)} ${count === 1 ? 'has' : 'have'} ${what}`);
	return `${noList(domain)}, so there is no picture. Of the ${number(total)} ${elements(total)}, ${listed.format(parts)}.`;
}

/** Why a value domain without values in the export has nothing to draw: what is entered instead. */
function noList(domain: NonNullable<Parts['valueDomain']>): string {
	const entered = enteredWithout(domain);
	if (entered === 'free entry') return 'The value domain is a free entry';
	if (entered === 'values kept elsewhere') return "The value domain's values are kept elsewhere";
	if (entered) return `The value domain's values are those of ${entered.replace('values of ', '')}`;
	return 'The value domain has no values in the export';
}

/** What can be pressed below that sentence; nothing where there is a picture, or nothing in common. */
export function freeEntries(groups: Groups, parts: Parts, by: Component): Entry[] {
	if (!isFreeEntry(parts, by)) return [];
	const sides: Entry[] = [
		{
			place: 'left',
			name: 'Same value domain',
			count: groups.valueDomain.sameValueDomain,
			choice: { by, side: 'same-domain' }
		},
		{ place: 'around', name: 'Same kind of entry', count: inDomains(groups), choice: { by, side: 'domains' } }
	];
	return sides.filter(({ count }) => count);
}

const isFreeEntry = ({ valueDomain }: Parts, by: Component) =>
	by === 'value-domain' && valueDomain !== undefined && valueDomain.type !== 'Enumerated' && !valueDomain.valueCount;

/** Why there is no picture; nothing where there is one. */
export function emptyOf(groups: Groups, parts: Parts, by: Component): string | undefined {
	if (isFreeEntry(parts, by) && parts.valueDomain) return freeEntrySaid(groups, parts.valueDomain);
	if (entriesOf(groups, parts, by).some(({ count }) => count)) return undefined;
	return by === 'value-domain'
		? 'No related data element has a value domain with something in common.'
		: `No related data element shares a concept of the ${COMPONENT_NAMED[by]}.`;
}

const PRESSED = ['by', 'primary', 'concepts', 'in', 'side'] as const;
export const sameChoice = (one: GroupChoice | undefined, other: GroupChoice | undefined) =>
	PRESSED.every((name) => one?.[name] === other?.[name]);

const WORDS: Record<Exclude<Side, 'same-domain' | 'domains'>, Schemas['ComponentWord']> = {
	same: 'same-concepts',
	'same-primary': 'same-primary-concept',
	narrower: 'narrower',
	broader: 'broader'
};
const DOMAINS: Record<'same-domain' | 'domains', readonly Schemas['DomainWord'][]> = {
	'same-domain': ['same-value-domain'],
	domains: ['same-meanings', ...SHARING.overlap, ...SHARING.some]
};
const isDomains = (side: Side): side is 'same-domain' | 'domains' => side in DOMAINS;

/** A side that is chosen whole, in words. */
function sideSaid(by: Component, side: Side): string {
	if (side === 'same-domain') return 'same value domain';
	if (side === 'domains') return 'value domain with something in common';
	return `${COMPONENT_NAMED[by]} ${COMPONENT_SAID[WORDS[side]].words}`;
}

const WAY: Partial<Record<Entry['place'], string>> = { above: ', broader', below: ', narrower' };
/** What is chosen, in words; by its code or id until the groups are there, or where none of them is meant. */
export function chosenSaid(groups: Groups | undefined, parts: Parts, choice: GroupChoice): string {
	const { by, side, primary, concepts, in: domain } = choice;
	if (side) return sideSaid(by, side);
	const entry =
		groups && entriesOf(groups, parts, by).find((one) => one.choice !== undefined && sameChoice(one.choice, choice));
	if (entry) return `${COMPONENT_NAMED[by]} ${entry.name}${WAY[entry.place] ?? ''}`;
	return `${COMPONENT_NAMED[by]} ${primary ?? concepts?.replaceAll('|', ', ') ?? domain ?? ''}`;
}

/** The filters of the API for a choice; none for a picture without a press. */
export function groupFilters({ by, side, primary, concepts, in: domain }: GroupChoice): string {
	const params = new URLSearchParams();
	if (side && isDomains(side)) params.set('valueDomain', DOMAINS[side].join(','));
	else if (side) params.set(by === 'property' ? 'property' : 'objectClass', WORDS[side]);
	const group = { primary, concepts, domain };
	for (const [name, value] of Object.entries(group)) {
		if (value === undefined) continue;
		params.set('component', by);
		params.set(name, value);
	}
	const written = params.toString();
	return written && `&${written}`;
}
