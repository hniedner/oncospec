# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON and schemathesis's loader is untyped)
"""Helpers for the tests of `oncospec.service`: the contract, the reader role of a test database, a loaded state."""

import asyncio
import base64
import contextlib
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import threading
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

import asyncpg
import schemathesis
import uvicorn
import yaml

from oncospec import store
from tests.store_support import FIXTURE_VERSION
from tests.store_support import REGISTRY_VERSION
from tests.store_support import Database
from tests.store_support import build_registry_state
from tests.store_support import build_state

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from collections.abc import Generator

    from fastapi.testclient import TestClient
    from httpx2 import Response
    import pytest
    from starlette.types import ASGIApp

    from oncospec.store import State

ROOT: Final = Path(__file__).parent.parent
CONTRACT: Final = ROOT / 'spec' / 'openapi.yaml'
OPERATIONS: Final = ROOT / 'spec' / 'operations.yaml'
READER_SQL: Final = ROOT / 'db' / 'reader.sql'
READER_ROLE_SQL: Final = ROOT / 'db' / 'reader-role.sql'

TRACEPARENT: Final = re.compile(r'00-(?P<trace>[0-9a-f]{32})-(?P<span>[0-9a-f]{16})-(?P<flags>[0-9a-f]{2})')
"""A response's `traceparent`: version `00` as the service writes it (W3C Trace Context, X13)."""

# The closed list of problem types: status and fixed title of each (docs/DECISIONS.md, D16; plan, section 4).
PROBLEMS: Final = {
    '/problems/invalid-request': (400, 'Invalid request'),
    '/problems/unknown-route': (404, 'Unknown route'),
    '/problems/unknown-state': (404, 'Unknown content state'),
    '/problems/unknown-concept': (404, 'Unknown concept'),
    '/problems/unknown-value-set': (404, 'Unknown value set'),
    '/problems/unknown-registry-item': (404, 'Unknown registry item'),
    '/problems/history-not-published': (404, 'History not published'),
    '/problems/search-not-built': (404, 'Search not built'),
    '/problems/filter-not-built': (501, 'Filter not built'),
    '/problems/search-unavailable': (503, 'Search unavailable'),
    '/problems/method-not-allowed': (405, 'Method not allowed'),
    '/problems/internal': (500, 'Internal error'),
    '/problems/unreadable-layout': (501, 'Unreadable content state'),
    '/problems/store-unavailable': (503, 'Store unavailable'),
    '/problems/payload-too-large': (413, 'Payload too large'),
    '/problems/unsupported-media-type': (415, 'Unsupported media type'),
}


def contract() -> dict[str, Any]:
    """The contract as YAML 1.1 reads it, as the served `/openapi.json` must equal it."""
    return yaml.safe_load(CONTRACT.read_text(encoding='utf-8'))


def built_operations() -> list[str]:
    """The operations the service is built for, by id: those the catalogue lists with `scope: in` whose routes the
    contract has (it names them in `x-operation`). Read from both files, so no test keeps a list of its own."""
    catalogue = cast('dict[str, object]', yaml.safe_load(OPERATIONS.read_text(encoding='utf-8')))
    entries = [
        cast('dict[str, object]', item)
        for value in catalogue.values()
        if isinstance(value, list)
        for item in cast('list[object]', value)
        if isinstance(item, dict)
    ]
    in_scope = {str(entry['id']) for entry in entries if entry.get('scope') == 'in'}
    paths = cast('dict[str, dict[str, object]]', contract()['paths'])
    named = {
        str(cast('dict[str, object]', item)['x-operation'])
        for path in paths.values()
        for item in path.values()
        if isinstance(item, dict) and 'x-operation' in item
    }
    return sorted(in_scope & named)


BATCH_ROUTE: Final = '/terminology/{t}@{v}/concepts:batchGet'
REPLACEMENTS_ROUTE: Final = '/terminology/{t}@{v}/concepts:replacements'


@dataclass(frozen=True)
class BatchBounds:
    """A3's bounds as the contract states them."""

    items: int
    key_length: int
    body_bytes: int


def batch_bounds(route: str = BATCH_ROUTE) -> BatchBounds:
    """`maxItems` and the keys' `maxLength` from `BatchRequest`, the body limit from the operation's
    `x-maxBodyBytes`."""
    document = contract()
    codes = document['components']['schemas']['BatchRequest']['properties']['codes']
    body_bytes = document['paths'][route]['post']['x-maxBodyBytes']
    return BatchBounds(codes['maxItems'], codes['items']['maxLength'], body_bytes)


def batch_path(version: str = FIXTURE_VERSION, terminology: str = 'ncit', route: str = BATCH_ROUTE) -> str:
    return route.format(t=terminology, v=version)


def concept_path(code: str, version: str = FIXTURE_VERSION, terminology: str = 'ncit') -> str:
    return f'/terminology/{terminology}@{version}/concepts/{code}'


def trace_of(response: Response) -> re.Match[str]:
    """The response's `traceparent` as a match with the groups `trace`, `span` and `flags`; fails if it is absent or
    not a version `00` value of lower-case hex."""
    value = response.headers.get('traceparent', '')
    match = TRACEPARENT.fullmatch(value)
    assert match is not None, f'traceparent is {value!r}'
    return match


def assert_problem(response: Response, problem_type: str) -> dict[str, Any]:
    """The response is the problem of this type, as the contract's `Problem`, X2 and X13 state it (it carries a
    `traceparent`); returns its body."""
    status, title = PROBLEMS[problem_type]
    assert response.status_code == status
    _ = trace_of(response)
    assert response.headers['content-type'].split(';')[0] == 'application/problem+json'
    assert response.headers['cache-control'] == 'no-store'
    body = response.json()
    assert body['type'] == problem_type
    assert body['title'] == title
    assert body['status'] == status
    assert set(body) <= set(contract()['components']['schemas']['Problem']['properties'])
    return body


def administer(statement: str) -> None:
    """Run `statement` as the admin user from the `postgres` database, for what cannot run in the database it changes;
    not from `template1`, which a concurrent test copies and which must then have no other session."""

    async def run() -> None:
        connection = await asyncpg.connect(database='postgres')
        try:
            _ = await connection.execute(statement)
        finally:
            await connection.close()

    asyncio.run(run())


def sql(database: Database, statement: str) -> None:
    """Run `statement` in the test database as the admin user."""
    _ = database.run(lambda connection: connection.execute(statement))


def stored_documents(database: Database, state: State) -> dict[str, dict[str, Any]]:
    """Every stored concept document of the state, by code, as the loader wrote it."""

    async def fetch(connection: asyncpg.Connection) -> dict[str, dict[str, Any]]:
        rows = await connection.fetch(f'select document from "{state.schema}".concepts')  # noqa: S608
        return {json.loads(row['document'])['code']: json.loads(row['document']) for row in rows}

    return database.run(fetch)


@dataclass(frozen=True)
class Reader:
    """A login role of the test's own and its password."""

    user: str
    password: str


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


@contextmanager
def made_role(database: Database, *, read_only: bool = True, superuser: bool = False) -> Generator[Reader]:
    """A login role `oncospec_test_role_<hex>` with a password, `db/reader-role.sql` run for it (its
    `default_transaction_read_only` then switched off where `read_only` is False) and `db/reader.sql` run in the test
    database for it (as the compose init script does for the main database), before anything is loaded. Dropped at the
    end, with what it owns."""
    reader = Reader(f'oncospec_test_role_{secrets.token_hex(4)}', secrets.token_hex(16))
    name = _quoted(reader.user)
    privileges = READER_SQL.read_text(encoding='utf-8').replace(':"reader"', name)
    privileges = privileges.replace(':"loader"', _quoted(os.environ['PGUSER'])).replace(
        ':"database"', _quoted(database.name)
    )
    settings = READER_ROLE_SQL.read_text(encoding='utf-8').replace(':"reader"', name)
    sql(database, f"create role {name} login {'superuser' if superuser else ''} password '{reader.password}'")
    try:
        sql(database, settings)
        if not read_only:
            sql(database, f'alter role {name} set default_transaction_read_only = off')
        sql(database, privileges)
        yield reader
    finally:
        sql(database, f'drop owned by {name}')
        sql(database, f'drop role {name}')


def rows_read(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """From now on, the rows each query of any asyncpg connection hands back, one entry per query (D26). Patched under
    `fetch`, `fetchrow` and `fetchval` alike, pooled connections included; a server-side cursor's rows are not seen."""
    handed: list[int] = []
    execute = cast('Callable[..., Awaitable[list[object]]]', getattr(asyncpg.Connection, '_execute'))  # noqa: B009

    async def counted(*args: object, **kwargs: object) -> list[object]:
        found = await execute(*args, **kwargs)
        handed.append(len(found))
        return found

    monkeypatch.setattr(asyncpg.Connection, '_execute', counted)
    return handed


def free_port() -> int:
    with socket.create_server(('127.0.0.1', 0)) as listener:
        return int(listener.getsockname()[1])


@contextmanager
def serving_process(command: list[str], env: dict[str, str], *, cwd: Path | None = None) -> Generator[list[bytes]]:
    """The `serve` command as a process of its own until the block ends, entered once uvicorn says it is running: the
    lines it wrote, all of them once the block has ended."""
    lines: list[bytes] = []
    process = subprocess.Popen(  # noqa: S603
        command, cwd=cwd, env=env | {'PYTHONUNBUFFERED': '1'}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    watchdog = threading.Timer(30, process.kill)
    watchdog.start()
    try:
        assert process.stdout is not None
        while not (lines and b'Uvicorn running on' in lines[-1]):
            line = process.stdout.readline()
            assert line, f'the service did not start: {b"".join(lines)!r}'
            lines.append(line)
        yield lines
    finally:
        process.terminate()
        rest, _ = process.communicate(timeout=20)
        watchdog.cancel()
        lines += rest.splitlines(keepends=True)


@contextmanager
def serving(app: ASGIApp) -> Generator[int]:
    """`app` in a real uvicorn server on a free port of 127.0.0.1 until the block ends: its port."""
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=0, log_level='warning'))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started
        yield int(server.servers[0].sockets[0].getsockname()[1])
    finally:
        server.should_exit = True
        thread.join()


def load_fixture_state(database: Database, directory: Path, *, activate: bool = True) -> State:
    """Build the committed fixture into `directory`, load it as the admin user and, unless told not to, make it
    current; the loaded state."""
    state_dir = build_state(directory / 'state')

    async def load(connection: asyncpg.Connection) -> State:
        await store.load(connection, state_dir)
        if activate:
            await store.activate(connection, 'ncit', FIXTURE_VERSION)
        state = await store.resolve(connection, 'ncit', FIXTURE_VERSION, kind='terminology')
        assert state is not None
        return state

    return database.run(load)


def load_registry_state(database: Database, directory: Path, *, activate: bool = True) -> Path:
    """Build the committed caDSR fixture into `directory / 'registry'`, load it as the admin user and, unless told not
    to, make it current; the state directory."""
    state_dir = build_registry_state(directory / 'registry')

    async def load(connection: asyncpg.Connection) -> None:
        await store.load(connection, state_dir)
        if activate:
            await store.activate(connection, 'cadsr', REGISTRY_VERSION)

    database.run(load)
    return state_dir


class Proxy:
    """A TCP forwarder from a port of its own on 127.0.0.1 to the PostgreSQL server, which a test closes to take the
    server away: the forwarded connections are cut and new ones are refused, as when the server stops; or stalls, to
    make a server that stops answering: connections stay open and new ones are accepted, but nothing is forwarded."""

    def __init__(self, host: str, port: int) -> None:
        self._target: Final = (host, port)
        self._listener: Final = socket.create_server(('127.0.0.1', 0))
        self._listener.settimeout(0.05)
        self.port: Final[int] = self._listener.getsockname()[1]
        self._open: Final = threading.Event()
        self._open.set()
        self._stalled: Final = threading.Event()
        self._sockets: Final[list[socket.socket]] = []
        self._lock: Final = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while self._open.is_set():
            try:
                client, _ = self._listener.accept()
            except TimeoutError:
                continue
            except OSError:  # closed by `close`
                return
            self._forward(client)

    def _forward(self, client: socket.socket) -> None:
        with self._lock:  # `close` holds it too, so no connection is forwarded after it ran
            if not self._open.is_set():
                client.close()
                return
            if self._stalled.is_set():  # accepted, never forwarded
                self._sockets.append(client)
                return
            server = socket.create_connection(self._target)
            self._sockets.extend((client, server))
        for source, sink in ((client, server), (server, client)):
            threading.Thread(target=self._pipe, args=(source, sink), daemon=True).start()

    def _pipe(self, source: socket.socket, sink: socket.socket) -> None:
        with contextlib.suppress(OSError):  # the other side was cut: the copy ends
            while data := source.recv(65536):
                if not self._stalled.is_set():  # stalled: read and dropped, so neither side hears anything
                    sink.sendall(data)

    def stall(self) -> None:
        """From now on forward nothing, on the open connections and on new ones, which are still accepted."""
        self._stalled.set()

    def close(self) -> None:
        """Cut every forwarded connection and stop accepting; idempotent."""
        self._open.clear()
        self._listener.close()
        with self._lock:
            for connection in self._sockets:
                with contextlib.suppress(OSError):
                    connection.shutdown(socket.SHUT_RDWR)
                connection.close()
            self._sockets.clear()


def answered(client: TestClient, url: str) -> dict[str, Any]:
    """The 200 answer's body."""
    response = client.get(url)
    assert response.status_code == 200, response.text
    return response.json()


def assert_conforms(response: Response, route: str) -> None:
    """The response is one the contract allows for the route: its status, headers and body schema."""
    contract = schemathesis.openapi.from_path(CONTRACT)
    _ = contract[f'/terminology/{{t}}@{{v}}/concepts/{{code}}/{route}']['GET'].validate_response(response)


def cursor_of(client: TestClient, url: str) -> str:
    """The `nextCursor` of the page at `url`, which must have a next page."""
    cursor = answered(client, url)['nextCursor']
    assert isinstance(cursor, str)
    return cursor


def with_query(url: str, query: str) -> str:
    return f'{url}{"&" if "?" in url else "?"}{query}'


def item_of(client: TestClient, code: str, extra: dict[str, object]) -> dict[str, Any]:
    """The item a list holds for `code`: A2's summary of the concept, `extra` (its edges or depth) and `stage`, D45's
    rule read here from the summary's `deprecated` and `status`; `code` and `extra` alone where the state has no concept
    of the code. The summary's `semanticTypes` are read here from the full view's P106 entries, and left out where there
    is none, so a list and A2 cannot agree by both leaving them out (#159)."""
    response = client.get(concept_path(code), params={'view': 'summary'})
    if response.status_code == 404:
        return {'code': code} | extra
    assert response.status_code == 200, response.text
    summary = response.json()['concept']
    entries = answered(client, f'{concept_path(code)}?view=full')['concept']['properties']
    types = [entry['value'] for entry in entries if entry['code'] == 'P106']
    summary = {key: value for key, value in summary.items() if key != 'semanticTypes'}
    summary |= {'semanticTypes': types} if types else {}
    return summary | extra | {'stage': stage_of(summary)}


def stage_of(summary: dict[str, Any]) -> str:
    """The furthest stage the summary's mark and statuses reach (D45)."""
    statuses = summary.get('status', [])
    if summary.get('deprecated') is True or 'Retired_Concept' in statuses:
        return 'retired'
    if 'Obsolete_Concept' in statuses:
        return 'obsolete'
    return 'deprecated' if 'Deprecated_Concept' in statuses else 'active'


def walk(client: TestClient, url: str, route: str, total: int) -> list[dict[str, Any]]:
    """Every item of the list at `url`, `next` followed to the end, each page stating `total`."""
    following: str | None = url
    found: list[dict[str, Any]] = []
    while following is not None:
        body = answered(client, following)
        assert body['total'] == total, following
        found += body[route]
        assert len(found) <= total, following
        following = body['next']
        assert following is None or body[route], 'an empty page names a next one'
    return found


BAD_CURSORS: Final = {
    'a length no base64 has': 'A',
    'no JSON': 'AAAA',
    'text': 'aGVsbG8',
    'a JSON list': 'W10',
    'an object without the fields': 'e30',
    'an object of six fields': 'eyJhIjowLCJiIjowLCJjIjowLCJkIjowLCJlIjowLCJmIjowfQ',
    'a JSON number': 'NQ',
    'bytes that are no UTF-8': '_____w',
    'a character outside the alphabet': 'AA%2BA',
    'padding': 'e30%3D',
    'empty': '',
    'too long': 'A' * 513,
}
"""Each decodes to nothing the service issues."""


def encoded(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).rstrip(b'=').decode()


def cursor_holding(parts: list[object]) -> str:
    """A cursor that decodes to `parts`, written as the service writes its own."""
    return encoded(json.dumps(parts, separators=(',', ':')))


def parts_of(cursor: str) -> list[object]:
    """What an issued cursor holds, as the list of its parts."""
    return json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))


OUTSIDE_THE_CONTRACTS_FORM: Final[dict[str, Callable[[str], str]]] = {
    'a character the decoder would skip': lambda cursor: f'{cursor[:8]}.{cursor[8:]}',
    'base64 padding': lambda cursor: cursor + '=' * (-len(cursor) % 4 or 4),
    'longer than 512 characters': lambda cursor: encoded(json.dumps(parts_of(cursor)) + ' ' * 400),
}
"""Each rewrites an issued cursor so that it still decodes to what was issued: only the contract's pattern or length
refuses it."""
