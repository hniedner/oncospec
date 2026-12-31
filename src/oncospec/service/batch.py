"""The batch read (A3): concepts by code, many at once, one result for every key sent, in the order sent.

The body's rules, and the order of their checks, are `keys`'; after them the query is checked, then the state. `view`
is therefore read here, not by FastAPI, which would check it before the body. The keys of code form are read in one
query within A3's time limit. Each result is `found` with A2's concept in the asked view, `not-found`, or `malformed`;
nothing is cut.
"""

import json
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import JSONResponse
from fastapi.responses import Response

from oncospec import store
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.keys import code_keys
from oncospec.service.keys import invalid
from oncospec.service.keys import posted_keys
from oncospec.service.keys import unfound
from oncospec.service.reads import readable
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.terminology import TERMINOLOGY
from oncospec.service.terminology import concept_view
from oncospec.service.terminology import license_of

if TYPE_CHECKING:
    import asyncpg
    from asyncpg.pool import PoolConnectionProxy

    from oncospec.service.reads import Store

ROUTE: Final = '/terminology/{t}@{v}/concepts:batchGet'
_VIEWS: Final = ('summary', 'full')
_QUERY: Final = frozenset({'view'})
_DOCUMENTS: Final = (
    'select (select document->>\'date\' from "{schema}".release),'
    ' array(select document from "{schema}".concepts where code = any($1::text[]))'
)


def _view(request: Request) -> str:
    check_query(request, _QUERY)
    view = request.query_params.get('view', 'summary')
    if view not in _VIEWS:
        raise invalid(f"the query's view is one of {', '.join(_VIEWS)}")
    return view


def _result(key: str, documents: dict[str, dict[str, object]], view: str) -> dict[str, object]:
    if key not in documents:
        return unfound(key)
    return {'key': key, 'outcome': 'found', 'concept': concept_view(documents[key], view)}


async def documents(
    connection: PoolConnectionProxy, state: store.State, codes: list[str]
) -> tuple[dict[str, dict[str, object]], str | None]:
    """The stored documents of those of `codes` the state holds, by code, and the release's date."""
    row = cast('asyncpg.Record', await connection.fetchrow(_DOCUMENTS.format(schema=state.schema), codes))
    date, stored = cast('tuple[str | None, list[str]]', tuple(row))
    found = [cast('dict[str, object]', json.loads(document)) for document in stored]
    return {cast('str', document['code']): document for document in found}, date


class Batch:
    """The batch route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_concepts(
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
    ) -> Response:
        """A3: one result for each key of the body's `codes`, at its position, from the state `t@v`."""
        keys = await posted_keys(request)
        view = _view(request)
        held, state = await self._read(t, v, code_keys(keys))
        body = {
            'state': state,
            'license': license_of(state),
            'view': view,
            'results': [_result(key, held, view) for key in keys],
        }
        return JSONResponse(body, headers={'Cache-Control': 'no-store'})

    async def _read(
        self, terminology: str, version: str, codes: list[str]
    ) -> tuple[dict[str, dict[str, object]], dict[str, str]]:
        """The stored documents of those of `codes` the state holds, by code, and the answer's state."""
        async with within(self.reads, 'A3') as read:
            state = readable(
                await store.resolve(read.connection, terminology, version, kind=TERMINOLOGY), terminology, version
            )
            read.state = state_answer(state)
            held, date = await documents(read.connection, state, codes)
        return held, state_answer(state, date)
