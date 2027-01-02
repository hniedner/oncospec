/** The shares in per cent at the start: of the height above the line, and of the width left of each pair's grip (D48). */
const START = { above: 40, upper: 50, lower: 50 } as const;
export type Edge = keyof typeof START;
type Shares = Partial<Record<Edge, number>>;

export const LOWEST = 25;
export const HIGHEST = 75;
const KEY = 'oncospec.divider';

/** What the browser holds. What is unreadable or impossible counts as not there, and so does a refused storage. */
function stored(): Shares {
	const shares: Shares = {};
	try {
		const held = JSON.parse(localStorage.getItem(KEY) ?? '{}') as Record<string, unknown> | null;
		for (const edge of Object.keys(START) as Edge[]) {
			const share = held?.[edge];
			if (typeof share === 'number' && share >= LOWEST && share <= HIGHEST) shares[edge] = Math.round(share);
		}
	} catch {
		// no JSON, or the browser refuses the storage
	}
	return shares;
}

/** How a concept's page is divided into its panes, for every concept alike. */
export class Divided {
	// Held here too, so that a browser that refuses the storage still keeps them while the page is open.
	#moved = $state.raw<Shares>(stored());

	share(edge: Edge): number {
		return this.#moved[edge] ?? START[edge];
	}

	move(edge: Edge, to: number): void {
		const share = Math.min(HIGHEST, Math.max(LOWEST, Math.round(to)));
		this.#moved = { ...this.#moved, [edge]: share };
		try {
			localStorage.setItem(KEY, JSON.stringify(this.#moved));
		} catch {
			// nothing is remembered
		}
	}

	/** A press without a drag: on to the next of three places, and after the last to the first. */
	step(edge: Edge): void {
		this.move(edge, [LOWEST, 50, HIGHEST].find((stop) => stop > this.share(edge)) ?? LOWEST);
	}

	reset(): void {
		this.#moved = {};
		try {
			localStorage.removeItem(KEY);
		} catch {
			// nothing was remembered
		}
	}
}
