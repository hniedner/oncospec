"""Load built content states into PostgreSQL, switch which one `current` names, and resolve a request's state.

The read store (`docs/DECISIONS.md`, D13): a catalogue schema `oncospec` lists the loaded states and, per terminology,
the state `current` names; each state is a schema of its own, `state_<id>`, named from its catalogue row's integer id,
so no request or release text ever becomes an identifier. The catalogue and the tables below are the declaration of
the store (D8): a reader reflects them and declares nothing twice.

Beside the files' rows, a terminology state holds what `oncospec.maps` derives from its concepts: the map sets and
mappings that the release carries, what of them is left out, and the concepts that are past use.

A state is of one of two kinds, named by its manifest: a terminology (`"terminology": "ncit"`, written by
`oncospec.ncit.build` in format 4, loaded as table layout 6) or a registry (`"registry": "cadsr"`, written by
`oncospec.cadsr.build` in format 3, loaded as table layout 7). `load` reads only those, opens the files the format
names, and streams their rows to the server by client-side COPY while it hashes them, so the bytes checked are the
bytes sent and the server never reads the directory (which the builder makes readable by its owner only). The whole
load is one transaction: the catalogue row, the schema, the tables and the rows commit together or not at all. A state
already loaded is refused, and so is another build of the same version: a published state is never changed.

Before the transaction, every entry of the directory must be a regular file (a symbolic link, a FIFO or a directory in
a file's place is refused), the manifest's version must be one its builder writes (`oncospec.ncit_release` for NCIt; a
calendar day for caDSR), and the state's own record of its source must name the manifest's source and version: NCIt's
`release.json` by its terminology and version, caDSR's `export.json` by the day in its first member's name.

The catalogue is created where it is missing and never altered. One of another shape, made by an earlier version of
this module, is refused by the loader and by the service, which name the remedy: a new database (#32).
"""

from dataclasses import dataclass
from datetime import date
import hashlib
import json
import re
import stat
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

import asyncpg

from oncospec import cadsr
from oncospec import maps
from oncospec import ncit_release
from oncospec import related
from oncospec.sources import quoted
from oncospec.states import BuildError

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterable
    from collections.abc import Iterator
    from io import BufferedReader
    from pathlib import Path

    from asyncpg.pool import PoolConnectionProxy

TERMINOLOGY_LAYOUT = 6
"""The table layout this loader writes for an NCIt state; a reader states the layouts it can read and refuses the
others."""
REGISTRY_LAYOUT = 7
"""The table layout this loader writes for a caDSR state. Layout 7 adds `used_by` and the statuses in
`related_elements` (D56)."""
ROLES: Final = ('object class', 'property', 'representation', 'value meaning')
"""The roles a data element uses a concept in, in the order lists give them. `used_by` holds a role's place, from 1."""

_MANIFEST = 'manifest.json'
_CURRENT = 'current'
VERSION_PATTERN = r'^[A-Za-z0-9][A-Za-z0-9._-]*$'
"""The release versions a state may have: the contract's pattern for `v` (`spec/openapi.yaml`), so every loaded state
can be addressed."""
_LOCK = 0x6F6E636F  # one advisory lock for every load and switch: the catalogue is created and checked by one at a time

_CATALOGUE = """
create schema if not exists oncospec;
create table if not exists oncospec.states (
    id bigint generated always as identity primary key,
    kind text not null check (kind in ('terminology', 'registry')),
    source text not null,
    version text not null,
    layout integer not null,
    manifest jsonb not null,
    manifest_sha256 text not null,
    loaded_at timestamptz not null default now(),
    unique (source, version),
    unique (id, source)
);
create table if not exists oncospec.current (
    source text primary key,
    state_id bigint not null,
    foreign key (state_id, source) references oncospec.states (id, source)
);
"""
# The catalogue's columns as `_CATALOGUE` declares them, by table; a catalogue with others is refused.
_CATALOGUE_COLUMNS = {
    'current': ['source', 'state_id'],
    'states': ['id', 'kind', 'source', 'version', 'layout', 'manifest', 'manifest_sha256', 'loaded_at'],
}
_COLUMNS = """
select c.relname::text, array_agg(a.attname::text order by a.attnum)
from pg_class c join pg_namespace n on n.oid = c.relnamespace join pg_attribute a on a.attrelid = c.oid
where n.nspname = 'oncospec' and c.relname in ('states', 'current') and a.attnum > 0 and not a.attisdropped
group by 1
"""

# Layout 6 (NCIt; caDSR has layouts of its own): the tables of layout 5 (#49) and those derived from the concepts
# (`oncospec.maps`, #205): `map_sets`, `maps_left_out`, `mappings` and `past_concepts`. Each table of a file keeps the
# line as `document` and the columns a reader queries, generated from it, so PostgreSQL checks every value's type.
# `names.tsv` holds the line's words (oncospec.words) with their positions, built without PostgreSQL's text parser: a
# query builds its tsquery by cast from the same words. The word rule is part of the layout.
_TABLES = """
create schema {schema};
create function {schema}.positional_tsvector(words jsonb) returns tsvector
    language sql immutable strict parallel safe
    return (
        select coalesce(
            string_agg(
                format('''%s'':%s', replace(replace(word, '\\', '\\\\'), '''', ''''''), position), ' '
            ),
            ''
        )::tsvector
        from jsonb_array_elements_text(words) with ordinality as w (word, position)
    );
create table {schema}.concepts (
    document jsonb not null,
    code text generated always as (document->>'code') stored primary key
);
create table {schema}.release (
    document jsonb not null
);
create table {schema}.parents (
    document jsonb not null,
    code text generated always as (document->>'code') stored not null,
    parent text generated always as (document->>'parent') stored not null,
    defining boolean generated always as ((document->'defining')::boolean) stored not null
);
create table {schema}.roles (
    document jsonb not null,
    code text generated always as (document->>'code') stored not null,
    role text generated always as (document->>'role') stored not null,
    target text generated always as (document->>'target') stored not null
);
create table {schema}.associations (
    document jsonb not null,
    code text generated always as (document->>'code') stored not null,
    association text generated always as (document->>'association') stored not null,
    target text generated always as (document->>'target') stored not null
);
create table {schema}.closure (
    document jsonb not null,
    ancestor text generated always as (document->>'ancestor') stored not null,
    descendant text generated always as (document->>'descendant') stored not null,
    depth integer generated always as ((document->'depth')::integer) stored not null
);
create table {schema}.kinds (
    document jsonb not null,
    code text generated always as (document->>'code') stored primary key,
    type text generated always as (document->>'type') stored not null
);
create table {schema}.history (
    document jsonb not null,
    code text generated always as (document->>'code') stored not null,
    position integer generated always as ((document->'position')::integer) stored not null,
    primary key (code, position)
);
create table {schema}.names (
    document jsonb not null,
    code text generated always as (document->>'code') stored not null,
    kind text generated always as (document->>'kind') stored not null,
    position integer generated always as ((document->'position')::integer) stored not null,
    tsv tsvector generated always as ({schema}.positional_tsvector(document->'words')) stored not null
);
create table {schema}.map_sets (
    id text primary key,
    target text not null,
    target_version text,
    rows integer not null
);
create table {schema}.maps_left_out (
    target text,
    target_version text,
    rows integer not null,
    why text not null
);
create table {schema}.mappings (
    set_id text not null references {schema}.map_sets,
    position integer not null,
    source_code text not null,
    target_code text,
    target_name text not null,
    name_plain text not null,
    name_key text not null,
    relation text,
    term_type text,
    primary key (set_id, position)
);
create table {schema}.past_concepts (
    code text primary key,
    stage text not null
);
"""
# Built after the rows are in, then the planner's statistics, so a query's plan does not wait for autovacuum.
_INDEXES = """
create index on {schema}.parents (code);
create index on {schema}.parents (parent);
create index on {schema}.roles (code);
create index on {schema}.roles (target);
create index on {schema}.associations (code);
create index on {schema}.associations (target);
alter table {schema}.closure add primary key (ancestor, depth, descendant);
create index on {schema}.closure (descendant);
create index on {schema}.names (code);
create index on {schema}.names using gin (tsv);
create index on {schema}.history ((document->>'reference')) where document->>'action' = 'merge';
create index on {schema}.mappings (set_id, source_code);
create index on {schema}.mappings (set_id, name_key);
create index on {schema}.mappings (set_id, target_code);
analyze {schema}.concepts, {schema}.parents, {schema}.roles, {schema}.associations, {schema}.closure, {schema}.names,
    {schema}.kinds, {schema}.history, {schema}.map_sets, {schema}.maps_left_out, {schema}.mappings,
    {schema}.past_concepts;
"""

# Layout 7 (caDSR), with an index for each list of where an item is used (B3), the tables of `related` (B14) and
# `used_by`: the line as `document`, the columns a read queries generated from it. An item is keyed by its public id
# and version, as text, as the export writes them. A permissible value's `position` is its line's place in the file,
# so a value domain's values keep the export's order.
_ITEMS = {
    'data_elements': ('PUBLICID', 'VERSION'),
    'data_element_concepts': ('PublicId', 'Version'),
    'value_domains': ('PublicId', 'Version'),
    'object_classes': ('PublicId', 'Version'),
    'properties': ('PublicId', 'Version'),
    'representations': ('PublicId', 'Version'),
    'conceptual_domains': ('PublicId', 'Version'),
    'classification_schemes': ('PublicId', 'Version'),
    'value_meanings': ('VMPUBLICID', 'VMVERSION'),
}
_ITEM_TABLE = """
create table {{schema}}.{table} (
    document jsonb not null,
    public_id text generated always as (document->>'{public_id}') stored not null,
    version text generated always as (document->>'{version}') stored not null,
    primary key (public_id, version)
);"""
_REGISTRY_TABLES = (
    'create schema {schema};'
    + ''.join(_ITEM_TABLE.format(table=table, public_id=key[0], version=key[1]) for table, key in _ITEMS.items())
    + """
create table {schema}.permissible_values (
    document jsonb not null,
    position bigint generated always as identity primary key,
    value_domain_id text generated always as (document->'value_domain'->>'PublicId') stored not null,
    value_domain_version text generated always as (document->'value_domain'->>'Version') stored not null,
    value_meaning_id text generated always as (document->>'VMPUBLICID') stored not null,
    value_meaning_version text generated always as (document->>'VMVERSION') stored not null
);
create table {schema}.concept_usage (
    document jsonb not null,
    code text generated always as (document->>'code') stored not null,
    role text generated always as (document->>'role') stored not null,
    data_element_id text generated always as (document->'data_element'->>0) stored not null,
    data_element_version text generated always as (document->'data_element'->>1) stored not null,
    ncit boolean generated always as ((document->'ncit')::boolean) stored not null
);
create table {schema}.export (
    document jsonb not null
);
"""
)
_REGISTRY_INDEXES = (
    """
create index on {schema}.permissible_values (value_domain_id, value_domain_version, position);
create index on {schema}.permissible_values (value_meaning_id, value_meaning_version);
create index on {schema}.data_elements
    ((document->'VALUEDOMAIN'->>'PublicId'), (document->'VALUEDOMAIN'->>'Version'));
create index on {schema}.data_elements
    ((document->'DATAELEMENTCONCEPT'->>'PublicId'), (document->'DATAELEMENTCONCEPT'->>'Version'));
create index on {schema}.data_element_concepts
    ((document->'ObjectClass'->>'PublicId'), (document->'ObjectClass'->>'Version'));
create index on {schema}.data_element_concepts
    ((document->'Property'->>'PublicId'), (document->'Property'->>'Version'));
create index on {schema}.concept_usage (code);
create index on {schema}.concept_usage (data_element_id, data_element_version);
analyze """
    + ', '.join(f'{{schema}}.{table}' for table in (*_ITEMS, 'permissible_values', 'concept_usage', 'export'))
    + ';'
    + related.TABLES
)


# The uses of NCIt's codes, one row for each code, role and data element; `main` where the export marks the code as
# primary in that role. Read by index alone, so that a broad concept's data elements are counted within the time limit
# (D56).
_USED_BY = """
create table {schema}.used_by as
select u.code, array_position(array[ROLES], u.role)::smallint as role, e.element,
    bool_or(u.document->>'primary' is not distinct from 'Yes') as main
from {schema}.concept_usage u
join {schema}.related_elements e on e.public_id = u.data_element_id and e.version = u.data_element_version
where u.ncit group by 1, 2, 3 order by 1, 2, 3;
alter table {schema}.used_by add primary key (code, role, element) include (main);
analyze {schema}.used_by;
""".replace('ROLES', ', '.join(f"'{role}'" for role in ROLES))


@dataclass(frozen=True)
class _Kind:
    """What a state of one kind is: the sources it may name, the manifest format and table layout, each file with its
    table, the file whose lines must carry a code, the file that holds one row (the state's record of its source), and
    its tables' SQL, the table whose index counts a broad concept's rows; why its builder would refuse a version, and
    the source and version its record names."""

    sources: tuple[str, ...]
    format: int
    layout: int
    files: dict[str, str]
    keyed: str | None
    single: str
    tables: str
    indexes: str
    counted: str
    version_fault: Callable[[str], str | None]
    recorded: Callable[[dict[str, object]], tuple[object, object]]


def _release_names(record: dict[str, object]) -> tuple[object, object]:
    """The terminology and version an NCIt state's `release.json` records."""
    return record.get('terminology'), record.get('version')


def _export_names(record: dict[str, object]) -> tuple[object, object]:
    """The registry and version a caDSR state's `export.json` records: the day its members' names carry, if they are
    names of one run of a caDSR export."""
    try:
        names = [cast('dict[str, object]', member)['name'] for member in cast('list[object]', record['members'])]
        return 'cadsr', cadsr.export_day(cast('list[str]', names))
    except (KeyError, TypeError) as error:
        raise StoreError('holds no list of members with names') from error
    except BuildError as error:
        raise StoreError(str(error)) from error


def _day_fault(version: str) -> str | None:
    """Why `version` is not a caDSR export's version, a calendar day written `yyyy-mm-dd`, or None."""
    try:
        day = date.fromisoformat(version).isoformat()
    except ValueError:
        day = None
    return None if day == version else "is no calendar day written yyyy-mm-dd, as a caDSR export's version is"


# By the manifest's key that names the source.
_KINDS: Final = {
    'terminology': _Kind(
        sources=('ncit',),
        format=4,
        layout=TERMINOLOGY_LAYOUT,
        files={
            'concepts.jsonl': 'concepts',
            'release.json': 'release',
            'parents.jsonl': 'parents',
            'roles.jsonl': 'roles',
            'associations.jsonl': 'associations',
            'closure.jsonl': 'closure',
            'names.jsonl': 'names',
            'kinds.jsonl': 'kinds',
            'history.jsonl': 'history',
        },
        keyed='concepts.jsonl',
        single='release.json',
        tables=_TABLES,
        indexes=_INDEXES,
        counted='closure',
        version_fault=ncit_release.version_fault,
        recorded=_release_names,
    ),
    'registry': _Kind(
        sources=('cadsr',),
        format=3,
        layout=REGISTRY_LAYOUT,
        files={f'{table}.jsonl': table for table in (*_ITEMS, 'permissible_values', 'concept_usage')}
        | {'export.json': 'export'},
        keyed=None,
        single='export.json',
        tables=_REGISTRY_TABLES,
        indexes=_REGISTRY_INDEXES + _USED_BY,
        counted='used_by',
        version_fault=_day_fault,
        recorded=_export_names,
    ),
}


class StoreError(Exception):
    """A load or a switch is refused; the message says why and names the state."""


@dataclass(frozen=True)
class State:
    """A loaded content state: its kind (`terminology` or `registry`), source (`ncit`, `cadsr`), version, table layout
    and schema."""

    kind: str
    source: str
    version: str
    layout: int
    schema: str


@dataclass(frozen=True)
class _Manifest:
    kind: str
    source: str
    version: str
    checksums: dict[str, str]
    history: bool
    """Whether it names a history file that the state was built with."""


async def load(connection: asyncpg.Connection, state_dir: Path, *, say: Callable[[str], object] = str) -> None:
    """Load the built state in `state_dir` into a schema of its own, in one transaction; never activates it. Once it is
    loaded, `say` is told what a reader of the state should be told: a line for each map set that has no rows."""
    data = _read_manifest(state_dir)
    manifest = _check_manifest(state_dir, data)
    _check_record(state_dir, manifest)
    digest = hashlib.sha256(data).hexdigest()
    kind = _KINDS[manifest.kind]
    async with connection.transaction():
        await _catalogue(connection, str(state_dir))
        loaded = cast(
            'str | None',
            await connection.fetchval(
                'select manifest_sha256 from oncospec.states where source = $1 and version = $2',
                manifest.source,
                manifest.version,
            ),
        )
        if loaded is not None:
            build = 'the same build' if loaded == digest else 'another build of that version'
            raise StoreError(f'{state_dir}: {manifest.source}@{manifest.version} is already loaded, from {build}')
        state_id = cast(
            'int',
            await connection.fetchval(
                """insert into oncospec.states (kind, source, version, layout, manifest, manifest_sha256)
                values ($1, $2, $3, $4, $5, $6) returning id""",
                manifest.kind,
                manifest.source,
                manifest.version,
                kind.layout,
                data.decode('utf-8'),
                digest,
            ),
        )
        schema = _schema(state_id)
        _ = await connection.execute(kind.tables.format(schema=f'"{schema}"'))
        for name, table in kind.files.items():
            stream = _Stream(state_dir, name, keyed=name == kind.keyed, single=name == kind.single)
            await _copy(connection, stream, table, schema, manifest)
        try:
            said = await maps.derive(connection, schema) if manifest.kind == 'terminology' else []
        except maps.MapsError as error:
            raise StoreError(f'{state_dir}: {error}') from error
        _ = await connection.execute(kind.indexes.format(schema=f'"{schema}"'))
    await _settle(connection, f'"{schema}".{kind.counted}')
    for line in said:
        _ = say(f'{manifest.source}@{manifest.version}: {line}')


async def _settle(connection: asyncpg.Connection, table: str) -> None:
    """Vacuum the loaded `table`, so that its index alone answers, without a look at each row. PostgreSQL does so itself
    some time later; within a caller's transaction it is left to it, as no vacuum can run there."""
    if not connection.is_in_transaction():
        _ = await connection.execute(f'vacuum {table}')


def named(state_dir: Path) -> tuple[str, str]:
    """The source and version that the manifest of `state_dir` names."""
    manifest = _check_manifest(state_dir, _read_manifest(state_dir))
    return manifest.source, manifest.version


@dataclass(frozen=True)
class Built:
    """A built state as its manifest names it, with the SHA-256 the loader would record for the manifest."""

    source: str
    version: str
    manifest_sha256: str


def built(state_dir: Path, name: str) -> tuple[Built, Iterator[dict[str, object]]]:
    """The terminology state in `state_dir`, and the rows of its file `name`: StoreError at their end where the file is
    not the one of the manifest."""
    data = _read_manifest(state_dir)
    manifest = _check_manifest(state_dir, data)
    if manifest.kind != 'terminology':
        raise StoreError(f'{state_dir}: holds a {manifest.kind}, not a terminology')
    return Built(manifest.source, manifest.version, hashlib.sha256(data).hexdigest()), _rows(state_dir, name, manifest)


def _rows(state_dir: Path, name: str, manifest: _Manifest) -> Iterator[dict[str, object]]:
    stream = _Stream(state_dir, name, keyed=True, single=False)
    with stream.open() as lines:
        for (row,) in stream.records(lines):
            yield _json(row.encode('utf-8'))
    stream.check(manifest.checksums[name], stream.digest.hexdigest())


async def activate(connection: asyncpg.Connection, source: str, version: str) -> None:
    """Make the loaded state `source@version`, of either kind, the one `source@current` resolves to."""
    async with connection.transaction():
        await _catalogue(connection, f'{source}@{version}')
        state_id = cast(
            'int | None',
            await connection.fetchval(
                'select id from oncospec.states where source = $1 and version = $2', source, version
            ),
        )
        if state_id is None:
            raise StoreError(f'{source}@{version} is not loaded')
        _ = await connection.execute(
            """insert into oncospec.current (source, state_id) values ($1, $2)
            on conflict (source) do update set state_id = excluded.state_id""",
            source,
            state_id,
        )


async def resolve(
    connection: asyncpg.Connection | PoolConnectionProxy, source: str, version: str, *, kind: str
) -> State | None:
    """The loaded state `source@version` of `kind`, where `version` may be `current`; None if there is none, or if
    that state is of another kind."""
    if await connection.fetchval("select to_regclass('oncospec.current')") is None:
        return None  # nothing was ever loaded here; asked without an error, so a caller's transaction goes on
    columns = 'select s.source, s.version, s.layout, s.id from oncospec.states s'
    if version == _CURRENT:
        row = await connection.fetchrow(
            f'{columns} join oncospec.current c on c.state_id = s.id where c.source = $1 and s.kind = $2', source, kind
        )
    else:
        row = await connection.fetchrow(
            f'{columns} where s.source = $1 and s.version = $2 and s.kind = $3', source, version, kind
        )
    if row is None:
        return None
    found: tuple[str, str, int, int] = tuple(row)
    return State(kind, *found[:3], schema=_schema(found[3]))


@dataclass(frozen=True)
class Loaded:
    """A loaded state as the catalogue lists it: whether its terminology's `current` names it, and the SHA-256 the
    loader recorded for its manifest."""

    state: State
    current: bool
    manifest_sha256: str


async def loaded(connection: asyncpg.Connection | PoolConnectionProxy) -> list[Loaded]:
    """Every loaded state, by source (byte order), then in load order. Empty where nothing was ever loaded."""
    if await connection.fetchval("select to_regclass('oncospec.current')") is None:
        return []
    rows = await connection.fetch(
        """select s.kind, s.source, s.version, s.layout, s.id, c.state_id is not null, s.manifest_sha256
        from oncospec.states s left join oncospec.current c on c.state_id = s.id
        order by s.source collate "C", s.id"""
    )
    found = [cast('tuple[str, str, str, int, int, bool, str]', tuple(row)) for row in rows]
    return [
        Loaded(State(kind, source, v, layout, schema=_schema(state_id)), current, digest)
        for kind, source, v, layout, state_id, current, digest in found
    ]


async def catalogue_fault(connection: asyncpg.Connection | PoolConnectionProxy) -> str | None:
    """Why this database's catalogue cannot be used, naming the remedy; None where it is the one `_CATALOGUE`
    declares or there is none yet."""
    found = {cast('str', row[0]): cast('list[str]', row[1]) for row in await connection.fetch(_COLUMNS)}
    if not found or found == _CATALOGUE_COLUMNS:
        return None
    held = '; '.join(f'oncospec.{table} has {", ".join(columns)}' for table, columns in sorted(found.items()))
    return (
        f'the catalogue in this database is not the one this version writes ({held}); '
        'load the states into a new database (README, "Run it locally")'
    )


def _schema(state_id: int) -> str:
    """The schema of the state with catalogue id `state_id`: from the integer, never stored or read from text."""
    return f'state_{state_id:d}'


async def _catalogue(connection: asyncpg.Connection, target: str) -> None:
    """Take the lock, refuse a catalogue of another shape (before anything is created beside it), then create what is
    missing."""
    _ = await connection.execute(f'select pg_advisory_xact_lock({_LOCK})')
    if reason := await catalogue_fault(connection):
        raise StoreError(f'{target}: {reason}')
    _ = await connection.execute(_CATALOGUE)


def _read_manifest(state_dir: Path) -> bytes:
    _check_regular(state_dir, _MANIFEST)
    try:
        return (state_dir / _MANIFEST).read_bytes()
    except OSError as error:
        raise StoreError(f'{state_dir}: cannot read {_MANIFEST}: {error.strerror}') from error


def _check_regular(state_dir: Path, name: str) -> None:
    """Refuse an entry `name` of the state directory that is not a regular file, before it is opened."""
    try:
        mode = (state_dir / name).lstat().st_mode
    except OSError as error:
        raise StoreError(f'{state_dir}: cannot read {name}: {error.strerror}') from error
    if not stat.S_ISREG(mode):
        raise StoreError(f'{state_dir}: {name} is not a regular file (a link, a directory or a FIFO in its place)')


def _check_record(state_dir: Path, manifest: _Manifest) -> None:
    """Refuse a state whose record of its source (`release.json`, `export.json`) names another source or version
    than its manifest, or has a history where the manifest names none, or the reverse; the record is first held, as its
    copy is, to its checksum and to being one JSON object."""
    kind = _KINDS[manifest.kind]
    stream = _Stream(state_dir, kind.single, keyed=False, single=True)
    with stream.open() as lines:
        rows = list(stream.records(lines))
    stream.check(manifest.checksums[kind.single], stream.digest.hexdigest())
    try:
        record = _json(rows[0][0].encode('utf-8'))
        source, version = kind.recorded(record)
    except StoreError as error:
        raise StoreError(f'{state_dir}: {kind.single}: {error}') from error
    if (source, version) != (manifest.source, manifest.version):
        recorded, named = quoted(f'{source}@{version}'), quoted(f'{manifest.source}@{manifest.version}')
        raise StoreError(f'{state_dir}: {kind.single} records {recorded}, but {_MANIFEST} names {named}')
    if manifest.history != ('history' in record):
        raise StoreError(f'{state_dir}: {_MANIFEST} and {kind.single} disagree on whether there is a history')


def _check_manifest(state_dir: Path, data: bytes) -> _Manifest:
    """The manifest's kind, source, version and checksums, once its kind, format, source and file set are the ones
    this loader reads and the directory holds exactly those files."""
    try:
        manifest = _json(data)
    except ValueError as error:
        raise StoreError(f'{state_dir}: {_MANIFEST} is not a JSON object: {error}') from error
    reason = _manifest_fault(manifest)
    if reason:
        raise StoreError(f'{state_dir}: {_MANIFEST} {reason}')
    kind = next(name for name in _KINDS if name in manifest)
    present = sorted(path.name for path in state_dir.iterdir())
    for name in present:
        _check_regular(state_dir, name)
    expected = sorted((*_KINDS[kind].files, _MANIFEST))
    if present != expected:
        raise StoreError(f'{state_dir}: holds {", ".join(present)}; a {kind} state holds {", ".join(expected)}')
    checksums = cast('dict[str, str]', manifest['files'])
    history = 'name' in cast('dict[str, object]', manifest.get('history', {}))
    return _Manifest(kind, cast('str', manifest[kind]), cast('str', manifest['version']), checksums, history)


def _manifest_fault(manifest: dict[str, object]) -> str | None:
    """What makes `manifest` one this loader does not read, or None."""
    named = [name for name in _KINDS if name in manifest]
    if len(named) != 1:
        which = 'both a terminology and a registry' if named else 'neither a terminology nor a registry'
        return f'names {which}; a state names one'
    return _kind_fault(named[0], manifest) or _history_fault(named[0], manifest)


def _kind_fault(name: str, manifest: dict[str, object]) -> str | None:
    """What makes `manifest`, which names a state of kind `name`, one this loader does not read, or None."""
    kind = _KINDS[name]
    found, files = manifest.get('format'), manifest.get('files')
    if not (type(found) is int and found == kind.format):
        written = f'format {found!r}' if 'format' in manifest else 'no format'
        again = f'build the state again (`oncospec build {kind.sources[0]}`)'
        return f'has {written}; this loader reads format {kind.format} for a {name}: {again}'
    if manifest[name] not in kind.sources:
        return f'names {name} {manifest[name]!r}; this loader loads {", ".join(kind.sources)}'
    if reason := _version_fault(kind, manifest.get('version')):
        return reason
    if not (isinstance(files, dict) and sorted(cast('dict[str, object]', files)) == sorted(kind.files)):
        return f'lists other files than {", ".join(kind.files)}'
    return None


def _history_fault(name: str, manifest: dict[str, object]) -> str | None:
    """Whether the `history` of a terminology's manifest holds neither the file's `name` nor, in its place, that of the
    `absent` one, or a registry's manifest holds any."""
    if name == 'registry':
        return 'names a history, which a registry state has none of' if 'history' in manifest else None
    history = manifest.get('history')
    if isinstance(history, dict) and ('name' in history) != ('absent' in history):
        return None
    return 'says neither which history file it was built with nor that there was none'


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
                f'{stream.state_dir}: {stream.name}: PostgreSQL refused a row: {" ".join(str(error).split())}'
            ) from error
    stream.check(expected, stream.digest.hexdigest())


def _version_fault(kind: _Kind, version: object) -> str | None:
    if not isinstance(version, str) or not version:
        return 'names no version'
    if version.casefold() == _CURRENT:
        return f"names the version {version!r}, which is the store's name {_CURRENT!r} for the state that is current"
    if not re.fullmatch(VERSION_PATTERN, version):
        return f'names the version {version!r}, which the contract cannot address (pattern {VERSION_PATTERN})'
    if (fault := kind.version_fault(version)) is not None:
        return f'names the version {version!r}, which {fault}'
    return None


class _Stream:
    """The lines of one state file as COPY records, hashed as they are read. The number of the first line that is not
    a row is kept and the whole file is read on, so a changed file is reported as changed, not as a bad line; the rows
    sent meanwhile go with the refused load's rollback. A keyed file's rows carry a code; a single one holds one row."""

    def __init__(self, state_dir: Path, name: str, *, keyed: bool, single: bool) -> None:
        self.state_dir: Final = state_dir
        self.name: Final = name
        self.keyed: Final = keyed
        self.single: Final = single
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
