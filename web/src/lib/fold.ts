/** Whether the hierarchy on a concept's page is folded: the browser keeps the reader's choice. */
const KEY = 'oncospec.hierarchy';
const FOLDED = 'folded';

/** Anything but the choice itself counts as none, and so does a refused storage. */
export function storedFold(): boolean {
	try {
		return localStorage.getItem(KEY) === FOLDED;
	} catch {
		return false;
	}
}

export function storeFold(folded: boolean): void {
	try {
		localStorage.setItem(KEY, folded ? FOLDED : 'open');
	} catch {
		// the browser refuses the storage: nothing is remembered
	}
}
