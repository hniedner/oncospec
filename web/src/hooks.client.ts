import type { HandleClientError } from '@sveltejs/kit/hooks';
import { ProblemError } from '#lib/api.svelte.ts';

/** What the error page is told of a failure: a service that is away, a problem it names, or a fault of the page. */
export const handleError: HandleClientError = ({ error, kind }) => {
	if (kind !== 'unknown') return; // an address that is no page, or a release that is not loaded: said by its own words
	if (error instanceof ProblemError) return { message: error.message, failure: error.passing ? 'away' : 'refused' };
	console.error(error);
	return { failure: 'fault' };
};
