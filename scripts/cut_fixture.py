"""Cut a small NCIt fixture, verbatim, from a published NCIt OWL release file.

Usage: python scripts/cut_fixture.py <Thesaurus.owl> <codes.txt> <out.owl>

The fixture keeps the file's prolog and `owl:Ontology` element, every annotation and object property (so the fixture's
restrictions stay declared roles), the `Concept_Status-enum` datatype, the top-level `rdf:Description` elements whose
subject is not a concept, and for each listed code its `owl:Class` block; with each kept element go the `owl:Axiom`
blocks whose source it is. Everything else is left out. It refuses a listed code that the file does not hold as a class,
and a listed concept that carries licensed content (`licensed_findings`); then it writes nothing.

The release is read by its layout, as the OWL API writes it: every top-level element starts on a line indented by
four spaces and ends on a line `    </tag>` at the same indentation (nested elements are indented deeper).
"""

from pathlib import Path
import re
import sys
from typing import TYPE_CHECKING

from defusedxml import ElementTree

if TYPE_CHECKING:
    from collections.abc import Iterator
    from collections.abc import Sequence

NS = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
_OWL = '{http://www.w3.org/2002/07/owl#}'
_RDF = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
_THESAURUS = '{' + NS + '}'

# The licensed-content rule. The licence characterisations are cautious and from memory: ICD-O-3, MedDRA and SNOMED CT
# are licensed; ICD-10 (WHO) is copyrighted; LOINC has its own terms; WHO-sourced terms are treated as WHO's.
# A value is licensed when, stripped and case-folded, it starts with ICD followed by a digit, a hyphen or O (ICD-10,
# ICD9CM, ICD10CM, ICDO3; not ICDC, the Integrated Canine Data Commons, an open source), with MedDRA, SNOMED or LOINC,
# or is WHO.
_LICENSED = re.compile(r'(?:icd[-\do]|meddra|snomed|loinc).*|who', re.DOTALL)
# The properties and qualifiers that name a source or a code system, and what each one names. Every P334 value is a
# licensed code. P396 occurs only on Maps_To (P375) axioms in the release (31,807 of each, counted on 26.09d).
_RULES = {
    'P334': 'ICD-O-3 code',
    'P322': 'contributing source',
    'P396': 'Maps_To target terminology',
    'P384': 'term source',
    'P386': 'subsource name',
    'P378': 'definition source',
}

_START = re.compile(r'    <(?P<tag>[\w:]+)(?:\s+rdf:about="(?P<about>[^"]*)")?[^>]*?(?P<empty>/)?>$')
_SOURCE = re.compile(r'\s*<owl:annotatedSource rdf:resource="(?P<about>[^"]*)"/>$')
_CONCEPT = re.compile(r'C\d+')


def _licensed(tag: str, value: str) -> bool:
    return tag == 'P334' or _LICENSED.fullmatch(value.strip().casefold()) is not None


def licensed_findings(owl: str) -> list[str]:
    """One finding per piece of licensed content in an NCIt OWL document, naming the concept and the value."""
    findings: list[str] = []
    for element in ElementTree.fromstring(owl.encode('utf-8')):
        if element.tag == f'{_OWL}Class':
            subject = element.get(f'{_RDF}about', '')
        elif element.tag == f'{_OWL}Axiom':
            source = element.find(f'{_OWL}annotatedSource')
            subject = '' if source is None else source.get(f'{_RDF}resource', '')
        else:
            continue
        findings += [
            f'{subject.removeprefix(NS)}: {what} ({tag}) {value.text}'
            for tag, what in _RULES.items()
            for value in element.iter(f'{_THESAURUS}{tag}')
            if _licensed(tag, value.text or '')
        ]
    return findings


def _rest_of(tag: str, lines: Iterator[str]) -> list[str]:
    """The lines after a top-level start tag, up to and including its closing line `    </tag>`."""
    rest: list[str] = []
    for line in lines:
        rest.append(line)
        if line.rstrip('\n') == f'    </{tag}>':
            break
    return rest


def _blocks(lines: Iterator[str]) -> Iterator[tuple[str, str, list[str]]]:
    """Yield (tag, subject, lines) for each top-level element after the ontology; the subject of an axiom is its
    source. Lines between elements (comments, blank lines) and the closing `</rdf:RDF>` are skipped."""
    for line in lines:
        start = _START.match(line)
        if start is None:
            continue
        block = [line] if start['empty'] else [line, *_rest_of(start['tag'], lines)]
        subject = start['about'] or ''
        if start['tag'] == 'owl:Axiom':
            subject = _axiom_source(block)
        yield start['tag'], subject.removeprefix(NS), block


def _axiom_source(block: list[str]) -> str:
    """The source of an axiom block, which the OWL API writes on its second line; refused when it is not there."""
    matched = _SOURCE.match(block[1]) if len(block) > 1 else None
    if matched is None:
        raise ValueError(f'an owl:Axiom block whose second line is not its annotatedSource: {block[0].strip()}')
    return matched['about']


def _wanted(tag: str, subject: str, listed: set[str], kept: set[str]) -> bool:
    if tag == 'owl:Axiom':
        return subject in kept
    keep = (
        tag in {'owl:AnnotationProperty', 'owl:ObjectProperty'}
        or (tag == 'rdfs:Datatype' and subject == 'Concept_Status-enum')
        or (tag == 'rdf:Description' and _CONCEPT.fullmatch(subject) is None)
        or (tag == 'owl:Class' and subject in listed)
    )
    if keep:
        kept.add(subject)
    return keep


def cut(source: Path, codes: Sequence[str], out: Path) -> None:
    """Write the fixture for `codes`, cut verbatim from `source`; raise ValueError, writing nothing, if a code is
    missing or a listed concept carries licensed content."""
    listed = set(codes)
    kept: set[str] = set()
    with source.open(encoding='utf-8', newline='') as file:
        lines = iter(file)
        head: list[str] = []
        for line in lines:
            head.append(line)
            if line.rstrip('\n') == '    </owl:Ontology>':
                break
        body = [''.join(block) for tag, subject, block in _blocks(lines) if _wanted(tag, subject, listed, kept)]
    missing = sorted(listed - kept)
    if missing:
        raise ValueError(f'not a class in {source}: {", ".join(missing)}')
    text = ''.join(head) + ''.join(body) + '</rdf:RDF>\n'
    findings = licensed_findings(text)
    if findings:
        raise ValueError('licensed content in listed concepts: ' + '; '.join(findings))
    _ = out.write_text(text, encoding='utf-8', newline='')


def main(argv: Sequence[str]) -> int:
    """`cut_fixture.py <source> <codes.txt> <out>`: 0 on success, 1 with the reason on stderr."""
    source, codes, out = argv
    try:
        cut(Path(source), Path(codes).read_text(encoding='utf-8').split(), Path(out))
    except ValueError as error:
        _ = sys.stderr.write(f'{error}\n')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
