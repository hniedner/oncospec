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

	/** The batch read of concepts by their codes; among what was asked it is a text with the first codes. */
	async readBatch<T>(path: string, codes: string[]): Promise<T> {
		const more = codes.length - 3;
		const told = codes.slice(0, 3).join(', ') + (more > 0 ? ` and ${String(more)} more` : '');
		this.asked.push(`POST ${path} (codes ${told})`);
		const headers = { 'Content-Type': 'application/json' };
		return this.#answer(path, { method: 'POST', headers, body: JSON.stringify({ codes }) });
	}

	async #answer<T>(path: string, request?: RequestInit): Promise<T> {
		let answer: Response;
		try {
			answer = await this.#fetch(path, request);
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
