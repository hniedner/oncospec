import type { components } from './api-types';
import type { Release } from './address';
import { Api } from './api.svelte';

export async function loadStart(fetcher: typeof fetch, release: Release) {
	const api = new Api(fetcher);
	const answer = await api.read<components['schemas']['TopConceptList']>(
		`/terminology/${release.terminology}@${release.version}/top-concepts`
	);
	return { kind: 'start' as const, release, answer, attribution: answer.license.attribution, asked: api.asked };
}
