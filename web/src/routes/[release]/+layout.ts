import { error, redirect } from '@sveltejs/kit';
import { namedRelease } from '#lib/address.ts';
import type { LayoutLoad } from './$types';

/** The release the address names. `current`, or an encoded `@`, leads to the plain address with the release. */
export const load: LayoutLoad = async ({ params, parent, url }) => {
	const { releases, away } = await parent();
	if (away) throw away as Error;
	const release = namedRelease(releases, params.release);
	if (!release) error(404, 'No such release', { release: params.release });
	const part = `/${release.terminology}@${release.version}`;
	const [, first = '', ...rest] = url.pathname.split('/');
	if (`/${first}` !== part) redirect(307, [part, ...rest].join('/') + url.search);
	return { release };
};
