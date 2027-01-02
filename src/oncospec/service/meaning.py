"""The search by words and by meaning (S1): the concepts nearest to a text, best first, paged by cursor (X4).

`oncospec.meaning` finds and orders them in the index of the release, in PostgreSQL; here are the request, the page's
items (A4's, read from the content state) and the limits. PostgreSQL compares the vectors and the model computes outside
Python's lock, so the searches run in threads, `PLACES` at once, each over a connection of its own. As in A8, one that
finds no free place until `WAIT` of its time has passed is refused, not begun, and a place is free again when its search
has ended, not when its request has. A search ends by itself: the server stops each statement at the time limit, and a
server that says nothing for longer loses the connection.

A cursor is the JSON array ['near', terminology, version, the search, the number of hits served], where the search is
the first half of a SHA-256 over the text, the filters, the index's build, its ranking and its model.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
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
from oncospec import store
from oncospec.connections import SEARCHING
from oncospec.connections import Connections
from oncospec.connections import Lent
from oncospec.meaning import OFFERED
from oncospec.meaning import MeaningIndex
from oncospec.meaning import Nearest
from oncospec.meaning import UnfitError
from oncospec.meaning import has_index
from oncospec.meaning import require_searchable
from oncospec.meaning import tables_of
from oncospec.search import QueryError
from oncospec.search import SearchError
from oncospec.service.answers import CursorParam
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.filters import FILTERS
from oncospec.service.filters import REPEATED
from oncospec.service.filters import Narrowed
from oncospec.service.filters import as_kept
from oncospec.service.filters import as_query
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import cursor_text
from oncospec.service.hierarchy import found_items
from oncospec.service.hierarchy import resolved
from oncospec.service.problems import ProblemError
from oncospec.service.reads import RETRY_AFTER
from oncospec.service.reads import TIME_LIMITS
from oncospec.service.reads import ServiceError
from oncospec.service.reads import reader_credentials
from oncospec.service.reads import within
from oncospec.service.references import ReleaseParam  # noqa: TC001 (FastAPI resolves a route's annotations)
from oncospec.service.search import PAGE
from oncospec.service.search import WAIT
from oncospec.service.search import TextParam
from oncospec.service.search import served_before
from oncospec.service.terminology import TERMINOLOGY
from oncospec.service.terminology import license_of
from oncospec.service.tracing import LOG
from oncospec.service.tracing import TRACE

if TYPE_CHECKING:
    from terminology_semantic_index.embeddings import EmbeddingProvider
    from terminology_semantic_index.postgres_store import PostgresStore

    from oncospec.search import Filters
    from oncospec.service.filters import Checked
    from oncospec.service.reads import Store

PLACES: Final = 4
"""The searches at once: each takes three processes of the server (D44)."""
_ROUTE: Final = '/semantic/search'
_QUERY: Final = frozenset({'q', 'types', 'mode', 'terminology', 'cursor'}) | FILTERS
_ELSEWHERE: Final = {
    'lexical': 'the mode lexical is not built here: /terminology/{t}@{v}/concepts:search is the search by words',
    'semantic': 'the mode semantic is not built: hybrid searches by words and by meaning',
}
"""The catalogue's other modes, each refused with where to go instead."""
_SILENCE: Final = 0.5
"""How much longer than a statement's limit a server may say nothing, in seconds: it stops a statement itself before."""
_OPENING: Final = 120.0
"""The limit of a statement at the start, in seconds: every text of an index is counted then, which takes a whole
release 1.5 s, and many times that when the server has just started and reads all from the disk (D44)."""


_WITHOUT: Final = 'that release is not searched by meaning'


@final
class Meaning:
    """The route over the reader's store, with `model`; without one nothing is searched by meaning."""

    def __init__(self, reads: Store, model: EmbeddingProvider | None) -> None:
        self._reads: Final = reads
        self._model: Final = model
        self._indexes: Final[dict[store.State, MeaningIndex]] = {}
        self._connections: Connections | None = None
        self._threads: Final = ThreadPoolExecutor(PLACES, thread_name_prefix='meaning')
        self._free: Final = asyncio.Semaphore(PLACES)

    async def open(self) -> None:
        """Open the index by meaning of every loaded terminology state that has one; ServiceError where one cannot be
        served."""
        if self._model is None:
            return
        user, password = reader_credentials()
        self._connections = _limited(user, password, _OPENING)
        states = await self._indexed()
        for entry in states:
            await self._add(entry, self._model, tables_of(entry.state, self._lend, user))
        self._connections.close()
        self._connections = _limited(user, password, TIME_LIMITS['S1'])

    async def _indexed(self) -> list[store.Loaded]:
        """The loaded terminology states that have an index by meaning; the log names the others."""
        try:
            async with cast('asyncpg.Pool', self._reads.pool).acquire() as connection:
                loaded = [entry for entry in await store.loaded(connection) if entry.state.kind == TERMINOLOGY]
                states = [entry for entry in loaded if await has_index(connection, entry.state)]
        except (OSError, asyncpg.PostgresError) as error:
            reason = f'{type(error).__name__} {error}'.strip()
            raise ServiceError(f'PostgreSQL does not say which states are loaded: {reason}') from error
        for entry in loaded:
            if entry not in states:
                LOG.warning('%s@%s has no index by meaning: %s', entry.state.source, entry.state.version, _WITHOUT)
        return states

    def _lend(self) -> Lent:
        return cast('Connections', self._connections)()

    async def _add(self, entry: store.Loaded, model: EmbeddingProvider, tables: PostgresStore) -> None:
        """Serve the index of `entry`; the release is served without it where it does not fit: an exchange of the
        model must not stop everything else."""
        try:
            self._indexes[entry.state] = await asyncio.to_thread(MeaningIndex, entry, model, tables)
        except UnfitError as error:
            LOG.warning('%s: %s', error, _WITHOUT)
        except SearchError as error:
            raise ServiceError(str(error)) from error

    def holds(self, entry: store.Loaded) -> bool:
        """Whether the loaded state can be searched by meaning."""
        return entry.state in self._indexes

    async def close(self) -> None:
        """Wait for the searches that still run, a few seconds at most, and close the connections."""
        await asyncio.to_thread(self._threads.shutdown)
        if self._connections is not None:
            self._connections.close()

    async def get_concepts(  # noqa: PLR0913 - the request and the query's five
        self,
        request: Request,
        *,
        text: TextParam,
        types: Annotated[Literal['concept'], Query()],
        mode: Annotated[Literal['hybrid', 'lexical', 'semantic'], Query()],
        terminology: ReleaseParam = None,
        narrowed: Narrowed,
        cursor: CursorParam = None,
    ) -> Response:
        """S1: a page of the concepts nearest to `text` of those that pass the filters, by its words and its meaning,
        best first."""
        check_query(request, _QUERY, REPEATED)
        if mode in _ELSEWHERE:
            raise ProblemError('invalid-request', _ELSEWHERE[mode])
        asked = terminology or 'ncit@current'
        until = asyncio.get_running_loop().time() + TIME_LIMITS['S1']
        async with within(self._reads, 'S1', until=until) as read:
            state, answer = await resolved(read, *asked.split('@', 1))
            filters = await narrowed.checked(read.connection, state, answer)
        index = self._indexes.get(state)
        if index is None:
            detail = f'no index by meaning of {state.source}@{state.version} is served'
            raise ProblemError('search-not-built', detail, answer)
        search = _search_id(text, filters, index)
        offset = 0 if cursor is None else served_before(cursor, ('near', search), state, answer, most=OFFERED - 1)
        found = await self._found(index, text, offset, until, answer, filters=as_kept(filters))
        if offset and offset >= found.offered:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        async with within(self._reads, 'S1', until=until, state=answer) as read:
            held = await hierarchy.counted(read.connection, state, [hit.code for hit in found.hits])
        items = found_items(held, f'the index by meaning of {state.source}@{state.version}')
        served = offset + PAGE
        next_cursor = (
            cursor_text(['near', state.source, state.version, search, served]) if served < found.offered else None
        )
        path = f'{_ROUTE}?q={quote(text, safe="")}&types={types}&mode={mode}&terminology={state.source}@{state.version}'
        path += as_query(filters)
        body = {
            'state': answer,
            'license': license_of(answer),
            'q': text,
            'types': [types],
            'mode': mode,
            'filters': filters,
            'ranking': index.ranking,
            'model': index.model,
            'texts': index.texts,
            'hits': [
                {
                    'type': 'concept',
                    **item,
                    'found': 'words-and-meaning' if index.holds_a_word(it.document, hit, text) else 'meaning',
                    'matched': hit.kind,
                    'text': hit.text,
                }
                for it, item, hit in zip(held, items, found.hits, strict=True)
            ],
            'offered': found.offered,
            'next': None if next_cursor is None else f'{path}&cursor={next_cursor}',
            'nextCursor': next_cursor,
        }
        return tagged(request, body, _located(asked, path, cursor))

    async def _found(  # noqa: PLR0913 - the search's four parts, its end and what a problem names
        self, index: MeaningIndex, text: str, offset: int, until: float, answer: dict[str, str], *, filters: Filters
    ) -> Nearest:
        await self._place(text, until, answer)
        try:
            searching = asyncio.get_running_loop().run_in_executor(self._threads, _search, index, text, offset, filters)
            searching.add_done_callback(self._ended)
            async with asyncio.timeout_at(until):
                found = await asyncio.shield(searching)
        except QueryError as error:
            raise ProblemError('invalid-request', f"the query's q cannot be searched: {error}", answer) from error
        except SearchError as error:
            raise _no_answer(str(error), answer) from error
        except TimeoutError as error:
            # Small words are what costs most (D44).
            detail = 'the search took too long; try fewer or rarer words, or again later'
            raise _no_answer(f'no answer within {TIME_LIMITS["S1"]} s', answer, detail) from error
        return found

    async def _place(self, text: str, until: float, answer: dict[str, str]) -> None:
        """Take one of the four places for `text`, if it can be searched at all."""
        try:
            require_searchable(text)
            async with asyncio.timeout_at(until - (1 - WAIT) * TIME_LIMITS['S1']):
                _ = await self._free.acquire()
        except QueryError as error:
            raise ProblemError('invalid-request', f"the query's q cannot be searched: {error}", answer) from error
        except TimeoutError as error:
            raise _no_answer('no free place', answer) from error

    def _ended(self, searching: asyncio.Future[Nearest]) -> None:
        self._free.release()
        _ = searching.cancelled() or searching.exception()  # taken here: its request may be gone


def _no_answer(
    reason: str, answer: dict[str, str], detail: str = 'the search has no answer now; try again later'
) -> ProblemError:
    """The problem for the caller; `reason` is for the log alone."""
    LOG.warning('no search (%s): %s', TRACE.get(), reason)
    return ProblemError('search-unavailable', detail, answer, {'Retry-After': RETRY_AFTER})


def _limited(user: str, password: str, limit: float) -> Connections:
    """Connections to search on, where the server stops each statement after `limit` seconds."""
    settings = {**SEARCHING, 'statement_timeout': str(round(limit * 1000))}
    return Connections(user, password, settings, silence=limit + _SILENCE)


def _search(index: MeaningIndex, text: str, offset: int, filters: Filters) -> Nearest:
    return index.search(text, limit=PAGE, offset=offset, filters=filters)


def _search_id(text: str, filters: Checked, index: MeaningIndex) -> str:
    asked = json.dumps([text, filters, index.build_id, index.ranking, index.model], sort_keys=True).encode()
    return hashlib.sha256(asked).hexdigest()[:32]


def _located(asked: str, path: str, cursor: str | None) -> dict[str, str]:
    """The same read with the release that was chosen, where the request did not name one by its version."""
    if not asked.endswith('@current'):
        return {}
    return {'Content-Location': path if cursor is None else f'{path}&cursor={cursor}'}
