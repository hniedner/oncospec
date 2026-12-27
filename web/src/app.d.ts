declare global {
	namespace App {
		interface Error {
			/** The first part of an address that names no loaded release. */
			release?: string;
		}
	}
}

export {};
