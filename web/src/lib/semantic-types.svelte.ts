import { SvelteMap, SvelteSet } from 'svelte/reactivity';
import type { components } from './api-types';
import { ProblemError } from './api.svelte';
import { semanticTypes } from './concept';

type BatchAnswer = components['schemas']['BatchAnswer'];

/** The most codes of one batch read (the contract's `maxItems`). */
const BATCH = 100;

/** The semantic types of concepts, read in batches. A code is asked for once, until "Try again". */
export class SemanticTypes {
	readonly held = new SvelteMap<string, readonly string[]>();
	readonly failed = new SvelteSet<string>();
	readonly #pending = new SvelteMap<string, Promise<void>>();
	readonly #read: (codes: string[]) => Promise<BatchAnswer>;
	readonly #wanted: () => boolean;

	constructor(read: (codes: string[]) => Promise<BatchAnswer>, wanted: () => boolean) {
		this.#read = read;
		this.#wanted = wanted;
	}

	has(codes: readonly string[]): boolean {
		return codes.every((code) => this.held.has(code));
	}

	/** Reads what is not yet held of `codes`; true when all are held now. */
	async read(codes: readonly string[]): Promise<boolean> {
		const missing = codes.filter((code) => !this.held.has(code) && !this.failed.has(code) && !this.#pending.has(code));
		if (missing.length) {
			const sending = this.#send(missing);
			for (const code of missing) this.#pending.set(code, sending);
		}
		await Promise.all(codes.flatMap((code) => this.#pending.get(code) ?? []));
		return this.has(codes);
	}

	/** Lets the codes whose read failed be asked again. */
	forgetFailures(): void {
		this.failed.clear();
	}

	async #send(codes: string[]): Promise<void> {
		for (let at = 0; at < codes.length && this.#wanted(); at += BATCH) {
			try {
				const { results } = await this.#read(codes.slice(at, at + BATCH));
				for (const result of results) {
					this.held.set(result.key, result.outcome === 'found' ? semanticTypes(result.concept) : []);
				}
			} catch (error) {
				if (!(error instanceof ProblemError)) throw error;
				for (const code of codes.slice(at)) this.failed.add(code);
				break;
			}
		}
		for (const code of codes) this.#pending.delete(code);
	}
}
