"""Fixtures for the tests that need PostgreSQL: each gets a database of its own, dropped afterwards."""

import os
from typing import TYPE_CHECKING

from fastapi.testclient import TestClient
import pytest

from oncospec import store
from oncospec.service import create_app
from tests.search_support import search_processes
from tests.service_support import Reader
from tests.service_support import load_fixture_state
from tests.service_support import made_role
from tests.store_support import Database
from tests.store_support import build_synthetic_second_version
from tests.store_support import made_database

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from oncospec.store import State


os.environ['ORT_DISABLE_TELEMETRY'] = '1'  # also where a test imports ONNX Runtime before `oncospec.model` does


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch) -> Iterator[Database]:
    """A new database of the test's own (`made_database`), reached by the CLI as well through `PGDATABASE`."""
    with made_database() as made:
        monkeypatch.setenv('PGDATABASE', made.name)
        yield made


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


@pytest.fixture
def no_search_process_left() -> Iterator[None]:
    """After the test, and after its other fixtures have ended, no search process it started runs; one that does is
    killed, so that it fails this test alone."""
    before = set(search_processes())
    yield
    left = [process for process in search_processes() if process not in before]
    for process in left:
        process.kill()
        process.join(10)
    assert not left, f'{len(left)} search processes were left behind'
