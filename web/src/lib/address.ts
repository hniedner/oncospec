import type { components } from './api-types';

type StateList = components['schemas']['StateList'];

/** A loaded release of a terminology, as an address names it. */
export interface Release {
	terminology: string;
	version: string;
	current: boolean;
	/** Whether the service searches it by meaning too. */
	meaning?: boolean;
}

/** The terminology releases among the loaded states: the current ones first, then the later version before the earlier. */
export function releasesOf({ states }: StateList): Release[] {
	return states
		.filter(({ kind }) => kind === 'terminology')
		.map(({ source, version, current, searches = [] }) => ({
			terminology: source,
			version,
			current,
			meaning: searches.includes('meaning')
		}))
		.sort((a, b) => Number(b.current) - Number(a.current) || b.version.localeCompare(a.version, 'en'));
}

/** The release the first part of an address names; `current` names the one that is current now. */
export function namedRelease(releases: Release[], part: string): Release | undefined {
	return releases.find(
		({ terminology, version, current }) =>
			part === `${terminology}@${version}` || (current && part === `${terminology}@current`)
	);
}

export const startPath = ({ terminology, version, current }: Release) => (current ? '/' : `/${terminology}@${version}`);

/** A concept's page, in the arrangement the reader is in, so that it goes along. */
export const conceptPath = ({ terminology, version }: Release, code: string, view: View = 'side') =>
	`/${terminology}@${version}/concepts/${code}${tableSearch({ view, filter: '', order: '', page: 1 })}`;

/** A data element's page; `item` is its public id and version, `2181650@1`. */
export const elementPath = ({ terminology, version }: Release, item: string) =>
	`/${terminology}@${version}/data-elements/${item}`;

export const isItem = (text: string) => /^[1-9][0-9]{0,9}@[0-9]{1,4}(\.[0-9]{1,4})?$/.test(text);

/** Whether two addresses search one release for one text, whatever their switches say. */
export const sameSearch = (one: URL, other: URL) =>
	one.pathname === other.pathname && searchedText(one) !== '' && searchedText(one) === searchedText(other);

/** The two switches of a search and its stages, as its address has them. */
export interface Switches {
	/** By words and by meaning, as long as the address does not say `off`; else by words alone. */
	meaning: boolean;
	/** The concepts around the best results too, once the address says `on`. */
	nearby: boolean;
	/** The last stage whose concepts are shown, each with those before it (D45). */
	upto: Stage;
}
export type Stage = components['schemas']['Stage'];
/** In the order a concept goes through them. */
export const STAGES: readonly Stage[] = ['active', 'deprecated', 'obsolete', 'retired'];
export const SWITCHES: Switches = { meaning: true, nearby: false, upto: 'active' };

/**
 * The page of a search for a text; the arrangement the reader is in goes along, for the concept they choose there, and
 * the switches stay as they are from one search to the next.
 */
export function searchPath(
	{ terminology, version }: Release,
	text: string,
	view: View = 'side',
	{ meaning, nearby, upto }: Switches = SWITCHES
): string {
	const params = new URLSearchParams({ q: text });
	if (view !== 'side') params.set('view', view);
	if (!meaning) params.set('meaning', 'off');
	if (nearby) params.set('nearby', 'on');
	if (upto !== 'active') params.set('upto', upto);
	return `/${terminology}@${version}/search?${params.toString()}`;
}

/** The text an address searches for, as it is searched: blanks at its ends fall away, and a tab or many are one. */
export function searchedText({
	pathname,
	searchParams
}: {
	pathname: string;
	searchParams: Pick<URLSearchParams, 'get'>;
}): string {
	return /^\/[^/]+\/search$/.test(pathname) ? spaced(searchParams.get('q') ?? '') : '';
}

/** How the switches stand in the address of a search. */
export const switchesOf = ({ searchParams }: { searchParams: Pick<URLSearchParams, 'get'> }): Switches => ({
	meaning: searchParams.get('meaning') !== 'off',
	nearby: searchParams.get('nearby') === 'on',
	upto: STAGES.find((stage) => stage === searchParams.get('upto')) ?? 'active'
});

/** The parameters of a search's address that the page follows; another value of a switch is not known. */
export const searchKnows = ({ searchParams }: { searchParams: Pick<URLSearchParams, 'get'> }): string[] => [
	'q',
	...(searchParams.get('meaning') === 'off' ? ['meaning'] : []),
	...(searchParams.get('nearby') === 'on' ? ['nearby'] : []),
	...(STAGES.slice(1).some((stage) => stage === searchParams.get('upto')) ? ['upto'] : [])
];

export const spaced = (text: string) => text.trim().replace(/\s+/g, ' ');

export const isCode = (text: string) => /^C[1-9][0-9]{0,8}$/.test(text);

export const NAMES: Record<string, string> = { ncit: 'NCIt' };

export const releaseName = ({ terminology, version }: Pick<Release, 'terminology' | 'version'>) =>
	`${NAMES[terminology] ?? terminology} ${version}`;

/** How a table's order is written in an address: a column's name, with `-` before it for descending. */
export type Order = '' | `${'' | '-'}${'relation' | 'name' | 'type' | 'children'}`;

/** How the table and the graph's pane are arranged (docs/CONCEPT-PAGE.md, Addresses). */
export const VIEWS = ['side', 'graph-table', 'table-graph', 'table', 'graph'] as const;
export type View = (typeof VIEWS)[number];

/** The relations a concept's page shows in place of its parents and children (docs/CONCEPT-PAGE.md, Addresses). */
export const GROUPS = ['roles', 'associations', 'others'] as const;
export type Group = (typeof GROUPS)[number];

/** What an address says about the table of a concept's page (docs/CONCEPT-PAGE.md, Addresses). */
export interface TableAddress {
	view: View;
	filter: string;
	order: Order;
	page: number;
	/** Nothing for the parents and children, to whose table the others belong. */
	group?: Group | undefined;
}

const ORDER = /^-?(relation|name|type|children)$/;

/** The parameters with a closed list of values. */
const LISTED = new Map<string, readonly string[]>([
	['view', VIEWS],
	['group', GROUPS]
]);

/** Takes one parameter into what was read, and says whether it is followed. */
function follow(read: TableAddress, name: string, value: string): boolean {
	if (LISTED.get(name)?.includes(value)) Object.assign(read, { [name]: value });
	else if (name === 'filter' && Array.from(value).length <= 200) read.filter = value;
	else if (name === 'order' && ORDER.test(value)) read.order = value as Order;
	else if (name === 'page' && /^[1-9]\d{0,5}$/.test(value)) read.page = Number(value);
	else return false;
	return true;
}

/** The table's part of an address, and the names of the parameters that are not followed. */
export function readTableAddress(params: Pick<URLSearchParams, 'get' | 'keys'>): TableAddress & { unknown: string[] } {
	const read: TableAddress = { view: 'side', filter: '', order: '', page: 1 };
	const unknown = [...new Set(params.keys())].filter((name) => !follow(read, name, params.get(name) ?? ''));
	return { ...read, unknown };
}

/** The names of an address's unknown parts, for the page. What is no short word is not quoted: it could say anything. */
export const partsTold = (names: readonly string[]) =>
	names.map((name) => (/^[\w-]{1,30}$/.test(name) ? name : '…')).join(', ');

/** The end of an address for the table: only what differs from the default. */
export function tableSearch({ view, filter, order, page, group }: TableAddress): string {
	const params = new URLSearchParams();
	if (group) params.set('group', group);
	if (view !== 'side') params.set('view', view);
	if (filter) params.set('filter', filter);
	if (order) params.set('order', order);
	if (page > 1) params.set('page', String(page));
	const written = params.toString();
	return written && `?${written}`;
}
