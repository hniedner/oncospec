"""Behaviour of the read store's `relationships` (A5, #38): the rows of the state's roles and associations that link a
concept with another, outgoing then incoming, roles then associations, by the kind's number, the other concept's
number and, for roles, their place (`in`, `expression`, `nesting`), paged by keyset.

The expected rows are literal: on the committed fixture read off its built state's rows, on the synthetic state worked
out from its description (`tests/relationships_support.py`). The refusals every query shares (a limit below one,
another table layout) are in test_queries.py.
"""

from typing import TYPE_CHECKING
from typing import Final
from typing import cast

import pytest

from oncospec import queries
from scripts.reference_queries import Reference
from tests.relationships_support import ABSENT
from tests.relationships_support import CROSSED_ASSOCIATION
from tests.relationships_support import CROSSED_ROLE
from tests.relationships_support import CROWD
from tests.relationships_support import CROWD_ROWS
from tests.relationships_support import HUB
from tests.relationships_support import HUB_INCOMING
from tests.relationships_support import HUB_OUTGOING
from tests.relationships_support import HUB_ROWS
from tests.relationships_support import NEAR
from tests.relationships_support import NESTED
from tests.relationships_support import NESTED_ROWS
from tests.relationships_support import Row
from tests.relationships_support import load_relationships
from tests.service_support import load_fixture_state
from tests.service_support import stored_documents

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from pathlib import Path

    import asyncpg

    from oncospec.queries import Connection
    from oncospec.queries import Direction
    from oncospec.queries import RelationshipPage
    from oncospec.store import State
    from tests.store_support import Database

    type Ask = Callable[..., RelationshipPage]
    type After = tuple[str, str, str, str, str]

BIG: Final = 1000
DIRECTIONS: Final[tuple[Direction | None, ...]] = (None, 'outgoing', 'incoming')


def ask(database: Database, state: State) -> Ask:
    """`queries.relationships` on the state, one connection each call."""

    def call(
        code: str,
        *,
        kind: str | None = None,
        direction: Direction | None = None,
        after: After | None = None,
        limit: int = BIG,
    ) -> RelationshipPage:
        async def run(connection: asyncpg.Connection) -> RelationshipPage:
            return await queries.relationships(
                connection, state, code, kind=kind, direction=direction, after=after, limit=limit
            )

        work: Callable[[asyncpg.Connection], Awaitable[RelationshipPage]] = run
        return database.run(work)

    return call


def rows(page: RelationshipPage) -> list[Row]:
    return [Row(item.direction, item.type, item.kind, item.other, item.place) for item in page.relationships]


def walk(relationships: Ask, code: str, limit: int, **filters: str | None) -> list[Row]:
    """Every row of the list, read `limit` at a time, each page after the `after` of the one before, every page
    stating the same `total` and full but the last."""
    seen: list[Row] = []
    after: After | None = None
    total: int | None = None
    while True:
        page = relationships(code, after=after, limit=limit, **filters)
        total = page.total if total is None else total
        assert page.total == total
        seen += rows(page)
        assert len(seen) <= total
        after = page.after
        if after is None:
            assert len(seen) == total
            return seen
        assert len(page.relationships) == limit


@pytest.fixture
def fixture_state(database: Database, tmp_path: Path) -> State:
    return load_fixture_state(database, tmp_path)


@pytest.fixture
def synthetic(database: Database, tmp_path: Path) -> State:
    return load_relationships(database, tmp_path)


def test_a_fixture_concepts_relationships_are_its_rows_outgoing_then_incoming(
    database: Database, fixture_state: State
) -> None:
    """Given C12578, which holds one role, has three associations and is the target of one role, when its relationships
    are asked for, then those five, outgoing first, roles before associations, the other ends by code number, each role
    with its place as stored and no place on an association."""
    page = ask(database, fixture_state)('C12578')

    assert rows(page) == [
        Row('outgoing', 'role', 'R82', 'C45714', {'in': 'subClassOf', 'expression': 1, 'nesting': []}),
        Row('outgoing', 'association', 'A8', 'C61410', None),
        Row('outgoing', 'association', 'A8', 'C66830', None),
        Row('outgoing', 'association', 'A8', 'C78734', None),
        Row(
            'incoming',
            'role',
            'R112',
            'C9292',
            {'in': 'equivalentClass', 'expression': 0, 'nesting': [{'operator': 'intersectionOf', 'member': 4}]},
        ),
    ]
    assert (page.total, page.after) == (5, None)


def test_the_order_is_direction_type_kind_number_other_number_then_the_roles_place(
    database: Database, synthetic: State
) -> None:
    """Given C40, whose rows are written out of order, with R2 and R10, A2 and A10, other ends of two to four digits,
    a definition written after the `subClassOf` elements and one restriction held at four places, when its
    relationships are asked for, then the 24 rows in A5's order: R2 before R10, C41 before C200 before C1000,
    `equivalentClass` before `subClassOf`, then `expression`, then `nesting`; its own association once in each
    direction."""
    page = ask(database, synthetic)(HUB)

    assert rows(page) == HUB_ROWS
    assert (page.total, page.after) == (len(HUB_ROWS), None)


def test_each_item_comes_with_the_other_ends_stored_document_or_none(database: Database, synthetic: State) -> None:
    """Given C40's rows, one of whose other ends (C500) is no concept of the state, then each item's `document` is the
    one the loader stored for the other code, and None for C500."""
    documents = stored_documents(database, synthetic)

    page = ask(database, synthetic)(HUB)

    assert [item.document for item in page.relationships] == [documents.get(row.other) for row in HUB_ROWS]
    assert {item.other for item in page.relationships if item.document is None} == {ABSENT}


FILTERS: Final[dict[str, tuple[str | None, Direction | None, list[Row]]]] = {
    'outgoing': (None, 'outgoing', HUB_OUTGOING),
    'incoming': (None, 'incoming', HUB_INCOMING),
    'a role kind, both directions': ('R2', None, [row for row in HUB_ROWS if row.kind == 'R2']),
    'an association kind, both directions': ('A2', None, [row for row in HUB_ROWS if row.kind == 'A2']),
    'a role kind of two digits': ('R10', None, [row for row in HUB_ROWS if row.kind == 'R10']),
    'a kind another kind starts with': ('A1', None, []),
    'a kind and a direction': ('A10', 'incoming', [row for row in HUB_INCOMING if row.kind == 'A10']),
    'a role kind and a direction': ('R2', 'outgoing', [row for row in HUB_OUTGOING if row.kind == 'R2']),
    'an unused role kind': ('R999', None, []),
    'an unused association kind': ('A999', 'outgoing', []),
}


@pytest.mark.parametrize(('kind', 'direction', 'expected'), FILTERS.values(), ids=FILTERS.keys())
def test_kind_and_direction_keep_only_their_rows_and_bound_the_total(
    database: Database, synthetic: State, kind: str | None, direction: Direction | None, expected: list[Row]
) -> None:
    """Given `kind`, `direction` or both, then only the rows within them, in the list's order, `total` their number;
    a kind no row uses gives an empty list with `total` 0."""
    page = ask(database, synthetic)(HUB, kind=kind, direction=direction)

    assert rows(page) == expected
    assert (page.total, page.after) == (len(expected), None)


@pytest.mark.parametrize('limit', [BIG, 1])
def test_a_kind_is_typed_by_the_table_its_row_is_in_not_by_its_letter(
    database: Database, tmp_path: Path, limit: int
) -> None:
    """Given an association `R777` and a role `A777` (files edited: the builder writes R-codes as roles and A-codes as
    associations only), when C40's relationships are read whole or one at a time, then `A777` is a role with its place,
    among the roles by its number, and `R777` an association without one, among the associations; `kind` finds each."""
    relationships = ask(database, load_relationships(database, tmp_path, crossed=True))
    roles = [row for row in HUB_OUTGOING if row.type == 'role']
    links = [row for row in HUB_OUTGOING if row.type == 'association']

    found = walk(relationships, HUB, limit, direction='outgoing')

    # A kind's number orders it, whatever its letter: A777 after R10, R777 after A10.
    assert found == [*roles, CROSSED_ROLE, *links, CROSSED_ASSOCIATION]
    assert rows(relationships(HUB, kind='R777')) == [CROSSED_ASSOCIATION]
    assert rows(relationships(HUB, kind='A777')) == [CROSSED_ROLE]


@pytest.mark.parametrize(
    ('limit', 'kind', 'direction'),
    [
        (1, None, None),
        (3, None, None),
        (7, None, None),
        (1, 'R2', None),
        (2, None, 'incoming'),
        (1, 'A2', 'outgoing'),
    ],
)
def test_the_pages_joined_by_after_are_every_row_once_across_the_four_sources(
    database: Database, synthetic: State, limit: int, kind: str | None, direction: Direction | None
) -> None:
    """Given C40's rows, several of which differ only in their place, when they are read `limit` at a time, with or
    without filters, then together every row once in order, the same `total` on every page, and `after` None on the
    last page only."""
    expected = [row for row in HUB_ROWS if kind in {None, row.kind} and direction in {None, row.direction}]

    assert walk(ask(database, synthetic), HUB, limit, kind=kind, direction=direction) == expected


@pytest.mark.parametrize('limit', [100, 60, 33])
def test_a_long_list_is_read_whole_in_pages(database: Database, synthetic: State, limit: int) -> None:
    """Given C50's 340 rows, when they are read `limit` at a time, page boundaries within and between the four sources,
    then every row once in order."""
    found = walk(ask(database, synthetic), CROWD, limit)

    assert [(row.direction, row.type, row.kind, row.other) for row in found] == CROWD_ROWS


def test_pages_that_end_between_rows_of_two_step_nestings_lose_none(database: Database, tmp_path: Path) -> None:
    """Given C91, whose four roles differ only in the second of their two nesting steps and, in pairs, share the first,
    when they are read one at a time, then every row once in order: the keyset compares a whole nesting."""
    state = load_relationships(database, tmp_path, deep=True)

    assert walk(ask(database, state), NESTED, 1) == NESTED_ROWS


@pytest.mark.parametrize('direction', DIRECTIONS, ids=['both', 'outgoing', 'incoming'])
def test_a_page_that_is_exactly_full_has_no_after_and_one_short_of_it_has(
    database: Database, synthetic: State, direction: Direction | None
) -> None:
    """Given a list of n rows, when n are asked for, then `after` is None; when n - 1 are, then the page after its
    `after` holds the last row alone."""
    relationships = ask(database, synthetic)
    expected = [row for row in HUB_ROWS if direction in {None, row.direction}]

    assert relationships(HUB, direction=direction, limit=len(expected)).after is None
    short = relationships(HUB, direction=direction, limit=len(expected) - 1)
    assert short.after is not None
    rest = relationships(HUB, direction=direction, limit=len(expected) - 1, after=short.after)
    assert (rows(rest), rest.total, rest.after) == (expected[-1:], len(expected), None)


@pytest.mark.parametrize('code', ['C12508', 'C999999999', 'not-a-code', ABSENT])
def test_a_code_the_state_has_no_concept_for_is_refused_naming_it(
    database: Database, synthetic: State, code: str
) -> None:
    """Given a code that is no concept of the state (C500 is the target of a role and an association, and is not a
    concept), when its relationships are asked for, then `QueryError` naming the code; a concept's are answered."""
    relationships = ask(database, synthetic)

    with pytest.raises(queries.QueryError) as error:
        _ = relationships(code)

    assert code in str(error.value)
    assert relationships(NEAR).total > 0


def between(codes: set[str], code: str, direction: Direction, page: RelationshipPage) -> list[str]:
    """The page's rows whose other end is a concept, each as (subject, target, type, kind, place)."""
    return [
        repr(
            (*((code, item.other) if direction == 'outgoing' else (item.other, code)), item.type, item.kind, item.place)
        )
        for item in page.relationships
        if item.other in codes
    ]


@pytest.mark.parametrize('case', ['fixture', 'synthetic'])
def test_a_row_outgoing_from_one_concept_is_that_row_incoming_to_the_other(
    database: Database, tmp_path: Path, case: str
) -> None:
    """Given every concept of the state, when each one's outgoing and incoming relationships are read, then the
    (subject, type, kind, target, place) rows between concepts of the state are the same read from either end."""
    state = (load_fixture_state if case == 'fixture' else load_relationships)(database, tmp_path)
    codes = set(stored_documents(database, state))

    async def read(connection: asyncpg.Connection) -> tuple[list[str], list[str]]:
        found: dict[str, list[str]] = {'outgoing': [], 'incoming': []}
        for code in codes:
            for direction in queries.DIRECTIONS:
                page = await queries.relationships(connection, state, code, direction=direction, limit=2000)
                assert page.after is None
                found[direction] += between(codes, code, direction, page)
        return sorted(found['outgoing']), sorted(found['incoming'])

    outgoing, incoming = database.run(read)

    assert outgoing
    assert incoming == outgoing


async def outcome(page: Awaitable[RelationshipPage]) -> RelationshipPage | None:
    """The store's page, or None where it refuses with `QueryError`."""
    try:
        return await page
    except queries.QueryError:
        return None


def referred(
    reference: Reference, code: str, direction: Direction | None, after: After | None, limit: int
) -> RelationshipPage | None:
    """The reference's page, or None where it refuses."""
    try:
        return reference.relationships(code, direction=direction, after=after, limit=limit)
    except queries.QueryError:
        return None


def compared(page: RelationshipPage) -> tuple[int, object, object]:
    """A page's total, items, and the row its `after` names (None on the last page). The place's text in `after` is the
    key's own encoding, so each side is walked with its own `after` and that part is not compared."""
    return page.total, page.relationships, None if page.after is None else page.after[:4]


async def walked(
    connection: asyncpg.Connection,
    state: State,
    reference: Reference,
    listing: tuple[str, Direction | None],
    limit: int,
) -> int | None:
    """Walk one list, `listing` its code and direction, holding each of the store's pages to the reference's: the
    number of its items, or None where both refuse the code."""
    code, direction = listing
    items = 0
    after: After | None = None
    referred_after: After | None = None
    while True:
        found = await outcome(
            queries.relationships(connection, state, code, direction=direction, after=after, limit=limit)
        )
        expected = referred(reference, code, direction, referred_after, limit)
        assert (found and compared(found)) == (expected and compared(expected)), f'{listing} after {after}'
        if found is None or expected is None:
            return None
        items += len(found.relationships)
        after, referred_after = found.after, expected.after
        if after is None:
            return items


ORACLE_STATES: Final = {'fixture': ('state', 'C12508'), 'synthetic': ('relationships', ABSENT)}
"""Each state's directory and a code it only names."""


@pytest.mark.parametrize('limit', [3, 100])
@pytest.mark.parametrize('case', ORACLE_STATES)
def test_every_page_of_every_concepts_relationships_equals_the_references(
    database: Database, tmp_path: Path, case: str, limit: int
) -> None:
    """Given every concept of the state, and one code that is only named, when its relationships (all, outgoing,
    incoming) are walked `limit` at a time, then each page (`total`, items, types, places, documents, the row `after`
    names) equals the one `scripts/reference_queries.py` reads from the state's files, and where one refuses the code
    the other does."""
    directory, no_concept = ORACLE_STATES[case]
    if case == 'fixture':
        state = load_fixture_state(database, tmp_path)
    else:
        state = load_relationships(database, tmp_path, crossed=True)
    reference = Reference(tmp_path / directory)
    listings: list[tuple[str, Direction | None]] = [
        (code, direction) for code in (*sorted(reference.concepts), no_concept) for direction in DIRECTIONS
    ]

    async def walk_all(connection: asyncpg.Connection) -> list[int | None]:
        return [await walked(connection, state, reference, listing, limit) for listing in listings]

    sizes = database.run(walk_all)

    assert sum(size for size in sizes if size is not None) > 0
    assert [listing for listing, size in zip(listings, sizes, strict=True) if size is None] == [
        (no_concept, direction) for direction in DIRECTIONS
    ]


class _Counted:
    """A connection that keeps the number of rows each `fetch` handed back (D26: rows reaching the service)."""

    def __init__(self, connection: asyncpg.Connection) -> None:
        self._connection: Final = connection
        self.rows: Final[list[int]] = []

    async def fetch(self, query: str, *arguments: object) -> list[asyncpg.Record]:
        found = await self._connection.fetch(query, *arguments)
        self.rows.append(len(found))
        return found


@pytest.mark.parametrize('code', [HUB, CROWD], ids=['the hub', "C50's 340 rows"])
def test_a_page_hands_the_service_at_most_one_row_past_its_limit_however_long_the_list(
    database: Database, synthetic: State, code: str
) -> None:
    """Given a list far longer than the page, when its first page of 5 and the next are read, then the query hands the
    service at most 6 rows each, in one round trip (D26; a page cut to 5 in Python would hide a read of the rest)."""
    handed: list[list[int]] = []
    after: After | None = None
    for _ in range(2):

        async def run(connection: asyncpg.Connection, last: After | None = after) -> RelationshipPage:
            counted = _Counted(connection)
            page = await queries.relationships(
                cast('Connection', cast('object', counted)), synthetic, code, after=last, limit=5
            )
            handed.append(counted.rows)
            return page

        work: Callable[[asyncpg.Connection], Awaitable[RelationshipPage]] = run
        page = database.run(work)
        assert len(page.relationships) == 5
        after = page.after

    assert [len(rows) for rows in handed] == [1, 1], handed
    assert max(max(rows) for rows in handed) <= 6, handed
