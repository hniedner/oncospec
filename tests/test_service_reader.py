# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of the service's read-only connection (docs/DECISIONS.md, D16): the reader role cannot write, whatever
its session says; the service refuses to start with a connection that could; `oncospec serve` refuses to start
without the reader's credentials; and the compose-made role is the same kind of role.
"""

import asyncio
import logging
import os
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
from oncospec.service import ServiceError
from oncospec.service import create_app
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
    ],
    ids=[
        'insert a concept',
        'insert a catalogue row',
        'create a table in the state',
        'create a table in public',
        'create a schema',
    ],
)
def test_the_reader_cannot_write_even_with_its_read_only_setting_switched_off(
    reader: Reader, loaded: State, statement: str
) -> None:
    """Given the reader role with `default_transaction_read_only` switched off in its session and a read-write
    transaction, when it inserts into the loaded state or the catalogue, or creates a table or a schema, then
    PostgreSQL refuses by privilege."""
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        asyncio.run(_as(reader, [statement.format(schema=loaded.schema)]))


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
    `ServiceError`: the privilege, not the session setting, decides."""
    with made_role(database, superuser=True) as role:
        monkeypatch.setenv(USER, role.user)
        monkeypatch.setenv(PASSWORD, role.password)

        with pytest.raises(ServiceError, match='is a superuser'), TestClient(create_app()):
            pass


def test_the_service_refuses_to_start_in_a_session_that_is_not_read_only(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a role that is no superuser and has the reader's privileges but not the read-only default, when the
    service starts as it, then `ServiceError`, and none of its sessions is left open."""
    with made_role(database, read_only=False) as role:
        monkeypatch.setenv(USER, role.user)
        monkeypatch.setenv(PASSWORD, role.password)

        with pytest.raises(ServiceError, match='not read-only'), TestClient(create_app()):
            pass

        assert sessions(role.user) == 0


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
    then it exists, is no superuser and has `default_transaction_read_only=on` in its settings."""

    async def look_up() -> asyncpg.Record | None:
        connection = await asyncpg.connect()
        try:
            return await connection.fetchrow(
                'select rolsuper, rolconfig from pg_roles where rolname = $1', os.environ[USER]
            )
        finally:
            await connection.close()

    role = asyncio.run(look_up())

    assert role is not None
    assert role['rolsuper'] is False
    assert 'default_transaction_read_only=on' in role['rolconfig']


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
