// The answers of B6 in the shape of spec/openapi.yaml, for the tests. Every name is invented.
import type { components } from './api-types';
import type { Role, Use, UseBelow } from './choice.svelte';

export const use = (id: number, roles: Role[], changed: Partial<Use> = {}): Use => ({
	id: String(id),
	version: '1',
	longName: `Widget ${String(id)}`,
	workflowStatus: 'RELEASED',
	registrationStatus: 'Qualified',
	roles,
	primaryRoles: [],
	...changed
});

const statusOf = ({ workflowStatus = 'none' }: Use) => workflowStatus;

/** A page of the data elements that use a concept; the counts are those of `all`. */
export function usesOf(all: Use[], listed = all, next: string | null = null): components['schemas']['ConceptUsesPage'] {
	const count = (role: Role) => all.filter(({ roles }) => roles.includes(role)).length;
	return {
		state: { registry: 'cadsr', version: '2026-07-01' },
		license: {
			stated: false,
			attribution: 'caDSR',
			lookedAt: 'https://example.invalid/',
			lookedOn: '2026-12-29'
		},
		notChecked: 'not asked',
		concept: { code: 'C9' },
		total: all.length,
		byRole: {
			'object class': count('object class'),
			property: count('property'),
			representation: count('representation'),
			'value meaning': count('value meaning')
		},
		byWorkflowStatus: [...new Set(all.map(statusOf))]
			.sort()
			.map((value) => ({ value, count: all.filter((one) => statusOf(one) === value).length })),
		otherwiseLabelled: 0,
		dataElements: listed,
		next,
		nextCursor: next && 'c'
	};
}

/** A use of a narrower concept, or of the one asked for where no name is given. */
export const match = (
	code: string,
	name: string | undefined,
	role: Role,
	value?: string
): UseBelow['uses'][number] => ({
	concept: { code, ...(name === undefined ? {} : { name }) },
	match: code === 'C9' ? 'exact' : 'narrower',
	role,
	item: { id: '7', version: '1' },
	...(value === undefined ? {} : { value })
});

/** A page of the data elements that use C9 or a concept below it. */
export const belowOf = (
	dataElements: UseBelow[],
	total = dataElements.length,
	next: string | null = null
): components['schemas']['UsagePage'] => {
	const { state, license } = usesOf([]);
	return {
		state,
		license,
		hierarchyOf: {
			terminology: 'ncit',
			version: '26.09d',
			license: { spdx: 'CC-BY-4.0', url: 'https://example.invalid/', attribution: 'NCIt', statedBy: 'a test' }
		},
		concept: { code: 'C9', check: { stage: 'active', name: 'Anatomy' } },
		includeDescendants: true,
		total,
		dataElements,
		next,
		nextCursor: next && 'c'
	};
};
