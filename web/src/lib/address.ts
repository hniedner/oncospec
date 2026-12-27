import type { components } from './api-types';

type StateList = components['schemas']['StateList'];

/** A loaded release of a terminology, as an address names it. */
export interface Release {
	terminology: string;
	version: string;
	current: boolean;
}

/** The terminology releases among the loaded states: the current ones first, then the later version before the earlier. */
export function releasesOf({ states }: StateList): Release[] {
	return states
		.filter(({ kind }) => kind === 'terminology')
		.map(({ source, version, current }) => ({ terminology: source, version, current }))
		.sort((a, b) => Number(b.current) - Number(a.current) || b.version.localeCompare(a.version, 'en'));
}

/** The release the first part of an address names; `current` names the one that is current now. */
export function namedRelease(releases: Release[], part: string): Release | undefined {
	return releases.find(
		({ terminology, version, current }) =>
			part === `${terminology}@${version}` || (current && part === `${terminology}@current`)
	);
}

export const startPath = ({ terminology, version, current }: Release) => (current ? '/' : `/${terminology}@${version}`);

export const conceptPath = ({ terminology, version }: Release, code: string) =>
	`/${terminology}@${version}/concepts/${code}`;

export const isCode = (text: string) => /^C[1-9][0-9]{0,8}$/.test(text);

/** What was typed as a code, or nothing if it is none. */
export function typedCode(text: string): string | undefined {
	const code = text.trim().toUpperCase();
	return isCode(code) ? code : undefined;
}

export const NAMES: Record<string, string> = { ncit: 'NCIt' };

export const releaseName = ({ terminology, version }: Pick<Release, 'terminology' | 'version'>) =>
	`${NAMES[terminology] ?? terminology} ${version}`;
