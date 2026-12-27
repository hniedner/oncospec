import { error } from '@sveltejs/kit';
import { loadStart } from '#lib/start.ts';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, parent }) => {
	const { releases, away } = await parent();
	if (away) throw away as Error;
	const release = releases.find(({ terminology, current }) => terminology === 'ncit' && current);
	if (!release) error(404, 'No release of NCIt is loaded and current.');
	return loadStart(fetch, release);
};
