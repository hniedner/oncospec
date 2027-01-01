# pyright: reportAny=false, reportExplicitAny=false
"""Helpers for the tests of `oncospec.store`: a database of the test's own, built states, a snapshot of the store."""

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import secrets
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
import zipfile

import asyncpg

from oncospec import cadsr
from oncospec import store
from oncospec.ncit import build

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from collections.abc import Generator

    from oncospec.store import State

HERE: Final = Path(__file__).parent
FIXTURE: Final = HERE / 'fixtures' / 'ncit' / 'ncit-26.09d-fixture.owl'
HISTORY: Final = HERE / 'fixtures' / 'ncit' / 'subset_cumulative_history_26.09d-fixture.zip'
"""The history rows of the fixture's codes, cut by `scripts/cut_history_fixture.py`."""
VERSION_INFO: Final = '<owl:versionInfo>26.09d</owl:versionInfo>'
FIXTURE_VERSION: Final = '26.09d'
SYNTHETIC_VERSION: Final = '26.09d-synthetic'
STATE_FILES: Final = [
    'associations.jsonl',
    'closure.jsonl',
    'concepts.jsonl',
    'history.jsonl',
    'kinds.jsonl',
    'manifest.json',
    'names.jsonl',
    'parents.jsonl',
    'release.json',
    'roles.jsonl',
]
"""The files of a built NCIt state (format 4), in name order."""

CADSR_FIXTURE: Final = HERE / 'fixtures' / 'cadsr' / '2026-07-01'
REGISTRY_VERSION: Final = '2026-07-01'
OLD_CATALOGUE: Final = """
create schema if not exists oncospec;
create table if not exists oncospec.states (
    id bigint generated always as identity primary key, terminology text not null, version text not null,
    layout integer not null, manifest jsonb not null, manifest_sha256 text not null,
    loaded_at timestamptz not null default now(), unique (terminology, version), unique (id, terminology)
);
create table if not exists oncospec.current (
    terminology text primary key, state_id bigint not null,
    foreign key (state_id, terminology) references oncospec.states (id, terminology)
);
"""
"""The catalogue as `oncospec.store` declared it up to 338862f: a database made then still has it."""


TEST_DATABASE: Final = 'oncospec_test_'
"""What the name of every database begins with that the tests make."""


@dataclass(frozen=True)
class Database:
    """A PostgreSQL database created for one test; `run` calls the coroutine function on a connection to it."""

    name: str

    def run[T](self, work: Callable[[asyncpg.Connection], Awaitable[T]]) -> T:
        async def connected() -> T:
            connection = await asyncpg.connect()
            try:
                return await work(connection)
            finally:
                await connection.close()

        return asyncio.run(connected())


async def _administer(statement: str, database: str | None) -> None:
    connection = await asyncpg.connect(database=database)
    try:
        _ = await connection.execute(statement)
    finally:
        await connection.close()


@contextmanager
def made_database() -> Generator[Database]:
    """A new database on the PostgreSQL server the standard `PG*` variables name (default template, so the cluster's
    encoding and collation), dropped at the end, even after a failure. Without a reachable server this fails; a test is
    never skipped. Leftover `oncospec_test_*` databases are not cleaned up automatically, since that would race with
    parallel workers."""
    name = f'{TEST_DATABASE}{os.getpid()}_{secrets.token_hex(4)}'
    # The database to administer from, read before PGDATABASE is pointed at the new one: the drop at the end must never
    # connect to the database it drops.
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
        yield Database(name)
    finally:
        asyncio.run(_administer(f'drop database if exists "{name}" with (force)', admin))


def build_state(directory: Path, *, replace: tuple[str, str] | None = None) -> Path:
    """Build the fixture into `directory` (a state directory), after replacing `replace[0]` by `replace[1]` in it; with
    the fixture's history, unless the replacement changes its version or date, which that file does not fit."""
    source = FIXTURE
    other_release = replace is not None and (replace[0] == VERSION_INFO or 'dc:date' in replace[0])
    history = None if other_release else HISTORY
    if replace is not None:
        text = FIXTURE.read_text(encoding='utf-8')
        assert replace[0] in text, 'the fixture lacks the text this test changes'
        source = directory.parent / f'{directory.name}.owl'
        _ = source.write_text(text.replace(replace[0], replace[1], 1), encoding='utf-8')
    build(source, directory, history=history)
    return directory


def build_synthetic_second_version(directory: Path) -> Path:
    """A synthetic second release: the fixture with its `owl:versionInfo` changed, so a state of version
    `SYNTHETIC_VERSION`. It does not exist as an NCIt release."""
    return build_state(directory, replace=(VERSION_INFO, VERSION_INFO.replace(FIXTURE_VERSION, SYNTHETIC_VERSION)))


def build_registry_state(directory: Path) -> Path:
    """Build the committed caDSR fixture, zipped beside `directory`, into the state directory `directory`."""
    source = directory.parent / f'{directory.name}.zip'
    with zipfile.ZipFile(source, 'w', zipfile.ZIP_DEFLATED) as archive:
        for member in sorted(CADSR_FIXTURE.glob('*.xml'), key=lambda path: int(path.stem.rsplit('_', 1)[1])):
            archive.write(member, member.name)
    cadsr.build(source, directory)
    return directory


def edit_manifest(state_dir: Path, change: Callable[[dict[str, Any]], None]) -> None:
    manifest = json.loads((state_dir / 'manifest.json').read_bytes())
    change(manifest)
    _ = (state_dir / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')


def replace_file(state_dir: Path, name: str, data: bytes) -> None:
    """Replace a state file and write its new SHA-256 into the manifest, so that only the content is wrong."""
    _ = (state_dir / name).write_bytes(data)

    def seal(manifest: dict[str, Any]) -> None:
        manifest['files'][name] = hashlib.sha256(data).hexdigest()

    edit_manifest(state_dir, seal)


def load_current(database: Database, current: Path, *others: Path) -> State:
    """Load the NCIt state directories, `others` first, and make `current` (version `FIXTURE_VERSION`) current; its
    state."""

    async def load(connection: asyncpg.Connection) -> State:
        for state_dir in (*others, current):
            await store.load(connection, state_dir)
        await store.activate(connection, 'ncit', FIXTURE_VERSION)
        state = await store.resolve(connection, 'ncit', FIXTURE_VERSION, kind='terminology')
        assert state is not None
        return state

    return database.run(load)


async def snapshot(connection: asyncpg.Connection) -> dict[str, Any]:
    """Everything the store holds that a refused load or switch must leave as it was: the catalogue rows (every
    column, whatever the catalogue names them), the `state_*` schemas and a digest of each table in them."""
    catalogue: list[Any] = []
    current: list[Any] = []
    if await connection.fetchval("select to_regclass('oncospec.states')") is not None:
        catalogue = [tuple(row) for row in await connection.fetch('select * from oncospec.states order by id')]
        current = [tuple(row) for row in await connection.fetch('select * from oncospec.current order by 1')]
    schemas = [
        row['nspname']
        for row in await connection.fetch(r"select nspname from pg_namespace where nspname like 'state\_%' order by 1")
    ]
    digests: dict[str, Any] = {}
    for row in await connection.fetch(
        r"select schemaname::text, tablename::text from pg_tables where schemaname like 'state\_%' order by 1, 2"
    ):
        schema, table = row
        digests[f'{schema}.{table}'] = await connection.fetchval(
            f"select md5(coalesce(string_agg(t::text, '' order by t::text), '')) from {schema}.{table} t"  # noqa: S608
        )
    return {'states': catalogue, 'current': current, 'schemas': schemas, 'digests': digests}
