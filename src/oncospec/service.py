"""The HTTP service: A2, a concept by code, from a loaded content state, as `spec/openapi.yaml` states it.

A concept answer names its content state (X1) and carries the licence statement (X8); every failure is an RFC 9457
problem of one of the contract's types, with `Cache-Control: no-store` (X2, `docs/DECISIONS.md`, D16), and a problem
raised once the request's state is resolved names that state, except `internal`, which says nothing beyond its type.
The contract itself is served at `/openapi.json` (X12) and is not one of its own paths until P5 enters whole.

The service reads as the reader role only: user and password come from `ONCOSPEC_READER_USER` and
`ONCOSPEC_READER_PASSWORD`, never from `PGUSER`, and it refuses to start as a superuser or in a session that is not
read-only (D16). Host, port and database come from the libpq variables, which asyncpg reads itself.
"""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import json
import logging
import os
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import Literal
from typing import cast

import asyncpg
from fastapi import FastAPI
from fastapi import Path
from fastapi import Query
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
import uvicorn

from oncospec import contract
from oncospec import store

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from collections.abc import Mapping

_LOG: Final = logging.getLogger(__name__)

READABLE_LAYOUTS: Final = frozenset({1})
"""The table layouts this service reads (`store.LAYOUT`); a state of another layout is answered 501."""

USER: Final = 'ONCOSPEC_READER_USER'
PASSWORD: Final = 'ONCOSPEC_READER_PASSWORD'  # noqa: S105 (the variable's name, not a password)

# The problem types (D16): status and fixed title of each; the contract's `ProblemType` lists the same names.
_PROBLEMS: Final = {
    'invalid-request': (400, 'Invalid request'),
    'unknown-route': (404, 'Unknown route'),
    'unknown-state': (404, 'Unknown content state'),
    'unknown-concept': (404, 'Unknown concept'),
    'method-not-allowed': (405, 'Method not allowed'),
    'internal': (500, 'Internal error'),
    'unreadable-layout': (501, 'Unreadable content state'),
    'store-unavailable': (503, 'Store unavailable'),
}

# NCIt's codes for the parts of a concept answer.
_NAME: Final = 'P108'
_STATUS: Final = 'P310'
_DEPRECATED: Final = 'owl:deprecated'
_SYNONYMS: Final = frozenset({'P90'})
_DEFINITIONS: Final = frozenset({'P97', 'P325'})

# The licence statement (D16): NCIt's release file states none; this is what EVS's terms of use page says.
_LICENSE_URL: Final = 'https://creativecommons.org/licenses/by/4.0/'
_STATED_BY: Final = 'https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm'
_QUERY: Final = frozenset({'view'})

_ROLE: Final = (
    "select rolsuper, current_setting('transaction_read_only') = 'on' from pg_roles where rolname = current_user"
)

_CONCEPT: Final = (
    'select (select document from "{schema}".release), (select document from "{schema}".concepts where code = $1)'
)


class ServiceError(Exception):
    """The service refuses to start; the message says why."""


class _ProblemError(Exception):
    """Answer the request with this problem."""

    def __init__(self, name: str, detail: str | None = None, state: dict[str, str] | None = None) -> None:
        super().__init__(name)
        self.name: Final = name
        self.detail: Final = detail
        self.state: Final = state


def _pattern(parameter: str) -> str:
    """The contract's pattern for the path parameter `parameter`, so the routes and the contract cannot differ."""
    components = cast('dict[str, dict[str, dict[str, dict[str, str]]]]', contract.document()['components'])
    return components['parameters'][parameter]['schema']['pattern']


def reader_credentials() -> tuple[str, str]:
    """The reader's user and password; ServiceError naming the variable that is missing."""
    values = {name: os.environ.get(name) for name in (USER, PASSWORD)}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ServiceError(f'{", ".join(missing)} not set: the service connects only as the reader role')
    return cast('str', values[USER]), cast('str', values[PASSWORD])


@dataclass
class _Store:
    pool: asyncpg.Pool | None = None

    async def open(self) -> None:
        """Open the reader's pool and check its role; ServiceError if it cannot. The caller closes it, also then."""
        user, password = reader_credentials()
        try:
            self.pool = await asyncpg.create_pool(user=user, password=password, min_size=1)
            row = await self.pool.fetchrow(_ROLE)
        except (OSError, ValueError, asyncpg.PostgresError, asyncpg.InterfaceError) as error:  # ValueError: a PG* value
            raise ServiceError(f'cannot connect to PostgreSQL as {user}: {error}') from error
        superuser, read_only = cast('tuple[bool, bool]', tuple(cast('asyncpg.Record', row)))
        if superuser or not read_only:
            reason = 'is a superuser' if superuser else 'has a session that is not read-only'
            raise ServiceError(f'the role {user} {reason}; the service reads only as the reader role')

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None


def _unavailable(error: OSError | asyncpg.PostgresError) -> bool:
    """Whether `error` says the store cannot be reached now: the network, or the server's SQLSTATE class 08 (the
    connection), 53 (out of connections or other resources), 57 (shut down or starting) or 55000 (a database that does
    not accept connections). Anything else, an asyncpg client error included, is a fault: 500."""
    if isinstance(error, OSError):
        return True
    sqlstate = error.sqlstate or ''
    return sqlstate[:2] in {'08', '53', '57'} or sqlstate == '55000'


def _state(state: store.State, release: dict[str, object] | None = None) -> dict[str, str]:
    answer = {'terminology': state.terminology, 'version': state.version}
    if release is not None and isinstance(date := release.get('date'), str):
        answer['date'] = date
    return answer


def _license(state: dict[str, str]) -> dict[str, str]:
    when = f' ({state["date"]})' if 'date' in state else ''
    return {
        'spdx': 'CC-BY-4.0',
        'url': _LICENSE_URL,
        'attribution': f'NCI Thesaurus {state["version"]}{when}, National Cancer Institute',
        'statedBy': _STATED_BY,
    }


def _concept(document: dict[str, object], view: str) -> dict[str, object]:
    """A2's concept from the stored document: the summary's projections, and in the full view every entry once."""
    entries = cast('list[dict[str, str]]', document['annotations'])
    concept: dict[str, object] = {'code': document['code']}
    names = [entry['value'] for entry in entries if entry['code'] == _NAME]
    if names:
        concept['name'] = names[0]
    statuses = [entry['value'] for entry in entries if entry['code'] == _STATUS]
    if statuses:
        concept['status'] = statuses
    if any(entry['code'] == _DEPRECATED for entry in entries):  # the builder serves only `true`
        concept['deprecated'] = True
    if view == 'full':
        concept['synonyms'] = [entry for entry in entries if entry['code'] in _SYNONYMS]
        concept['definitions'] = [entry for entry in entries if entry['code'] in _DEFINITIONS]
        concept['properties'] = [entry for entry in entries if entry['code'] not in _SYNONYMS | _DEFINITIONS]
    return concept


def _problem(problem: _ProblemError, headers: Mapping[str, str] | None = None) -> JSONResponse:
    status, title = _PROBLEMS[problem.name]
    body: dict[str, object] = {'type': f'/problems/{problem.name}', 'title': title, 'status': status}
    if problem.detail is not None:
        body['detail'] = problem.detail
    if problem.state is not None:
        body['state'] = problem.state
    return JSONResponse(
        body,
        status_code=status,
        media_type='application/problem+json',
        headers={'Cache-Control': 'no-store', **(headers or {})},
    )


def _invalid(error: RequestValidationError) -> str:
    return '; '.join(
        f'{" ".join(str(part) for part in cast("tuple[object, ...]", item["loc"]))}: {item["msg"]}'
        for item in cast('list[dict[str, object]]', error.errors())
    )


class _Service:
    """The routes of the service over one reader's connection pool, opened and closed by the app's lifespan."""

    def __init__(self) -> None:
        self.reads: Final = _Store()

    @asynccontextmanager
    async def lifespan(self, _app: FastAPI) -> AsyncGenerator[None]:
        try:
            await self.reads.open()
            yield
        finally:
            await self.reads.close()

    async def get_concept(
        self,
        request: Request,
        t: Annotated[str, Path(pattern=_pattern('terminology'))],
        v: Annotated[str, Path(pattern=_pattern('version'))],
        code: Annotated[str, Path(pattern=_pattern('code'))],
        view: Annotated[Literal['summary', 'full'], Query()] = 'summary',
    ) -> JSONResponse:
        """A2: the concept `code` of the state `t@v` in the view asked for."""
        names = [name for name, _value in request.query_params.multi_items()]
        if set(names) - _QUERY or len(names) != len(set(names)):
            raise _ProblemError(
                'invalid-request', f'the query takes only {", ".join(sorted(_QUERY))}, each at most once'
            )
        document, state = await self._read(t, v, code)
        headers: dict[str, str] = {}
        if v == 'current':
            query = f'?{request.url.query}' if request.url.query else ''
            headers['Content-Location'] = f'/terminology/{t}@{state["version"]}/concepts/{code}{query}'
        answer = {'state': state, 'license': _license(state), 'concept': _concept(document, view)}
        return JSONResponse(answer, headers=headers)

    async def _read(self, terminology: str, version: str, code: str) -> tuple[dict[str, object], dict[str, str]]:
        """The stored document of `code` and the answer's state; a problem when there is none or the store is away."""
        pool = cast('asyncpg.Pool', self.reads.pool)
        state: store.State | None = None
        try:
            async with pool.acquire() as connection:
                state = _readable(await store.resolve(connection, terminology, version), terminology, version)
                row = cast('asyncpg.Record', await connection.fetchrow(_CONCEPT.format(schema=state.schema), code))
        except (OSError, asyncpg.PostgresError) as error:
            if not _unavailable(error):
                raise
            _LOG.warning('the store cannot be reached: %s: %s', type(error).__name__, error)
            raise _ProblemError(
                'store-unavailable',
                'the content store cannot be reached; try again later',
                None if state is None else _state(state),
            ) from error
        release, document = (_document(value) for value in cast('tuple[str | None, str | None]', tuple(row)))
        answer = _state(state, release)
        if document is None:
            raise _ProblemError(
                'unknown-concept', f'{state.terminology}@{state.version} holds no concept {code}', answer
            )
        return document, answer


def _readable(state: store.State | None, terminology: str, version: str) -> store.State:
    """`state`, if there is one and its layout is one this service reads; else the problem that says which."""
    if state is None:
        raise _ProblemError('unknown-state', f'no content state {terminology}@{version} is loaded')
    if state.layout not in READABLE_LAYOUTS:
        readable = ', '.join(map(str, sorted(READABLE_LAYOUTS)))
        raise _ProblemError(
            'unreadable-layout',
            f'{state.terminology}@{state.version} has table layout {state.layout}; this service reads {readable}',
            _state(state),
        )
    return state


def _document(value: str | None) -> dict[str, object] | None:
    return None if value is None else cast('dict[str, object]', json.loads(value))


async def _on_problem(_request: Request, error: Exception) -> JSONResponse:
    return _problem(cast('_ProblemError', error))


async def _on_invalid(_request: Request, error: Exception) -> JSONResponse:
    return _problem(_ProblemError('invalid-request', _invalid(cast('RequestValidationError', error))))


async def _on_routing(_request: Request, error: Exception) -> JSONResponse:
    routing = cast('HTTPException', error)
    name = {404: 'unknown-route', 405: 'method-not-allowed'}[routing.status_code]
    return _problem(_ProblemError(name), headers=routing.headers)


async def _on_internal(_request: Request, _error: Exception) -> JSONResponse:
    return _problem(_ProblemError('internal'))


async def _served_contract() -> JSONResponse:
    return JSONResponse(contract.document())


def create_app() -> FastAPI:
    """The service as an ASGI app; its lifespan opens the reader's connection pool and checks the role."""
    service = _Service()
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False, lifespan=service.lifespan)
    app.add_exception_handler(_ProblemError, _on_problem)
    app.add_exception_handler(RequestValidationError, _on_invalid)
    app.add_exception_handler(HTTPException, _on_routing)
    app.add_exception_handler(Exception, _on_internal)
    app.add_api_route('/openapi.json', _served_contract, methods=['GET'])
    app.add_api_route('/terminology/{t}@{v}/concepts/{code}', service.get_concept, methods=['GET'])
    return app


async def _check() -> None:
    reads = _Store()
    try:
        await reads.open()
    finally:
        await reads.close()


def serve(host: str, port: int) -> None:
    """Run the service with uvicorn until it is stopped. Before anything starts, the reader's connection is opened and
    checked once, so a refusal is a ServiceError to the caller and not a failed startup inside uvicorn."""
    asyncio.run(_check())
    uvicorn.run(create_app(), host=host, port=port)
