"""Behaviour of the read store's A4 lists: `parents` and `children` (#35), each related concept once with its edges,
ordered by code number; `ancestors` and `descendants` (#36), each reached concept once at its shortest depth, ordered by
depth, then code number. All paged by keyset. `paths` (#37), each path from a concept up to a root once, step by step
by code number, paged by offset.

The expected lists are literal: on the committed fixture read off its OWL, on the synthetic hierarchy worked out from
its description (`tests/hierarchy_support.py`). The refusals every query shares (a limit below one, another table
layout) are in test_queries.py.
"""

from typing import TYPE_CHECKING
from typing import Final

import pytest

from oncospec import hierarchy
from oncospec import queries
from scripts.reference_queries import Reference
from tests.hierarchy_support import ABSENT
from tests.hierarchy_support import APEX
from tests.hierarchy_support import APEX_DESCENDANTS
from tests.hierarchy_support import BELOW
from tests.hierarchy_support import BELOW_ANCESTORS
from tests.hierarchy_support import BOTH
from tests.hierarchy_support import CHILDREN
from tests.hierarchy_support import EVEN
from tests.hierarchy_support import EVEN_PATHS
from tests.hierarchy_support import FEW
from tests.hierarchy_support import FEW_ANCESTORS
from tests.hierarchy_support import FEW_PARENTS
from tests.hierarchy_support import FEW_PATHS
from tests.hierarchy_support import HUNDRED
from tests.hierarchy_support import HUNDRED_DESCENDANTS
from tests.hierarchy_support import MANY
from tests.hierarchy_support import MANY_ANCESTORS
from tests.hierarchy_support import MANY_PATHS
from tests.hierarchy_support import SHORTCUT
from tests.hierarchy_support import STEP
from tests.hierarchy_support import TOP
from tests.hierarchy_support import TOP_DESCENDANTS
from tests.hierarchy_support import child_edges
from tests.hierarchy_support import load_hierarchy
from tests.service_support import load_fixture_state
from tests.service_support import stored_documents

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from pathlib import Path

    import asyncpg

    from oncospec.hierarchy import PathPage
    from oncospec.hierarchy import ReachedPage
    from oncospec.hierarchy import RelatedPage
    from oncospec.store import State
    from tests.hierarchy_support import Depths
    from tests.store_support import Database

    type Ask = Callable[..., RelatedPage]

BIG: Final = 1000
ROUTES: Final = ('parents', 'children')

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
    """`hierarchy.parents` or `hierarchy.children` on the state, one connection each call."""

    def call(code: str, *, after: str | None = None, limit: int = BIG) -> RelatedPage:
        query = hierarchy.parents if route == 'parents' else hierarchy.children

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


ORACLE_STATES: Final[dict[str, tuple[Callable[[Database, Path], State], str, str]]] = {
    'fixture': (load_fixture_state, 'state', 'C12508'),
    'synthetic': (load_hierarchy, 'hierarchy', ABSENT),
}
"""How each state is loaded, the directory it is built into, and a code it only names as a parent."""


# --- the top concepts (#113) ---


def test_counted_concepts_come_in_the_order_asked_each_with_its_code_document_and_number_of_children(
    database: Database, tree: State
) -> None:
    """Given concepts of the synthetic state asked for out of code-number order, when they are counted, then each comes
    in the order asked, with its code, its stored document and the number of concepts that are its children."""
    documents = stored_documents(database, tree)
    asked = [HUNDRED, TOP, APEX]

    async def run(connection: asyncpg.Connection) -> list[hierarchy.Top]:
        return await hierarchy.counted(connection, tree, asked)

    found = database.run(run)

    assert [(item.code, item.children) for item in found] == [(HUNDRED, 100), (TOP, len(CHILDREN)), (APEX, 2)]
    assert [item.document for item in found] == [documents[code] for code in asked]


def test_a_counted_code_the_state_has_no_concept_for_stands_at_its_place_without_a_document(
    database: Database, tree: State
) -> None:
    async def run(connection: asyncpg.Connection) -> list[hierarchy.Top]:
        return await hierarchy.counted(connection, tree, [APEX, 'C99999999', TOP])

    found = database.run(run)

    assert [(item.code, item.children) for item in found] == [(APEX, 2), ('C99999999', None), (TOP, len(CHILDREN))]
    assert found[1].document is None


# --- ancestors and descendants (#36) ---


def reached(database: Database, state: State, route: str) -> Callable[..., ReachedPage]:
    """`hierarchy.ancestors` or `hierarchy.descendants` on the state, one connection each call."""

    def call(code: str, *, after: tuple[int, str] | None = None, limit: int = BIG, **within: int | None) -> ReachedPage:
        query = hierarchy.ancestors if route == 'ancestors' else hierarchy.descendants

        async def run(connection: asyncpg.Connection) -> ReachedPage:
            return await query(connection, state, code, after=after, limit=limit, **within)

        work: Callable[[asyncpg.Connection], Awaitable[ReachedPage]] = run
        return database.run(work)

    return call


def depths(page: ReachedPage) -> Depths:
    return [(item.code, item.depth) for item in page.reached]


FIXTURE_ANCESTORS: Final[dict[str, Depths]] = {
    'C6621': [('C4835', 1), ('C7807', 1), ('C153073', 1), ('C4817', 2), ('C9312', 2), ('C35871', 2)],
    'C6622': [('C4835', 1), ('C7808', 1), ('C222481', 1), ('C4817', 2), ('C9312', 2), ('C35871', 2)],
    'C3810': [('C3263', 1), ('C27574', 1), ('C3262', 2)],
    'C12578': [('C12508', 1)],
}
"""Read off the fixture's OWL: the first path through each parent, then the others. At C6621's third step C35871 is
before C4817 as text and after it as a number; C3810's paths end at parents that are no concepts, at two depths."""


@pytest.mark.parametrize(('code', 'expected'), FIXTURE_ANCESTORS.items(), ids=FIXTURE_ANCESTORS.keys())
def test_a_fixture_concepts_ancestors_come_by_depth_then_code_number(
    database: Database, fixture_state: State, code: str, expected: Depths
) -> None:
    """Given the fixture, when a concept's ancestors are asked for, then exactly those its parent links lead to, by
    depth, then code number, `total` their number and no `after`."""
    page = reached(database, fixture_state, 'ancestors')(code)

    assert depths(page) == expected
    assert (page.total, page.after) == (len(expected), None)


@pytest.mark.parametrize(('route', 'code'), [('ancestors', 'C6621'), ('descendants', 'C4835')])
def test_a_reached_concept_comes_with_its_stored_document_or_none_where_the_state_has_no_such_concept(
    database: Database, fixture_state: State, route: str, code: str
) -> None:
    """Given a list whose items are concepts of the state (and, among C6621's ancestors, some that are not), then each
    item's `document` is the one the loader stored for its code, and None for a code without a concept."""
    documents = stored_documents(database, fixture_state)

    page = reached(database, fixture_state, route)(code)

    assert page.reached
    assert [item.document for item in page.reached] == [documents.get(item.code) for item in page.reached]
    assert any(item.document is not None for item in page.reached)


SYNTHETIC_LISTS: Final[dict[str, tuple[str, str, Depths]]] = {
    'descendants reached by paths of two lengths': ('descendants', APEX, APEX_DESCENDANTS),
    'ancestors reached by paths of two lengths': ('ancestors', BELOW, BELOW_ANCESTORS),
    'descendants below the longer path': ('descendants', STEP, [('C300', 1), (SHORTCUT, 2), (BELOW, 3)]),
    'descendants of two depths': ('descendants', TOP, TOP_DESCENDANTS),
    'ancestors past one page': ('ancestors', MANY, MANY_ANCESTORS),
    'ancestors with one that is no concept': ('ancestors', FEW, FEW_ANCESTORS),
}


@pytest.mark.parametrize(('route', 'code', 'expected'), SYNTHETIC_LISTS.values(), ids=SYNTHETIC_LISTS.keys())
def test_each_reached_concept_comes_once_at_its_shortest_depth_by_depth_then_code_number(
    database: Database, tree: State, route: str, code: str, expected: Depths
) -> None:
    """Given the synthetic hierarchy, where `SHORTCUT` is one edge below `APEX` by a definition and three by
    `subClassOf`, when a list is asked for, then each concept once, at the fewest edges over both kinds, by depth and
    then code number, and `total` counts each once."""
    page = reached(database, tree, route)(code)

    assert depths(page) == expected
    assert page.total == len(expected)


@pytest.mark.parametrize(
    ('code', 'max_depth', 'expected'),
    [
        (TOP, 1, TOP_DESCENDANTS[:-2]),
        (TOP, 2, TOP_DESCENDANTS),
        (APEX, 1, APEX_DESCENDANTS[:2]),
        (APEX, 100, APEX_DESCENDANTS),
        (STEP, 2, [('C300', 1), (SHORTCUT, 2)]),
    ],
    ids=['the children', 'the deepest', 'a shortcut kept', 'past the deepest', 'the middle'],
)
def test_max_depth_bounds_the_descendants_and_their_total(
    database: Database, tree: State, code: str, max_depth: int, expected: Depths
) -> None:
    """Given `max_depth`, then only the descendants within it, `total` their number; one reached within it by a short
    path stays, however long its other paths."""
    page = reached(database, tree, 'descendants')(code, max_depth=max_depth)

    assert depths(page) == expected
    assert (page.total, page.after) == (len(expected), None)


@pytest.mark.parametrize('limit', [BIG, 100, 7])
@pytest.mark.parametrize(
    ('route', 'code', 'expected'),
    [('descendants', TOP, TOP_DESCENDANTS), ('ancestors', MANY, MANY_ANCESTORS)],
    ids=['207 descendants', '103 ancestors'],
)
def test_the_pages_joined_by_after_are_every_reached_concept_once_across_the_depths(  # noqa: PLR0913, PLR0917 - fixtures and the case
    database: Database, tree: State, route: str, code: str, expected: Depths, limit: int
) -> None:
    """Given a list of two depths, when it is read `limit` at a time, each page after the last (depth, code) of the one
    before, then together every item once in order, `total` the whole list's on every page, and `after` None on the
    last page only."""
    ask_list = reached(database, tree, route)
    seen: Depths = []
    after: tuple[int, str] | None = None

    for _ in expected:
        page = ask_list(code, after=after, limit=limit)
        seen += depths(page)
        assert page.total == len(expected)
        after = page.after
        if after is None:
            break
        assert len(page.reached) == limit
        assert after == (page.reached[-1].depth, page.reached[-1].code)

    assert after is None
    assert seen == expected


@pytest.mark.parametrize(
    ('route', 'code', 'expected'),
    [('descendants', TOP, TOP_DESCENDANTS), ('ancestors', MANY, MANY_ANCESTORS)],
    ids=['descendants', 'ancestors'],
)
def test_a_page_that_is_exactly_full_has_no_after_and_one_short_of_it_has(
    database: Database, tree: State, route: str, code: str, expected: Depths
) -> None:
    """Given a list of n items, when n are asked for, then `after` is None; when n - 1 are, it is the (depth, code)
    of the last but one."""
    ask_list = reached(database, tree, route)

    assert ask_list(code, limit=len(expected)).after is None
    assert ask_list(code, limit=len(expected) - 1).after == (expected[-2][1], expected[-2][0])


def test_max_depth_holds_across_pages(database: Database, tree: State) -> None:
    """Given HUNDRED's 100 children and two grandchildren, when it is read to depth 1, then 100 fill one last page and
    99 leave one more, which holds the hundredth alone."""
    descendants = reached(database, tree, 'descendants')

    assert descendants(HUNDRED, max_depth=1, limit=100).after is None
    first = descendants(HUNDRED, max_depth=1, limit=99)
    second = descendants(HUNDRED, max_depth=1, limit=99, after=first.after)
    assert depths(first) + depths(second) == HUNDRED_DESCENDANTS[:100]
    assert (second.total, second.after) == (100, None)


@pytest.mark.parametrize(('route', 'code'), [('ancestors', TOP), ('ancestors', APEX), ('descendants', BELOW)])
def test_a_roots_ancestors_and_a_leafs_descendants_are_an_empty_page(
    database: Database, tree: State, route: str, code: str
) -> None:
    """Given a concept with no parent edge, or one no edge points to, when that list is asked for, then no item,
    `total` 0 and no `after`."""
    page = reached(database, tree, route)(code)

    assert (page.total, page.reached, page.after) == (0, [], None)


@pytest.mark.parametrize('route', ['ancestors', 'descendants'])
@pytest.mark.parametrize('code', ['C12508', 'C3262', 'C999999999', 'not-a-code'])
def test_the_reached_of_a_code_the_state_has_no_concept_for_are_refused_naming_it(
    database: Database, fixture_state: State, route: str, code: str
) -> None:
    """Given a code that is no concept of the state (C12508 and C3262 have descendants in the closure), when its
    ancestors or descendants are asked for, then `QueryError` naming the code."""
    with pytest.raises(queries.QueryError) as error:
        _ = reached(database, fixture_state, route)(code)

    assert code in str(error.value)


def test_a_concept_is_a_descendant_of_another_at_a_depth_exactly_when_that_other_is_its_ancestor_at_it(
    database: Database, tree: State
) -> None:
    """Given every concept of the synthetic state, when each one's ancestors and descendants are read, then the
    (above, below, depth) triples between concepts of the state are the same read from either side."""
    codes = set(stored_documents(database, tree))

    async def read(connection: asyncpg.Connection) -> tuple[set[tuple[str, str, int]], set[tuple[str, str, int]]]:
        upward: set[tuple[str, str, int]] = set()
        downward: set[tuple[str, str, int]] = set()
        for code in codes:
            above = await hierarchy.ancestors(connection, tree, code, limit=BIG)
            upward |= {(item.code, code, item.depth) for item in above.reached if item.code in codes}
            below = await hierarchy.descendants(connection, tree, code, limit=BIG)
            downward |= {(code, item.code, item.depth) for item in below.reached}
        return upward, downward

    upward, downward = database.run(read)

    assert (APEX, SHORTCUT, 1) in upward
    assert ('C4835', 'C6621', 1) in upward
    assert downward == upward


type Listing = tuple[str, str, int | None]
"""A list's route, code and `max_depth` (descendants only)."""


async def reached_page(
    source: asyncpg.Connection | Reference,
    state: State,
    listing: Listing,
    after: tuple[int, str] | None,
    limit: int,
) -> ReachedPage | None:
    """The store's page (`source` a connection) or the reference's, or None where it refuses."""
    route, code, max_depth = listing
    try:
        if isinstance(source, Reference):
            if route == 'ancestors':
                return source.ancestors(code, after=after, limit=limit)
            return source.descendants(code, max_depth=max_depth, after=after, limit=limit)
        if route == 'ancestors':
            return await hierarchy.ancestors(source, state, code, after=after, limit=limit)
        return await hierarchy.descendants(source, state, code, max_depth=max_depth, after=after, limit=limit)
    except queries.QueryError:
        return None


async def walked_down(
    connection: asyncpg.Connection, state: State, reference: Reference, listing: Listing, limit: int
) -> bool:
    """Walk one list, holding each of the store's pages to the reference's: False where both refuse the code."""
    after: tuple[int, str] | None = None
    while True:
        found = await reached_page(connection, state, listing, after, limit)
        expected = await reached_page(reference, state, listing, after, limit)
        assert found == expected, f'{listing} after {after}'
        if expected is None or expected.after is None:
            return expected is not None
        after = expected.after


@pytest.mark.parametrize('limit', [1, 3])
@pytest.mark.parametrize('case', ORACLE_STATES.values(), ids=ORACLE_STATES.keys())
def test_every_page_of_every_concepts_ancestors_and_descendants_equals_the_references(
    database: Database, tmp_path: Path, case: tuple[Callable[[Database, Path], State], str, str], limit: int
) -> None:
    """Given every concept of the state, and one code that is only named as a parent, when its ancestors and its
    descendants (whole, to depth 1 and to depth 2) are walked `limit` at a time, then each page (`total`, items,
    depths, documents, `after`) equals the one `scripts/reference_queries.py` reads from the state's files, and where
    one refuses the code the other does."""
    load, directory, no_concept = case
    state = load(database, tmp_path)
    reference = Reference(tmp_path / directory)
    kinds: list[tuple[str, int | None]] = [('ancestors', None), *(('descendants', depth) for depth in (None, 1, 2))]
    listings: list[Listing] = [
        (route, code, depth) for code in (*sorted(reference.concepts), no_concept) for route, depth in kinds
    ]

    async def walk(connection: asyncpg.Connection) -> list[Listing]:
        return [listing for listing in listings if not await walked_down(connection, state, reference, listing, limit)]

    assert database.run(walk) == [(route, no_concept, depth) for route, depth in kinds]


async def outcome(page: Awaitable[RelatedPage]) -> RelatedPage | None:
    """The store's page, or None where it refuses with `QueryError`."""
    try:
        return await page
    except queries.QueryError:
        return None


def referred(reference: Reference, route: str, code: str, after: str | None, limit: int) -> RelatedPage | None:
    """The reference's page, or None where it refuses."""
    query = reference.parents if route == 'parents' else reference.children
    try:
        return query(code, after=after, limit=limit)
    except queries.QueryError:
        return None


async def walked(
    connection: asyncpg.Connection, state: State, reference: Reference, listing: tuple[str, str], limit: int
) -> int | None:
    """Walk one list, `listing` its route and code, holding each of the store's pages to the reference's: the number
    of its items, or None where both refuse the code."""
    route, code = listing
    query = hierarchy.parents if route == 'parents' else hierarchy.children
    items, after = 0, None
    while True:
        found = await outcome(query(connection, state, code, after=after, limit=limit))
        expected = referred(reference, route, code, after, limit)
        assert found == expected, f'{route} of {code} after {after}'
        if expected is None:
            return None
        items, after = items + len(expected.related), expected.after
        if after is None:
            return items


@pytest.mark.parametrize('limit', [1, 3])
@pytest.mark.parametrize('case', ORACLE_STATES.values(), ids=ORACLE_STATES.keys())
def test_every_page_of_every_concepts_parents_and_children_equals_the_references(
    database: Database, tmp_path: Path, case: tuple[Callable[[Database, Path], State], str, str], limit: int
) -> None:
    """Given every concept of the state, and one code that is only named as a parent, when its parents and its
    children are walked `limit` at a time, then each page (`total`, items, edges, documents, `after`) equals the one
    `scripts/reference_queries.py` reads from the state's files, and where one refuses the code the other does."""
    load, directory, no_concept = case
    state = load(database, tmp_path)
    reference = Reference(tmp_path / directory)
    listings = [(route, code) for code in (*sorted(reference.concepts), no_concept) for route in ROUTES]

    async def walk(connection: asyncpg.Connection) -> list[int | None]:
        return [await walked(connection, state, reference, listing, limit) for listing in listings]

    sizes = database.run(walk)

    assert sum(size for size in sizes if size is not None) > 0
    assert [listing for listing, size in zip(listings, sizes, strict=True) if size is None] == [
        ('parents', no_concept),
        ('children', no_concept),
    ]


# --- paths (#37) ---


def asked_paths(database: Database, state: State, code: str, **page: int) -> PathPage:
    """`hierarchy.paths` on the state, on a connection of its own; `limit` defaults to more than any concept has."""

    async def run(connection: asyncpg.Connection) -> PathPage:
        return await hierarchy.paths(connection, state, code, **{'limit': BIG, **page})

    return database.run(run)


def children_of(database: Database, state: State, codes: set[str]) -> dict[str, int]:
    """The total of each concept's own children list."""

    async def run(connection: asyncpg.Connection) -> dict[str, int]:
        return {code: (await hierarchy.children(connection, state, code, limit=1)).total for code in codes}

    return database.run(run)


def codes_on(paths: list[tuple[str, ...]]) -> set[str]:
    return {code for path in paths for code in path}


SYNTHETIC_PATHS: Final[dict[str, tuple[str, list[tuple[str, ...]]]]] = {
    'a root is one path, itself': (TOP, [(TOP,)]),
    'a root below nothing in a cluster of its own': (APEX, [(APEX,)]),
    'a parent by both kinds is one step': (BOTH, [(BOTH, TOP), (BOTH, HUNDRED)]),
    'order by number, a parent that is no concept ends its path': (FEW, FEW_PATHS),
    'two routes of different lengths to one root': (SHORTCUT, [(SHORTCUT, APEX), (SHORTCUT, 'C300', STEP, APEX)]),
    'two routes below the fork': (BELOW, [(BELOW, SHORTCUT, APEX), (BELOW, SHORTCUT, 'C300', STEP, APEX)]),
}


@pytest.mark.parametrize(('code', 'expected'), SYNTHETIC_PATHS.values(), ids=SYNTHETIC_PATHS.keys())
def test_a_concepts_paths_run_up_to_each_root_once_step_by_step_by_code_number(
    database: Database, tree: State, code: str, expected: list[tuple[str, ...]]
) -> None:
    """Given the synthetic hierarchy, when a concept's paths are asked for, then every route up to a concept without
    parents (or to a parent that is no concept) once, over both kinds of edge, the first through each parent and then
    the others, both step by step by code number,
    `total` their number, no `after`, and `documents` the stored document of every code on them, each once, None for
    a code without a concept; `below` the number of children of each concept."""
    stored = stored_documents(database, tree)

    page = asked_paths(database, tree, code)

    assert page.paths == expected
    assert (page.total, page.after) == (len(expected), None)
    assert page.documents == {on: stored.get(on) for on in codes_on(expected)}
    assert page.below == children_of(database, tree, codes_on(expected) & stored.keys())


FIXTURE_PATHS: Final[dict[str, list[tuple[str, ...]]]] = {
    'C6621': [
        ('C6621', 'C4835', 'C4817'),
        ('C6621', 'C7807'),
        ('C6621', 'C153073'),
        ('C6621', 'C4835', 'C9312'),
        ('C6621', 'C4835', 'C35871'),
    ],
    'C3810': [('C3810', 'C3263', 'C3262'), ('C3810', 'C27574')],
}
"""Read off the fixture's OWL: the first path through each parent, then the others. At C6621's third step C35871 is
before C4817 as text and after it as a number; C3810's paths end at parents that are no concepts, at two depths."""


@pytest.mark.parametrize(('code', 'expected'), FIXTURE_PATHS.items(), ids=FIXTURE_PATHS.keys())
def test_a_fixture_concepts_paths_are_ordered_by_code_number_at_every_step(
    database: Database, fixture_state: State, code: str, expected: list[tuple[str, ...]]
) -> None:
    """Given the fixture, when a concept's paths are asked for, then those its parent links give, the first through
    each parent before the others, compared step by step by code number."""
    page = asked_paths(database, fixture_state, code)

    assert page.paths == expected
    assert (page.total, page.after) == (len(expected), None)


@pytest.mark.parametrize(
    ('offset', 'after'),
    [(0, 100), (100, 200), (200, None), (201, None), (301, None)],
    ids=['the first page', 'the second', 'the last', 'at the total', 'past the total'],
)
def test_a_page_of_paths_is_the_limit_after_the_offset_with_the_whole_total_and_its_own_documents(
    database: Database, tree: State, offset: int, after: int | None
) -> None:
    """Given `MANY`'s 201 paths, whose first page ends among the first paths through each parent, when a page is read
    at an offset, then those paths in order (none at or past the total), `total` 201, `after` the number served while
    more follow, and `documents` for exactly the codes on the page."""
    stored = stored_documents(database, tree)
    expected = MANY_PATHS[offset : offset + 100]

    page = asked_paths(database, tree, MANY, offset=offset, limit=100)

    assert page.paths == expected
    assert (page.total, page.after) == (201, after)
    assert page.documents == {on: stored.get(on) for on in codes_on(expected)}
    assert page.below == children_of(database, tree, codes_on(expected) & stored.keys())


@pytest.mark.parametrize(('offset', 'after'), [(0, 100), (100, None)], ids=['the first', 'the last'])
def test_a_last_page_of_paths_that_is_exactly_full_has_no_after(
    database: Database, tmp_path: Path, offset: int, after: int | None
) -> None:
    """Given `EVEN`'s 200 paths, when the second page of 100 is read, then it is full and `after` is None."""
    state = load_hierarchy(database, tmp_path, even=True)

    page = asked_paths(database, state, EVEN, offset=offset, limit=100)

    assert page.paths == EVEN_PATHS[offset : offset + 100]
    assert (page.total, page.after) == (200, after)


@pytest.mark.parametrize('limit', [1, 2, 7])
def test_the_pages_of_paths_joined_by_after_are_every_path_once_in_order(
    database: Database, tree: State, limit: int
) -> None:
    """Given `FEW`'s five paths, when they are read `limit` at a time, each page at the `after` of the one before, then
    together they are all of them once, in order."""
    seen: list[tuple[str, ...]] = []
    offset: int | None = 0

    for _ in FEW_PATHS:
        page = asked_paths(database, tree, FEW, offset=offset, limit=limit)
        seen += page.paths
        offset = page.after
        if offset is None:
            break

    assert offset is None
    assert seen == FEW_PATHS


@pytest.mark.parametrize('code', ['C12508', 'C3262', 'C999999999', 'not-a-code'])
def test_the_paths_of_a_code_the_state_has_no_concept_for_are_refused_naming_it(
    database: Database, fixture_state: State, code: str
) -> None:
    """Given a code that is no concept of the state (C12508 and C3262 are named as parents), when its paths are asked
    for, then `QueryError` naming the code."""
    with pytest.raises(queries.QueryError) as error:
        _ = asked_paths(database, fixture_state, code)

    assert code in str(error.value)


@pytest.mark.parametrize('limit', [3, 100])
@pytest.mark.parametrize('case', ORACLE_STATES.values(), ids=ORACLE_STATES.keys())
def test_every_page_of_every_concepts_paths_equals_the_references(
    database: Database, tmp_path: Path, case: tuple[Callable[[Database, Path], State], str, str], limit: int
) -> None:
    """Given every concept of the state, when its paths are walked `limit` at a time, then each page (`total`, paths,
    documents, `after`) equals the one `scripts/reference_queries.py` reads from the state's files."""
    load, directory, _ = case
    state = load(database, tmp_path)
    reference = Reference(tmp_path / directory)

    async def walk(connection: asyncpg.Connection) -> int:
        walked = 0
        for code in sorted(reference.concepts):
            offset: int | None = 0
            while offset is not None:
                found = await hierarchy.paths(connection, state, code, offset=offset, limit=limit)
                assert found == reference.paths(code, offset=offset, limit=limit), f'{code} at {offset}'
                offset = found.after
            walked += 1
        return walked

    assert database.run(walk) == len(reference.concepts)
