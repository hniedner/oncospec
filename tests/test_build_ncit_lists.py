# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `oncospec.ncit.build` with a release's own closed lists (#49): what `release.json` holds of the
datatype `Semantic_Type-enum` and of the semantic types the release writes that it does not list, and which lists are
refused. Every release is synthetic; the lists' order and the concepts outside them are also in test_build_ncit.py."""

import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest

from oncospec.states import BuildError
from tests.ncit_support import NS
from tests.ncit_support import build_document
from tests.ncit_support import closed_list
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass

if TYPE_CHECKING:
    from pathlib import Path

TYPES: Final = 'Semantic_Type-enum'
STATUSES: Final = 'Concept_Status-enum'
MAX: Final = 1000
"""The most values the contract's answers hold (`maxItems`)."""
P106: Final = declaration('owl:AnnotationProperty', 'P106', 'Semantic_Type')


def typed(number: int, *types: str) -> str:
    """The concept C`number` with these semantic types."""
    return klass(f'C{number}', *(f'<P106>{written}</P106>' for written in types))


def release(directory: Path, *body: str) -> dict[str, Any]:
    """The `release.json` of a release holding `body` after the declaration of P106."""
    state = build_document(directory, document(P106 + ''.join(body)))
    return json.loads((state / 'release.json').read_text(encoding='utf-8'))


def test_the_list_of_semantic_types_is_kept_as_written_apart_from_the_types_it_lacks(tmp_path: Path) -> None:
    """Given a list of three types out of alphabetical order, of which one is never used, and concepts that write two
    types it lacks, one of them twice, then release.json holds the list whole, in the release's order, and beside it
    each type it lacks once, in the order of their characters, never one in the other."""
    found = release(
        tmp_path,
        typed(3, 'Virus', 'Steroid'),
        closed_list(TYPES, 'Virus', 'Amino Acid, Peptide, or Protein', 'Gene &amp; Genome'),
        typed(1, 'Steroid'),
        typed(2, 'Lipid', 'Gene &amp; Genome'),
    )

    assert found['semanticTypes'] == ['Virus', 'Amino Acid, Peptide, or Protein', 'Gene & Genome']
    assert found['semanticTypesUnlisted'] == ['Lipid', 'Steroid']


def test_a_release_whose_types_are_all_listed_has_none_unlisted(tmp_path: Path) -> None:
    """Given a list that holds every type used, then nothing is outside it: an empty list, not an absent one."""
    found = release(tmp_path, closed_list(TYPES, 'Virus'), typed(1, 'Virus'))

    assert (found['semanticTypes'], found['semanticTypesUnlisted']) == (['Virus'], [])


def test_a_release_without_a_list_of_semantic_types_gets_none_made_from_its_concepts(tmp_path: Path) -> None:
    """Given concepts with semantic types and no `Semantic_Type-enum`, then both are null: no list is made up from
    what the concepts write, and nothing is called outside a list there is none of."""
    found = release(tmp_path, typed(1, 'Virus'))

    assert (found['semanticTypes'], found['semanticTypesUnlisted']) == (None, None)


def _many(count: int) -> list[str]:
    return [f'Type {number:05}' for number in range(count)]


def test_lists_of_the_most_values_are_built_whole(tmp_path: Path) -> None:
    """Given a list of 1,000 types and as many written that it lacks, then both are held whole."""
    outside = [f'Other {number:05}' for number in range(MAX)]

    found = release(tmp_path, closed_list(TYPES, *_many(MAX)), typed(1, *outside))

    assert (found['semanticTypes'], found['semanticTypesUnlisted']) == (_many(MAX), outside)


_NIL: Final = '<rdf:rest rdf:resource="http://www.w3.org/1999/02/22-rdf-syntax-ns#nil"/>'


def _declared(within: str) -> str:
    """The datatype of semantic types holding `within`."""
    return f'<rdfs:Datatype rdf:about="{NS}{TYPES}">{within}</rdfs:Datatype>'


REFUSED: Final[dict[str, tuple[str, tuple[str, ...]]]] = {
    'types listed twice': (closed_list(TYPES, 'Gene', 'Virus', 'Virus'), (TYPES, "'Virus'", 'twice')),
    'statuses listed twice': (
        closed_list(STATUSES, 'Retired_Concept', 'Retired_Concept'),
        (STATUSES, "'Retired_Concept'", 'twice'),
    ),
    'two lists of types': (closed_list(TYPES, 'Virus') + closed_list(TYPES, 'Gene'), (TYPES, 'declared twice')),
    'two lists of statuses': (
        closed_list(STATUSES, 'Retired_Concept') + closed_list(STATUSES, 'Header_Concept'),
        (STATUSES, 'declared twice'),
    ),
    'a value with an attribute': (
        closed_list(TYPES, 'Virus').replace('<rdf:first>', '<rdf:first rdf:datatype="http://example.org/t">'),
        (TYPES, 'datatype'),
    ),
    'a value that holds an element': (closed_list(TYPES, '<rdfs:label>Virus</rdfs:label>'), (TYPES, 'label')),
    'a datatype that says nothing': (_declared(''), (TYPES, 'equivalentClass')),
    'a datatype with a label alone': (_declared('<rdfs:label>Types</rdfs:label>'), (TYPES, 'equivalentClass')),
    'a list that goes on elsewhere': (
        closed_list(TYPES, 'Virus').replace(_NIL, '<rdf:rest rdf:resource="http://example.org/more"/>'),
        (TYPES, 'http://example.org/more'),
    ),
    'a list that goes on at an unnamed node': (
        closed_list(TYPES, 'Virus').replace(_NIL, '<rdf:rest rdf:nodeID="b"/>'),
        (TYPES, 'nodeID'),
    ),
    'a list that goes on here and elsewhere': (
        closed_list(TYPES, 'Virus', 'Gene').replace('<rdf:rest>', '<rdf:rest rdf:resource="http://example.org/more">'),
        (TYPES, 'resource'),
    ),
    'a list that does not end': (closed_list(TYPES, 'Virus').replace(_NIL, ''), (TYPES, 'rest')),
    'a value that is not there': (
        closed_list(TYPES, 'Virus').replace('<rdf:first>Virus</rdf:first>', ''),
        (TYPES, 'first'),
    ),
    'a value written as an attribute': (
        closed_list(TYPES, 'Virus', 'Gene').replace(
            '<rdf:Description><rdf:type', '<rdf:Description rdf:first="A"><rdf:type', 1
        ),
        (TYPES, 'first'),
    ),
    'all but what is listed': (
        closed_list(TYPES, 'Gene')
        .replace('<owl:oneOf>', '<owl:datatypeComplementOf><rdfs:Datatype><owl:oneOf>')
        .replace('</owl:oneOf>', '</owl:oneOf></rdfs:Datatype></owl:datatypeComplementOf>'),
        (TYPES, 'datatypeComplementOf'),
    ),
    'a long value listed twice': (closed_list(TYPES, 'V' * 5000, 'V' * 5000), (TYPES, 'twice', '(5000 characters)')),
    'too many types listed': (closed_list(TYPES, *_many(MAX + 1)), (TYPES, str(MAX))),
    'too many types unlisted': (closed_list(TYPES, 'Virus') + typed(1, *_many(MAX + 1)), (TYPES, str(MAX))),
}


def test_a_values_rest_may_stand_before_it(tmp_path: Path) -> None:
    """The order of a node's own parts says nothing in RDF: the list's order is that of its chain."""
    written = closed_list(TYPES, 'Virus', 'Gene')
    first = '<rdf:first>Virus</rdf:first>'
    end = '</rdf:Description></owl:oneOf>'

    found = release(tmp_path, written.replace(first, '').replace(end, first + end), typed(1, 'Virus'))

    assert found['semanticTypes'] == ['Virus', 'Gene']


@pytest.mark.parametrize(('body', 'words'), list(REFUSED.values()), ids=list(REFUSED))
def test_a_list_that_cannot_be_served_whole_and_as_written_is_refused(
    tmp_path: Path, body: str, words: tuple[str, ...]
) -> None:
    """Given a list with a value twice, a list declared twice (which is the release's is not stated), a value that is
    more than its text, more values than the contract's answer holds, or a datatype that states its values
    otherwise than as one list from its first to its end, then the build fails naming the list: never a part of it, or
    an empty one."""
    with pytest.raises(BuildError) as refused:
        _ = release(tmp_path, body)

    assert all(word in str(refused.value) for word in words), str(refused.value)
    assert not (tmp_path / 'state').exists()
