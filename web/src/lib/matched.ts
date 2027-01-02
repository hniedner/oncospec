import type { Role, UseBelow } from './choice.svelte';

type Found = UseBelow['uses'][number];

/** What a data element uses a concept as, in the page's words. */
export const ROLES: Record<Role, string> = {
	'object class': 'Object class',
	property: 'Property',
	representation: 'Representation',
	'value meaning': 'Value'
};

/** A concept that a data element uses, with what it is used as and the values that stand for it, each once. */
export interface Matched {
	concept: Found['concept'];
	exact: boolean;
	as: string[];
}

/** The concepts that matched in a data element, each once, in the answer's order. */
export function matchedIn({ uses }: UseBelow): Matched[] {
	const byCode = new Map<string, Matched>();
	for (const { concept, match, role, value } of uses) {
		const one = byCode.get(concept.code) ?? { concept, exact: match === 'exact', as: [] };
		const told = value === undefined ? ROLES[role] : `${ROLES[role]} “${value}”`;
		if (!one.as.includes(told)) one.as.push(told);
		byCode.set(concept.code, one);
	}
	return [...byCode.values()];
}
