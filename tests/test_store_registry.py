# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `oncospec.store` and of `oncospec load` and `activate` for a registry state (#32): the caDSR state
built from the committed fixture, loaded into PostgreSQL in table layout 7.

The expected tables, columns, keys and indexes are the design's (the issue's design comment), and the expected rows
are the built files' own lines; none is read back from the loader. Layout 5 adds the tables the loader derives from
the rows it has loaded (#171); their names and columns are not fixed here, only how many rows they hold.
"""

from collections import Counter
import json
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest

from oncospec import store
from oncospec.cli import main
from oncospec.store import State
from oncospec.store import StoreError
from tests.store_support import FIXTURE_VERSION
from tests.store_support import REGISTRY_VERSION
from tests.store_support import build_registry_state
from tests.store_support import build_state
from tests.store_support import edit_manifest
from tests.store_support import replace_file
from tests.store_support import snapshot
from tests.test_service_concept_uses import ROWS
from tests.test_service_registry import load_export

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import asyncpg

    from tests.store_support import Database

ITEM_TABLES: Final = (
    'classification_schemes',
    'conceptual_domains',
    'data_element_concepts',
    'data_elements',
    'object_classes',
    'properties',
    'representations',
    'value_domains',
    'value_meanings',
)
FILES: Final = {
    **{table: f'{table}.jsonl' for table in (*ITEM_TABLES, 'permissible_values', 'concept_usage')},
    'export': 'export.json',
}
"""Each table of the layout that holds a file, one row per line."""


def load(database: Database, state_dir: Path) -> None:
    database.run(lambda connection: store.load(connection, state_dir))


def activate(database: Database, source: str, version: str) -> None:
    database.run(lambda connection: store.activate(connection, source, version))


def resolve(database: Database, source: str, version: str, kind: str) -> State | None:
    return database.run(lambda connection: store.resolve(connection, source, version, kind=kind))


def registry(database: Database) -> State:
    state = resolve(database, 'cadsr', REGISTRY_VERSION, 'registry')
    assert state is not None, f'cadsr@{REGISTRY_VERSION} does not resolve'
    return state


def lines(state_dir: Path, table: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (state_dir / FILES[table]).read_bytes().splitlines()]


def rows(database: Database, query: str, *arguments: str) -> list[tuple[Any, ...]]:
    async def fetch(connection: asyncpg.Connection) -> list[tuple[Any, ...]]:
        return [tuple(row) for row in await connection.fetch(query, *arguments)]

    return database.run(fetch)


def test_a_registry_state_is_loaded_into_a_schema_of_its_own_in_layout_seven(
    database: Database, tmp_path: Path
) -> None:
    """Given the caDSR fixture built, when it is loaded, then its catalogue row says kind `registry`, source `cadsr`,
    version 2026-07-01 and layout 7, it resolves to a schema `state_<n>`, and nothing is made current."""
    load(database, build_registry_state(tmp_path / 'registry'))

    state = registry(database)

    assert (state.kind, state.source, state.version, state.layout) == ('registry', 'cadsr', REGISTRY_VERSION, 7)
    assert state.schema.startswith('state_')
    assert rows(database, 'select kind, source, version, layout from oncospec.states') == [
        ('registry', 'cadsr', REGISTRY_VERSION, 7)
    ]
    assert resolve(database, 'cadsr', 'current', 'registry') is None
    assert rows(database, 'select * from oncospec.current') == []


def test_each_registry_table_holds_one_row_per_line_of_its_file_and_values_in_the_files_order(
    database: Database, tmp_path: Path
) -> None:
    """Given the caDSR fixture loaded, then each table's documents are its file's lines (as JSON), none missing and
    none twice, and the permissible values ordered by `position` are the file's lines in order."""
    state_dir = build_registry_state(tmp_path / 'registry')
    load(database, state_dir)
    schema = registry(database).schema
    built = {table: lines(state_dir, table) for table in FILES}
    assert all(built.values()), 'a file of the built fixture is empty'

    def documents(table: str, order: str = '') -> list[dict[str, Any]]:
        return [json.loads(value) for (value,) in rows(database, f'select document from {schema}.{table} {order}')]  # noqa: S608

    def unordered(found: list[dict[str, Any]]) -> list[str]:
        return sorted(json.dumps(item, sort_keys=True) for item in found)

    assert {table: unordered(documents(table)) for table in FILES} == {
        table: unordered(found) for table, found in built.items()
    }
    assert documents('permissible_values', 'order by position') == built['permissible_values']


def _item(names: tuple[str, str]) -> Callable[[dict[str, Any]], tuple[Any, ...]]:
    return lambda line: (line[names[0]], line[names[1]])


# Each table's generated columns and, from a line of its file, the values the design says they hold.
GENERATED: Final[dict[str, tuple[str, Callable[[dict[str, Any]], tuple[Any, ...]]]]] = {
    **{table: ('public_id, version', _item(('PublicId', 'Version'))) for table in ITEM_TABLES},
    'data_elements': ('public_id, version', _item(('PUBLICID', 'VERSION'))),
    'value_meanings': ('public_id, version', _item(('VMPUBLICID', 'VMVERSION'))),
    'permissible_values': (
        'value_domain_id, value_domain_version, value_meaning_id, value_meaning_version',
        lambda line: (
            line['value_domain']['PublicId'],
            line['value_domain']['Version'],
            line['VMPUBLICID'],
            line['VMVERSION'],
        ),
    ),
    'concept_usage': (
        'code, role, data_element_id, data_element_version, ncit',
        lambda line: (line['code'], line['role'], *line['data_element'], line['ncit']),
    ),
}


def test_the_columns_of_each_registry_table_hold_what_its_line_says(database: Database, tmp_path: Path) -> None:
    """Given the caDSR fixture loaded, then in every row the columns a read queries hold the values of its own line:
    the item's public id and version, the value's value domain and value meaning, the use's code, role, data element
    and `ncit`."""
    state_dir = build_registry_state(tmp_path / 'registry')
    load(database, state_dir)
    schema = registry(database).schema
    assert {line['ncit'] for line in lines(state_dir, 'concept_usage')} == {True, False}

    for table, (columns, expected) in GENERATED.items():
        found = rows(database, f'select {columns} from {schema}.{table}')  # noqa: S608
        assert sorted(found) == sorted(expected(line) for line in lines(state_dir, table)), table


_COLUMNS: Final = """
select table_name::text, column_name::text, data_type::text, is_nullable::text, is_generated::text, is_identity::text
from information_schema.columns where table_schema = $1
"""
# Each index as (table, primary, unique, method, columns in index order): the design names no index.
_INDEXES: Final = """
select c.relname::text, i.indisprimary, i.indisunique, m.amname::text,
    array_agg(a.attname::text order by k.place)
from pg_index i
join pg_class c on c.oid = i.indrelid
join pg_class x on x.oid = i.indexrelid
join pg_am m on m.oid = x.relam
join pg_namespace n on n.oid = c.relnamespace
cross join lateral unnest(i.indkey) with ordinality as k (number, place)
join pg_attribute a on a.attrelid = c.oid and a.attnum = k.number
where n.nspname = $1
group by c.relname, x.oid, i.indisprimary, i.indisunique, m.amname
"""
# Each index as (table, its keys as PostgreSQL writes them, a generated column written as what it is made from), so
# that an index on an expression and one on a generated column read the same; unique indexes are the items' keys.
_INDEX_DEFINITIONS: Final = """
select c.relname::text, pg_get_indexdef(i.indexrelid),
    coalesce((select jsonb_object_agg(column_name, generation_expression) from information_schema.columns g
        where g.table_schema = n.nspname and g.table_name = c.relname and g.is_generated = 'ALWAYS'), '{}')::text
from pg_index i
join pg_class c on c.oid = i.indrelid
join pg_namespace n on n.oid = c.relnamespace
where n.nspname = $1
"""
USED_BY: Final = {
    'a value domain': ('data_elements', 'VALUEDOMAIN'),
    'a data element concept': ('data_elements', 'DATAELEMENTCONCEPT'),
    'an object class': ('data_element_concepts', 'ObjectClass'),
    'a property': ('data_element_concepts', 'Property'),
    'a value meaning': ('permissible_values', 'VMPUBLICID'),
}
"""Each list of where an item is used: the table of its users and the tag by which a user names the item."""


def _keys(definition: str, generated: str) -> str:
    """What the keys of an index are made from: its definition after `USING`, generated columns written out."""
    keys = definition.split(' USING ', 1)[1]
    for column, expression in json.loads(generated).items():
        keys = re.sub(rf'\b{column}\b', lambda _match, made=expression: made, keys)
    return keys


@pytest.mark.parametrize('used', USED_BY)
def test_the_users_of_an_item_are_indexed_by_their_reference_to_its_id_and_version(
    database: Database, tmp_path: Path, used: str
) -> None:
    """Given the caDSR fixture loaded, then the table of the item's users has an index whose keys are made from the
    id and the version by which a user names the item."""
    load(database, build_registry_state(tmp_path / 'registry'))
    table, tag = USED_BY[used]
    words = (tag, 'VMVERSION') if tag == 'VMPUBLICID' else (f"'{tag}'", 'PublicId', 'Version')

    keys = [
        _keys(each, made)
        for name, each, made in rows(database, _INDEX_DEFINITIONS, registry(database).schema)
        if name == table
    ]

    assert [each for each in keys if all(word in each for word in words)], keys


# The tables that have statistics; an index on an expression has its own in `pg_stats` too.
_ANALYSED: Final = """select distinct tablename::text from pg_stats s
    where schemaname = $1
        and exists (select from pg_tables t where (t.schemaname, t.tablename) = (s.schemaname, s.tablename))"""


def _expected_columns() -> list[tuple[str, str, str, str, str, str]]:
    def generated(table: str, *names: str, kind: str = 'text') -> list[tuple[str, str, str, str, str, str]]:
        return [(table, name, kind, 'NO', 'ALWAYS', 'NO') for name in names]

    return sorted(
        [(table, 'document', 'jsonb', 'NO', 'NEVER', 'NO') for table in FILES]
        + [column for table in ITEM_TABLES for column in generated(table, 'public_id', 'version')]
        + [('permissible_values', 'position', 'bigint', 'NO', 'NEVER', 'YES')]
        + generated(
            'permissible_values',
            'value_domain_id',
            'value_domain_version',
            'value_meaning_id',
            'value_meaning_version',
        )
        + generated('concept_usage', 'code', 'role', 'data_element_id', 'data_element_version')
        + generated('concept_usage', 'ncit', kind='boolean')
    )


def test_each_file_of_a_loaded_registry_state_has_its_table_and_every_table_its_statistics(
    database: Database, tmp_path: Path
) -> None:
    """Contract (D8): there is one table per file in the state's schema, each with the line as `document jsonb` and
    the columns a read queries generated from it, the items keyed by (public_id, version), the permissible values by
    their position and indexed by value domain, concept usage indexed by code and by data element, one more index for
    each of the five used-by lists, and the planner's statistics taken in the load, of the derived tables too."""
    load(database, build_registry_state(tmp_path / 'registry'))
    schema = registry(database).schema

    assert sorted(each for each in rows(database, _COLUMNS, schema) if each[0] in FILES) == _expected_columns()
    designed = [(table, True, True, 'btree', ['public_id', 'version']) for table in ITEM_TABLES] + [
        ('permissible_values', True, True, 'btree', ['position']),
        (
            'permissible_values',
            False,
            False,
            'btree',
            ['value_domain_id', 'value_domain_version', 'position'],
        ),
        ('concept_usage', False, False, 'btree', ['code']),
        ('concept_usage', False, False, 'btree', ['data_element_id', 'data_element_version']),
    ]
    found = rows(database, _INDEXES, schema)
    assert [each for each in designed if each not in found] == []
    indexes = [each for each in rows(database, _INDEX_DEFINITIONS, schema) if each[0] in FILES]
    assert len(indexes) == len(designed) + len(USED_BY)
    assert sorted(rows(database, _ANALYSED, schema)) == sorted(rows(database, _TABLES, schema))


_TABLES: Final = 'select tablename::text from pg_tables where schemaname = $1'


def _derived_rows(state_dir: Path) -> list[int]:
    """How many rows each derived table holds, from the built files: one for each data element, one for each value
    domain and meaning (the codes of its concepts, a meaning without any being itself), and one for each value domain
    and written value (trimmed, in lower case)."""
    meanings: set[tuple[object, ...]] = set()
    written: set[tuple[object, ...]] = set()
    concepts = {
        (item['VMPUBLICID'], item['VMVERSION']): item.get('MEANINGCONCEPTS') or ''
        for item in lines(state_dir, 'value_meanings')
    }
    for line in lines(state_dir, 'permissible_values'):
        domain = (line['value_domain']['PublicId'], line['value_domain']['Version'])
        meaning = (line['VMPUBLICID'], line['VMVERSION'])
        codes = frozenset(token.strip() for token in concepts[meaning].split(',') if token.strip())
        meanings.add((domain, codes or meaning))
        if text := (line.get('VALIDVALUE') or '').strip():
            written.add((domain, text.lower()))
    return [len(lines(state_dir, 'data_elements')), len(meanings), len(written)]


def test_the_loader_derives_a_row_per_data_element_and_per_meaning_and_written_value_of_each_domain(
    database: Database, tmp_path: Path
) -> None:
    """Given the caDSR fixture loaded, then beside the files' tables the state's schema holds tables with as many rows
    as there are data elements, as there are pairs of value domain and meaning, and as pairs of value domain and
    written value."""
    state_dir = build_registry_state(tmp_path / 'registry')
    load(database, state_dir)
    schema = registry(database).schema

    derived = [table for (table,) in rows(database, _TABLES, schema) if table not in FILES]
    counts = Counter(rows(database, f'select count(*) from {schema}.{table}')[0][0] for table in derived)  # noqa: S608

    assert not Counter(_derived_rows(state_dir)) - counts, (derived, counts)


ROLES: Final = ('object class', 'property', 'representation', 'value meaning')
"""A use's role by the number that `used_by` holds for it, from 1."""


def test_the_loader_derives_a_row_per_ncit_code_role_and_data_element_that_says_whether_it_is_primary(
    database: Database, tmp_path: Path
) -> None:
    """Given the caDSR fixture loaded, then `used_by` holds each code, role and data element of the usage lines that are
    references to NCIt once, and `main` says whether one of those lines marks the code as primary."""
    state_dir = build_registry_state(tmp_path / 'registry')
    load(database, state_dir)
    expected: dict[tuple[str, str, str, str], bool] = {}
    for line in lines(state_dir, 'concept_usage'):
        if line['ncit']:
            use = (line['code'], line['role'], *line['data_element'])
            expected[use] = expected.get(use, False) or line.get('primary') == 'Yes'

    found = rows(
        database,
        f"""select u.code, u.role, e.public_id, e.version, u.main from {registry(database).schema}.used_by u
        join {registry(database).schema}.related_elements e using (element)""",  # noqa: S608
    )

    served: dict[tuple[str, str, str, str], bool] = {
        (row[0], ROLES[row[1] - 1], row[2], row[3]): row[4] for row in found
    }
    assert (served, len(found)) == (expected, len(expected))
    assert set(expected.values()) == {True, False}


@pytest.mark.parametrize('table', ['used_by', 'closure'])
def test_what_a_broad_concepts_data_elements_are_counted_from_can_be_read_from_its_index_alone(
    database: Database, tmp_path: Path, table: str
) -> None:
    """Given both fixtures loaded, then PostgreSQL knows every page of the uses by code and of the hierarchy's closure
    as visible to all. Otherwise the count looks at each row as well and takes twice the time."""
    load(database, build_registry_state(tmp_path / 'registry'))
    load(database, build_state(tmp_path / 'ncit'))

    found = rows(
        database,
        'select relpages > 0, relallvisible = relpages from pg_class where relname = $1',
        table,
    )

    assert found == [(True, True)]


def test_the_data_elements_are_numbered_in_the_order_of_the_lists_and_hold_their_statuses(
    database: Database, tmp_path: Path
) -> None:
    """Given data elements whose ids and versions sort otherwise as text, some without a status, then each is numbered
    by its id as a number and its version as a decimal, and a status that the export does not give is null."""
    load_export(database, tmp_path / 'export', *ROWS)
    state = resolve(database, 'cadsr', 'current', 'registry')
    assert state is not None

    found = rows(
        database,
        f"""select public_id, version, workflow_status, registration_status
        from {state.schema}.related_elements order by element limit 5""",  # noqa: S608
    )

    assert found == [
        ('99', '1', 'RETIRED ARCHIVED', 'Retired'),
        ('100', '2', None, None),
        ('100', '2.5', 'RELEASED', 'Standard'),
        ('100', '10', 'DRAFT NEW', 'Standard'),
        ('101', '1', None, None),
    ]


def _manifest(change: Callable[[dict[str, Any]], object]) -> Callable[[Path], None]:
    def apply(manifest: dict[str, Any]) -> None:
        _ = change(manifest)

    return lambda state_dir: edit_manifest(state_dir, apply)


def _without(name: str, key: str) -> Callable[[Path], None]:
    """The first line of `name` without `key`, with the manifest's checksum rewritten: only the line is wrong."""

    def spoil(state_dir: Path) -> None:
        first, *others = (state_dir / name).read_bytes().splitlines(keepends=True)
        line = json.loads(first)
        del line[key]
        replace_file(state_dir, name, json.dumps(line).encode() + b'\n' + b''.join(others))

    return spoil


def _export_rows(count: int) -> Callable[[Path], None]:
    return lambda state_dir: replace_file(state_dir, 'export.json', (state_dir / 'export.json').read_bytes() * count)


def _missing(state_dir: Path) -> None:
    (state_dir / 'properties.jsonl').unlink()


def _extra(state_dir: Path) -> None:
    _ = (state_dir / 'notes.txt').write_text('extra', encoding='utf-8')


def _changed(state_dir: Path) -> None:
    data = (state_dir / 'value_domains.jsonl').read_bytes()
    _ = (state_dir / 'value_domains.jsonl').write_bytes(data.replace(b'TEST_VD', b'TEST_VX', 1))
    assert (state_dir / 'value_domains.jsonl').read_bytes() != data


def _refused_row(name: str) -> tuple[str, str]:
    return (name, 'PostgreSQL refused a row')


# What is wrong with the registry state directory, and the words the reason must hold.
REFUSALS: Final[dict[str, tuple[Callable[[Path], None], tuple[str, ...]]]] = {
    'format 1, built before the rule of D36': (
        _manifest(lambda manifest: manifest.update(format=1)),
        ('format 1', 'reads format 3', '`oncospec build cadsr`'),
    ),
    'format 2, built before the rule of D52': (
        _manifest(lambda manifest: manifest.update(format=2)),
        ('format 2', 'reads format 3', '`oncospec build cadsr`'),
    ),
    'a format to come': (_manifest(lambda manifest: manifest.update(format=4)), ('format 4', 'reads format 3')),
    'another registry': (_manifest(lambda manifest: manifest.update(registry='elsewhere')), ('elsewhere',)),
    'both kinds named': (
        _manifest(lambda manifest: manifest.update(terminology='ncit')),
        ('names both a terminology and a registry',),
    ),
    'neither kind named': (
        _manifest(lambda manifest: manifest.pop('registry')),
        ('names neither a terminology nor a registry',),
    ),
    'version the contract cannot address': (
        _manifest(lambda manifest: manifest.update(version='2026/07/01')),
        ('2026/07/01',),
    ),
    **{
        f'a history: {named!r}': (
            _manifest(lambda manifest, named=named: manifest.update(history=named)),
            ('manifest.json', 'names a history', 'registry'),
        )
        for named in (None, 7, 'name', {}, {'absent': 'x'}, {'name': 'x'})
    },
    'version current': (_manifest(lambda manifest: manifest.update(version='current')), ('current',)),
    'file missing': (_missing, ('holds', 'properties.jsonl')),
    'extra file': (_extra, ('notes.txt',)),
    'other files listed': (
        _manifest(lambda manifest: manifest['files'].update({'extra.json': '0' * 64})),
        ('manifest.json', 'lists other files'),
    ),
    'bytes differ': (_changed, ('value_domains.jsonl', 'checksum')),
    'export with no row': (_export_rows(0), ('export.json', 'one row')),
    'export with two rows': (_export_rows(2), ('export.json', 'one row')),
    'data element without its id': (_without('data_elements.jsonl', 'PUBLICID'), _refused_row('data_elements.jsonl')),
    'object class without its version': (
        _without('object_classes.jsonl', 'Version'),
        _refused_row('object_classes.jsonl'),
    ),
    'value meaning without its version': (
        _without('value_meanings.jsonl', 'VMVERSION'),
        _refused_row('value_meanings.jsonl'),
    ),
    'permissible value without its value domain': (
        _without('permissible_values.jsonl', 'value_domain'),
        _refused_row('permissible_values.jsonl'),
    ),
    'concept use without ncit': (_without('concept_usage.jsonl', 'ncit'), _refused_row('concept_usage.jsonl')),
}


@pytest.mark.parametrize('case', REFUSALS)
def test_a_registry_state_that_is_not_a_sound_build_is_refused_and_the_store_is_unchanged(
    database: Database, tmp_path: Path, case: str
) -> None:
    """Given the NCIt fixture loaded, when a registry state directory with this fault (built, then spoiled) is loaded,
    then `StoreError` names the directory and the fault, and the catalogue, the schemas and every loaded table are as
    before."""
    spoil, words = REFUSALS[case]
    load(database, build_state(tmp_path / 'good'))
    before = database.run(snapshot)
    bad = build_registry_state(tmp_path / 'bad')
    spoil(bad)

    with pytest.raises(StoreError) as refused:
        load(database, bad)

    reason = str(refused.value)
    assert bad.name in reason
    said = reason.replace(str(bad), '')  # the test's own path holds words such as `registry`
    assert [word for word in words if word not in said] == [], said
    assert database.run(snapshot) == before


def test_a_registry_line_that_is_not_a_json_object_is_refused_naming_the_file_and_the_line(
    database: Database, tmp_path: Path
) -> None:
    """Given a registry state whose data_elements.jsonl line 2 is a JSON list (checksum rewritten), then the reason
    is exactly that the line is not a JSON object: a registry line needs no code, unlike an NCIt concept's."""
    bad = build_registry_state(tmp_path / 'bad')
    first, _, *others = (bad / 'data_elements.jsonl').read_bytes().splitlines(keepends=True)
    replace_file(bad, 'data_elements.jsonl', b''.join([first, b'[]\n', *others]))

    with pytest.raises(StoreError) as refused:
        load(database, bad)

    assert str(refused.value) == f'{bad}: data_elements.jsonl line 2 is not a JSON object'


@pytest.mark.parametrize('build', ['the same build', 'another build'])
def test_a_loaded_registry_version_is_never_loaded_again(database: Database, tmp_path: Path, build: str) -> None:
    """Given the registry state loaded, when its directory is loaded again, or another build of its version (the
    manifest's record of the source changed), then it is refused as that and the loaded state is as it was."""
    state_dir = build_registry_state(tmp_path / 'registry')
    load(database, state_dir)
    before = database.run(snapshot)
    if build == 'another build':
        edit_manifest(state_dir, lambda manifest: manifest['source'].update(name='another.zip'))

    with pytest.raises(StoreError, match=build):
        load(database, state_dir)

    assert database.run(snapshot) == before


def test_activating_a_registry_state_makes_it_current_and_leaves_ncit_current_as_it_was(
    database: Database, tmp_path: Path
) -> None:
    """Given the NCIt fixture loaded and current and the registry state loaded, when `cadsr@2026-07-01` is activated,
    then `cadsr@current` resolves to it as a registry, `ncit@current` as before, and `cadsr` resolves to no
    terminology, neither as `current` nor by its version."""
    load(database, build_state(tmp_path / 'state'))
    activate(database, 'ncit', FIXTURE_VERSION)
    ncit = resolve(database, 'ncit', 'current', 'terminology')
    assert ncit is not None
    load(database, build_registry_state(tmp_path / 'registry'))

    activate(database, 'cadsr', REGISTRY_VERSION)

    assert resolve(database, 'cadsr', 'current', 'registry') == registry(database)
    assert resolve(database, 'ncit', 'current', 'terminology') == ncit
    assert resolve(database, 'cadsr', 'current', 'terminology') is None
    assert resolve(database, 'cadsr', REGISTRY_VERSION, 'terminology') is None


@pytest.mark.parametrize('version', ['current', FIXTURE_VERSION])
def test_a_terminology_state_does_not_resolve_as_a_registry(database: Database, tmp_path: Path, version: str) -> None:
    """Given the NCIt fixture loaded and current, when `ncit` is asked for as a registry, then None; as a terminology
    it resolves."""
    load(database, build_state(tmp_path / 'state'))
    activate(database, 'ncit', FIXTURE_VERSION)

    assert resolve(database, 'ncit', version, 'registry') is None
    assert resolve(database, 'ncit', version, 'terminology') is not None


def test_the_command_loads_and_activates_a_registry_state(database: Database, tmp_path: Path) -> None:
    """Given the registry state built, when `oncospec load` and then `oncospec activate cadsr@2026-07-01` run, then
    each returns 0, the state is loaded and it is what `cadsr@current` resolves to."""
    state_dir = build_registry_state(tmp_path / 'registry')

    assert main(['load', str(state_dir)]) == 0
    assert resolve(database, 'cadsr', 'current', 'registry') is None
    assert main(['activate', f'cadsr@{REGISTRY_VERSION}']) == 0

    assert resolve(database, 'cadsr', 'current', 'registry') == registry(database)
