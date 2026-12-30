/** The kinds of subject a role's label begins with in NCIt, the longer before the shorter that it begins with. */
const SUBJECTS =
	/^(?:EO_Disease|Disease|Gene_Product_Sequence_Variation|Gene_Product|Gene_Mutant|Gene|Allele|Chemical_Or_Drug|Anatomic_Structure|Biological_Process|Chemotherapy_Regimen|Regimen|Procedure|Cytogenetic_Abnormality|Molecular_Abnormality)_/;
const EXCLUDES = 'Excludes_';

interface Kind {
	code: string;
	type: 'role' | 'association';
	/** As the release spells it. */
	label?: string;
	mark: string;
}

/** A word of a capital and small letters is set small; any other, such as CTCAE, is a name and stays. */
const spoken = (label: string) =>
	label
		.split('_')
		.map((word) => (/^[A-Z][a-z]+$/.test(word) ? word.toLowerCase() : word))
		.join(' ');

/** A relation in words, from the release's own label. What a relation excludes never reads as if it held. */
export function relationWords({ code, type, label = code, mark }: Kind): {
	tag?: 'Excludes' | 'Absence' | 'Does not hold';
	words: string;
} {
	const rest = type === 'role' ? label.replace(SUBJECTS, '') : label;
	if (mark !== 'excluding') return { words: spoken(rest) };
	if (rest.startsWith(EXCLUDES)) return { tag: 'Excludes', words: spoken(rest.slice(EXCLUDES.length)) };
	return { tag: rest.startsWith('Absent_') ? 'Absence' : 'Does not hold', words: spoken(rest) };
}
