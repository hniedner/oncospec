declare global {
	namespace App {
		interface Error {
			/** The first part of an address that names no loaded release. */
			release?: string;
			/** Why content could not be shown: the service is away, it refused, or the page has a fault. */
			failure?: 'away' | 'refused' | 'fault';
		}
	}
}

export {};
