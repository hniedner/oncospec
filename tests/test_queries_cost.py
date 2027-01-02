# pyright: reportAny=false
"""The cost of a page (#84; D26, "a small request causes huge work"): the rows a paged query of the read store hands
back to the service are bounded by the page asked, not by the length of the list.

The bound is the queries' own contract: the page and one more row, which says whether another page follows. It is held
at lists of N and 4N entries, for the first page and for the page reached by `after`. The pages themselves cannot show
this, because the service cuts them to `limit` too.

This counts rows that reach the service, not the work PostgreSQL does to produce them: every page still costs the whole
list there (D26, A4), and the full-release check scripts hold its time. `complete` is not here: it returns every row it
reads, so a read beyond its limit shows in its answer (test_queries.py).
"""

from typing import TYPE_CHECKING
from typing import Final
from typing import cast

import pytest

from oncospec import hierarchy
from oncospec import queries
from oncospec import usage
from oncospec.usage import Asked
from tests.hierarchy_support import Sized
from tests.hierarchy_support import load_sized
from tests.usage_support import OBJECT_CLASS
from tests.usage_support import build_usage_state
from tests.usage_support import load_state
from tests.usage_support import use_line

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from pathlib import Path

    import asyncpg

    from oncospec.hierarchy import ReachedPage
    from oncospec.hierarchy import RelatedPage
    from oncospec.queries import Connection
    from oncospec.queries import SearchPage
    from oncospec.store import State
    from oncospec.usage import UsagePage
    from tests.store_support import Database

    type Page = RelatedPage | ReachedPage | SearchPage | UsagePage

LIMIT: Final = 5
N: Final = 20
"""More than two pages and a row, so that the page reached by `after` also has more behind it than it may read."""
LISTS: Final = (Sized(N, 'C900001', 'C900002', 'zzsmall'), Sized(4 * N, 'C900003', 'C900004', 'zzlarge'))


class Recorder:
    """A connection that keeps, for each query sent through it, the number of rows handed back."""

    def __init__(self, connection: asyncpg.Connection) -> None:
        self._connection: Final = connection
        self.rows: Final[list[int]] = []

    async def fetch(self, query: str, *arguments: object) -> list[asyncpg.Record]:
        rows = await self._connection.fetch(query, *arguments)
        self.rows.append(len(rows))
        return rows

    async def fetchrow(self, query: str, *arguments: object) -> asyncpg.Record | None:
        row = await self._connection.fetchrow(query, *arguments)
        self.rows.append(int(row is not None))
        return row


def _entries(page: Page) -> int:
    if isinstance(page, hierarchy.RelatedPage):
        return len(page.related)
    if isinstance(page, hierarchy.ReachedPage):
        return len(page.reached)
    if isinstance(page, queries.SearchPage):
        return len(page.hits)
    return len(page.entries)


def _read(database: Database, ask: Callable[[Connection], Awaitable[Page]]) -> tuple[Page, list[int]]:
    """The page `ask` answers and the rows each of its queries handed back."""

    async def run(connection: asyncpg.Connection) -> tuple[Page, list[int]]:
        recorder = Recorder(connection)
        page = await ask(cast('Connection', cast('object', recorder)))
        return page, recorder.rows

    return database.run(run)


type Query = Callable[[Connection, State, Sized, Page | None], Awaitable[Page]]
"""A page of one list of `Sized`: the first, or the one after the page given."""

type Ask = Callable[[Page | None], Callable[[Connection], Awaitable[Page]]]
"""A list's first page (given None) or the page after the one given."""

PAGED: Final[dict[str, tuple[Query, int]]] = {
    'parents': (
        lambda c, state, sized, last: hierarchy.parents(
            c, state, sized.sink, after=cast('RelatedPage', last).after if last else None, limit=LIMIT
        ),
        1,
    ),
    'children': (
        lambda c, state, sized, last: hierarchy.children(
            c, state, sized.hub, after=cast('RelatedPage', last).after if last else None, limit=LIMIT
        ),
        1,
    ),
    'ancestors': (
        lambda c, state, sized, last: hierarchy.ancestors(
            c, state, sized.sink, after=cast('ReachedPage', last).after if last else None, limit=LIMIT
        ),
        1,
    ),
    'descendants': (
        lambda c, state, sized, last: hierarchy.descendants(
            c, state, sized.hub, after=cast('ReachedPage', last).after if last else None, limit=LIMIT
        ),
        1,
    ),
    'search by a text': (
        lambda c, state, sized, last: queries.search(
            c,
            state,
            text=sized.word,
            match='words',
            after=cast('SearchPage', last).after if last else None,
            limit=LIMIT,
        ),
        1,
    ),
    'search by a filter alone': (
        lambda c, state, sized, last: queries.search(
            c,
            state,
            text=None,
            match='words',
            prop='P363',
            value=sized.word,
            after=cast('SearchPage', last).after if last else None,
            limit=LIMIT,
        ),
        2,  # the filter's check, then the page
    ),
}
"""Each paged query of the terminology state, with the number of queries one page takes."""


def _assert_bounded(database: Database, asks: dict[int, Ask], queries_per_page: int) -> None:
    """Given lists of the sizes `asks` is keyed by, when the first page of `LIMIT` and the next are asked, then each
    page holds `LIMIT` entries of the whole list and says more follow, and no query handed back more than `LIMIT + 1`
    rows."""
    handed: dict[tuple[int, str], list[int]] = {}
    for size, ask in asks.items():
        last: Page | None = None
        for which in ('first page', 'next page'):
            last, handed[size, which] = _read(database, ask(last))
            assert (last.total, _entries(last), last.after is not None) == (size, LIMIT, True), (size, which)

    assert [len(rows) for rows in handed.values()] == [queries_per_page] * len(handed), handed
    over = {key: rows for key, rows in handed.items() if max(rows) > LIMIT + 1}
    assert not over, f'rows handed back by (list size, page), more than limit + 1 = {LIMIT + 1}: {over}'


@pytest.mark.parametrize('name', PAGED)
def test_a_page_hands_the_service_at_most_one_row_beyond_its_limit_however_long_the_list(
    database: Database, tmp_path: Path, name: str
) -> None:
    state = load_sized(database, tmp_path, LISTS)
    query, queries_per_page = PAGED[name]

    def asked(sized: Sized) -> Ask:
        return lambda last: lambda c: query(c, state, sized, last)

    _assert_bounded(database, {sized.size: asked(sized) for sized in LISTS}, queries_per_page)


def test_a_usage_page_hands_the_service_at_most_one_row_beyond_its_limit_however_long_the_list(
    database: Database, tmp_path: Path
) -> None:
    """A row of usage is one use of a data element, so each data element here has one."""
    terminology = load_sized(database, tmp_path, LISTS)
    lines = [
        use_line(sized.hub, OBJECT_CLASS, ('500', '1'), (str(1000 * index + number), '1'))
        for index, sized in enumerate(LISTS, start=1)
        for number in range(sized.size)
    ]
    registry = load_state(database, build_usage_state(tmp_path / 'cadsr', lines))

    def asked(sized: Sized) -> Ask:
        return lambda last: (
            lambda c: usage.usage(
                c,
                terminology,
                registry,
                Asked(sized.hub, descendants=False),
                after=cast('UsagePage', last).after if last else None,
                limit=LIMIT,
                most=LIMIT,
            )
        )

    _assert_bounded(database, {sized.size: asked(sized) for sized in LISTS}, 1)
