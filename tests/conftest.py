"""Fixtures for the tests that need PostgreSQL: each gets a database of its own, dropped afterwards."""

import asyncio
import os
import secrets
from typing import TYPE_CHECKING

import asyncpg
import pytest

from tests.store_support import Database

if TYPE_CHECKING:
    from collections.abc import Iterator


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
