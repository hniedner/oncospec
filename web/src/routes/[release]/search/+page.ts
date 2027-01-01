import { redirect } from '@sveltejs/kit';
import { conceptPath, readTableAddress, searchedText, switchesOf } from '#lib/address.ts';
import { Api } from '#lib/api.svelte.ts';
import { codeOf, heldSearch, loadSearch } from '#lib/search.svelte.ts';
import { way } from '#lib/way.ts';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, parent, url }) => {
	const { release } = await parent();
	const text = searchedText(url);
	const { view } = readTableAddress(url.searchParams);
	const meaning = release.meaning === true && switchesOf(url).meaning;
	const held = way.back ? heldSearch(release, text, meaning) : undefined;
	const api = new Api(fetch);
	const code = held ? undefined : await codeOf(api, release, text);
	if (code) redirect(307, conceptPath(release, code, view));
	const search = held ?? (await loadSearch(api, release, text, meaning));
	return { kind: 'search' as const, release, text, view, search, attribution: search.found && search.attribution };
};
