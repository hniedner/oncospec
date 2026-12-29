import js from '@eslint/js';
import vitest from '@vitest/eslint-plugin';
import playwright from 'eslint-plugin-playwright';
import svelte from 'eslint-plugin-svelte';
import ts from 'typescript-eslint';

// No comment can switch a rule off.
const linterOptions = { noInlineConfig: true, reportUnusedDisableDirectives: /** @type {const} */ ('error') };

// What the policy refuses (docs/CONCEPT-PAGE.md, Safety), or what would put a release's text on the page as code:
// refused in the source too.
const bans = [
	['SvelteMustacheTag[kind="raw"]', '{@html}: write the value as text, {value}'],
	['SvelteStyleDirective', 'a style: directive: use a class'],
	['SvelteAttribute[key.name=/^style$/i]', 'a style attribute: use a class'],
	['SvelteShorthandAttribute[key.name=/^style$/i]', 'a style attribute: use a class'],
	[
		'SvelteDirective[kind="Binding"][key.name.name=/^(innerHTML|outerHTML)$/i]',
		'bind:innerHTML: write the value as text'
	],
	[
		'AssignmentExpression[left.property.name=/^(innerHTML|outerHTML|srcdoc|cssText)$/]',
		'innerHTML and its kin: set textContent'
	],
	['CallExpression[callee.property.name="insertAdjacentHTML"]', 'insertAdjacentHTML: set textContent']
].map(([selector, message]) => ({ selector, message }));

export default ts.config(
	{ ignores: ['.svelte-kit/', 'build/', 'coverage/', 'playwright-report/', 'test-results/', 'src/lib/api-types.ts'] },
	js.configs.recommended,
	{
		files: ['**/*.ts', '**/*.svelte'],
		extends: [ts.configs.strictTypeChecked, ts.configs.stylisticTypeChecked],
		languageOptions: { parserOptions: { projectService: true, extraFileExtensions: ['.svelte'] } },
		rules: {
			complexity: ['error', 10],
			'max-lines-per-function': ['error', { max: 60, skipBlankLines: true, skipComments: true }],
			'no-undef': 'off' // TypeScript checks names itself
		}
	},
	...svelte.configs.recommended,
	{
		files: ['**/*.svelte', '**/*.svelte.ts'],
		languageOptions: { parserOptions: { parser: ts.parser } },
		rules: {
			'svelte/comment-directive': 'off',
			// The pages stand at the root of their address, so a path needs no base; `address.ts` writes every one.
			'svelte/no-navigation-without-resolve': 'off',
			// `let` for what Svelte may write to, such as a component's properties; this rule knows them
			'prefer-const': 'off',
			'svelte/prefer-const': 'error'
		}
	},
	{ linterOptions, rules: { 'no-restricted-syntax': ['error', ...bans] } },
	{
		// A test that cannot fail, is skipped, or stops the others from running.
		files: ['src/**/*.test.ts'],
		plugins: { vitest },
		rules: {
			'vitest/expect-expect': 'error',
			'vitest/no-focused-tests': 'error',
			'vitest/no-disabled-tests': 'error',
			'vitest/valid-expect': 'error'
		}
	},
	{
		...playwright.configs['flat/recommended'],
		files: ['browser/**/*.ts'],
		rules: {
			...playwright.configs['flat/recommended'].rules,
			// Only to weigh a page: all it loads must have arrived. Elsewhere a test waits for what it expects.
			'playwright/no-networkidle': 'off'
		}
	}
);
