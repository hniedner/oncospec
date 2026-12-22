"""The HTTP service: the built operations of `spec/operations.yaml` (A1, A2, P1, P5), as `spec/openapi.yaml` states
them.

A concept answer names its content state (X1) and carries the licence statement (X8); every failure is an RFC 9457
problem of one of the contract's types, with `Cache-Control: no-store` (X2, `docs/DECISIONS.md`, D16), and a problem
raised once the request's state is resolved names that state, except `internal`, which says nothing beyond its type.
The contract itself is served at `/openapi.json` (X12, P5) and is one of its own paths, with the rules of the others.

The service reads as the reader role only: user and password come from `ONCOSPEC_READER_USER` and
`ONCOSPEC_READER_PASSWORD`, never from `PGUSER`, and it refuses to start as a superuser or in a session that is not
read-only (D16). Host, port and database come from the libpq variables, which asyncpg reads itself.

Around the routes (D17): a concept answer carries a strong `ETag` and is 304 to a matching `If-None-Match` (X11);
every response carries a W3C `traceparent` (X13); the terminology routes allow cross-origin reads (X14); A2's read of
the store has one time limit, past which it is 503.
"""

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
import copy
from dataclasses import dataclass
import hashlib
from http import HTTPStatus
import json
import logging
import os
import re
import secrets
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import Literal
from typing import cast
from typing import override

import asyncpg
from fastapi import FastAPI
from fastapi import Path
from fastapi import Query
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.responses import Response
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware
import uvicorn
from uvicorn.config import LOGGING_CONFIG

from oncospec import contract
from oncospec import store

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from collections.abc import Mapping

    from asyncpg.pool import PoolConnectionProxy
    from starlette.datastructures import Headers
    from starlette.types import ASGIApp
    from starlette.types import Message
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

_LOG: Final = logging.getLogger(__name__)

READABLE_LAYOUTS: Final = frozenset({2})
"""The table layouts this service reads (`store.TERMINOLOGY_LAYOUT`); a state of another layout is answered 501."""

TIME_LIMITS: Final[dict[str, float]] = {'A1': 2.0, 'A2': 2.0, 'P1': 2.0, 'P5': 2.0}
"""Each built operation's time limit in seconds (X10), published at `/platform/limits` and held to: one deadline over
everything a read asks of the store; past it, 503 (D17). P5 reads nothing from the store, so it meets its own."""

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

# X11 (D17): the cache lifetimes of a read that names its release and of a `current` read.
_PINNED_CACHE: Final = 'public, max-age=86400'
_TERMINOLOGY: Final = 'terminology'  # the kind of state the terminology routes (A1, A2) read
_CURRENT_CACHE: Final = 'public, max-age=60'
_TAG: Final = r'(?:W/)?("[\x21\x23-\x7e\x80-\xff]*")'  # an entity-tag, its opaque-tag a group (RFC 9110, 8.8.3)
_ENTITY_TAG: Final = re.compile(_TAG)
_TAG_LIST: Final = re.compile(rf'[ \t]*(?:,[ \t]*)*{_TAG}(?:[ \t]*,(?:[ \t]*{_TAG})?)*[ \t]*')  # 5.6.1's list

# X14 (D17, D19): cross-origin reads on the terminology routes (`/terminology` and every path below it) and on the
# contract and the two platform routes, by their exact paths.
_CORS_ROOT: Final = '/terminology'
_CORS_PATHS: Final = frozenset({'/openapi.json', '/platform/states', '/platform/limits'})
_BODY_HEADERS: Final = frozenset({'content-length', 'content-type'})

# X13 (D17): W3C Trace Context, Level 1, section 3.2.
_TRACEPARENT: Final = re.compile(r'([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(-.*)?')

_ROLE: Final = (
    "select rolsuper, current_setting('transaction_read_only') = 'on' from pg_roles where rolname = current_user"
)

_DATE: Final = 'select document->>\'date\' from "{schema}".release'
_CONCEPT: Final = (
    'select (select document->>\'date\' from "{schema}".release),'
    ' (select document from "{schema}".concepts where code = $1)'
)


class ServiceError(Exception):
    """The service refuses to start; the message says why."""


@dataclass(frozen=True)
class _Trace:
    """The trace context of one request: the trace-id kept or started, this request's span-id, the flags."""

    trace_id: str
    span_id: str
    flags: str

    @classmethod
    def of(cls, values: list[str]) -> _Trace:
        """The trace of a request whose `traceparent` headers are `values`: a single valid one keeps its trace-id and
        flags; anything else starts a new trace, never refused (Trace Context, 3.2 and 4.3)."""
        span = secrets.token_hex(8)
        if len(values) == 1 and (match := _TRACEPARENT.fullmatch(values[0])):
            version, trace_id, parent_id, flags, rest = match.groups()
            if version != 'ff' and not (version == '00' and rest) and int(trace_id, 16) and int(parent_id, 16):
                return cls(trace_id, span, f'{int(flags, 16) & 1:02x}')  # 3.2.2.5.2: other flags to zero
        return cls(secrets.token_hex(16), span, '00')

    def header(self) -> str:
        return f'00-{self.trace_id}-{self.span_id}-{self.flags}'

    @override
    def __str__(self) -> str:
        return f'trace {self.trace_id}, span {self.span_id}'


_TRACE: Final[ContextVar[_Trace]] = ContextVar('trace')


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
            # A statement's timeout bounds the cancellation that a read's limit starts, so a server that stops
            # answering cannot hold a read past about twice its limit (D17); the longest limit bounds them all.
            timeout = max(TIME_LIMITS.values())
            self.pool = await asyncpg.create_pool(user=user, password=password, min_size=1, command_timeout=timeout)
            async with self.pool.acquire() as connection:
                row = await connection.fetchrow(_ROLE)
                fault = await store.catalogue_fault(connection)
        except (OSError, ValueError, asyncpg.PostgresError, asyncpg.InterfaceError) as error:  # ValueError: a PG* value
            raise ServiceError(f'cannot connect to PostgreSQL as {user}: {error}') from error
        superuser, read_only = cast('tuple[bool, bool]', tuple(cast('asyncpg.Record', row)))
        if superuser or not read_only:
            reason = 'is a superuser' if superuser else 'has a session that is not read-only'
            raise ServiceError(f'the role {user} {reason}; the service reads only as the reader role')
        if fault:
            raise ServiceError(fault)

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


def _state(state: store.State, date: str | None = None) -> dict[str, str]:
    answer = {'terminology': state.source, 'version': state.version}
    if date is not None:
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


def _check_query(request: Request, allowed: frozenset[str]) -> None:
    """A problem unless the query names only `allowed` parameters, each at most once."""
    names = [name for name, _value in request.query_params.multi_items()]
    if set(names) - allowed or len(names) != len(set(names)):
        takes = f'only {", ".join(sorted(allowed))}, each at most once' if allowed else 'no parameters'
        raise _ProblemError('invalid-request', f'the query takes {takes}')


def _tagged(request: Request, body: Mapping[str, object], headers: dict[str, str]) -> Response:
    """`body` with `headers` and its strong tag (X11): 304 without a body when `If-None-Match` names the tag."""
    answer = JSONResponse(body)
    headers['ETag'] = f'"{hashlib.sha256(answer.body).hexdigest()}"'
    if _matches(request.headers.getlist('if-none-match'), headers['ETag']):
        return Response(status_code=304, headers=headers)
    answer.headers.update(headers)
    return answer


def _store_away(error: OSError | asyncpg.PostgresError, limit: float, state: dict[str, str] | None) -> _ProblemError:
    """The `store-unavailable` problem of a store that did not answer in time or cannot be reached, logged."""
    if isinstance(error, TimeoutError):
        _LOG.warning('the store did not answer within %s s (%s)', limit, _TRACE.get())
        detail = 'the content store did not answer in time; try again later'
    else:
        _LOG.warning('the store cannot be reached (%s): %s: %s', _TRACE.get(), type(error).__name__, error)
        detail = 'the content store cannot be reached; try again later'
    return _ProblemError('store-unavailable', detail, state)


async def _date(connection: PoolConnectionProxy, state: store.State) -> str | None:
    """The release's own date, for a state of a layout this service reads; else None (it is not read)."""
    if state.layout not in READABLE_LAYOUTS:
        return None
    return cast('str | None', await connection.fetchval(_DATE.format(schema=state.schema)))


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
    ) -> Response:
        """A2: the concept `code` of the state `t@v` in the view asked for."""
        _check_query(request, _QUERY)
        document, state = await self._read(t, v, code)
        headers: dict[str, str] = {}
        if v == 'current':
            query = f'?{request.url.query}' if request.url.query else ''
            headers['Content-Location'] = f'/terminology/{t}@{state["version"]}/concepts/{code}{query}'
        headers['Cache-Control'] = _CURRENT_CACHE if v == 'current' else _PINNED_CACHE
        body = {'state': state, 'license': _license(state), 'concept': _concept(document, view)}
        return _tagged(request, body, headers)

    async def list_terminologies(self, request: Request) -> Response:
        """A1: each terminology with a loaded state, by name, with the version its `current` names, if any."""
        _check_query(request, frozenset())
        terminologies: dict[str, dict[str, str]] = {}
        for listed, _date in await self._listed('A1', _TERMINOLOGY):
            entry = terminologies.setdefault(listed.state.source, {'terminology': listed.state.source})
            if listed.current:
                entry['current'] = listed.state.version
        return _tagged(request, {'terminologies': list(terminologies.values())}, {'Cache-Control': _CURRENT_CACHE})

    async def list_versions(
        self, request: Request, t: Annotated[str, Path(pattern=_pattern('terminology'))]
    ) -> Response:
        """A1: every loaded state of `t`, in load order, with its release's date where it is read and whether
        `current` names it."""
        _check_query(request, frozenset())
        versions = [
            {'version': listed.state.version, **({} if date is None else {'date': date}), 'current': listed.current}
            for listed, date in await self._states_of(t)
        ]
        return _tagged(request, {'terminology': t, 'versions': versions}, {'Cache-Control': _CURRENT_CACHE})

    async def list_channels(
        self, request: Request, t: Annotated[str, Path(pattern=_pattern('terminology'))]
    ) -> Response:
        """A1: the channels of `t` that name a state: `current`, the only one, when it names one."""
        _check_query(request, frozenset())
        channels = [
            {'channel': 'current', 'version': listed.state.version}
            for listed, _date in await self._states_of(t)
            if listed.current
        ]
        return _tagged(request, {'terminology': t, 'channels': channels}, {'Cache-Control': _CURRENT_CACHE})

    async def list_states(self, request: Request) -> Response:
        """P1: every loaded state of either kind, by source, then in load order, with its kind, its table layout, the
        SHA-256 recorded for its manifest and whether `current` names it. Read from the catalogue alone."""
        _check_query(request, frozenset())
        states = [
            {
                'kind': listed.state.kind,
                'source': listed.state.source,
                'version': listed.state.version,
                'layout': listed.state.layout,
                'manifestSha256': listed.manifest_sha256,
                'current': listed.current,
            }
            for listed, _date in await self._listed('P1')
        ]
        return _tagged(request, {'states': states}, {'Cache-Control': _CURRENT_CACHE})

    async def list_limits(self, request: Request) -> Response:
        """P5: each built operation's time limit, by operation id, as the service holds its reads to it (X10)."""
        _check_query(request, frozenset())
        limits = [{'operation': name, 'timeLimitSeconds': seconds} for name, seconds in sorted(TIME_LIMITS.items())]
        return _tagged(request, {'limits': limits}, {'Cache-Control': _CURRENT_CACHE})

    async def _states_of(self, terminology: str) -> list[tuple[store.Loaded, str | None]]:
        states = await self._listed('A1', _TERMINOLOGY, terminology)
        if not states:
            raise _ProblemError('unknown-state', f'no content state of terminology {terminology} is loaded')
        return states

    async def _listed(
        self, operation: str, kind: str | None = None, terminology: str | None = None
    ) -> list[tuple[store.Loaded, str | None]]:
        """Every loaded state, or those of `kind`, or of `kind` and `terminology`, with whether `current` names it; for
        one terminology also its release's date (`_date`), which the list of terminologies does not need. Within
        `operation`'s limit."""
        limit = TIME_LIMITS[operation]
        pool = cast('asyncpg.Pool', self.reads.pool)
        try:
            async with asyncio.timeout(limit), pool.acquire() as connection:
                listed = [
                    entry
                    for entry in await store.loaded(connection)
                    if kind in {None, entry.state.kind} and terminology in {None, entry.state.source}
                ]
                return [
                    (entry, None if terminology is None else await _date(connection, entry.state)) for entry in listed
                ]
        except (OSError, asyncpg.PostgresError) as error:  # a TimeoutError of the limit is an OSError
            if not _unavailable(error):
                raise
            raise _store_away(error, limit, None) from error

    async def _read(self, terminology: str, version: str, code: str) -> tuple[dict[str, object], dict[str, str]]:
        """The stored document of `code` and the answer's state; a problem when there is none or the store is away."""
        pool = cast('asyncpg.Pool', self.reads.pool)
        state: store.State | None = None
        try:
            async with asyncio.timeout(TIME_LIMITS['A2']), pool.acquire() as connection:
                state = _readable(
                    await store.resolve(connection, terminology, version, kind=_TERMINOLOGY), terminology, version
                )
                row = cast('asyncpg.Record', await connection.fetchrow(_CONCEPT.format(schema=state.schema), code))
        except (OSError, asyncpg.PostgresError) as error:  # a TimeoutError of the limit is an OSError
            if not _unavailable(error):
                raise
            raise _store_away(error, TIME_LIMITS['A2'], None if state is None else _state(state)) from error
        date, stored = cast('tuple[str | None, str | None]', tuple(row))
        document = _document(stored)
        answer = _state(state, date)
        if document is None:
            raise _ProblemError('unknown-concept', f'{state.source}@{state.version} holds no concept {code}', answer)
        return document, answer


def _readable(state: store.State | None, terminology: str, version: str) -> store.State:
    """`state`, if there is one and its layout is one this service reads; else the problem that says which."""
    if state is None:
        raise _ProblemError('unknown-state', f'no content state {terminology}@{version} is loaded')
    if state.layout not in READABLE_LAYOUTS:
        readable = ', '.join(map(str, sorted(READABLE_LAYOUTS)))
        raise _ProblemError(
            'unreadable-layout',
            f'{state.source}@{state.version} has table layout {state.layout}; this service reads {readable}',
            _state(state),
        )
    return state


def _document(value: str | None) -> dict[str, object] | None:
    return None if value is None else cast('dict[str, object]', json.loads(value))


def _matches(conditions: list[str], tag: str) -> bool:
    """Whether `If-None-Match` (its field lines) names `tag`: `*`, or the tag among its entity tags, weak or strong
    (RFC 9110, 13.1.2). A value that does not parse names nothing."""
    condition = ', '.join(conditions)
    if condition.strip() == '*':
        return True
    return _TAG_LIST.fullmatch(condition) is not None and tag in _ENTITY_TAG.findall(condition)


async def _on_problem(_request: Request, error: Exception) -> JSONResponse:
    return _problem(cast('_ProblemError', error))


async def _on_invalid(_request: Request, error: Exception) -> JSONResponse:
    return _problem(_ProblemError('invalid-request', _invalid(cast('RequestValidationError', error))))


async def _on_routing(_request: Request, error: Exception) -> JSONResponse:
    routing = cast('HTTPException', error)
    name = {404: 'unknown-route', 405: 'method-not-allowed'}[routing.status_code]
    return _problem(_ProblemError(name), headers=routing.headers)


async def _served_contract(request: Request) -> Response:
    """P5: the contract the service answers by, tagged and cached as the other routes; a query is refused."""
    _check_query(request, frozenset())
    return _tagged(request, contract.document(), {'Cache-Control': _CURRENT_CACHE})


def _cross_origin(path: str) -> bool:
    return path == _CORS_ROOT or path.startswith(f'{_CORS_ROOT}/') or path in _CORS_PATHS


class _TraceContext:
    """Outermost: the request's trace context (X13), and its `traceparent` on every response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: Final = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        headers = cast('list[tuple[bytes, bytes]]', scope['headers'])
        values = [value.decode('latin-1') for name, value in headers if name == b'traceparent']
        trace = _Trace.of(values)
        _ = _TRACE.set(trace)

        async def traced(message: Message) -> None:
            if message['type'] == 'http.response.start':
                MutableHeaders(scope=message).append('traceparent', trace.header())
            await send(message)

        await self.app(scope, receive, traced)


class _PublicCORS(CORSMiddleware):
    """Starlette's CORS on the routes X14's rule note names (`_cross_origin`), with a refused preflight as a problem."""

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] == 'http' and _cross_origin(cast('str', scope['path'])):
            await super().__call__(scope, receive, send)
        else:
            await self.app(scope, receive, send)

    @override
    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        # Starlette refuses in plain text, "Disallowed CORS <what was refused>": the same, as a problem.
        # Its headers (`Vary` among them) stay.
        if response.status_code == HTTPStatus.BAD_REQUEST:
            kept = {name: value for name, value in response.headers.items() if name not in _BODY_HEADERS}
            detail = f'the preflight is refused: {bytes(response.body).decode()}'
            return _problem(_ProblemError('invalid-request', detail), headers=kept)
        return response


class _InternalErrors:
    """Innermost: what the routes raise unhandled is logged here, with its traceback and trace, and answered as the
    `internal` problem, inside the other middleware so that it carries `traceparent` and CORS (D17)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: Final = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        except Exception as error:  # every route answers with a complete response, so none has started here
            _LOG.error('internal error (%s)', _TRACE.get(), exc_info=error)
            await _problem(_ProblemError('internal'))(scope, receive, send)


def create_app() -> FastAPI:
    """The service as an ASGI app; its lifespan opens the reader's connection pool and checks the role."""
    service = _Service()
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False, lifespan=service.lifespan)
    app.add_exception_handler(_ProblemError, _on_problem)
    app.add_exception_handler(RequestValidationError, _on_invalid)
    app.add_exception_handler(HTTPException, _on_routing)
    # Added innermost first: a request passes _TraceContext, then _PublicCORS, then _InternalErrors.
    app.add_middleware(_InternalErrors)
    app.add_middleware(
        _PublicCORS,
        allow_origins=['*'],
        allow_methods=['GET', 'HEAD'],
        allow_headers=['If-None-Match', 'traceparent', 'tracestate'],
        expose_headers=['ETag', 'Content-Location', 'traceparent'],
        max_age=600,
    )
    app.add_middleware(_TraceContext)
    app.add_api_route('/openapi.json', _served_contract, methods=['GET', 'HEAD'])
    app.add_api_route('/platform/limits', service.list_limits, methods=['GET', 'HEAD'])
    app.add_api_route('/platform/states', service.list_states, methods=['GET', 'HEAD'])
    app.add_api_route('/terminology', service.list_terminologies, methods=['GET', 'HEAD'])
    app.add_api_route('/terminology/{t}/versions', service.list_versions, methods=['GET', 'HEAD'])
    app.add_api_route('/terminology/{t}/channels', service.list_channels, methods=['GET', 'HEAD'])
    app.add_api_route('/terminology/{t}@{v}/concepts/{code}', service.get_concept, methods=['GET', 'HEAD'])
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
    uvicorn.run(create_app(), host=host, port=port, log_config=_log_config())


def _log_config() -> dict[str, object]:
    """uvicorn's logging, with the service's logger on uvicorn's handler, so its lines carry their level as uvicorn's
    own do."""
    config = copy.deepcopy(LOGGING_CONFIG)
    loggers = cast('dict[str, object]', config['loggers'])
    loggers['oncospec'] = {'handlers': ['default']}  # its lines are warnings and errors
    return config
