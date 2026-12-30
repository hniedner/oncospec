"""How the elements of an NCIt release file are read (`oncospec.ncit`): its namespaces, each top-level element whole,
the concept an IRI names, and the checks that an element holds only what is served.
"""

import re
from typing import TYPE_CHECKING

from oncospec import sources
from oncospec.sources import quoted
from oncospec.states import BuildError

if TYPE_CHECKING:
    from collections.abc import Iterator
    from typing import IO
    from xml.etree.ElementTree import Element

NS = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
OWL = '{http://www.w3.org/2002/07/owl#}'
RDF = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
RDFS = '{http://www.w3.org/2000/01/rdf-schema#}'
DC = '{http://purl.org/dc/elements/1.1/}'
OBO = '{http://www.geneontology.org/formats/oboInOwl#}'
THESAURUS = '{' + NS + '}'

ABOUT = f'{RDF}about'
RESOURCE = f'{RDF}resource'
DATATYPE = f'{RDF}datatype'
_CONCEPT = re.compile(r'C[1-9][0-9]*')  # A4 orders by length, then characters: the number, only without leading zeros
MAX_CODE_LENGTH = 10
"""The longest concept, role or association code a build accepts, so no A5 cursor passes the contract's maxLength."""


def top_level(handle: IO[bytes]) -> Iterator[Element]:
    """Each top-level element of the document, whole; the parsed tree is cleared behind it."""
    return _children_of_root(sources.events(handle))


def _children_of_root(events: Iterator[tuple[str, Element]]) -> Iterator[Element]:
    depth = 0
    root: Element | None = None
    for event, element in events:
        depth += 1 if event == 'start' else -1
        if root is None:
            if element.tag != f'{RDF}RDF':
                raise BuildError(f'the document root is {element.tag}, not rdf:RDF')
            root = element
        elif event == 'end' and depth == 1:
            yield element
            root.clear()


def concept_code(iri: str | None) -> str | None:
    """The code of a concept IRI (the namespace, C and digits without a leading zero), else None."""
    if iri is None or not iri.startswith(NS):
        return None
    code = iri.removeprefix(NS)
    if _CONCEPT.fullmatch(code) is None:
        return None
    if len(code) > MAX_CODE_LENGTH:
        raise BuildError(f'{quoted(code)}: a concept code longer than {MAX_CODE_LENGTH} characters')
    return code


def concept_ref(code: str, iri: str | None) -> str:
    referred = concept_code(iri)
    if referred is None:
        raise BuildError(f'{code}: a class expression or link to {quoted(iri or "")}, which is not a concept IRI')
    return referred


def no_content(code: str, element: Element) -> None:
    """An element that names its resource only: no element and no text inside."""
    if len(element) or (element.text or '').strip():
        raise BuildError(f'{code}: {element.tag} holds content (an element or text); it names its resource only')


def text_of(code: str, element: Element) -> str:
    """The text of a served element, which holds no element of its own."""
    if len(element):
        raise BuildError(f'{code}: {element.tag} holds the element {element[0].tag}; only text is served')
    return element.text or ''


def no_text(code: str, element: Element) -> None:
    """A class or an axiom holds elements only: text between them would be dropped."""
    if any((text or '').strip() for text in [element.text, *(child.tail for child in element)]):
        raise BuildError(f'{code}: text between the elements of {element.tag}')


def expect_attributes(code: str, child: Element, allowed: frozenset[str]) -> None:
    unexpected = sorted(set(child.attrib) - allowed)
    if unexpected:
        raise BuildError(f'{code}: unexpected attribute {", ".join(unexpected)} on {child.tag}')
