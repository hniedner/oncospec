import type { components } from '#lib/api-types.ts';
import { releasesOf, type Release } from '#lib/address.ts';
import { Api } from '#lib/api.svelte.ts';
import type { LayoutLoad } from './$types';

// The pages are files: nothing is rendered on a server, and the address is read in the browser.
export const ssr = false;

/** The loaded releases. Where the service does not answer, that is for the page to say: its load throws `away`. */
export const load: LayoutLoad = async ({ fetch }): Promise<{ releases: Release[]; away?: unknown }> => {
	try {
		const states = await new Api(fetch).read<components['schemas']['StateList']>('/platform/states');
		return { releases: releasesOf(states) };
	} catch (away) {
		return { releases: [], away };
	}
};
