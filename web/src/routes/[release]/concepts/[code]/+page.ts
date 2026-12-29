import { error } from '@sveltejs/kit';
import { isCode } from '#lib/address.ts';
import { loadConcept } from '#lib/page.ts';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, parent }) => {
	if (!isCode(params.code)) error(404, 'No page at this address');
	const { release } = await parent();
	return loadConcept(fetch, release, params.code);
};
