import AxeBuilder from '@axe-core/playwright';
import { expect, type APIRequestContext, type Locator, type Page, type Route } from '@playwright/test';

/** The address of a concept's page: the current release of tests/web_service.py, or the earlier one. */
export const at = (code: string, release = '99.02b') => `/ncit@${release}/concepts/${code}`;

/** The pattern of a text that holds all the words, in any order. */
export const holding = (...words: string[]) =>
	new RegExp(words.map((word) => `(?=[\\s\\S]*${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`).join(''));

export const heading = (page: Page) => page.getByRole('heading', { level: 1 });

export const region = (page: Page, name: string | RegExp) => page.getByRole('region', { name });

/** A word that stands by itself on the screen and outside the table, as a concept's status or semantic type does. */
export const word = (page: Page, text: string) =>
	page.getByRole('main').getByText(text, { exact: true }).and(page.locator(':not(table *)')).filter({ visible: true });

/** The one table of a concept's page: its parents and children. */
export const table = (page: Page) => page.getByRole('table');

/** The table's rows below the heads: the first group of rows is the heads'. */
export const bodyRows = (page: Page) => table(page).getByRole('rowgroup').nth(1).getByRole('row');

export const filterField = (page: Page) => page.getByRole('searchbox', { name: 'Filter by name or code' });

export const codeField = (page: Page) => page.getByRole('textbox', { name: 'Find a name or a code' });

export async function openCode(page: Page, code: string): Promise<void> {
	await expect(codeField(page)).toBeVisible();
	await codeField(page).fill(code);
	await page.getByRole('button', { name: 'Find', exact: true }).click();
}

/** The key that moves to the next control. On a Mac, WebKit's Tab passes over links; Option+Tab reaches every one. */
export const tabKey = (browserName: string) =>
	browserName === 'webkit' && process.platform === 'darwin' ? 'Alt+Tab' : 'Tab';

/** Moves the focus to the target with the Tab key alone. */
export async function tabTo(page: Page, browserName: string, target: Locator): Promise<void> {
	await expect(target).toBeVisible();
	const key = tabKey(browserName);
	for (let press = 0; press < 100; press += 1) {
		const reached = await target.evaluate((element) => {
			const control = element.closest('a, button, summary, input, select');
			return control !== null && control === document.activeElement;
		});
		if (reached) return;
		await page.keyboard.press(key);
	}
	await expect(target).toBeFocused();
}

/** Presses the arrows given until the graph's button over the current node has the name, as a user does who hears it. */
export async function arrowTo(page: Page, node: Locator, name: string, arrows: readonly string[]): Promise<void> {
	for (const arrow of arrows) {
		const before = await node.getAttribute('aria-label');
		if (before === name) return;
		await page.keyboard.press(arrow);
		await twoFrames(page);
	}
	await expect(node).toHaveAccessibleName(name);
}

/** The rows of the hierarchy's tree. */
export const treeRows = (page: Page) =>
	region(page, /^Hierarchy/)
		.getByRole('tree')
		.getByRole('treeitem');

/** The tree's row of a concept: its name first, then nothing but the tree's own words about it. */
export const treeRow = (page: Page, name: string) =>
	region(page, /^Hierarchy/)
		.getByRole('tree')
		.getByRole('treeitem', { name: rowName(name) });

const SAID =
	'(?:this concept|a top concept|chosen|Deprecated|Obsolete|Retired|Header, not for coding|Provisional|Pending Approval|[\\d,]+ child(?:ren)?|no children|Reading…)';

/** The accessible name of a concept's row in the tree. */
export const rowName = (name: string) => {
	const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
	return new RegExp(`^${escaped}(?:[\\s,.:;·()–-]*${SAID})*[\\s,.:;·()]*$`);
};

/** Tabs forward to the tree, which is one stop, and expects the focus on the row given. */
export async function tabToTreeRow(page: Page, browserName: string, target: Locator): Promise<void> {
	const tree = region(page, /^Hierarchy/).getByRole('tree');
	await expect(tree).toBeVisible();
	// On a Mac, WebKit's Tab passes over links, as Safari's does; Option+Tab reaches every control.
	const key = browserName === 'webkit' && process.platform === 'darwin' ? 'Alt+Tab' : 'Tab';
	const inside = () => tree.evaluate((element) => element.contains(document.activeElement));
	for (let press = 0; press < 100 && !(await inside()); press += 1) await page.keyboard.press(key);
	await expect(target).toBeFocused();
}

/** Replaces the browser's clipboard with a list, so that no test touches the machine's; call before the page opens. */
export async function fakeClipboard(page: Page, refuses = false): Promise<() => Promise<string[]>> {
	await page.addInitScript((refused) => {
		const written: string[] = [];
		const writeText = (text: string) => {
			written.push(text);
			return refused ? Promise.reject(new DOMException('refused', 'NotAllowedError')) : Promise.resolve();
		};
		Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
		Object.assign(window, { written });
	}, refuses);
	return () => page.evaluate(() => (window as unknown as { written: string[] }).written);
}

/** Two frames: what the page does with an answer it has received is on the screen. */
export async function twoFrames(page: Page): Promise<void> {
	await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
}

/** Holds the requests that match until `release`, which lets them and all later ones go and waits for their answers. */
export async function hold(page: Page, pattern: RegExp) {
	const waiting: Route[] = [];
	let open = false;
	await page.route(pattern, (route) => (open ? route.continue() : void waiting.push(route)));
	const release = async () => {
		open = true;
		await Promise.all(
			waiting.map(async (route) => {
				await route.continue();
				await (await route.request().response())?.finished();
			})
		);
	};
	return { waiting, release };
}

// Concepts the test service does not hold: hundreds of siblings, thousands of paths, 24 levels. They are answered in the
// browser, in the shapes of spec/openapi.yaml, in the current release of tests/web_service.py. Their codes are C9xxxx.

export interface Invented {
	code: string;
	name?: string;
	parents: string[];
	retired?: boolean;
}

export interface World {
	/** The concept whose page is opened. */
	code: string;
	concepts: Invented[];
	/** Its paths as the API gives them: each from the concept up, in the API's order. */
	paths: string[][];
}

const number = (code: string) => Number(code.slice(1));
const PAGE = 100;

function indexed({ concepts }: World) {
	const known = new Map(concepts.map((concept) => [concept.code, concept]));
	const below = new Map<string, string[]>();
	for (const { code, parents } of concepts) {
		for (const parent of parents) below.set(parent, [...(below.get(parent) ?? []), code]);
	}
	for (const codes of below.values()) codes.sort((a, b) => number(a) - number(b));
	const summary = (code: string) => {
		const { name, retired } = known.get(code) ?? {};
		return {
			code,
			...(name === undefined ? {} : { name }),
			...(retired ? { deprecated: true as const } : {}),
			stage: retired ? ('retired' as const) : ('active' as const),
			childCount: below.get(code)?.length ?? 0
		};
	};
	return { known, below, summary };
}

function pageOf<T>(all: T[], url: URL) {
	const from = Number(url.searchParams.get('cursor') ?? 0);
	const nextCursor = from + PAGE < all.length ? String(from + PAGE) : null;
	const next = nextCursor === null ? null : `${url.pathname}?cursor=${nextCursor}`;
	return { items: all.slice(from, from + PAGE), total: all.length, next, nextCursor };
}

/** A concept as the concept route gives it: JSON leaves out what is undefined here. */
const conceptOf = (held: Invented | undefined, code: string) => ({
	code,
	name: held?.name,
	deprecated: held?.retired ? true : undefined
});

function pathsAnswer(world: World, summary: (code: string) => object, code: string, url: URL) {
	const { items, ...paging } = pageOf(code === world.code ? world.paths : [[code]], url);
	const held = [...new Set(items.flat())].sort((a, b) => number(a) - number(b));
	return { code, paths: items.map((codes) => ({ codes })), concepts: held.map(summary), ...paging };
}

/** The body of one of the reads of an invented concept, or nothing for a read this world does not have. */
function answerOf(world: World, index: ReturnType<typeof indexed>, url: URL) {
	const [, , , , code = '', part = ''] = url.pathname.split('/');
	const { known, below, summary } = index;
	const related = (codes: string[]) => codes.map((one) => ({ ...summary(one), edges: ['stated'] }));
	if (part === '') return { concept: conceptOf(known.get(code), code) };
	if (part === 'paths') return pathsAnswer(world, summary, code, url);
	if (part !== 'children' && part !== 'parents') return undefined;
	const codes = part === 'children' ? below.get(code) : known.get(code)?.parents;
	const { items, ...paging } = pageOf(codes ?? [], url);
	return { code, [part]: related(items), ...paging };
}

/** Answers the reads of the invented concepts; the state and the licence are those of the service's own answers. */
export async function invent(page: Page, request: APIRequestContext, world: World): Promise<void> {
	const real = await request.get('/terminology/ncit@99.02b/concepts/C15');
	const { state, license } = (await real.json()) as { state: object; license: object };
	const index = indexed(world);
	await page.route(/\/terminology\/ncit@99\.02b\/concepts\/C9\d{4}([/?]|$)/, (route) => {
		const body = answerOf(world, index, new URL(route.request().url()));
		if (body) return route.fulfill({ json: { state, license, ...body } });
		const problem = { type: '/problems/history-not-published', title: 'Not published', status: 404 };
		return route.fulfill({ status: 404, contentType: 'application/problem+json', json: problem });
	});
}

const range = (count: number) => Array.from({ length: count }, (_, at) => at + 1);

/** "Target" with 2,061 paths: each runs through its own child of "Group", then through "Passage". */
export function manyPaths(): World {
	const ways = range(2061).map((at) => ({ code: `C${String(91000 + at)}`, name: `Route ${String(at)}` }));
	return {
		code: 'C90003',
		concepts: [
			{ code: 'C90000', name: 'Everything', parents: [] },
			{ code: 'C90001', name: 'Group', parents: ['C90000'] },
			{ code: 'C90002', name: 'Passage', parents: ways.map(({ code }) => code) },
			{ code: 'C90003', name: 'Target', parents: ['C90002'] },
			...ways.map((way) => ({ ...way, parents: ['C90001'] }))
		],
		paths: ways.map(({ code }) => ['C90003', 'C90002', code, 'C90001', 'C90000'])
	};
}

/** The name of the `at`th of Group's 1,235 children; the 150th is the concept of the page. */
export const kid = (at: number) => `Kid ${String(at).padStart(4, '0')}`;

export function manySiblings(): World {
	const kids = range(1235).map((at) => ({ code: `C${String(91000 + at)}`, name: kid(at), parents: ['C90001'] }));
	return {
		code: 'C91150',
		concepts: [
			{ code: 'C90000', name: 'Everything', parents: [] },
			{ code: 'C90001', name: 'Group', parents: ['C90000'] },
			...kids
		],
		paths: [['C91150', 'C90001', 'C90000']]
	};
}

export const deepName = (level: number) =>
	`Malignant Connective and Soft Tissue Neoplasm of Uncertain Behaviour, level ${String(level)}`;

/** One path of 24 levels; the concept of the page is the lowest. */
export function deep(): World {
	const concepts = range(24).map((level) => ({
		code: `C${String(90000 + level)}`,
		name: deepName(level),
		parents: level === 1 ? [] : [`C${String(90000 + level - 1)}`]
	}));
	return { code: 'C90024', concepts, paths: [concepts.map(({ code }) => code).reverse()] };
}

/** What the page breaks: errors, console errors and refusals of the policy, from its first byte on. */
export async function complaints(page: Page): Promise<string[]> {
	const found: string[] = [];
	page.on('pageerror', (error) => found.push(error.message));
	page.on('console', (message) => {
		if (message.type() === 'error') found.push(message.text());
	});
	await page.exposeFunction('refused', (directive: string) => found.push(`refused: ${directive}`));
	await page.addInitScript(() => {
		addEventListener('securitypolicyviolation', (event) => {
			(window as unknown as { refused: (directive: string) => void }).refused(event.violatedDirective);
		});
	});
	return found;
}

/** The lines of the names on the drawing as it stands: the package writes them on a canvas that it clears before. */
export async function writtenNames(page: Page): Promise<() => Promise<string[]>> {
	await page.addInitScript(() => {
		const written: string[] = [];
		const pen = CanvasRenderingContext2D.prototype;
		const watch = (name: 'fillText' | 'clearRect', heard: (given: unknown[]) => void) => {
			const act = Object.getOwnPropertyDescriptor(pen, name)?.value as (this: unknown, ...given: unknown[]) => void;
			Object.defineProperty(pen, name, {
				value(this: unknown, ...given: unknown[]) {
					heard(given);
					act.apply(this, given);
				}
			});
		};
		// Without the marks that keep a name's direction of reading
		watch('fillText', ([line]) => written.push(String(line).replace(/[\u2066-\u2069]/g, '')));
		watch('clearRect', () => (written.length = 0));
		Object.assign(window, { written });
	});
	return () => page.evaluate(() => (window as unknown as { written: string[] }).written);
}

/** What axe finds against WCAG 2.2 A and AA. */
export const findings = async (page: Page) => {
	const report = await new AxeBuilder({ page })
		.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
		.analyze();
	return report.violations;
};
