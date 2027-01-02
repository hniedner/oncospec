"""Behaviour of `oncospec load <state-dir>` and `oncospec activate <source@version>`, against the per-test
database (`database`, tests/conftest.py), which the CLI reaches through the `PG*` environment variables."""

import asyncio
import os
import secrets
import signal
import tempfile
from typing import TYPE_CHECKING

import asyncpg
import pytest

from oncospec import store
from oncospec.cli import main
from tests.store_support import FIXTURE_VERSION
from tests.store_support import REGISTRY_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import Database
from tests.store_support import build_registry_state
from tests.store_support import build_state
from tests.store_support import build_synthetic_second_version
from tests.store_support import snapshot

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from oncospec.store import State


def resolve(database: Database, version: str) -> State | None:
    return database.run(lambda connection: store.resolve(connection, 'ncit', version, kind='terminology'))


def test_load_loads_the_state_and_returns_zero(database: Database, tmp_path: Path) -> None:
    """Given a built state, when `oncospec load` runs, then it returns 0 and `ncit@26.09d` resolves."""
    state_dir = build_state(tmp_path / 'state')

    assert main(['load', str(state_dir)]) == 0

    state = resolve(database, FIXTURE_VERSION)
    assert state is not None
    assert state.version == FIXTURE_VERSION


def test_activate_switches_current_and_returns_zero(database: Database, tmp_path: Path) -> None:
    """Given two loaded states, when `oncospec activate ncit@<version>` runs for each, then it returns 0 and
    `current` names that state."""
    assert main(['load', str(build_state(tmp_path / 'first'))]) == 0
    assert main(['load', str(build_synthetic_second_version(tmp_path / 'second'))]) == 0

    for version in (FIXTURE_VERSION, SYNTHETIC_VERSION):
        assert main(['activate', f'ncit@{version}']) == 0
        current = resolve(database, 'current')
        assert current is not None
        assert current.version == version


def _where(database: Database) -> str:
    return f'the database {database.name} on {os.environ["PGHOST"]}:{os.environ["PGPORT"]}'


def _said(capsys: pytest.CaptureFixture[str]) -> str:
    """What the command wrote: one line on stdout, nothing on stderr but the map sets that the invented state has no
    rows for, and never the password."""
    captured = capsys.readouterr()
    assert all(': the map set ' in line for line in captured.err.splitlines()), captured.err
    assert os.environ['PGPASSWORD'] not in captured.out
    [line] = captured.out.splitlines()
    return line


def test_load_says_in_one_line_what_it_loaded_where_and_what_is_current(
    database: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given an empty database, when a state is loaded, then one line names the state, the database, host and port, and
    that no release is current; once one is current, the next load names that one as still current."""
    first = build_state(tmp_path / 'first')
    second = build_synthetic_second_version(tmp_path / 'second')

    assert main(['load', str(first)]) == 0
    assert _said(capsys) == f'ncit@{FIXTURE_VERSION} loaded into {_where(database)}; no ncit release is current'

    assert main(['activate', f'ncit@{FIXTURE_VERSION}']) == 0
    _ = capsys.readouterr()
    assert main(['load', str(second)]) == 0
    assert _said(capsys) == (
        f'ncit@{SYNTHETIC_VERSION} loaded into {_where(database)}; current is ncit@{FIXTURE_VERSION}'
    )


def test_activate_says_in_one_line_where_and_that_a_service_may_need_a_new_start(
    database: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a loaded NCIt release, when it is activated, then one line names the state, the database, host and port,
    what is current now, and that a service started before it was loaded and indexed must be started again."""
    assert main(['load', str(build_state(tmp_path / 'state'))]) == 0
    _ = capsys.readouterr()

    assert main(['activate', f'ncit@{FIXTURE_VERSION}']) == 0

    assert _said(capsys) == (
        f'ncit@{FIXTURE_VERSION} activated in {_where(database)}; current is ncit@{FIXTURE_VERSION}. '
        'A service that was started before this release was loaded and indexed does not search it: start it again.'
    )


def test_a_registry_is_loaded_and_activated_with_no_word_of_a_search_index(
    database: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a caDSR state, which has no search index, when it is loaded and activated beside a current NCIt release,
    then each line names caDSR's own current state alone."""
    assert main(['load', str(build_state(tmp_path / 'ncit'))]) == 0
    assert main(['activate', f'ncit@{FIXTURE_VERSION}']) == 0
    _ = capsys.readouterr()

    assert main(['load', str(build_registry_state(tmp_path / 'registry'))]) == 0
    assert _said(capsys) == f'cadsr@{REGISTRY_VERSION} loaded into {_where(database)}; no cadsr release is current'

    assert main(['activate', f'cadsr@{REGISTRY_VERSION}']) == 0
    assert _said(capsys) == (
        f'cadsr@{REGISTRY_VERSION} activated in {_where(database)}; current is cadsr@{REGISTRY_VERSION}'
    )


def test_a_refused_load_is_one_reason_line_on_stderr_and_returns_one(
    database: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a state directory whose concepts.jsonl differs from its manifest's checksum (the store's tests cover each
    refusal), then exit status 1, a single line on stderr naming the directory, no traceback, and nothing loaded."""
    state_dir = build_state(tmp_path / 'bad')
    data = (state_dir / 'concepts.jsonl').read_bytes()
    _ = (state_dir / 'concepts.jsonl').write_bytes(data.replace(b'Cellosaurus', b'Cellosaurux', 1))

    assert main(['load', str(state_dir)]) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert state_dir.name in err
    assert 'Traceback' not in err
    assert database.run(snapshot)['schemas'] == []


def test_activating_a_state_that_is_not_loaded_is_one_reason_line_on_stderr_and_returns_one(
    database: Database, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given nothing loaded, when `oncospec activate ncit@26.09d` runs, then exit status 1 and a single line naming
    the state, and `current` names nothing."""
    assert main(['activate', f'ncit@{FIXTURE_VERSION}']) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert f'ncit@{FIXTURE_VERSION}' in err
    assert 'Traceback' not in err
    assert resolve(database, 'current') is None


@pytest.mark.parametrize('state', ['ncit', '@26.09d', 'ncit@', '@', ''])
def test_activate_needs_a_source_and_a_version_joined_by_an_at_sign(
    state: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given an argument that is not `<source>@<version>`, then argparse refuses it with exit status 2, naming the
    argument `source@version` and the form it must have."""
    with pytest.raises(SystemExit) as refused:
        _ = main(['activate', state])
    assert refused.value.code == 2
    assert f'argument source@version: {state!r} is not <source>@<version>' in capsys.readouterr().err


@pytest.fixture
def no_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """`PGHOST` set to a socket directory that holds no socket, so nothing can answer; yields the `host:port` the CLI
    must name. The directory is made under the system temp directory, not pytest's `tmp_path`, whose path can exceed
    the length a Unix socket path may have (macOS: 104), which would test another error."""
    with tempfile.TemporaryDirectory(prefix='pg') as directory:
        monkeypatch.setenv('PGHOST', directory)
        yield f'{directory}:{os.environ.get("PGPORT", "5432")}'


@pytest.mark.parametrize('command', ['load', 'activate'])
def test_a_server_that_cannot_be_reached_is_one_line_naming_it_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], no_server: str, command: str
) -> None:
    """Given PostgreSQL not listening where `PGHOST` and `PGPORT` say, when `load` or `activate` runs, then exit
    status 1 and a single stderr line naming the host and port, not a traceback."""
    argument = str(build_state(tmp_path / 'state')) if command == 'load' else f'ncit@{FIXTURE_VERSION}'

    assert main([command, argument]) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert no_server in err
    assert 'Traceback' not in err


@pytest.mark.parametrize(
    ('variables', 'named'),
    [({}, 'localhost:5432'), ({'PGHOST': 'db.example.org', 'PGPORT': '6543'}, 'db.example.org:6543')],
    ids=['neither set', 'both set'],
)
def test_the_refusal_names_the_server_of_pghost_and_pgport_or_libpqs_defaults(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, variables: dict[str, str], named: str
) -> None:
    """Given PostgreSQL refusing the connection, when `oncospec activate` runs, then its line names the host and port
    of `PGHOST` and `PGPORT`, and `localhost` and `5432` where they are not set."""

    async def refused(*_args: object, **_kwargs: object) -> asyncpg.Connection:
        raise ConnectionRefusedError('refused')

    monkeypatch.setattr(asyncpg, 'connect', refused)
    for variable in ('PGHOST', 'PGPORT'):
        monkeypatch.delenv(variable, raising=False)
    for variable, value in variables.items():
        monkeypatch.setenv(variable, value)

    assert main(['activate', f'ncit@{FIXTURE_VERSION}']) == 1

    assert f'cannot connect to PostgreSQL at {named}: ' in capsys.readouterr().err


@pytest.mark.parametrize('command', ['load', 'activate'])
@pytest.mark.usefixtures('database')
def test_a_database_that_does_not_exist_is_one_line_naming_the_server_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """Given the server reachable but `PGDATABASE` naming a database that does not exist, when `load` or `activate`
    runs, then exit status 1 and a single stderr line naming the host and port, not a traceback."""
    missing = f'oncospec_test_missing_{secrets.token_hex(4)}'
    monkeypatch.setenv('PGDATABASE', missing)
    argument = str(build_state(tmp_path / 'state')) if command == 'load' else f'ncit@{FIXTURE_VERSION}'

    assert main([command, argument]) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert f'{os.environ["PGHOST"]}:{os.environ["PGPORT"]}' in err
    assert missing in err
    assert 'Traceback' not in err


@pytest.fixture
def role_without_create(database: Database, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A login role of the test's own that may connect to the test database but not create in it, set as `PGUSER`
    and `PGPASSWORD`; dropped afterwards. Roles are cluster-wide, so its name is unique per process and run."""
    name, password = f'oncospec_test_role_{secrets.token_hex(4)}', secrets.token_hex(16)

    async def create(connection: asyncpg.Connection) -> None:
        _ = await connection.execute(f"create role {name} login password '{password}'")

    async def drop(connection: asyncpg.Connection) -> None:
        _ = await connection.execute(f'drop owned by {name}')
        _ = await connection.execute(f'drop role {name}')

    database.run(create)
    owner = {key: os.environ[key] for key in ('PGUSER', 'PGPASSWORD')}
    monkeypatch.setenv('PGUSER', name)
    monkeypatch.setenv('PGPASSWORD', password)
    try:
        yield name
    finally:
        for key, value in owner.items():  # the owner again, for this drop and the test database's own
            monkeypatch.setenv(key, value)
        database.run(drop)


@pytest.mark.usefixtures('role_without_create')
def test_a_load_postgresql_refuses_is_one_line_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a role that may not create schemas in the database, when `oncospec load` runs, then exit status 1 and a
    single stderr line with PostgreSQL's reason, not a traceback."""
    state_dir = build_state(tmp_path / 'state')

    assert main(['load', str(state_dir)]) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert 'permission denied' in err
    assert str(state_dir) in err
    assert 'Traceback' not in err


def test_a_port_that_is_not_a_number_is_one_line_and_returns_one(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given `PGPORT` that is not a number, when `oncospec activate` runs, then exit status 1 and one stderr line."""
    monkeypatch.setenv('PGPORT', 'not-a-port')

    assert main(['activate', f'ncit@{FIXTURE_VERSION}']) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert 'not-a-port' in err


@pytest.mark.usefixtures('role_without_create')
def test_an_activate_postgresql_refuses_is_one_line_naming_the_state_and_returns_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Given a role that may not create the catalogue in the database, when `oncospec activate` runs, then exit
    status 1 and a single stderr line that names the state and PostgreSQL's reason, not a traceback."""
    assert main(['activate', f'ncit@{FIXTURE_VERSION}']) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert 'permission denied' in err
    assert f'ncit@{FIXTURE_VERSION}:' in err
    assert 'Traceback' not in err


@pytest.mark.parametrize('command', ['load', 'activate'])
def test_ctrl_c_of_load_or_activate_is_one_line_naming_the_signal_and_returns_130(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """Given `load` or `activate` waiting for PostgreSQL, when Ctrl-C comes (INT), then exit status 130 (128 plus
    the signal's number) and a single stderr line naming the command and the signal, not a traceback."""
    argument = str(build_state(tmp_path / 'state')) if command == 'load' else f'ncit@{FIXTURE_VERSION}'

    async def interrupted(*_args: object, **_kwargs: object) -> asyncpg.Connection:
        signal.raise_signal(signal.SIGINT)
        await asyncio.sleep(60)  # cancelled by `asyncio.run` on the signal, which then raises KeyboardInterrupt
        raise AssertionError

    monkeypatch.setattr(asyncpg, 'connect', interrupted)
    # Ctrl-C as an interactive shell delivers it, whatever pytest was started with (a job started with `&` ignores INT).
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        status = main([command, argument])
    finally:
        _ = signal.signal(signal.SIGINT, previous)

    assert status == 128 + signal.SIGINT
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert err.startswith(f'{command}: ')
    assert 'SIGINT' in err
    assert 'Traceback' not in err
