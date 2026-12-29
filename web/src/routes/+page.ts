import { error, redirect } from '@sveltejs/kit';
import { startPath } from '#lib/address.ts';
import { loadStart } from '#lib/start.ts';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, parent }) => {
	const { releases, away } = await parent();
	if (away) throw away as Error;
	const [release] = releases.filter(({ terminology }) => terminology === 'ncit'); // the current one, or the latest
	if (!release) error(404, 'No release of NCIt is loaded');
	if (!release.current) redirect(307, startPath(release));
	return loadStart(fetch, release);
};
