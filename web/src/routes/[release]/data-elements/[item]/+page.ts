import { error } from '@sveltejs/kit';
import { isItem } from '#lib/address.ts';
import { loadElement } from '#lib/element.ts';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, parent }) => {
	if (!isItem(params.item)) error(404, 'No page at this address');
	const { release } = await parent();
	return loadElement(fetch, release, params.item);
};
