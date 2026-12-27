import { loadStart } from '#lib/start.ts';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, parent }) => {
	const { release } = await parent();
	return loadStart(fetch, release);
};
