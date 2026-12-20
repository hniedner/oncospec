# pyright: reportAny=false, reportExplicitAny=false
"""The reference evaluation (`scripts/reference_queries.py`) gives the answers worked out by hand from the fixture.

It is the yardstick `tests/test_queries.py` and `scripts/check_d5.py` hold the store to, so it is held to the same
literal answers (`tests/queries_support.py`) that the store is; no database is needed. Refusals and the filters are
checked once here, since the store tests cannot show that the yardstick refuses alike.
"""

from typing import TYPE_CHECKING
from typing import Any

import pytest

from oncospec.queries import QueryError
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
