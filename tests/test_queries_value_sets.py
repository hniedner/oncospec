# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of the read store's A9 queries (#45): `value_set`, which says whether a code is a value set and how many
direct members it has, and `members`, a page of them by code number, paged by keyset, or None for a code that is
no value set.

The expected lists are worked out from the synthetic value sets' description (`tests/value_sets_support.py`).
"""

from dataclasses import replace
from typing import TYPE_CHECKING
from typing import Any

import pytest

from oncospec import queries
from oncospec import value_sets
from oncospec.queries import QueryError
from tests.service_support import stored_documents
from tests.value_sets_support import ABSENT_MEMBER
from tests.value_sets_support import ABSENT_SET
from tests.value_sets_support import EMPTY
from tests.value_sets_support import FULL
from tests.value_sets_support import FULL_MEMBERS
from tests.value_sets_support import GONE
from tests.value_sets_support import LARGE
from tests.value_sets_support import MAIN
from tests.value_sets_support import MAIN_MEMBERS
from tests.value_sets_support import NESTED
from tests.value_sets_support import NESTED_MEMBERS
from tests.value_sets_support import PLAIN
from tests.value_sets_support import RETIRED
from tests.value_sets_support import SCALED_MEMBERS
from tests.value_sets_support import SMALL
from tests.value_sets_support import UNFLAGGED
from tests.value_sets_support import UNFLAGGED_MEMBERS
from tests.value_sets_support import UNPUBLISHED
from tests.value_sets_support import load_value_sets

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from pathlib import Path

    import asyncpg

    from oncospec.store import State
    from tests.store_support import Database

BIG = 1000


@pytest.fixture
def state(database: Database, tmp_path: Path) -> State:
    return load_value_sets(database, tmp_path)


def read(database: Database, state: State, code: str) -> tuple[dict[str, object], int] | None:
    return database.run(lambda connection: value_sets.value_set(connection, state, code))


def page(
    database: Database, state: State, code: str, *, after: str | None = None, limit: int = BIG
) -> value_sets.MemberPage:
    found = asked(database, state, code, after=after, limit=limit)
    assert found is not None, code
    return found


def asked(
    database: Database, state: State, code: str, *, after: str | None = None, limit: int = BIG
) -> value_sets.MemberPage | None:
    return database.run(lambda connection: value_sets.members(connection, state, code, after=after, limit=limit))


@pytest.mark.parametrize(
    ('code', 'count'),
    [(MAIN, 207), (UNFLAGGED, 3), (NESTED, 2), (EMPTY, 0), (RETIRED, 1), (FULL, 100)],
    ids=[
        'flagged Yes, with members',
        'flagged No, with members',
        'no flag, with members',
        'flagged Yes, without members',
        'deprecated',
        'exactly one page',
    ],
)
def test_an_a8_target_or_a_concept_flagged_yes_is_a_value_set_with_the_number_of_its_direct_members(
    database: Database, state: State, code: str, count: int
) -> None:
    """Given a concept that `A8` associations target or that holds `P372` `Yes`, when it is asked for, then its stored
    document and the number of its direct members: not its children, not the members of a member, not the value sets it
    is in, not the sources of its other associations."""
    assert read(database, state, code) == (stored_documents(database, state)[code], count)


@pytest.mark.parametrize(
    'code',
    [UNPUBLISHED, PLAIN, 'C9', ABSENT_SET, ABSENT_MEMBER, 'C999999999'],
    ids=[
        'flagged No, without members',
        'the target of another association only',
        'a member and no value set',
        'an A8 target without a concept',
        'a member code without a concept',
        'a code nothing names',
    ],
)
def test_a_code_that_is_no_value_set_is_none(database: Database, state: State, code: str) -> None:
    """Given a concept that is neither an `A8` target nor flagged `Yes`, or a code the state holds no concept for, when
    it or a page of its members is asked for, then None: the members' page says whether the value set exists, so the
    members route needs no second query."""
    assert read(database, state, code) is None
    assert asked(database, state, code) is None


@pytest.mark.parametrize(
    ('code', 'expected'),
    [
        (MAIN, MAIN_MEMBERS),
        (UNFLAGGED, UNFLAGGED_MEMBERS),
        (NESTED, NESTED_MEMBERS),
        (FULL, FULL_MEMBERS),
        (EMPTY, []),
    ],
    ids=['with a nested value set', 'holding a value set', 'the nested one', 'exactly one page', 'none'],
)
def test_the_members_are_the_direct_a8_sources_by_code_number_each_with_its_document_or_none(
    database: Database, state: State, code: str, expected: list[str]
) -> None:
    """Given a value set, when all its members are asked for, then exactly its direct members by code number (C9 before
    C10), each with its stored document or None where the state holds no concept of it, `total` their number and no
    `after`."""
    documents = stored_documents(database, state)

    found = page(database, state, code)

    assert found.members == [value_sets.Member(member, documents.get(member)) for member in expected]
    assert (found.total, found.after) == (len(expected), None)


@pytest.mark.parametrize(
    ('after', 'limit', 'start', 'last'),
    [
        (None, 1, 0, False),
        ('C9', 1, 1, False),
        (GONE, 3, 2, False),
        ('C10002', 1, 206, True),
        (NESTED, 5, 207, True),
        (None, 207, 0, True),
        (None, 206, 0, False),
    ],
    ids=[
        'the first of one',
        'after C9 comes C10',
        'past a two-digit code',
        'the last of one',
        'past the last',
        'a limit equal to the total',
        'a limit one short of the total',
    ],
)
def test_a_page_of_members_starts_after_the_code_given_and_names_its_last_code_while_more_follow(  # noqa: PLR0913, PLR0917 - the case
    database: Database, state: State, after: str | None, limit: int, start: int, last: bool
) -> None:
    """Given a value set of 207 members, when a page of at most `limit` after the code `after` is asked for, then those
    that follow it by code number, `total` all 207, and `after` the page's last code unless no member follows."""
    found = page(database, state, MAIN, after=after, limit=limit)

    expected = MAIN_MEMBERS[start : start + limit]
    assert [member.code for member in found.members] == expected
    assert (found.total, found.after) == (207, None if last else expected[-1])


@pytest.mark.parametrize(
    'after',
    ['C11', f'C{10**30}', 'C12578', 'C800103'],
    ids=['no member', 'past every member', 'a concept', 'a source of another association to the value set'],
)
def test_a_page_of_members_after_a_code_that_is_no_member_is_refused(
    database: Database, state: State, after: str
) -> None:
    """Given a value set and a code that is none of its members, when a page after it is asked for, then
    `UnlistedKeyError`: a page follows only a row of its list."""
    with pytest.raises(queries.UnlistedKeyError, match='no row of the list'):
        _ = page(database, state, MAIN, after=after, limit=5)


class Handed:
    """The connection the queries are given, recording how many rows each round trip hands back to the service. It does
    not see what PostgreSQL reads or sorts to produce them."""

    def __init__(self, connection: asyncpg.Connection) -> None:
        self.connection: asyncpg.Connection = connection
        self.rows: list[int] = []

    async def fetch(self, *arguments: Any) -> list[asyncpg.Record]:  # noqa: ANN401 - as asyncpg takes them
        found = await self.connection.fetch(*arguments)
        self.rows.append(len(found))
        return found

    async def fetchrow(self, *arguments: Any) -> asyncpg.Record | None:  # noqa: ANN401
        found = await self.connection.fetchrow(*arguments)
        self.rows.append(int(found is not None))
        return found

    async def fetchval(self, *arguments: Any) -> Any:  # noqa: ANN401
        found = await self.connection.fetchval(*arguments)
        self.rows.append(1)
        return found


def handed[T](database: Database, work: Callable[[Any], Awaitable[T]]) -> tuple[T, list[int]]:
    """What `work` returns over a recording connection, and the rows of each of its round trips."""

    async def run(connection: asyncpg.Connection) -> tuple[T, list[int]]:
        recording = Handed(connection)
        return await work(recording), recording.rows

    return database.run(run)


@pytest.mark.parametrize('code', [SMALL, LARGE], ids=['N members', '4N members'])
def test_a_page_of_members_hands_back_at_most_a_page_of_rows_whatever_the_value_sets_size(
    database: Database, tmp_path: Path, code: str
) -> None:
    """Given a value set of N members and one of 4N, both longer than a page, when a first and a later page of 100 are
    read, then each is one round trip of 101 rows (the page and the one that says more follow), holds 100 members and
    states the exact total (D26). That round trip is the members route's whole read of the value set: whether it is
    one comes with the page, not from a second count."""
    state = load_value_sets(database, tmp_path, scaled=True)
    expected = SCALED_MEMBERS[code]

    for after, start in ((None, 0), (expected[9], 10)):
        found, rows = handed(
            database,
            lambda connection, after=after: value_sets.members(connection, state, code, after=after, limit=100),
        )

        assert found is not None
        assert [member.code for member in found.members] == expected[start : start + 100]
        assert found.total == len(expected)
        assert rows == [101], rows


@pytest.mark.parametrize('code', [SMALL, LARGE], ids=['N members', '4N members'])
def test_counting_a_value_sets_members_hands_back_one_row_whatever_its_size(
    database: Database, tmp_path: Path, code: str
) -> None:
    """Given a value set of N members and one of 4N, when each is asked for, then one round trip of one row, with the
    exact number of members (D26)."""
    state = load_value_sets(database, tmp_path, scaled=True)

    found, rows = handed(database, lambda connection: value_sets.value_set(connection, state, code))

    assert found is not None
    assert found[1] == len(SCALED_MEMBERS[code])
    assert rows == [1]


@pytest.mark.parametrize('limit', [0, -1])
def test_a_page_of_members_of_less_than_one_is_refused(database: Database, state: State, limit: int) -> None:
    """Given a limit below one, when members are asked for, then `QueryError`."""
    with pytest.raises(QueryError, match='limit'):
        _ = page(database, state, MAIN, limit=limit)


@pytest.mark.parametrize('query', ['value_set', 'members'])
def test_a_state_of_another_table_layout_is_refused(database: Database, state: State, query: str) -> None:
    """Given a state of another table layout, when either query is made of it, then `QueryError` naming the layout."""
    other = replace(state, layout=1)

    with pytest.raises(QueryError, match='layout 1'):
        _ = read(database, other, MAIN) if query == 'value_set' else page(database, other, MAIN)
