"""The service's access to the store: the reader role, the time limits (X10, D17), one read within an operation's limit
(`within`), the listing of loaded states, and the problems of a state that cannot be read or a store that is away.
Every route reads the store through `within`.

User and password come from `ONCOSPEC_READER_USER` and `ONCOSPEC_READER_PASSWORD`, never from `PGUSER`, and the
service refuses to start as a superuser or in a session that is not read-only (D16). Host, port and database come
from the libpq variables, which asyncpg reads itself.
"""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import math
import os
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

import asyncpg

from oncospec import store
from oncospec.service.problems import ProblemError
from oncospec.service.tracing import LOG
from oncospec.service.tracing import TRACE

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from asyncpg.pool import PoolConnectionProxy

READABLE_LAYOUTS: Final = {'terminology': store.TERMINOLOGY_LAYOUT, 'registry': store.REGISTRY_LAYOUT}
"""The table layout this service reads of each kind of state; a state of another layout is answered 501."""

TIME_LIMITS: Final[dict[str, float]] = {
    'A1': 2.0,
    'A2': 2.0,
    'A3': 2.0,
    'A4': 2.0,
    'A5': 2.0,
    'A6': 2.0,
    'A7': 2.0,
    'A8': 2.0,
    'A9': 2.0,
    'A10': 2.0,
    'A16': 2.0,
    'A17': 2.0,
    'A18': 2.0,
    'B2': 2.0,
    'B3': 2.0,
    'B4': 2.0,
    'B6': 2.0,
    'B7': 2.0,
    'B14': 2.0,
    'S1': 2.0,
    'S4': 2.0,
    'S5': 2.0,
    'P1': 2.0,
    'P5': 2.0,
}
"""Each built operation's time limit in seconds (X10), published at `/platform/limits` and held to: one deadline over
everything a read asks of the store; past it, 503 (D17). P5 reads nothing from the store, so it meets its own."""

RETRY_AFTER: Final = str(math.ceil(max(TIME_LIMITS.values())))
"""A `store-unavailable` answer's `Retry-After`, in seconds: the longest limit. By then the cancellation a read past its
limit starts has usually ended (the command timeout of `Store.open` bounds it by that limit), so a retry seldom waits
for its connection; and a store that is away for a moment is asked again within seconds."""

USER: Final = 'ONCOSPEC_READER_USER'
PASSWORD: Final = 'ONCOSPEC_READER_PASSWORD'  # noqa: S105 (the variable's name, not a password)

_ROLE: Final = (
    "select rolsuper, current_setting('transaction_read_only') = 'on' from pg_roles where rolname = current_user"
)
_DATE: Final = 'select document->>\'date\' from "{schema}".release'
_WITHDRAWN: Final = (
    'lo_create(oid)',
    'lo_creat(integer)',
    'lo_from_bytea(oid, bytea)',
    'lo_put(oid, bigint, bytea)',
    'lowrite(integer, bytea)',
    'lo_import(text)',
    'lo_import(text, oid)',
    *(
        f'pg_{try_}advisory_{xact}lock{shared}({arguments})'
        for try_ in ('', 'try_')
        for xact in ('', 'xact_')
        for shared in ('', '_shared')
        for arguments in ('bigint', 'integer, integer')
    ),
)
"""The functions db/reader.sql withdraws from every role: those that make or write a large object, and every advisory
lock."""
_OPEN_TO_ALL: Final = """select current_database(), has_database_privilege('public', current_database(), 'CONNECT')
    or has_database_privilege(current_user, current_database(), 'TEMPORARY')
    or (select bool_or(has_function_privilege(current_user, function, 'EXECUTE')) from unnest($1::text[]) function)"""
# Whether every role (PUBLIC) may connect to the database, or the reader (by PUBLIC or a grant of its own) may make
# temporary tables, or run a function of `_WITHDRAWN` there: what db/reader.sql withdraws.


class ServiceError(Exception):
    """The service refuses to start; the message says why."""


def reader_credentials() -> tuple[str, str]:
    """The reader's user and password; ServiceError naming the variable that is missing."""
    values = {name: os.environ.get(name) for name in (USER, PASSWORD)}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ServiceError(f'{", ".join(missing)} not set: the service connects only as the reader role')
    return cast('str', values[USER]), cast('str', values[PASSWORD])


@dataclass
class Store:
    pool: asyncpg.Pool | None = None

    async def open(self) -> None:
        """Open the reader's pool and check its role; ServiceError if it cannot. The caller closes it, also then."""
        user, password = reader_credentials()
        try:
            # A statement's timeout bounds the cancellation that a read's limit starts, so a server that stops
            # answering cannot hold a read past about twice its limit (D17); the longest limit bounds them all.
            timeout = max(TIME_LIMITS.values())
            # Read-only sessions asked for at connect, so a role setting switched off (by a holder of the reader's
            # credentials) does not reach the service's sessions; it binds only the service, not such a holder.
            self.pool = await asyncpg.create_pool(
                user=user,
                password=password,
                min_size=1,
                command_timeout=timeout,
                server_settings={
                    'default_transaction_read_only': 'on',
                    # The server ends a query whose cancellation was lost with its connection (D40).
                    'statement_timeout': str(math.ceil(timeout * 1000) + 500),
                },
            )
            async with self.pool.acquire() as connection:
                row = await connection.fetchrow(_ROLE)
                database, open_to_all = cast(
                    'tuple[str, bool]',
                    tuple(cast('asyncpg.Record', await connection.fetchrow(_OPEN_TO_ALL, list(_WITHDRAWN)))),
                )
                fault = await store.catalogue_fault(connection)
        except (OSError, ValueError, asyncpg.PostgresError, asyncpg.InterfaceError) as error:  # ValueError: a PG* value
            raise ServiceError(f'cannot connect to PostgreSQL as {user}: {error}') from error
        superuser, read_only = cast('tuple[bool, bool]', tuple(cast('asyncpg.Record', row)))
        if superuser or not read_only:
            reason = 'is a superuser' if superuser else 'has a session that is not read-only'
            raise ServiceError(f'the role {user} {reason}; the service reads only as the reader role')
        if open_to_all:
            who = 'every role, or the reader,'
            raise ServiceError(f'{who} may connect to or write into the database {database}: run db/reader.sql in it')
        if fault:
            raise ServiceError(fault)

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None


def _closed(connection: PoolConnectionProxy) -> bool:
    """Whether a read's connection is closed. The pool takes a closed one back at once and then refuses the question."""
    try:
        return connection.is_closed()
    except asyncpg.InterfaceError:
        return True


def _unavailable(error: OSError | asyncpg.PostgresError | asyncpg.InterfaceError, *, closed: bool) -> bool:
    """Whether `error` says the store cannot be reached now: the network, or the server's SQLSTATE class 08 (the
    connection), 53 (out of connections or other resources), 57 (shut down or starting) or 55000 (a database that does
    not accept connections), or an asyncpg client error while the read's connection is `closed`, which is how the next
    statement fails after a connection was lost between two. Anything else, a client error on an open connection
    included, is a fault: 500."""
    if isinstance(error, OSError):
        return True
    if isinstance(error, asyncpg.InterfaceError):
        return closed
    sqlstate = error.sqlstate or ''
    return sqlstate[:2] in {'08', '53', '57'} or sqlstate == '55000'


def _store_away(
    error: OSError | asyncpg.PostgresError | asyncpg.InterfaceError, limit: float, state: dict[str, str] | None
) -> ProblemError:
    """The `store-unavailable` problem of a store that did not answer in time or cannot be reached, logged."""
    if isinstance(error, TimeoutError):
        LOG.warning('the store did not answer within %s s (%s)', limit, TRACE.get())
        detail = 'the content store did not answer in time; try again later'
    else:
        LOG.warning('the store cannot be reached (%s): %s: %s', TRACE.get(), type(error).__name__, error)
        detail = 'the content store cannot be reached; try again later'
    return ProblemError('store-unavailable', detail, state, {'Retry-After': RETRY_AFTER})


def state_answer(state: store.State, date: str | None = None) -> dict[str, str]:
    """The state an answer names (X1): its terminology or registry, its version, and its release's date where it is
    read."""
    answer = {state.kind: state.source, 'version': state.version}
    if date is not None:
        answer['date'] = date
    return answer


def readable(state: store.State | None, source: str, version: str) -> store.State:
    """`state`, if there is one and its layout is one this service reads; else the problem that says which."""
    if state is None:
        raise ProblemError('unknown-state', f'no content state {source}@{version} is loaded')
    layout = READABLE_LAYOUTS[state.kind]
    if state.layout != layout:
        raise ProblemError(
            'unreadable-layout',
            f'{state.source}@{state.version} has table layout {state.layout}; this service reads {layout}',
            state_answer(state),
        )
    return state


async def release_date(connection: PoolConnectionProxy, state: store.State) -> str | None:
    """The release's own date, for a state of a layout this service reads; else None (it is not read)."""
    if state.layout != READABLE_LAYOUTS[state.kind]:
        return None
    return cast('str | None', await connection.fetchval(_DATE.format(schema=state.schema)))


@dataclass
class Read:
    """One read of the store: its pooled connection, and the state its answer names once the read has resolved one, so
    that a store away after that names it too."""

    connection: PoolConnectionProxy
    state: dict[str, str] | None = None


@asynccontextmanager
async def within(
    reads: Store, operation: str, *, until: float | None = None, state: dict[str, str] | None = None
) -> AsyncGenerator[Read]:
    """A read of the store held to `operation`'s limit: one deadline over the pooled connection and every query on it
    (D17); for a request that reads again, `until` is the deadline it began with, on the loop's clock, and `state` the
    one it has resolved. Past the deadline, or with the store unreachable, the problem `store-unavailable`, logged; any
    other fault of the store is raised as it is (500)."""
    limit = TIME_LIMITS[operation]
    deadline = asyncio.get_running_loop().time() + limit if until is None else until
    pool = cast('asyncpg.Pool', reads.pool)
    read: Read | None = None
    closed = False
    try:
        async with asyncio.timeout_at(deadline), pool.acquire() as connection:
            read = Read(connection, state)
            try:
                yield read
            except asyncpg.InterfaceError:
                closed = _closed(connection)  # asked here, while the read still holds it
                raise
    except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError) as error:  # the limit's TimeoutError is an OSError
        if not _unavailable(error, closed=closed):
            raise
        raise _store_away(error, limit, state if read is None else read.state) from error


async def listed(
    reads: Store, operation: str, kind: str | None = None, terminology: str | None = None
) -> list[tuple[store.Loaded, str | None]]:
    """Every loaded state, or those of `kind`, or of `kind` and `terminology`, with whether `current` names it; for
    one terminology also its release's date (`release_date`), which the list of terminologies does not need. Within
    `operation`'s limit."""
    async with within(reads, operation) as read:
        entries = [
            entry
            for entry in await store.loaded(read.connection)
            if kind in {None, entry.state.kind} and terminology in {None, entry.state.source}
        ]
        return [
            (entry, None if terminology is None else await release_date(read.connection, entry.state))
            for entry in entries
        ]


async def loaded_digest(read: Read, state: store.State, what: str, known: str | None = None) -> str:
    """The SHA-256 of the manifest of the content loaded as `state`, by which what is kept of it is known: a store made
    anew can give another content the same names. The problem `store-unavailable`, naming `what`, where the state is no
    longer loaded, or its content is not `known`: a store can be made anew while it is read."""
    for entry in await store.loaded(read.connection):
        if entry.state == state and known in {None, entry.manifest_sha256}:
            return entry.manifest_sha256
    detail = f'{what} was replaced while it was read; try again'
    raise ProblemError('store-unavailable', detail, state_answer(state), {'Retry-After': RETRY_AFTER})
