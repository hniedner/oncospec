import { redirect } from '@sveltejs/kit';
import { conceptPath, readTableAddress, typedCode } from '#lib/address.ts';
import { knows, loadSearch } from '#lib/search.svelte.ts';
import type { PageLoad } from './$types';

/** What was typed is a code only where the release or its history knows it: "C1 Esterase Inhibitor" is a name. */
export const load: PageLoad = async ({ fetch, parent, url }) => {
	const { release } = await parent();
	const text = (url.searchParams.get('q') ?? '').trim();
	const { view } = readTableAddress(url.searchParams);
	const code = typedCode(text);
	if (code && (await knows(fetch, release, code))) redirect(307, conceptPath(release, code, view));
	const search = await loadSearch(fetch, release, text);
	return { kind: 'search' as const, release, text, view, search, attribution: search.found && search.attribution };
};
