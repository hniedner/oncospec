"""The search route (A8): the concepts with a word of a text in one of their names, best first, paged by cursor (X4).

`oncospec.search` finds and orders them in the index file of the state, opened at the service's start; here are the
request, the page's items (A4's, read from the content state) and the limits. A search cannot be stopped once it runs,
so each has a thread of its own, at most `PLACES` at once, and its place is free again when the thread has ended, not
when the request has. One that has no place after `_WAIT` of its time is refused, not begun: under a load just above
what the places can do, each would else begin too late to be answered, and none would be. No connection of the store is
held while a search waits or runs.

A cursor is the JSON array ['search', terminology, version, the search, the number of hits served], where the search is
the first half of a SHA-256 over the text, the match, the index's build and its ranking: the hits keep their order only
within one build and one ranking.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
import hashlib
import json
import re
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import Literal
from typing import cast
from typing import final
from urllib.parse import quote

import asyncpg
from fastapi import Query
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import hierarchy
from oncospec import queries
from oncospec import store
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.search import Found
from oncospec.search import Index
from oncospec.search import QueryError
from oncospec.search import SearchError
from oncospec.search import open_index
from oncospec.service.answers import CURRENT_CACHE
from oncospec.service.answers import CursorParam
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.answers import read_headers
from oncospec.service.answers import tagged
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import cursor_parts
from oncospec.service.hierarchy import cursor_text
from oncospec.service.hierarchy import item_summary
from oncospec.service.hierarchy import resolved
from oncospec.service.problems import ProblemError
from oncospec.service.reads import RETRY_AFTER
from oncospec.service.reads import TIME_LIMITS
from oncospec.service.reads import ServiceError
from oncospec.service.reads import within
from oncospec.service.terminology import TERMINOLOGY
from oncospec.service.terminology import license_of
from oncospec.service.tracing import LOG
from oncospec.service.tracing import TRACE

if TYPE_CHECKING:
    from concurrent.futures import Future
    from pathlib import Path

    from oncospec.service.reads import Store

PAGE: Final = 20
"""The fixed page size of a search."""
PLACES: Final = 3
"""The most searches at once: they share one processor, and the dearest text of 200 characters takes it for half a
second."""

_WAIT: Final = 0.25
"""The share of A8's limit within which a search has to begin."""
_FILTERS: Final = ('status', 'property', 'valueSet')
"""The catalogue's filters, refused by name: a filter that is ignored would serve more than was asked for."""
_QUERY: Final = frozenset({'q', 'match', 'cursor'})
_RELEASE: Final = re.compile(f'{pattern("terminology").strip("^$")}@{pattern("version").strip("^$")}')
"""A cursor's release by form, checked before it is named in a problem: a forged one may hold any text."""

_TextParam = Annotated[str, Query(alias='q', pattern=pattern('searchText'), max_length=max_length('searchText'))]


@final
class _Places:
    """Threads for the searches, and a place for each."""

    def __init__(self) -> None:
        self._free: Final = asyncio.Semaphore(PLACES)
        self._threads: Final = ThreadPoolExecutor(PLACES, thread_name_prefix='search')

    async def search(self, index: Index, text: str, offset: int, begin_by: float) -> Found:
        async with asyncio.timeout_at(begin_by):
            _ = await self._free.acquire()
        loop = asyncio.get_running_loop()
        running = self._threads.submit(index.search, text, limit=PAGE, offset=offset)

        def ended(_search: Future[Found]) -> None:
            with suppress(RuntimeError):  # the loop is closed: the service has stopped before the search did
                _ = loop.call_soon_threadsafe(self._free.release)

        running.add_done_callback(ended)
        return await asyncio.wrap_future(running)

    def close(self) -> None:
        self._threads.shutdown(wait=False, cancel_futures=True)


@final
class Search:
    """The search route over the reader's store and the index files of `directory`; without one nothing is searched."""

    def __init__(self, reads: Store, directory: Path | None) -> None:
        self.reads: Final = reads
        self._directory: Final = directory
        self._indexes: Final[dict[str, Index]] = {}
        """By the SHA-256 of the state's manifest: a store made anew can give another content the same names."""
        self._places: _Places | None = None

    async def open(self) -> None:
        """Open the index of every loaded terminology state that has one; ServiceError where one cannot be served."""
        self._places = _Places()
        if self._directory is None:
            return
        if not self._directory.is_dir():
            raise ServiceError(f'{self._directory} is no directory of search indexes')
        try:
            async with cast('asyncpg.Pool', self.reads.pool).acquire() as connection:
                states = [entry for entry in await store.loaded(connection) if entry.state.kind == TERMINOLOGY]
        except (OSError, asyncpg.PostgresError) as error:
            reason = f'{type(error).__name__} {error}'.strip()
            raise ServiceError(f'PostgreSQL does not say which states are loaded: {reason}') from error
        try:
            opened = {
                entry.manifest_sha256: await asyncio.to_thread(open_index, self._directory, entry) for entry in states
            }
        except SearchError as error:
            raise ServiceError(str(error)) from error
        self._indexes.update({digest: index for digest, index in opened.items() if index is not None})

    def close(self) -> None:
        if self._places is not None:
            self._places.close()

    async def get_concepts(  # noqa: PLR0913 - the request, the path's two parts and the query's three
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
        *,
        text: _TextParam,
        match: Annotated[Literal['any'], Query()],
        cursor: CursorParam = None,
    ) -> Response:
        """A8: a page of the concepts of the state `t@v` with a word of `text` in one of their names, best first."""
        _check_filters(request)
        check_query(request, _QUERY)
        until = asyncio.get_running_loop().time() + TIME_LIMITS['A8']
        async with within(self.reads, 'A8', until=until) as read:
            state, answer = await resolved(read, t, v)
            loaded = {entry.state: entry.manifest_sha256 for entry in await store.loaded(read.connection)}
        index = self._indexes.get(loaded.get(state, ''))
        if index is None:
            detail = f'no search index of {state.source}@{state.version} is served'
            raise ProblemError('search-not-built', detail, answer)
        search = _search_id(text, match, index)
        offset = 0 if cursor is None else _offset(cursor, search, state, answer)
        found = await self._found(index, text, offset, until, answer)
        if offset and offset >= found.total:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        async with within(self.reads, 'A8', until=until, state=answer) as read:
            items = await hierarchy.counted(read.connection, state, [hit.code for hit in found.hits])
        served = offset + PAGE
        next_cursor = (
            cursor_text(['search', state.source, state.version, search, served]) if served < found.total else None
        )
        pinned = f'/terminology/{t}@{state.version}/concepts:search'
        asked = f'{pinned}?q={quote(text, safe="")}&match={match}'
        body = {
            'state': answer,
            'license': license_of(answer),
            'q': text,
            'match': match,
            'ranking': index.ranking,
            'hits': [
                {**item_summary(it.code, it.document), 'childCount': it.children, 'matched': hit.kind}
                for it, hit in zip(items, found.hits, strict=True)
            ],
            'total': found.total,
            'next': None if next_cursor is None else f'{asked}&cursor={next_cursor}',
            'nextCursor': next_cursor,
        }
        # An index can be made again for the same release, so no answer is kept for longer than a `current` read's.
        return tagged(request, body, read_headers(request, v, pinned) | {'Cache-Control': CURRENT_CACHE})

    async def _found(self, index: Index, text: str, offset: int, until: float, answer: dict[str, str]) -> Found:
        try:
            async with asyncio.timeout_at(until):
                begin_by = until - (1 - _WAIT) * TIME_LIMITS['A8']
                found = await cast('_Places', self._places).search(index, text, offset, begin_by)
        except QueryError as error:
            raise ProblemError('invalid-request', f"the query's q cannot be searched: {error}", answer) from error
        except (TimeoutError, SearchError) as error:
            LOG.warning('no search (%s): %s', TRACE.get(), str(error) or f'no answer within {TIME_LIMITS["A8"]} s')
            detail = 'the search has no answer now; try again later'
            raise ProblemError('search-unavailable', detail, answer, {'Retry-After': RETRY_AFTER}) from error
        if found.words_not_searched:
            detail = "the query's q holds more than 64 words"
            raise ProblemError('invalid-request', detail, answer)
        return found


def _check_filters(request: Request) -> None:
    """A problem where the query names one of the catalogue's filters: none is built yet."""
    asked = [name for name in _FILTERS if name in request.query_params]
    if asked:
        raise ProblemError('filter-not-built', f'the filter {", ".join(asked)} is not built')


def _search_id(text: str, match: str, index: Index) -> str:
    asked = json.dumps([text, match, index.build_id, index.ranking]).encode()
    return hashlib.sha256(asked).hexdigest()[:32]


def _offset(cursor: str, search: str, state: store.State, answer: dict[str, str]) -> int:
    """The number of hits served before, from a cursor of this search, release and index; else a problem."""
    match cursor_parts(cursor):
        case ['search', str(terminology), str(version), str(of), int(served)] if _RELEASE.fullmatch(
            f'{terminology}@{version}'
        ):
            if (terminology, version) != (state.source, state.version):
                detail = f'the cursor continues {terminology}@{version}, not {state.source}@{state.version}'
            elif of != search:
                detail = 'the cursor continues a search for another text, or in another index'
            elif type(served) is bool or served <= 0 or served % PAGE or served > queries.DEEPEST:
                detail = NOT_ISSUED
            else:
                return served
        case _:
            detail = NOT_ISSUED
    raise ProblemError('invalid-request', detail, answer)
