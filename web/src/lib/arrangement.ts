import type { View } from './address';

/** The context by which a concept's page tells its links the present arrangement. Elsewhere there is none. */
export const ARRANGEMENT = Symbol('arrangement');
export type Arrangement = () => View;
