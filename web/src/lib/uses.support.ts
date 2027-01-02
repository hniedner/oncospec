// The answers of B6 in the shape of spec/openapi.yaml, for the tests. Every name is invented.
import type { components } from './api-types';
import type { Role, Use } from './uses.svelte';

export const use = (id: number, roles: Role[], changed: Partial<Use> = {}): Use => ({
	id: String(id),
	version: '1',
	longName: `Widget ${String(id)}`,
	workflowStatus: 'RELEASED',
	registrationStatus: 'Qualified',
	roles,
	...changed
});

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
		retiredArchived: all.filter(({ workflowStatus }) => workflowStatus === 'RETIRED ARCHIVED').length,
		byRole: {
			'object class': count('object class'),
			property: count('property'),
			representation: count('representation'),
			'value meaning': count('value meaning')
		},
		otherwiseLabelled: 0,
		dataElements: listed,
		next,
		nextCursor: next && 'c'
	};
}
