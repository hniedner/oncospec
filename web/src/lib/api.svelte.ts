import type { components } from './api-types';

type Problem = components['schemas']['Problem'];

/** No content: the API's problem by its type, or no type where something else answered, or nothing. */
export class ProblemError extends Error {
	readonly type: string | undefined;
	/** The version of the state the problem names, where it names one. */
	readonly version: string | undefined;

	constructor(message: string, type?: string, version?: string) {
		super(message);
		this.name = 'ProblemError';
		this.type = type;
		this.version = version;
	}

	/** The service, its store or its search is away and may be back in a moment. */
	get passing(): boolean {
		return this.type === undefined || /^\/problems\/(store|search)-unavailable$/.test(this.type);
	}
}

/** Reads the public API and remembers what was asked, for "Show the API requests". */
export class Api {
	readonly asked = $state<string[]>([]);
	readonly #fetch: typeof fetch;

	constructor(fetcher: typeof fetch) {
		this.#fetch = fetcher;
	}

	async read<T>(path: string): Promise<T> {
		this.asked.push(path);
		return this.#answer(path);
	}

	async #answer<T>(path: string): Promise<T> {
		let answer: Response;
		try {
			answer = await this.#fetch(path);
			if (answer.ok) return (await answer.json()) as T;
		} catch (error) {
			throw new ProblemError(`${path}: no answer (${String(error)})`); // or one cut off on its way
		}
		const problem = (await answer.json().catch(() => ({}))) as Partial<Problem>;
		throw new ProblemError(
			problem.detail ?? `${path}: HTTP ${String(answer.status)}`,
			problem.type,
			problem.state?.version
		);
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
