"""Cut a small NCIt fixture, verbatim, from a published NCIt OWL release file.

Usage: python scripts/cut_fixture.py <Thesaurus.owl> <codes.txt> <out.owl>

The fixture keeps the file's prolog, the `owl:Ontology` element, every annotation property with its axioms, the
`Concept_Status-enum` datatype, the top-level `rdf:Description` elements, and for each listed code its `owl:Class`
block and every `owl:Axiom` whose source is that class. It refuses a listed code that the file does not hold, and a
listed concept that carries licensed content (`licensed_findings`).
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def licensed_findings(owl: str) -> list[str]:
    raise NotImplementedError(len(owl))


def cut(source: Path, codes: Sequence[str], out: Path) -> None:
    raise NotImplementedError(source, codes, out)


def main(argv: Sequence[str] | None = None) -> int:
    raise NotImplementedError(argv)
