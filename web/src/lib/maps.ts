import type { Concept } from './concept';

/** A value of GDC that the release maps the concept to, with the fields of GDC that have it, each once. */
export interface FieldValue {
	value: string;
	relation: string;
	fields: string[];
}
/** A code of a terminology, with the term the release gives it. */
export interface MappedCode {
	code: string;
	term: string;
	relation: string;
	/** The kind of the term there, as the release writes it: `PT`, `SY`. */
	termType: string;
}
export interface Maps {
	gdc: FieldValue[];
	icdo: MappedCode[];
	/** What else the release maps the concept to: ICD-O-3 in version 3.1, and other terminologies. */
	earlier: number;
	others: number;
}

type Entry = NonNullable<Concept['properties']>[number];
/** One mapping as the release states it. An annotation has several where the same term is mapped more than once. */
const stated = ({ code, value, axioms = [] }: Entry) =>
	(code === 'P375' ? axioms : []).map((axiom) => {
		const of = (name: string) => axiom.find((qualifier) => qualifier.code === name)?.value ?? '';
		return {
			term: value,
			relation: of('P393'),
			termType: of('P394'),
			code: of('P395'),
			target: [of('P396'), of('P396') === 'ICDO3' ? of('P397') : ''].join(' ').trim()
		};
	});

/** The codes the release itself maps a concept to (`Maps_To`, P375), in its order (D47: GDC and ICD-O-3 3.2). */
export function mapsOf({ properties = [] }: Pick<Concept, 'properties'>): Maps {
	const all = properties.flatMap(stated);
	const to = (target: string) => all.filter((one) => one.target === target);
	const values = Map.groupBy(to('GDC'), ({ term, relation }) => JSON.stringify([term, relation]));
	const icdo = to('ICDO3 3.2').map(({ code, term, relation, termType }) => ({ code, term, relation, termType }));
	const earlier = to('ICDO3 3.1').length;
	return {
		gdc: [...values.values()].flatMap(([first, ...more]) =>
			first
				? [
						{
							value: first.term,
							relation: first.relation,
							fields: [...new Set([first, ...more].map(({ code }) => code))]
						}
					]
				: []
		),
		icdo,
		earlier,
		others: all.length - to('GDC').length - icdo.length - earlier
	};
}
