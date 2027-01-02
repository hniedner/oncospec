import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { svelteTesting } from '@testing-library/svelte/vite';
import { defineConfig } from 'vitest/config';

// The policy (docs/CONCEPT-PAGE.md, Safety). SvelteKit adds the hash of its shell's own script and writes the policy into
// the shell; `oncospec serve --pages` sends it as a header, with frame-ancestors, which counts only there.
const policy = {
	'default-src': ['self'],
	'script-src': ['self'],
	'style-src': ['self'],
	// The style of SvelteKit's route announcer, and no other (SvelteDT's docs/accessibility.md has the recipe).
	'style-src-attr': ['unsafe-hashes', 'sha256-S8qMpvofolR8Mpjy4kQvEm7m1q8clzU4dfDH0AmvZjo='],
	'object-src': ['none'],
	'base-uri': ['none']
} as const;

export default defineConfig({
	plugins: [
		sveltekit({
			// One shell for every address: the server answers it, the page reads the address (docs/CONCEPT-PAGE.md, Addresses).
			adapter: adapter({ fallback: 'index.html' }),
			compilerOptions: { runes: true },
			csp: { mode: 'hash', directives: structuredClone(policy) as never }
		}),
		svelteTesting()
	],
	// What three pages or more share of our own code and of SvelteKit's helpers is one file: many small ones weigh 3 kB more,
	// compressed (docs/CONCEPT-PAGE.md, Limits). No more of SvelteKit: `$app/env` and its like read what the shell hands over
	// as they load, and in this file they load before that. Then every unknown address loads itself again without an end.
	// The folders are SvelteKit's own: should a new version move them, the weight test shows about 1 kB more.
	build: {
		rolldownOptions: {
			output: {
				codeSplitting: {
					groups: [{ name: 'shared', test: /\/src\/lib\/|\/kit\/src\/(utils|exports)\//, minShareCount: 3 }]
				}
			}
		}
	},
	test: {
		environment: 'jsdom',
		setupFiles: ['./test-setup.ts'],
		include: ['src/**/*.test.ts'],
		coverage: {
			include: ['src/**/*.{ts,svelte}'],
			exclude: ['src/**/*.test.ts', 'src/lib/api-types.ts'],
			thresholds: {
				'**/*.ts': { lines: 95, branches: 95, functions: 95, statements: 95 },
				// No figure for branches: Svelte's compiler adds some that no input reaches, such as a fallback for each text.
				'**/*.svelte': { lines: 95, functions: 95, statements: 95 }
			}
		}
	}
});
