"""Fixtures for the tests that need PostgreSQL: each gets a database of its own, dropped afterwards."""

import asyncio
import os
import secrets
from typing import TYPE_CHECKING

import asyncpg
from fastapi.testclient import TestClient
import pytest

from oncospec import store
from oncospec.service import create_app
from tests.service_support import Reader
from tests.service_support import load_fixture_state
from tests.service_support import made_role
from tests.store_support import Database
from tests.store_support import build_synthetic_second_version

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from oncospec.store import State


async def _administer(statement: str, database: str | None) -> None:
    connection = await asyncpg.connect(database=database)
    try:
        _ = await connection.execute(statement)
    finally:
        await connection.close()


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch) -> Iterator[Database]:
    """A new database on the PostgreSQL server the standard `PG*` variables name (default template, so the cluster's
    encoding and collation), reached by the CLI as well through `PGDATABASE`; dropped when the test ends, even when it
    failed. Without a reachable server the test errors; it is never skipped. Leftover `oncospec_test_*` databases are
    not cleaned up automatically, since that would race with parallel workers."""
    name = f'oncospec_test_{os.getpid()}_{secrets.token_hex(4)}'
    # The database to administer from, read before PGDATABASE is pointed at the test's own: the drop at the end must
    # never connect to the database it drops.
    admin = os.environ.get('PGDATABASE')
    if not admin:
        message = 'PGDATABASE is not set: the tests need an existing database to create and drop their own from'
        raise RuntimeError(message)
    try:
        asyncio.run(_administer(f'create database "{name}"', admin))
    except (OSError, asyncpg.PostgresError) as error:
        host, port = os.environ.get('PGHOST', 'localhost'), os.environ.get('PGPORT', '5432')
        message = f'PostgreSQL server at {host}:{port} cannot be reached or refused the test database: {error!r}'
        raise RuntimeError(message) from error
    try:
        monkeypatch.setenv('PGDATABASE', name)
        yield Database(name)
    finally:
        asyncio.run(_administer(f'drop database if exists "{name}" with (force)', admin))


@pytest.fixture
def reader(database: Database, monkeypatch: pytest.MonkeyPatch) -> Iterator[Reader]:
    """The service's login role in the test database: read-only by default, with `db/reader.sql` run before anything
    is loaded; named to the service through `ONCOSPEC_READER_USER` and `ONCOSPEC_READER_PASSWORD`; dropped at the
    end."""
    with made_role(database) as role:
        monkeypatch.setenv('ONCOSPEC_READER_USER', role.user)
        monkeypatch.setenv('ONCOSPEC_READER_PASSWORD', role.password)
        yield role


@pytest.fixture
def loaded(database: Database, reader: Reader, tmp_path: Path) -> State:
    """The committed fixture, built, loaded and activated, after the reader's privileges (so it can read it). Per
    test, never session-scoped: mutmut credits a function to the tests during which it runs."""
    del reader
    return load_fixture_state(database, tmp_path)


@pytest.fixture
def client(loaded: State) -> Iterator[TestClient]:
    """The service over the loaded state, lifespan run, redirects not followed."""
    del loaded
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


@pytest.fixture
def two_states(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The synthetic version loaded first, then the fixture's 26.09d, loaded and made current: two states of `ncit`,
    one current."""
    del reader
    synthetic = build_synthetic_second_version(tmp_path / 'synthetic')
    database.run(lambda connection: store.load(connection, synthetic))
    _ = load_fixture_state(database, tmp_path)
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running
