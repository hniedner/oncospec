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

export const conceptPath = ({ terminology, version }: Release, code: string) =>
	`/${terminology}@${version}/concepts/${code}`;

/** A data element's page; `item` is its public id and version, `2181650@1`. */
export const elementPath = ({ terminology, version }: Release, item: string) =>
	`/${terminology}@${version}/data-elements/${item}`;

export const isItem = (text: string) => /^[1-9][0-9]{0,9}@[0-9]{1,4}(\.[0-9]{1,4})?$/.test(text);

/** Whether two addresses search one release for one text, whatever their switches say. */
export const sameSearch = (one: URL, other: URL) =>
	one.pathname === other.pathname && searchedText(one) !== '' && searchedText(one) === searchedText(other);

/** The two switches of a search, its stages and its words, as its address has them. */
export interface Switches {
	/** By words and by meaning, as long as the address does not say `off`; else by words alone. */
	meaning: boolean;
	/** The concepts around the best results too, once the address says `on`. */
	nearby: boolean;
	/** The last stage whose concepts are shown, each with those before it (D45). */
	upto: Stage;
	/** Concepts with some of the words too; else, where the words are searched, those with all of them come alone. */
	some: boolean;
}
export type Stage = components['schemas']['Stage'];
/** In the order a concept goes through them. */
export const STAGES: readonly Stage[] = ['active', 'deprecated', 'obsolete', 'retired'];
export const SWITCHES: Switches = { meaning: true, nearby: false, upto: 'active', some: false };

/** The page of a search for a text; the switches stay as they are from one search to the next. */
export function searchPath(
	{ terminology, version }: Release,
	text: string,
	{ meaning, nearby, upto, some }: Switches = SWITCHES
): string {
	const params = new URLSearchParams({ q: text });
	if (!meaning) params.set('meaning', 'off');
	if (nearby) params.set('nearby', 'on');
	if (upto !== 'active') params.set('upto', upto);
	if (some) params.set('words', 'some');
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
	upto: STAGES.find((stage) => stage === searchParams.get('upto')) ?? 'active',
	some: searchParams.get('words') === 'some'
});

/** The parameters of a search's address that the page follows; another value of a switch is not known. */
export const searchKnows = ({ searchParams }: { searchParams: Pick<URLSearchParams, 'get'> }): string[] => [
	'q',
	...(hasOldView(searchParams) ? ['view'] : []),
	...(searchParams.get('meaning') === 'off' ? ['meaning'] : []),
	...(searchParams.get('nearby') === 'on' ? ['nearby'] : []),
	...(STAGES.slice(1).some((stage) => stage === searchParams.get('upto')) ? ['upto'] : []),
	...(searchParams.get('words') === 'some' ? ['words'] : [])
];

export const spaced = (text: string) => text.trim().replace(/\s+/g, ' ');

export const isCode = (text: string) => /^C[1-9][0-9]{0,8}$/.test(text);

export const NAMES: Record<string, string> = { ncit: 'NCIt' };

export const releaseName = ({ terminology, version }: Pick<Release, 'terminology' | 'version'>) =>
	`${NAMES[terminology] ?? terminology} ${version}`;

/** How a table's order is written in an address: a column's name, with `-` before it for descending. */
export type Order = '' | `${'' | '-'}${'relation' | 'name' | 'type' | 'children'}`;

const VIEWS = ['side', 'graph-table', 'table-graph', 'table', 'graph'];
/** Whether an address is of the time when a reader chose one of five arrangements (D48): its `view` is passed over. */
export const hasOldView = (params: Pick<URLSearchParams, 'get'>) => VIEWS.includes(params.get('view') ?? '');

/** What a concept's page shows in place of its parents and children (docs/CONCEPT-PAGE.md, Addresses). */
export const GROUPS = ['roles', 'associations', 'others', 'data-elements'] as const;
export type Group = (typeof GROUPS)[number];
/** The groups of relations that the release states. */
export type StatedGroup = Exclude<Group, 'data-elements'>;

/** What an address says about the table of a concept's page (docs/CONCEPT-PAGE.md, Addresses). */
export interface TableAddress {
	filter: string;
	order: Order;
	page: number;
	/** Nothing for the parents and children, to whose table the others belong. */
	group?: Group | undefined;
}

const ORDER = /^-?(relation|name|type|children)$/;

/** Takes one parameter into what was read, and says whether it is followed. */
function follow(read: TableAddress, name: string, value: string): boolean {
	if (name === 'group' && GROUPS.some((group) => group === value)) read.group = value as Group;
	else if (name === 'filter' && Array.from(value).length <= 200) read.filter = value;
	else if (name === 'order' && ORDER.test(value)) read.order = value as Order;
	else if (name === 'page' && /^[1-9]\d{0,5}$/.test(value)) read.page = Number(value);
	else return false;
	return true;
}

/** The table's part of an address, and the names of the parameters that are not followed. */
export function readTableAddress(params: Pick<URLSearchParams, 'get' | 'keys'>): TableAddress & { unknown: string[] } {
	const read: TableAddress = { filter: '', order: '', page: 1 };
	const unknown = [...new Set(params.keys())].filter(
		(name) => !follow(read, name, params.get(name) ?? '') && !(name === 'view' && hasOldView(params))
	);
	return { ...read, unknown };
}

/** The names of an address's unknown parts, for the page. What is no short word is not quoted: it could say anything. */
export const partsTold = (names: readonly string[]) =>
	names.map((name) => (/^[\w-]{1,30}$/.test(name) ? name : '…')).join(', ');

/** The end of an address for the table: only what differs from the default. */
export function tableSearch({ filter, order, page, group }: TableAddress): string {
	const params = new URLSearchParams();
	if (group) params.set('group', group);
	if (filter) params.set('filter', filter);
	if (order) params.set('order', order);
	if (page > 1) params.set('page', String(page));
	const written = params.toString();
	return written && `?${written}`;
}
