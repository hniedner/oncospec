import { ProblemError } from './api.svelte';

/**
 * A part of a page beside the thing it shows: it came, or it did not and can be read again by itself. Only the thing
 * itself may fail its page.
 */
export class Part<T> {
	#value = $state.raw<T>();
	came = $state(false);
	reading = $state(false);
	readonly #read: () => Promise<T>;
	#pending: Promise<this> | undefined;

	private constructor(read: () => Promise<T>) {
		this.#read = read;
	}

	/** The part, once its first read is over. */
	static of<T>(read: () => Promise<T>): Promise<Part<T>> {
		return new Part(read).read();
	}

	/** What came; nothing while it has not, and where there is nothing of it. */
	get value(): T | undefined {
		return this.#value;
	}

	/** Reads it; a second call while one runs is that one. */
	read(): Promise<this> {
		this.#pending ??= this.#ask().finally(() => {
			this.#pending = undefined;
		});
		return this.#pending;
	}

	async #ask(): Promise<this> {
		this.reading = true;
		try {
			this.#value = await this.#read();
			this.came = true;
		} catch (error) {
			if (!(error instanceof ProblemError)) throw error;
		} finally {
			this.reading = false;
		}
		return this;
	}
}
