/** The arrangements with both panes, and the first pane's share in per cent where the reader has not moved the divider. */
export const START = { side: 50, 'graph-table': 55, 'table-graph': 55 } as const;
export type Divided = keyof typeof START;

export const LOWEST = 30;
export const HIGHEST = 70;
const KEY = 'oncospec.divider';

export const clamp = (share: number) => Math.min(HIGHEST, Math.max(LOWEST, Math.round(share)));

/** A press without a drag: on to the next of these, and after the last to the first. */
export const stepped = (share: number) => [LOWEST, 50, HIGHEST].find((stop) => stop > share) ?? LOWEST;

/** What the browser holds. What is unreadable or impossible counts as not there, and so does a refused storage. */
export function storedShares(): Partial<Record<Divided, number>> {
	const shares: Partial<Record<Divided, number>> = {};
	try {
		const held = JSON.parse(localStorage.getItem(KEY) ?? '{}') as Record<string, unknown> | null;
		for (const view of Object.keys(START) as Divided[]) {
			const share = held?.[view];
			if (typeof share === 'number' && share >= LOWEST && share <= HIGHEST) shares[view] = Math.round(share);
		}
	} catch {
		// no JSON, or the browser refuses the storage
	}
	return shares;
}

export function storeShare(view: Divided, share: number): void {
	try {
		localStorage.setItem(KEY, JSON.stringify({ ...storedShares(), [view]: share }));
	} catch {
		// the browser refuses the storage: nothing is remembered
	}
}
