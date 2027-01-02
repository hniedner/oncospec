"""The search route (A8): the concepts with the words of a text in their names, best first, paged by cursor (X4).

`oncospec.search` finds and orders them in the index file of the state, opened at the service's start; here are the
request, the page's items (A4's, read from the content state) and the limits. The searches run in processes of their
own (`search_processes`), one in each at a time. One that finds no free place until `WAIT` of its time has passed is
refused, not begun: under a load just above what the places can do, each would else begin too late to be answered, and
none would be. No connection of the store is held while a search waits or runs.

A cursor is the JSON array ['search', terminology, version, the search, the number of hits served], where the search is
the first half of a SHA-256 over the text, the match, the filters, the index's build and its ranking: the hits keep
their order only within one build and one ranking.
"""

import asyncio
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
from oncospec.service.answers import CursorParam
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.answers import read_headers
from oncospec.service.answers import tagged
from oncospec.service.filters import FILTERS
from oncospec.service.filters import REPEATED
from oncospec.service.filters import Narrowed
from oncospec.service.filters import as_kept
from oncospec.service.filters import as_query
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import cursor_parts
from oncospec.service.hierarchy import cursor_text
from oncospec.service.hierarchy import found_items
from oncospec.service.hierarchy import resolved
from oncospec.service.problems import ProblemError
from oncospec.service.reads import RETRY_AFTER
from oncospec.service.reads import TIME_LIMITS
from oncospec.service.reads import ServiceError
from oncospec.service.reads import within
from oncospec.service.search_processes import ProcessEndedError
from oncospec.service.search_processes import SearchProcesses
from oncospec.service.terminology import TERMINOLOGY
from oncospec.service.terminology import license_of
from oncospec.service.tracing import LOG
from oncospec.service.tracing import TRACE

if TYPE_CHECKING:
    from pathlib import Path

    from oncospec.search import Filters
    from oncospec.search import WordMatch
    from oncospec.service.filters import Checked
    from oncospec.service.reads import Store

SEARCH_PROCESSES: Final = 4
"""The search processes where nothing else is asked for: the most searches at once (D41)."""
PAGE: Final = 20
"""The fixed page size of a search."""
WAIT: Final = 0.25
"""The share of a search's limit, from the request's start, after which a search that has no place yet is refused."""
_QUERY: Final = frozenset({'q', 'match', 'cursor'}) | FILTERS
_RELEASE: Final = re.compile(f'{pattern("terminology").strip("^$")}@{pattern("version").strip("^$")}')
"""A cursor's release by form, checked before it is named in a problem: a forged one may hold any text."""

TextParam = Annotated[str, Query(alias='q', pattern=pattern('searchText'), max_length=max_length('searchText'))]


@final
class Search:
    """The search route over the reader's store and the index files of `directory`; without one nothing is searched."""

    def __init__(self, reads: Store, directory: Path | None, processes: int = SEARCH_PROCESSES) -> None:
        self.reads: Final = reads
        self._directory: Final = directory
        self._indexes: Final[dict[str, Index]] = {}
        """By the SHA-256 of the state's manifest: a store made anew can give another content the same names."""
        self._number: Final = processes
        self._processes: SearchProcesses | None = None

    async def open(self) -> None:
        """Open the index of every loaded terminology state that has one; ServiceError where one cannot be served."""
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
        _name_unindexed(states, opened)
        self._indexes.update({digest: index for digest, index in opened.items() if index is not None})

    def holds(self, entry: store.Loaded) -> bool:
        """Whether the names of the loaded state can be searched."""
        return entry.manifest_sha256 in self._indexes

    async def start(self) -> None:
        """Start the search processes over the opened indexes, if there are any, and wait until each can search;
        ServiceError where one cannot."""
        if self._indexes:
            self._processes = SearchProcesses(
                self._number, {index.path: index.build_id for index in self._indexes.values()}
            )
            try:
                await self._processes.ready()
            except SearchError as error:
                raise ServiceError(str(error)) from error

    async def close(self) -> None:
        if self._processes is not None:
            await self._processes.close()

    async def get_concepts(  # noqa: PLR0913 - the request, the path's two parts and the query's three
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
        *,
        text: TextParam,
        match: Annotated[Literal['any', 'all'], Query()],
        cursor: CursorParam = None,
        narrowed: Narrowed,
    ) -> Response:
        """A8: a page of the concepts of the state `t@v` with any word of `text` in their names, or all its words in
        one name, as `match` asks, that pass the filters, best first."""
        check_query(request, _QUERY, REPEATED)
        until = asyncio.get_running_loop().time() + TIME_LIMITS['A8']
        async with within(self.reads, 'A8', until=until) as read:
            state, answer = await resolved(read, t, v)
            loaded = {entry.state: entry.manifest_sha256 for entry in await store.loaded(read.connection)}
            filters = await narrowed.checked(read.connection, state, answer)
        index = self._indexes.get(loaded.get(state, ''))
        if index is None:
            detail = f'no search index of {state.source}@{state.version} is served'
            raise ProblemError('search-not-built', detail, answer)
        search = _search_id(text, match, filters, index)
        offset = 0 if cursor is None else served_before(cursor, ('search', search), state, answer)
        found = await self._found(index, text, offset, until, answer, filters=as_kept(filters), match=match)
        if offset and offset >= found.total:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        async with within(self.reads, 'A8', until=until, state=answer) as read:
            held = await hierarchy.counted(read.connection, state, [hit.code for hit in found.hits])
        items = found_items(held, f'the index of {state.source}@{state.version}')
        served = offset + PAGE
        next_cursor = (
            cursor_text(['search', state.source, state.version, search, served]) if served < found.total else None
        )
        pinned = f'/terminology/{t}@{state.version}/concepts:search'
        asked = f'{pinned}?q={quote(text, safe="")}&match={match}{as_query(filters)}'
        body = {
            'state': answer,
            'license': license_of(answer),
            'q': text,
            'match': match,
            'filters': filters,
            'ranking': index.ranking_of(match),
            'hits': [{**item, 'matched': hit.kind} for item, hit in zip(items, found.hits, strict=True)],
            'total': found.total,
            'next': None if next_cursor is None else f'{asked}&cursor={next_cursor}',
            'nextCursor': next_cursor,
        }
        return tagged(request, body, read_headers(request, v, pinned))

    async def _found(  # noqa: PLR0913 - the search's five parts, its end and what a problem names
        self,
        index: Index,
        text: str,
        offset: int,
        until: float,
        answer: dict[str, str],
        *,
        filters: Filters,
        match: WordMatch,
    ) -> Found:
        try:
            async with asyncio.timeout_at(until):
                begin_by = until - (1 - WAIT) * TIME_LIMITS['A8']
                processes = cast('SearchProcesses', self._processes)
                found = await processes.search(
                    index.path, text, (PAGE, offset), begin_by, until, filters=filters, match=match
                )
        except QueryError as error:
            raise ProblemError('invalid-request', f"the query's q cannot be searched: {error}", answer) from error
        except (TimeoutError, SearchError) as error:
            if not isinstance(error, ProcessEndedError):
                LOG.warning('no search (%s): %s', TRACE.get(), str(error) or f'no answer within {TIME_LIMITS["A8"]} s')
            detail = 'the search has no answer now; try again later'
            raise ProblemError('search-unavailable', detail, answer, {'Retry-After': RETRY_AFTER}) from error
        if found.words_not_searched:
            detail = "the query's q holds more than 64 words"
            raise ProblemError('invalid-request', detail, answer)
        return found


def _name_unindexed(states: list[store.Loaded], opened: dict[str, Index | None]) -> None:
    """The log names each loaded release that no index file was found for."""
    for entry in states:
        if opened[entry.manifest_sha256] is None:
            source, version = entry.state.source, entry.state.version
            LOG.warning('%s@%s has no search index: that release is not searched by words', source, version)


def _search_id(text: str, match: str, filters: Checked, index: Index) -> str:
    # `index.ranking` is that of `any` whatever `match` is, so `match` alone tells the two searches apart
    asked = json.dumps([text, match, filters, index.build_id, index.ranking], sort_keys=True).encode()
    return hashlib.sha256(asked).hexdigest()[:32]


def served_before(
    cursor: str, search: tuple[str, str], state: store.State, answer: dict[str, str], *, most: int = queries.DEEPEST
) -> int:
    """The number of hits served before, at most `most`, from a cursor of this `search` (the kind of search, and what
    was asked of which index), and release; else a problem."""
    match cursor_parts(cursor):
        case [str(kind), str(terminology), str(version), str(of), int(served)] if kind == search[0] and (
            _RELEASE.fullmatch(f'{terminology}@{version}')
        ):
            if (terminology, version) != (state.source, state.version):
                detail = f'the cursor continues {terminology}@{version}, not {state.source}@{state.version}'
            elif of != search[1]:
                detail = 'the cursor continues a search for another text or other filters, or in another index'
            elif served <= 0 or served % PAGE or served > most:
                detail = NOT_ISSUED
            else:
                return served
        case _:
            detail = NOT_ISSUED
    raise ProblemError('invalid-request', detail, answer)
