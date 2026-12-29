import type { components } from '#lib/api-types.ts';
import { releasesOf, type Release } from '#lib/address.ts';
import { Api } from '#lib/api.svelte.ts';
import type { LayoutLoad } from './$types';

// The pages are files: nothing is rendered on a server, and the address is read in the browser.
export const ssr = false;

/**
 * The loaded releases, asked for at each move: the service may have another current one by then. Where the service does
 * not answer, that is for the page to say: its load throws `away`.
 */
export const load: LayoutLoad = async ({ depends, fetch, url }): Promise<{ releases: Release[]; away?: unknown }> => {
	depends(`page:${url.pathname}`); // reads the path, so that a new one runs this again; nothing invalidates it by name
	try {
		const states = await new Api(fetch).read<components['schemas']['StateList']>('/platform/states');
		return { releases: releasesOf(states) };
	} catch (away) {
		return { releases: [], away };
	}
};
