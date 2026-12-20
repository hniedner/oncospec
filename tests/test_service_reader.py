# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of the service's read-only connection (docs/DECISIONS.md, D16): the reader role cannot write, whatever
its session says; the service refuses to start with a connection that could; `oncospec serve` refuses to start
without the reader's credentials; and the compose-made role is the same kind of role.
"""

import asyncio
import os
from typing import TYPE_CHECKING
from typing import Final

import asyncpg
from fastapi.testclient import TestClient
import pytest
import uvicorn

from oncospec.cli import main
from oncospec.service import ServiceError
from oncospec.service import create_app
from tests.service_support import Reader
from tests.service_support import made_role

if TYPE_CHECKING:
    from oncospec.store import State
    from tests.store_support import Database

USER: Final = 'ONCOSPEC_READER_USER'
PASSWORD: Final = 'ONCOSPEC_READER_PASSWORD'  # noqa: S105  the variable's name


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
        "insert into oncospec.states (terminology, version, layout, manifest, manifest_sha256) values ('ncit', 'x', 1, '{{}}', 'x')",  # noqa: E501
        'create table "{schema}".stolen (a int)',
    ],
    ids=['insert a concept', 'insert a catalogue row', 'create a table in the state'],
)
def test_the_reader_cannot_write_even_with_its_read_only_setting_switched_off(
    reader: Reader, loaded: State, statement: str
) -> None:
    """Given the reader role with `default_transaction_read_only` switched off in its session and a read-write
    transaction, when it inserts into the loaded state, inserts into the catalogue or creates a table in the state's
    schema, then PostgreSQL refuses by privilege."""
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

    with pytest.raises(ServiceError), TestClient(create_app()):
        pass


def test_the_service_refuses_to_start_as_a_superuser_whose_session_is_read_only(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a superuser role with `default_transaction_read_only = on`, when the service starts as it, then
    `ServiceError`: the privilege, not the session setting, decides."""
    with made_role(database, superuser=True) as role:
        monkeypatch.setenv(USER, role.user)
        monkeypatch.setenv(PASSWORD, role.password)

        with pytest.raises(ServiceError), TestClient(create_app()):
            pass


def test_the_service_refuses_to_start_in_a_session_that_is_not_read_only(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a role that is no superuser and has the reader's privileges but not the read-only default, when the
    service starts as it, then `ServiceError`."""
    with made_role(database, read_only=False) as role:
        monkeypatch.setenv(USER, role.user)
        monkeypatch.setenv(PASSWORD, role.password)

        with pytest.raises(ServiceError), TestClient(create_app()):
            pass


@pytest.mark.parametrize('variable', [USER, PASSWORD])
def test_serve_without_a_reader_variable_names_it_on_one_line_and_starts_no_server(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], variable: str
) -> None:
    """Given one of the two reader variables missing, when `oncospec serve` runs, then it returns 1 with one line on
    stderr naming the variable, and no server is started."""

    def started(*_args: object, **_kwargs: object) -> None:
        raise AssertionError('a server was started')

    monkeypatch.setattr(uvicorn, 'run', started)
    monkeypatch.setattr(uvicorn.Server, 'run', started)
    monkeypatch.setattr(uvicorn.Server, 'serve', started)
    monkeypatch.setenv(USER, 'someone')
    monkeypatch.setenv(PASSWORD, 'secret')
    monkeypatch.delenv(variable)

    assert main(['serve', '--port', '0']) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert variable in err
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


@pytest.mark.usefixtures('loaded')
def test_the_service_refuses_to_start_when_the_reader_cannot_connect_and_names_the_role(
    monkeypatch: pytest.MonkeyPatch, reader: Reader
) -> None:
    """Given the reader's variables with a wrong password, when the service starts, then `ServiceError` names the role
    it could not connect as, and no pool is left open."""
    monkeypatch.setenv(PASSWORD, reader.password + 'x')

    with pytest.raises(ServiceError, match=reader.user), TestClient(create_app()):
        pass
