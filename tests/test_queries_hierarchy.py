"""Behaviour of the read store's `parents` and `children` (A4, #35): each related concept once with its edges, ordered
by code number, paged by keyset.

The expected lists are literal: on the committed fixture read off its OWL, on the synthetic hierarchy worked out from
its description (`tests/hierarchy_support.py`). The refusals every query shares (a limit below one, another table
layout) are in test_queries.py.
"""

from typing import TYPE_CHECKING
from typing import Final

import pytest

from oncospec import queries
from tests.hierarchy_support import ABSENT
from tests.hierarchy_support import BOTH
from tests.hierarchy_support import CHILDREN
from tests.hierarchy_support import FEW
from tests.hierarchy_support import FEW_PARENTS
from tests.hierarchy_support import HUNDRED
from tests.hierarchy_support import TOP
from tests.hierarchy_support import child_edges
from tests.hierarchy_support import load_hierarchy
from tests.service_support import load_fixture_state
from tests.service_support import stored_documents

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from pathlib import Path

    import asyncpg

    from oncospec.queries import RelatedPage
    from oncospec.store import State
    from tests.store_support import Database

    type Ask = Callable[..., RelatedPage]

BIG: Final = 1000

FIXTURE_LISTS: Final[dict[str, tuple[str, str, list[tuple[str, str]]]]] = {
    'parents by number, not as text': ('parents', 'C4835', [('C4817', 'd'), ('C9312', 'd'), ('C35871', 'd')]),
    'parents with and without a concept': ('parents', 'C3810', [('C3263', 'd'), ('C27574', 'd')]),
    'stated parents': ('parents', 'C36779', [('C12917', 's'), ('C36807', 's')]),
    'defined children': ('children', 'C4835', [('C6621', 'd'), ('C6622', 'd')]),
    'one child': ('children', 'C3263', [('C3810', 'd')]),
    'a leaf': ('children', 'C3810', []),
}
"""Each list of the fixture asked for, with each item's code and its one edge (`s` stated, `d` defining)."""
EDGE: Final = {'s': ('stated',), 'd': ('defining',)}


def ask(database: Database, state: State, route: str) -> Ask:
    """`queries.parents` or `queries.children` on the state, one connection each call."""

    def call(code: str, *, after: str | None = None, limit: int = BIG) -> RelatedPage:
        query = queries.parents if route == 'parents' else queries.children

        async def run(connection: asyncpg.Connection) -> RelatedPage:
            return await query(connection, state, code, after=after, limit=limit)

        work: Callable[[asyncpg.Connection], Awaitable[RelatedPage]] = run
        return database.run(work)

    return call


def listed(page: RelatedPage) -> list[tuple[str, tuple[str, ...]]]:
    return [(item.code, item.edges) for item in page.related]


@pytest.fixture
def fixture_state(database: Database, tmp_path: Path) -> State:
    return load_fixture_state(database, tmp_path)


@pytest.fixture
def tree(database: Database, tmp_path: Path) -> State:
    return load_hierarchy(database, tmp_path)


@pytest.mark.parametrize(('route', 'code', 'expected'), FIXTURE_LISTS.values(), ids=FIXTURE_LISTS.keys())
def test_a_fixture_concepts_list_holds_its_parents_or_children_by_code_number_with_their_edges(
    database: Database, fixture_state: State, route: str, code: str, expected: list[tuple[str, str]]
) -> None:
    """Given the fixture, when a concept's parents or children are asked for, then exactly those the file's
    `subClassOf` links and definitions give, by code number, each with its edge, `total` their number and no `after`."""
    page = ask(database, fixture_state, route)(code)

    assert listed(page) == [(related, EDGE[edge]) for related, edge in expected]
    assert (page.total, page.after) == (len(expected), None)


@pytest.mark.parametrize(('route', 'code'), [('parents', 'C3810'), ('children', 'C4835')])
def test_a_related_concept_comes_with_its_stored_document_or_none_where_the_state_has_no_such_concept(
    database: Database, fixture_state: State, route: str, code: str
) -> None:
    """Given a list whose items are concepts of the state (and, for C3810's parents, one, C27574, that is not), then
    each item's `document` is the one the loader stored for its code, and None for the code without a concept."""
    documents = stored_documents(database, fixture_state)

    page = ask(database, fixture_state, route)(code)

    assert page.related
    assert [item.document for item in page.related] == [documents.get(item.code) for item in page.related]
    assert any(item.document is not None for item in page.related)


@pytest.mark.parametrize('route', ['parents', 'children'])
@pytest.mark.parametrize('code', ['C12508', 'C999999999', 'not-a-code'])
def test_a_code_the_state_has_no_concept_for_is_refused_naming_it(
    database: Database, fixture_state: State, route: str, code: str
) -> None:
    """Given a code that is no concept of the state (C12508 has a child, C12578, but is not a concept), when its
    parents or children are asked for, then `QueryError` naming the code."""
    with pytest.raises(queries.QueryError) as error:
        _ = ask(database, fixture_state, route)(code)

    assert code in str(error.value)


def test_a_pair_held_by_both_kinds_of_edge_is_one_item_with_both_edges_in_order(
    database: Database, tree: State
) -> None:
    """Given C188 whose definition names C7 and which is also `subClassOf` C7 (the definition written first), when
    C7's children and C188's parents are asked for, then the other concept comes once, with `('stated', 'defining')`,
    and `total` counts it once."""
    below = ask(database, tree, 'children')(TOP)
    above = ask(database, tree, 'parents')(BOTH)

    assert [item.edges for item in below.related if item.code == BOTH] == [('stated', 'defining')]
    assert below.total == len(CHILDREN)
    assert listed(above) == [(TOP, ('stated', 'defining')), (HUNDRED, ('stated',))]
    assert above.total == 2


def test_parents_of_every_kind_and_length_come_by_code_number_with_the_missing_one_in_its_place(
    database: Database, tree: State
) -> None:
    """Given C8 with parents written as C1000, C100 (both kinds), C30 and C500 (no concept), when its parents are
    asked for, then C30, C100, C500, C1000 with their edges, and only C500 without a document."""
    page = ask(database, tree, 'parents')(FEW)

    assert listed(page) == FEW_PARENTS
    assert page.total == 4
    assert [item.code for item in page.related if item.document is None] == [ABSENT]


@pytest.mark.parametrize('limit', [BIG, 100, 7])
def test_the_pages_joined_by_after_are_every_child_once_by_code_number(
    database: Database, tree: State, limit: int
) -> None:
    """Given C7's 205 children of codes of two to five digits, when they are read `limit` at a time, each page after
    the last code of the one before, then together they are all of them once, by code number, each with its edges,
    every page's `total` is 205, and `after` is the page's last code, None on the last page."""
    children = ask(database, tree, 'children')
    seen: list[tuple[str, tuple[str, ...]]] = []
    after: str | None = None

    for _ in range(len(CHILDREN)):
        page = children(TOP, after=after, limit=limit)
        seen += listed(page)
        assert page.total == len(CHILDREN)
        assert len(page.related) == min(limit, len(CHILDREN) - len(seen) + len(page.related))
        after = page.after
        if after is None:
            break
        assert after == page.related[-1].code

    assert seen == [(code, child_edges(code)) for code in CHILDREN]


def test_a_list_that_fills_the_page_exactly_has_no_after_and_one_short_of_it_has(
    database: Database, tree: State
) -> None:
    """Given C7's 205 children, when 205 are asked for, then `after` is None; when 204 are, it is the 204th code."""
    children = ask(database, tree, 'children')

    assert children(TOP, limit=len(CHILDREN)).after is None
    assert children(TOP, limit=len(CHILDREN) - 1).after == CHILDREN[-2]


def test_the_parents_pages_joined_by_after_are_every_parent_once(database: Database, tree: State) -> None:
    """Given C8's four parents, when they are read one at a time, then each comes once, in order, `total` is 4 on
    every page and the fourth page has no `after`."""
    parents = ask(database, tree, 'parents')
    seen: list[tuple[str, tuple[str, ...]]] = []
    after: str | None = None

    for _ in FEW_PARENTS:
        page = parents(FEW, after=after, limit=1)
        seen += listed(page)
        assert page.total == 4
        after = page.after

    assert seen == FEW_PARENTS
    assert after is None


@pytest.mark.parametrize(('route', 'code'), [('parents', TOP), ('parents', HUNDRED), ('children', FEW)])
def test_a_roots_parents_and_a_leafs_children_are_an_empty_page(
    database: Database, tree: State, route: str, code: str
) -> None:
    """Given a concept with no parent edge, or one no edge points to, when that list is asked for, then no item,
    `total` 0 and no `after`."""
    page = ask(database, tree, route)(code)

    assert (page.total, page.related, page.after) == (0, [], None)


def test_a_concept_is_a_child_of_another_exactly_when_that_other_is_its_parent_by_the_same_edges(
    database: Database, tree: State
) -> None:
    """Given every concept of the synthetic state, when each one's parents and each one's children are read, then
    the (parent, child, edges) triples between concepts of the state are the same read from either side."""
    codes = set(stored_documents(database, tree))
    parents, children = ask(database, tree, 'parents'), ask(database, tree, 'children')

    upward = {(item.code, code, item.edges) for code in codes for item in parents(code).related if item.code in codes}
    downward = {(code, item.code, item.edges) for code in codes for item in children(code).related}

    assert (TOP, BOTH, ('stated', 'defining')) in upward
    assert ('C4835', 'C6621', ('defining',)) in upward
    assert downward == upward
