# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of the service's read-only connection (docs/DECISIONS.md, D16): the reader role cannot write, whatever
its session says; the service refuses to start with a connection that could; `oncospec serve` refuses to start
without the reader's credentials; and the compose-made role is the same kind of role.
"""

import asyncio
import logging
import os
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

import asyncpg
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
import uvicorn
from uvicorn.config import LOGGING_CONFIG

from oncospec.cli import main
from oncospec.service import TIME_LIMITS
from oncospec.service import ServiceError
from oncospec.service import create_app
from oncospec.service.reads import _WITHDRAWN  # pyright: ignore[reportPrivateUsage]
from oncospec.service.reads import Store
from tests.service_support import READER_SQL
from tests.service_support import Reader
from tests.service_support import concept_path
from tests.service_support import made_role
from tests.service_support import sql
from tests.store_support import OLD_CATALOGUE

if TYPE_CHECKING:
    from oncospec.store import State
    from tests.store_support import Database

USER: Final = 'ONCOSPEC_READER_USER'
PASSWORD: Final = 'ONCOSPEC_READER_PASSWORD'  # noqa: S105  the variable's name


def sql_on_server(statement: str) -> None:
    """Run `statement` as the loader in the main database (for one that must run outside any test database)."""

    async def run() -> None:
        connection = await asyncpg.connect()
        try:
            _ = await connection.execute(statement)
        finally:
            await connection.close()

    asyncio.run(run())


def sessions(user: str) -> int:
    """How many sessions `user` has open on the server now."""

    async def count() -> int:
        connection = await asyncpg.connect()
        try:
            return int(await connection.fetchval('select count(*) from pg_stat_activity where usename = $1', user))
        finally:
            await connection.close()

    return asyncio.run(count())


async def _as(reader: Reader, statements: list[str]) -> None:
    """Run each statement in a transaction of its own, as `reader` with the session's read-only default switched off
    and the transaction made read-write, so that only privileges can refuse."""
    connection = await asyncpg.connect(user=reader.user, password=reader.password)
    try:
        _ = await connection.execute('set default_transaction_read_only = off')
        for statement in statements:
            async with connection.transaction():
                _ = await connection.execute('set transaction read write')
                _ = await connection.execute(statement)
    finally:
        await connection.close()


@pytest.mark.usefixtures('loaded')
def test_the_reader_session_is_read_only_by_default(reader: Reader) -> None:
    """Given the reader role, when it connects, then `transaction_read_only` is `on`."""

    async def show() -> object:
        connection = await asyncpg.connect(user=reader.user, password=reader.password)
        try:
            return await connection.fetchval('show transaction_read_only')
        finally:
            await connection.close()

    assert asyncio.run(show()) == 'on'


@pytest.mark.parametrize(
    'statement',
    [
        'insert into "{schema}".concepts (document) values (\'{{"code": "C9", "annotations": []}}\')',
        "insert into oncospec.states (kind, source, version, layout, manifest, manifest_sha256) values ('terminology', 'ncit', 'x', 1, '{{}}', 'x')",  # noqa: E501
        'create table "{schema}".stolen (a int)',
        'create table public.stolen (a int)',
        'create schema stolen',
        'create temporary table stolen (a int)',
        "select lo_from_bytea(0, '\\x00')",
        'select lo_create(0)',
        'select lo_creat(-1)',
        "select lo_import('/etc/hosts')",
        "select lo_put(0, 0, '\\x00')",
        "select lowrite(0, '\\x00')",
        'select pg_advisory_xact_lock(1869505391)',
        'select pg_advisory_lock(1)',
        'select pg_try_advisory_xact_lock(1)',
        'select pg_advisory_xact_lock_shared(1, 2)',
    ],
    ids=[
        'insert a concept',
        'insert a catalogue row',
        'create a table in the state',
        'create a table in public',
        'create a schema',
        'create a temporary table',
        'a large object from bytes',
        'a large object made',
        'a large object made the old way',
        'a large object from a server file',
        'a large object written at an offset',
        'a large object written through a descriptor',
        "the load's lock",
        'a session lock',
        'a lock tried',
        'a shared lock of two keys',
    ],
)
def test_the_reader_cannot_write_even_with_its_read_only_setting_switched_off(
    reader: Reader, loaded: State, statement: str
) -> None:
    """Given the reader role with `default_transaction_read_only` switched off in its session and a read-write
    transaction, when it inserts into the loaded state or the catalogue, creates a table, a temporary table, a schema or
    a large object, writes one, or takes an advisory lock (the load's among them), then PostgreSQL refuses by
    privilege: a holder of the reader's credentials can switch the setting off, not the privileges."""
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        asyncio.run(_as(reader, [statement.format(schema=loaded.schema)]))


@pytest.mark.parametrize(
    'statement',
    [
        "set temp_file_limit = '-1'",
        "alter role current_user set temp_file_limit = '-1'",
        'alter role current_user connection limit -1',
    ],
    ids=['in its session', 'on its role', 'its connection limit'],
)
@pytest.mark.usefixtures('loaded')
def test_the_reader_cannot_lift_its_own_bounds(reader: Reader, statement: str) -> None:
    """Given the reader role, when it lifts its bound on temporary files (a superuser's setting) in its session or on
    its role, or its connection limit, then PostgreSQL refuses: these bind a holder of its credentials."""
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        asyncio.run(_as(reader, [statement]))


@pytest.mark.usefixtures('loaded')
def test_the_reader_role_is_bounded_in_temporary_files_and_connections(reader: Reader) -> None:
    """Given the reader role as `db/reader-role.sql` makes it, when its settings are read, then its temporary files
    are bounded and so are its connections (the service's pool and a margin)."""

    async def read() -> tuple[object, object]:
        connection = await asyncpg.connect(user=reader.user, password=reader.password)
        try:
            limit = await connection.fetchval('show temp_file_limit')
            connections = await connection.fetchval('select rolconnlimit from pg_roles where rolname = current_user')
        finally:
            await connection.close()
        return limit, connections

    assert asyncio.run(read()) == ('256MB', 16)


def test_a_role_not_granted_the_database_cannot_connect_to_it(database: Database, reader: Reader) -> None:
    """Given a login role that `db/reader.sql` did not run for, when it connects to a database it did run in, then
    PostgreSQL refuses: `CONNECT` is not every role's (PUBLIC's) there; the reader it ran for connects."""
    stranger = Reader(f'oncospec_test_role_{os.urandom(4).hex()}', os.urandom(16).hex())
    sql(database, f'create role "{stranger.user}" login password \'{stranger.password}\'')
    try:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            asyncio.run(_as(stranger, []))
        asyncio.run(_as(reader, []))
    finally:
        sql(database, f'drop role "{stranger.user}"')


def _revoked_functions() -> list[str]:
    """Every function `db/reader.sql` withdraws from every role, as `name(arguments)`."""
    text = READER_SQL.read_text(encoding='utf-8')
    revokes = re.findall(r'revoke execute on function (.*?) from public\b', text, flags=re.DOTALL)
    return [found.strip() for revoke in revokes for found in re.findall(r'\w+\([^)]*\)', revoke)]


def _grants() -> dict[str, str]:
    """Each privilege `db/reader.sql` withdraws, put back to every role or to the reader alone."""
    grants = {
        'connect to every role': 'grant connect on database {database} to public',
        'temporary tables to every role': 'grant temporary on database {database} to public',
        'temporary tables to the reader': 'grant temporary on database {database} to {reader}',
    }
    for function in _revoked_functions():
        grants[f'{function} to every role'] = f'grant execute on function {function} to public'
        grants[f'{function} to the reader'] = f'grant execute on function {function} to {{reader}}'
    return grants


GRANTS: Final = _grants()


def test_db_reader_sql_withdraws_every_overload_of_the_large_object_writers_and_the_advisory_locks(
    database: Database,
) -> None:
    """The functions `db/reader.sql` withdraws (and the start-up check below tries) are, as the server itself lists
    them, every overload of each function that makes or writes a large object and of each advisory lock: a signature
    left out, or one a PostgreSQL upgrade adds, fails here."""
    names = ['lo_create', 'lo_creat', 'lo_from_bytea', 'lo_put', 'lowrite', 'lo_import']
    names += [
        f'pg_{try_}advisory_{xact}lock{shared}'
        for try_ in ('', 'try_')
        for xact in ('', 'xact_')
        for shared in ('', '_shared')
    ]

    async def overloads(connection: asyncpg.Connection) -> set[str]:
        rows = await connection.fetch(
            """select proname || '(' || pg_get_function_identity_arguments(oid) || ')' from pg_proc
            where proname = any($1::text[]) and pronamespace = 'pg_catalog'::regnamespace""",
            names,
        )
        return {row[0] for row in rows}

    assert set(_revoked_functions()) == database.run(overloads)
    assert set(_revoked_functions()) == set(_WITHDRAWN)


@pytest.mark.parametrize('grant', GRANTS.values(), ids=GRANTS.keys())
@pytest.mark.usefixtures('loaded')
def test_the_service_refuses_to_start_on_a_database_where_the_reader_may_write(
    database: Database, reader: Reader, grant: str
) -> None:
    """Given the served database where every role (PUBLIC) may again connect, or where the reader, by PUBLIC or by a
    grant of its own, may again make temporary tables, run a function that makes or writes a large object or take an
    advisory lock, as in a database `db/reader.sql` never ran in, when the service starts, then `ServiceError` naming
    the database and the remedy."""
    sql(database, grant.format(database=f'"{database.name}"', reader=f'"{reader.user}"'))

    with pytest.raises(ServiceError, match=f'{database.name}.*db/reader.sql'), TestClient(create_app()):
        pass


@pytest.mark.parametrize('grant', GRANTS.values(), ids=GRANTS.keys())
@pytest.mark.usefixtures('loaded')
def test_db_reader_sql_run_again_withdraws_each_privilege_and_the_service_starts(
    database: Database, reader: Reader, grant: str
) -> None:
    """Given a privilege `db/reader.sql` withdraws put back, to every role or to the reader alone, when `db/reader.sql`
    runs again in the database (the remedy the refusal names), then the service starts."""
    sql(database, grant.format(database=f'"{database.name}"', reader=f'"{reader.user}"'))
    privileges = READER_SQL.read_text(encoding='utf-8').replace(':"reader"', f'"{reader.user}"')
    privileges = privileges.replace(':"loader"', f'"{os.environ["PGUSER"]}"').replace(
        ':"database"', f'"{database.name}"'
    )

    sql(database, privileges)

    with TestClient(create_app()) as running:
        assert running.get(concept_path('C12578')).status_code == 200


@pytest.mark.parametrize('variable', [USER, PASSWORD])
@pytest.mark.usefixtures('loaded')
def test_the_service_refuses_to_start_without_a_reader_variable_and_names_it(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    """Given one of the two reader variables missing (the owner's `PG*` variables still set), when the service starts,
    then `ServiceError` names the variable: it never falls back to the owner's role."""
    monkeypatch.delenv(variable)

    with pytest.raises(ServiceError, match=variable), TestClient(create_app()):
        pass


@pytest.mark.usefixtures('database')
def test_the_service_refuses_to_start_as_the_admin_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """Given the reader variables naming the admin user (a superuser), when the service starts, then `ServiceError`."""
    monkeypatch.setenv(USER, os.environ['PGUSER'])
    monkeypatch.setenv(PASSWORD, os.environ['PGPASSWORD'])

    with pytest.raises(ServiceError, match='is a superuser'), TestClient(create_app()):
        pass


def test_the_service_refuses_to_start_as_a_superuser_whose_session_is_read_only(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a superuser role with `default_transaction_read_only = on`, when the service starts as it, then
    `ServiceError`, and none of its sessions is left open: the privilege, not the session setting, decides."""
    with made_role(database, superuser=True) as role:
        monkeypatch.setenv(USER, role.user)
        monkeypatch.setenv(PASSWORD, role.password)

        with pytest.raises(ServiceError, match='is a superuser'), TestClient(create_app()):
            pass

        assert sessions(role.user) == 0


def test_the_services_sessions_are_read_only_whatever_its_role_says(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a role with the reader's privileges whose read-only default was switched off on the role (as a holder of
    its credentials can), when the service opens its store as it, then the store's sessions are read-only all the
    same: the service asks for read-only sessions itself, and starts."""

    async def mode() -> object:
        reads = Store()
        try:
            await reads.open()
            async with cast('asyncpg.Pool', reads.pool).acquire() as connection:
                return await connection.fetchval('show transaction_read_only')
        finally:
            await reads.close()

    with made_role(database, read_only=False) as role:
        monkeypatch.setenv(USER, role.user)
        monkeypatch.setenv(PASSWORD, role.password)

        assert asyncio.run(mode()) == 'on'


@pytest.mark.usefixtures('reader')
def test_the_service_refuses_to_start_on_an_old_catalogue_and_names_the_remedy(database: Database) -> None:
    """Given a database whose catalogue was made before #32 (the column `terminology`), which the reader can read,
    when the service starts, then `ServiceError` names the column found and the remedy, a new database."""
    sql(database, OLD_CATALOGUE)

    with pytest.raises(ServiceError, match='new database') as refused, TestClient(create_app()):
        pass

    assert 'terminology' in str(refused.value)


@pytest.mark.parametrize('missing', [[USER], [PASSWORD], [USER, PASSWORD]], ids=['user', 'password', 'both'])
def test_serve_without_a_reader_variable_names_it_on_one_line_and_starts_no_server(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], missing: list[str]
) -> None:
    """Given one or both of the two reader variables missing, when `oncospec serve` runs, then it returns 1 with one
    line on stderr naming the missing ones, joined by a comma, and no server is started."""

    def started(*_args: object, **_kwargs: object) -> None:
        raise AssertionError('a server was started')

    monkeypatch.setattr(uvicorn, 'run', started)
    monkeypatch.setattr(uvicorn.Server, 'run', started)
    monkeypatch.setattr(uvicorn.Server, 'serve', started)
    monkeypatch.setenv(USER, 'someone')
    monkeypatch.setenv(PASSWORD, 'secret')
    for variable in missing:
        monkeypatch.delenv(variable)

    assert main(['serve', '--port', '0']) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert f'{", ".join(missing)} not set' in err
    assert 'Traceback' not in err


def test_the_compose_made_reader_is_no_superuser_and_reads_only_by_default() -> None:
    """Given the server `.env` (locally) or CI's variables name, when the role `ONCOSPEC_READER_USER` is looked up,
    then it exists, is no superuser, has `default_transaction_read_only=on` and its bound on temporary files in its
    settings, and its connection limit (`db/reader-role.sql`)."""

    async def look_up() -> asyncpg.Record | None:
        connection = await asyncpg.connect()
        try:
            return await connection.fetchrow(
                'select rolsuper, rolconfig, rolconnlimit from pg_roles where rolname = $1', os.environ[USER]
            )
        finally:
            await connection.close()

    role = asyncio.run(look_up())

    assert role is not None
    assert role['rolsuper'] is False
    assert 'default_transaction_read_only=on' in role['rolconfig']
    assert 'temp_file_limit=256MB' in role['rolconfig']
    assert role['rolconnlimit'] == 16


def test_the_compose_init_gave_the_reader_its_default_privileges_in_the_main_database() -> None:
    """Given the main database (`PGDATABASE`, which compose's init script set up), when its default privileges are
    read, then the loader's role grants the reader `USAGE` on the schemas and `SELECT` on the tables it creates there,
    as `db/reader.sql` says, so a state loaded there can be served."""

    async def grants() -> set[tuple[str, str]]:
        connection = await asyncpg.connect()
        try:
            rows = await connection.fetch(
                """select d.defaclobjtype::text, a.privilege_type from pg_default_acl d,
                aclexplode(d.defaclacl) a where d.defaclrole = (select oid from pg_roles where rolname = current_user)
                and a.grantee = (select oid from pg_roles where rolname = $1)""",
                os.environ[USER],
            )
        finally:
            await connection.close()
        return {(row[0], row[1]) for row in rows}

    assert asyncio.run(grants()) == {('n', 'USAGE'), ('r', 'SELECT')}


def test_in_the_main_database_only_the_reader_and_the_loader_may_connect() -> None:
    """Given the main database (`PGDATABASE`, set up by compose's init script or the README's step for an existing one),
    when its access list is read, then every role (PUBLIC) may neither connect nor make temporary tables, and the
    reader may connect (`db/reader.sql`)."""

    async def grants() -> list[tuple[str, str]]:
        connection = await asyncpg.connect()
        try:
            rows = await connection.fetch(
                """select coalesce(r.rolname, 'PUBLIC'), a.privilege_type from pg_database d,
                aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a left join pg_roles r on r.oid = a.grantee
                where d.datname = current_database() and a.privilege_type in ('CONNECT', 'TEMPORARY')"""
            )
        finally:
            await connection.close()
        return [(row[0], row[1]) for row in rows]

    found = asyncio.run(grants())

    assert ('PUBLIC', 'CONNECT') not in found
    assert ('PUBLIC', 'TEMPORARY') not in found
    assert (os.environ[USER], 'CONNECT') in found


def test_on_the_compose_made_server_no_role_may_connect_to_its_own_databases_or_inherit_large_objects() -> None:
    """Given the server compose's init script made (or one the README's step brought up to date), when its databases
    `postgres` and `template1` and a database newly made from `template1` are read, then every role (PUBLIC) may
    connect to neither of the two, and in the new database may neither make a large object nor take an advisory lock
    before `db/reader.sql` runs there (`db/server.sql`)."""
    fresh = f'oncospec_test_{os.getpid()}_{os.urandom(4).hex()}'

    async def read() -> tuple[object, object]:
        connection = await asyncpg.connect()
        try:
            allowed = await connection.fetchval(
                """select array_agg(datname order by datname) from pg_database
                where datname in ('postgres', 'template1') and has_database_privilege('public', datname, 'CONNECT')"""
            )
            _ = await connection.execute(f'create database "{fresh}"')
        finally:
            await connection.close()
        made = await asyncpg.connect(database=fresh)
        try:
            inherited = await made.fetchval(
                """select array[has_function_privilege('public', 'lo_create(oid)', 'EXECUTE'),
                has_function_privilege('public', 'pg_advisory_lock(bigint)', 'EXECUTE')]"""
            )
        finally:
            await made.close()
        return allowed, inherited

    try:
        allowed, inherited = asyncio.run(read())
    finally:
        sql_on_server(f'drop database if exists "{fresh}"')

    assert (allowed, inherited) == (None, [False, False])


@pytest.mark.usefixtures('loaded')
def test_the_service_refuses_to_start_when_the_reader_cannot_connect_and_names_the_role(
    monkeypatch: pytest.MonkeyPatch, reader: Reader
) -> None:
    """Given the reader's variables with a wrong password, when the service starts, then `ServiceError` names the role
    it could not connect as."""
    monkeypatch.setenv(PASSWORD, reader.password + 'x')

    with pytest.raises(ServiceError, match=reader.user), TestClient(create_app()):
        pass


@pytest.mark.usefixtures('loaded', 'reader')
def test_serve_runs_the_service_on_the_loopback_port_8000_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Given the reader's variables and a loaded state, when `oncospec serve` runs with no options, then it starts
    uvicorn with the service on 127.0.0.1, port 8000 (never all interfaces unless told), with the host and port given
    when they are, and returns 0 when it stops."""
    started: list[tuple[object, str, int]] = []

    def run(app: object, *, host: str, port: int, **_options: object) -> None:
        started.append((app, host, port))

    monkeypatch.setattr(uvicorn, 'run', run)

    assert main(['serve']) == 0
    assert main(['serve', '--host', '127.0.0.2', '--port', '8123']) == 0

    [(app, host, port), (_, other_host, other_port)] = started
    assert isinstance(app, FastAPI)
    assert (host, port) == ('127.0.0.1', 8000)
    assert (other_host, other_port) == ('127.0.0.2', 8123)  # the port as a number, as uvicorn takes it


@pytest.mark.usefixtures('loaded', 'reader')
def test_serve_logs_the_services_lines_with_their_level_as_uvicorn_logs_its_own(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given `oncospec serve`, when uvicorn takes the logging configuration serve starts it with, then a warning of the
    service's logger reaches stderr with its level, as uvicorn's own lines do (the 503 and 500 lines are the
    service's, and must be told apart by level). uvicorn's own default configuration is left as it was."""
    configs: list[object] = []

    def run(_app: object, **options: object) -> None:
        configs.append(options.get('log_config'))

    monkeypatch.setattr(uvicorn, 'run', run)
    assert main(['serve']) == 0
    logger = logging.getLogger('oncospec')
    handlers, level = logger.handlers[:], logger.level
    try:
        _ = uvicorn.Config(create_app(), log_config=cast('dict[str, Any] | None', configs[0]))
        logging.getLogger('oncospec.service').warning('a probe line')
        stderr = capsys.readouterr().err
    finally:
        logger.handlers[:] = handlers
        logger.setLevel(level)

    assert 'WARNING:' in stderr
    assert 'a probe line' in stderr
    assert 'oncospec' not in LOGGING_CONFIG['loggers']


@pytest.mark.usefixtures('database')
def test_serve_as_a_superuser_is_refused_on_one_line_and_starts_no_server(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given the reader variables naming the admin user (a superuser), when `oncospec serve` runs, then it returns 1
    with one line on stderr saying the role is a superuser, and no server is started."""

    def started(*_args: object, **_kwargs: object) -> None:
        raise AssertionError('a server was started')

    monkeypatch.setattr(uvicorn, 'run', started)
    monkeypatch.setenv(USER, os.environ['PGUSER'])
    monkeypatch.setenv(PASSWORD, os.environ['PGPASSWORD'])

    assert main(['serve']) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert 'is a superuser' in err


@pytest.mark.usefixtures('reader')
def test_serve_with_a_port_variable_that_is_no_number_is_refused_on_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given `PGPORT` set to text that is no port, when `oncospec serve` runs, then it returns 1 with one line on
    stderr, not a traceback."""

    def started(*_args: object, **_kwargs: object) -> None:
        raise AssertionError('a server was started')

    monkeypatch.setattr(uvicorn, 'run', started)
    with pytest.MonkeyPatch.context() as patch:  # undone before the fixtures' teardown, which connects
        patch.setenv('PGPORT', 'abc')
        code = main(['serve'])

    assert code == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert 'cannot connect' in err


def test_a_reader_role_that_may_hold_one_connection_is_enough_to_start_and_answer(
    database: Database, loaded: State, reader: Reader
) -> None:
    """Given a reader role limited to one connection, when the service starts as it and a concept is read, then 200:
    the service asks for more connections only as reads need them."""
    del loaded
    sql(database, f'alter role "{reader.user}" connection limit 1')

    with TestClient(create_app()) as running:
        assert running.get(concept_path('C12578')).status_code == 200


@pytest.mark.usefixtures('loaded')
def test_the_database_ends_a_query_that_outlives_the_longest_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Given time limits whose longest is 1 second, when a query on a connection of the service's own pool runs past
    it and nothing cancels it (the client is told to wait), then the server ends it, by a `statement_timeout` above
    the longest limit and at most 1 second above it; a query within the limit still answers."""
    for operation in TIME_LIMITS:
        monkeypatch.setitem(TIME_LIMITS, operation, 0.2)
    monkeypatch.setitem(TIME_LIMITS, 'B4', 1.0)

    async def run() -> None:
        reads = Store()
        try:
            await reads.open()
            assert reads.pool is not None
            async with reads.pool.acquire() as connection:
                assert await connection.fetchval('select 1 from pg_sleep(0.05)') == 1
                with pytest.raises(asyncpg.QueryCanceledError):
                    _ = await connection.execute('select pg_sleep(5)', timeout=30)
                setting = "select setting::int from pg_settings where name = 'statement_timeout'"
                assert 1000 < cast('int', await connection.fetchval(setting)) <= 2000
        finally:
            await reads.close()

    asyncio.run(run())
