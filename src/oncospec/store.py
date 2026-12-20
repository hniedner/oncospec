"""Load built content states into PostgreSQL, switch which one `current` names, and resolve a request's state.

The read store (`docs/DECISIONS.md`, D13): a catalogue schema `oncospec` lists the loaded states and, per terminology,
the state `current` names; each state is a schema of its own, `state_<id>`, named from its catalogue row's integer id,
so no request or release text ever becomes an identifier. The catalogue and the tables below are the declaration of
the store (D8): a reader reflects them and declares nothing twice.

`load` takes a directory written by `oncospec.ncit.build`. It reads manifest format 1 only, opens the two files that
format names, and streams their rows to the server by client-side COPY while it hashes them, so the bytes checked are
the bytes sent and the server never reads the directory (which the builder makes readable by its owner only). The
whole load is one transaction: the catalogue row, the schema, the tables and the rows commit together or not at all.
A state already loaded is refused, and so is another build of the same version: a published state is never changed.
"""

from dataclasses import dataclass
import hashlib
import json
import re
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

import asyncpg

if TYPE_CHECKING:
    from collections.abc import Iterable
    from collections.abc import Iterator
    from io import BufferedReader
    from pathlib import Path

    from asyncpg.pool import PoolConnectionProxy

LAYOUT = 1
"""The table layout this loader writes; a reader states the layouts it can read and refuses the others."""

_FORMAT = 1
_FILES = {'concepts.jsonl': 'concepts', 'release.json': 'release'}  # format 1's files, each with its table
_MANIFEST = 'manifest.json'
_TERMINOLOGIES = ('ncit',)
_CURRENT = 'current'
VERSION_PATTERN = r'^[A-Za-z0-9][A-Za-z0-9._-]*$'
"""The release versions a state may have: the contract's pattern for `v` (`spec/openapi.yaml`), so every loaded state
can be addressed."""
_LOCK = 0x6F6E636F  # one advisory lock for every load and switch: the catalogue is created and checked by one at a time

_CATALOGUE = """
create schema if not exists oncospec;
create table if not exists oncospec.states (
    id bigint generated always as identity primary key,
    terminology text not null,
    version text not null,
    layout integer not null,
    manifest jsonb not null,
    manifest_sha256 text not null,
    loaded_at timestamptz not null default now(),
    unique (terminology, version),
    unique (id, terminology)
);
create table if not exists oncospec.current (
    terminology text primary key,
    state_id bigint not null,
    foreign key (state_id, terminology) references oncospec.states (id, terminology)
);
"""

_TABLES = """
create schema {schema};
create table {schema}.concepts (
    document jsonb not null,
    code text generated always as (document->>'code') stored primary key
);
create table {schema}.release (
    document jsonb not null
);
"""


class StoreError(Exception):
    """A load or a switch is refused; the message says why and names the state."""


@dataclass(frozen=True)
class State:
    """A loaded content state: its terminology, release version, table layout and schema."""

    terminology: str
    version: str
    layout: int
    schema: str


@dataclass(frozen=True)
class _Manifest:
    terminology: str
    version: str
    checksums: dict[str, str]


async def load(connection: asyncpg.Connection, state_dir: Path) -> None:
    """Load the built state in `state_dir` into a schema of its own, in one transaction; never activates it."""
    data = _read_manifest(state_dir)
    manifest = _check_manifest(state_dir, data)
    digest = hashlib.sha256(data).hexdigest()
    async with connection.transaction():
        await _catalogue(connection)
        loaded = cast(
            'str | None',
            await connection.fetchval(
                'select manifest_sha256 from oncospec.states where terminology = $1 and version = $2',
                manifest.terminology,
                manifest.version,
            ),
        )
        if loaded is not None:
            build = 'the same build' if loaded == digest else 'another build of that version'
            raise StoreError(f'{state_dir}: {manifest.terminology}@{manifest.version} is already loaded, from {build}')
        state_id = cast(
            'int',
            await connection.fetchval(
                """insert into oncospec.states (terminology, version, layout, manifest, manifest_sha256)
                values ($1, $2, $3, $4, $5) returning id""",
                manifest.terminology,
                manifest.version,
                LAYOUT,
                data.decode('utf-8'),
                digest,
            ),
        )
        schema = _schema(state_id)
        _ = await connection.execute(_TABLES.format(schema=f'"{schema}"'))
        for name, table in _FILES.items():
            await _copy(connection, _Stream(state_dir, name, keyed=table == 'concepts'), table, schema, manifest)


async def activate(connection: asyncpg.Connection, terminology: str, version: str) -> None:
    """Make the loaded state `terminology@version` the one `terminology@current` resolves to."""
    async with connection.transaction():
        await _catalogue(connection)
        state_id = cast(
            'int | None',
            await connection.fetchval(
                'select id from oncospec.states where terminology = $1 and version = $2', terminology, version
            ),
        )
        if state_id is None:
            raise StoreError(f'{terminology}@{version} is not loaded')
        _ = await connection.execute(
            """insert into oncospec.current (terminology, state_id) values ($1, $2)
            on conflict (terminology) do update set state_id = excluded.state_id""",
            terminology,
            state_id,
        )


async def resolve(connection: asyncpg.Connection | PoolConnectionProxy, terminology: str, version: str) -> State | None:
    """The loaded state `terminology@version`, where `version` may be `current`; None if there is none."""
    if await connection.fetchval("select to_regclass('oncospec.current')") is None:
        return None  # nothing was ever loaded here; asked without an error, so a caller's transaction goes on
    columns = 'select s.terminology, s.version, s.layout, s.id from oncospec.states s'
    if version == _CURRENT:
        row = await connection.fetchrow(
            f'{columns} join oncospec.current c on c.state_id = s.id where c.terminology = $1', terminology
        )
    else:
        row = await connection.fetchrow(f'{columns} where s.terminology = $1 and s.version = $2', terminology, version)
    if row is None:
        return None
    found: tuple[str, str, int, int] = tuple(row)
    return State(*found[:3], schema=_schema(found[3]))


def _schema(state_id: int) -> str:
    """The schema of the state with catalogue id `state_id`: from the integer, never stored or read from text."""
    return f'state_{state_id:d}'


async def _catalogue(connection: asyncpg.Connection) -> None:
    _ = await connection.execute(f'select pg_advisory_xact_lock({_LOCK})')
    _ = await connection.execute(_CATALOGUE)


def _read_manifest(state_dir: Path) -> bytes:
    try:
        return (state_dir / _MANIFEST).read_bytes()
    except OSError as error:
        raise StoreError(f'{state_dir}: cannot read {_MANIFEST}: {error.strerror}') from error


def _check_manifest(state_dir: Path, data: bytes) -> _Manifest:
    """The manifest's terminology, version and checksums, once its format, terminology and file set are the ones this
    loader reads and the directory holds exactly those files."""
    try:
        manifest = _json(data)
    except ValueError as error:
        raise StoreError(f'{state_dir}: {_MANIFEST} is not a JSON object: {error}') from error
    reason = _manifest_fault(manifest)
    if reason:
        raise StoreError(f'{state_dir}: {_MANIFEST} {reason}')
    present = sorted(path.name for path in state_dir.iterdir())
    expected = sorted((*_FILES, _MANIFEST))
    if present != expected:
        raise StoreError(f'{state_dir}: holds {", ".join(present)}; a state holds {", ".join(expected)}')
    checksums = cast('dict[str, str]', manifest['files'])
    return _Manifest(cast('str', manifest['terminology']), cast('str', manifest['version']), checksums)


def _manifest_fault(manifest: dict[str, object]) -> str | None:
    """What makes `manifest` one this loader does not read, or None."""
    found, files = manifest.get('format'), manifest.get('files')
    if not (type(found) is int and found == _FORMAT):
        written = f'format {found!r}' if 'format' in manifest else 'no format'
        return f'has {written}; this loader reads format {_FORMAT}'
    if manifest.get('terminology') not in _TERMINOLOGIES:
        return f'names terminology {manifest.get("terminology")!r}; this loader loads {", ".join(_TERMINOLOGIES)}'
    if reason := _version_fault(manifest.get('version')):
        return reason
    if not (isinstance(files, dict) and sorted(cast('dict[str, object]', files)) == sorted(_FILES)):
        return f'lists other files than {", ".join(_FILES)}'
    return None


def _json(data: bytes) -> dict[str, object]:
    """`data` as a JSON object, read as strictly as PostgreSQL's jsonb reads it where Python's json is lenient: UTF-8
    only, no byte order mark, no NaN or Infinity; else ValueError."""
    value = cast('object', json.loads(data.decode('utf-8'), parse_constant=_no_constant))
    if not isinstance(value, dict):
        raise ValueError(f'a JSON {type(value).__name__}')
    return cast('dict[str, object]', value)


def _no_constant(name: str) -> object:
    raise ValueError(f'{name} is not JSON')


async def _copy(connection: asyncpg.Connection, stream: _Stream, table: str, schema: str, manifest: _Manifest) -> None:
    """Copy the stream's file into `schema.table`. What PostgreSQL refuses is one reason, after the checksum: the rest
    of the file is hashed first, so a changed file is still reported as changed."""
    expected = manifest.checksums[stream.name]
    lines = stream.open()
    with lines:
        try:
            _ = await connection.copy_records_to_table(
                table, records=stream.records(lines), columns=['document'], schema_name=schema
            )
        except asyncpg.PostgresError as error:
            _ = lines.seek(0)  # COPY may have stopped part way: the checksum is of the whole file
            stream.check(expected, hashlib.file_digest(lines, 'sha256').hexdigest())
            raise StoreError(
                f'{stream.state_dir}: {stream.name}: PostgreSQL refused a row: {_one_line(error)}'
            ) from error
    stream.check(expected, stream.digest.hexdigest())


def _one_line(error: asyncpg.PostgresError) -> str:
    detail = error.detail
    return ' '.join(f'{error} {detail or ""}'.split())


def _version_fault(version: object) -> str | None:
    if not isinstance(version, str) or not version:
        return 'names no version'
    if version.casefold() == _CURRENT:
        return f"names the version {version!r}, which is the store's name {_CURRENT!r} for the state that is current"
    if not re.fullmatch(VERSION_PATTERN, version):
        return f'names the version {version!r}, which the contract cannot address (pattern {VERSION_PATTERN})'
    return None


class _Stream:
    """The lines of one state file as COPY records, hashed as they are read. The number of the first line that is not
    a row is kept and the whole file is read on, so a changed file is reported as changed, not as a bad line; the rows
    sent meanwhile go with the refused load's rollback. A keyed file's rows carry a code; a single one holds one row."""

    def __init__(self, state_dir: Path, name: str, *, keyed: bool) -> None:
        self.state_dir: Final = state_dir
        self.name: Final = name
        self.keyed: Final = keyed
        self.single: Final = not keyed
        self.digest: Final = hashlib.sha256()
        self.bad_line: int | None = None
        self.rows: int = 0

    def open(self) -> BufferedReader:
        try:
            return (self.state_dir / self.name).open('rb')
        except OSError as error:
            raise StoreError(f'{self.state_dir}: cannot read {self.name}: {error.strerror}') from error

    def records(self, lines: Iterable[bytes]) -> Iterator[tuple[str]]:
        for number, line in enumerate(lines, start=1):
            self.digest.update(line)
            row = self._row(line)
            if row is not None:
                self.rows += 1
                yield (row,)
            elif self.bad_line is None:
                self.bad_line = number

    def _row(self, line: bytes) -> str | None:
        """The line as text, if it is a row this file may hold; else None."""
        try:
            value = _json(line)
        except ValueError:
            return None
        return line.decode('utf-8') if not self.keyed or isinstance(value.get('code'), str) else None

    def check(self, expected: str, digest: str) -> None:
        """Refuse the file if its `digest` is not the `expected` one, then if a line was not a row."""
        if digest != expected:
            raise StoreError(f'{self.state_dir}: {self.name} does not match its checksum in {_MANIFEST}')
        if self.bad_line is not None:
            what = 'a JSON object with a code' if self.keyed else 'a JSON object'
            raise StoreError(f'{self.state_dir}: {self.name} line {self.bad_line} is not {what}')
        if self.single and self.rows != 1:
            raise StoreError(f'{self.state_dir}: {self.name} holds {self.rows} rows; it holds one row')
