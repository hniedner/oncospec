import { error, redirect } from '@sveltejs/kit';
import { namedRelease } from '#lib/address.ts';
import type { LayoutLoad } from './$types';

/** The release the address names. `current` leads to the address with the release of today. */
export const load: LayoutLoad = async ({ params, parent, url }) => {
	const { releases, away } = await parent();
	if (away) throw away as Error;
	const release = namedRelease(releases, params.release);
	if (!release) error(404, 'No such release', { release: params.release });
	const part = `${release.terminology}@${release.version}`;
	if (params.release !== part) redirect(307, url.href.replace(`/${params.release}`, `/${part}`));
	return { release };
};
