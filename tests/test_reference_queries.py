# pyright: reportAny=false, reportExplicitAny=false
"""The reference evaluation (`scripts/reference_queries.py`) gives the answers worked out by hand from the fixture.

It is the yardstick `tests/test_queries.py` and `scripts/check_d5.py` hold the store to, so it is held to the same
literal answers (`tests/queries_support.py`) that the store is; no database is needed. Refusals and the filters are
checked once here, since the store tests cannot show that the yardstick refuses alike.
"""

import json
from typing import TYPE_CHECKING
from typing import Any

import pytest

from oncospec.queries import QueryError
from oncospec.queries import Related
from oncospec.queries import RelatedPage
from oncospec.queries import SearchKey
from scripts.reference_queries import Reference
from tests.queries_support import CASES
from tests.queries_support import COMPLETIONS
from tests.queries_support import EWING_SARC
from tests.queries_support import MALIGNANT
from tests.queries_support import SUBSET_SOURCES
from tests.queries_support import Case
from tests.queries_support import codes_of
from tests.store_support import build_state

if TYPE_CHECKING:
    from pathlib import Path

BIG = 1000


@pytest.fixture
def reference(tmp_path: Path) -> Reference:
    return Reference(build_state(tmp_path / 'state'))


@pytest.mark.parametrize('case', CASES, ids=lambda case: f'{case.match}-{case.text}')
def test_the_reference_search_returns_the_codes_worked_out_by_hand(reference: Reference, case: Case) -> None:
    page = reference.search(text=case.text, match=case.match, limit=BIG)
    assert codes_of(page.hits) == case.codes, case.why
    assert page.total == len(case.codes)


@pytest.mark.parametrize(('text', 'codes'), COMPLETIONS)
def test_the_reference_completion_returns_the_codes_worked_out_by_hand(
    reference: Reference, text: str, codes: list[str]
) -> None:
    assert codes_of(reference.complete(text, BIG)) == codes


def test_the_reference_names_the_best_row_and_pages_by_key(reference: Reference) -> None:
    page = reference.search(text='disease or disorder', match='exact', limit=BIG)
    assert [(h.code, h.name.kind, h.name.position) for h in page.hits if h.name] == [('C2991', 'P108', 2)]
    first = reference.search(text='ewing sarc', match='prefix', limit=4)
    assert (codes_of(first.hits), first.after) == (EWING_SARC[:4], SearchKey(3, 0, 4, 6621))
    last = reference.search(text='ewing sarc', match='prefix', limit=4, after=SearchKey(3, 0, 6, 27291))
    assert (codes_of(last.hits), last.after, last.total) == (EWING_SARC[8:], None, 9)


def test_the_reference_filters_by_status_property_and_value_set(reference: Reference) -> None:
    assert codes_of(reference.search(text=None, match='exact', status='Retired_Concept', limit=BIG).hits) == [
        'C13111',
        'C15368',
    ]
    assert (
        codes_of(reference.search(text=None, match='exact', prop='P363', value='Malignant', limit=BIG).hits)
        == MALIGNANT
    )
    assert codes_of(reference.search(text=None, match='exact', value_set='*', limit=BIG).hits) == SUBSET_SOURCES
    assert codes_of(reference.search(text=None, match='exact', value_set='C156952', limit=BIG).hits) == [
        'C3264',
        'C9292',
    ]


@pytest.mark.parametrize(
    'arguments',
    [
        {'status': 'Nope'},
        {'prop': 'P999', 'value': 'x'},
        {'prop': 'A8', 'value': 'x'},
        {'prop': 'P363'},
        {'value': 'x'},
        {'value_set': 'C116977'},
    ],
)
def test_the_reference_refuses_what_the_state_lacks(reference: Reference, arguments: dict[str, Any]) -> None:
    with pytest.raises(QueryError):
        _ = reference.search(text=None, match='exact', limit=BIG, **arguments)


def test_the_reference_descendants(reference: Reference) -> None:
    page = reference.descendants('C4835', limit=1)
    assert ([(d.code, d.depth) for d in page.descendants], page.after, page.total) == ([('C6621', 1)], (1, 'C6621'), 2)
    assert reference.descendants('C3810', limit=BIG).total == 0
    assert reference.descendants('C4835', max_depth=0, limit=BIG).total == 0
    with pytest.raises(QueryError):
        _ = reference.descendants('C3262', limit=BIG)


def _document(state_dir: Path, code: str) -> dict[str, Any]:
    """The concept's line in the state's `concepts.jsonl`, parsed."""
    with (state_dir / 'concepts.jsonl').open(encoding='utf-8') as lines:
        return next(concept for concept in map(json.loads, lines) if concept['code'] == code)


def test_the_reference_parents_are_ordered_by_code_number_with_their_documents(
    reference: Reference, tmp_path: Path
) -> None:
    state = tmp_path / 'state'
    # C4835's three defining parents are none of them in the fixture; C35871 sorts first by text, last by number.
    assert reference.parents('C4835', limit=BIG) == RelatedPage(
        3,
        [
            Related('C4817', ('defining',), None),
            Related('C9312', ('defining',), None),
            Related('C35871', ('defining',), None),
        ],
        None,
    )
    assert reference.parents('C3810', limit=BIG) == RelatedPage(
        2,
        [Related('C3263', ('defining',), _document(state, 'C3263')), Related('C27574', ('defining',), None)],
        None,
    )
    assert reference.parents('C36779', limit=BIG) == RelatedPage(
        2, [Related('C12917', ('stated',), None), Related('C36807', ('stated',), None)], None
    )


def test_the_reference_children_name_the_concepts_with_the_code_as_parent(reference: Reference, tmp_path: Path) -> None:
    state = tmp_path / 'state'
    assert reference.children('C4835', limit=BIG) == RelatedPage(
        2,
        [
            Related('C6621', ('defining',), _document(state, 'C6621')),
            Related('C6622', ('defining',), _document(state, 'C6622')),
        ],
        None,
    )
    assert reference.children('C3263', limit=BIG) == RelatedPage(
        1, [Related('C3810', ('defining',), _document(state, 'C3810'))], None
    )
    assert reference.children('C27291', limit=BIG) == RelatedPage(0, [], None)


def test_the_reference_pages_parents_after_a_code_by_number(reference: Reference) -> None:
    first = reference.parents('C4835', limit=2)
    assert ([r.code for r in first.related], first.after, first.total) == (['C4817', 'C9312'], 'C9312', 3)
    middle = reference.parents('C4835', after='C4817', limit=1)
    assert ([r.code for r in middle.related], middle.after) == (['C9312'], 'C9312')
    last = reference.parents('C4835', after='C9312', limit=2)
    assert ([r.code for r in last.related], last.after, last.total) == (['C35871'], None, 3)
    assert reference.parents('C4835', limit=3).after is None
    assert reference.parents('C4835', after='C35871', limit=2) == RelatedPage(3, [], None)


def test_the_reference_lists_a_pair_with_both_kinds_of_edge_once(tmp_path: Path) -> None:
    # Synthetic: C27291, whose equivalentClass intersection names C3264, is also made rdfs:subClassOf C3264.
    about = '<owl:Class rdf:about="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C27291">'
    stated = '<rdfs:subClassOf rdf:resource="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C3264"/>'
    state = build_state(tmp_path / 'state', replace=(about, f'{about}\n        {stated}'))
    reference = Reference(state)
    assert reference.parents('C27291', limit=BIG) == RelatedPage(
        1, [Related('C3264', ('stated', 'defining'), _document(state, 'C3264'))], None
    )
    assert reference.children('C3264', limit=BIG) == RelatedPage(
        1, [Related('C27291', ('stated', 'defining'), _document(state, 'C27291'))], None
    )


@pytest.mark.parametrize(
    ('relation', 'code', 'limit', 'named'),
    [
        ('parents', 'C3262', BIG, 'C3262'),
        ('children', 'C7135', BIG, 'C7135'),
        ('parents', 'C4835', 0, 'limit 0'),
        ('children', 'C4835', 0, 'limit 0'),
    ],
)
def test_the_reference_refuses_a_code_without_a_concept_and_an_empty_page_naming_it(
    reference: Reference, relation: str, code: str, limit: int, named: str
) -> None:
    query = reference.parents if relation == 'parents' else reference.children
    with pytest.raises(QueryError, match=named):
        _ = query(code, limit=limit)
