import { expect, type Locator, type Page } from '@playwright/test';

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

export const codeField = (page: Page) => page.getByRole('textbox', { name: 'Open a code' });

export async function openCode(page: Page, code: string): Promise<void> {
	await expect(codeField(page)).toBeVisible();
	await codeField(page).fill(code);
	await page.getByRole('button', { name: 'Open', exact: true }).click();
}

/** Moves the focus to the target with the Tab key alone. */
export async function tabTo(page: Page, browserName: string, target: Locator): Promise<void> {
	await expect(target).toBeVisible();
	// On a Mac, WebKit's Tab passes over links, as Safari's does; Option+Tab reaches every control.
	const key = browserName === 'webkit' && process.platform === 'darwin' ? 'Alt+Tab' : 'Tab';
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
