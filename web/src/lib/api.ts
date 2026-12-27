import type { components } from './api-types';

type Problem = components['schemas']['Problem'];

/** An answer of the API that is no content: its problem's type, or none where something else answered. */
export class ProblemError extends Error {
	readonly type: string | undefined;

	constructor(message: string, type?: string) {
		super(message);
		this.name = 'ProblemError';
		this.type = type;
	}
}

/** Reads the public API and remembers what was asked, for "Show the API requests". */
export class Api {
	readonly asked: string[] = [];
	readonly #fetch: typeof fetch;

	constructor(fetcher: typeof fetch) {
		this.#fetch = fetcher;
	}

	async read<T>(path: string): Promise<T> {
		this.asked.push(path);
		let answer: Response;
		try {
			answer = await this.#fetch(path);
		} catch (error) {
			throw new ProblemError(`${path}: no answer (${String(error)})`);
		}
		if (answer.ok) return (await answer.json()) as T;
		const problem = (await answer.json().catch(() => ({}))) as Partial<Problem>;
		throw new ProblemError(problem.detail ?? `${path}: HTTP ${String(answer.status)}`, problem.type);
	}
}

/** What `reading` gives, or nothing where the API answers with a problem of the type `type`. */
export async function unless<T>(type: string, reading: Promise<T>): Promise<T | undefined> {
	try {
		return await reading;
	} catch (error) {
		if (error instanceof ProblemError && error.type === type) return undefined;
		throw error;
	}
}
