# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `oncospec.store`: built NCIt content states loaded into PostgreSQL, which state `current` names, and
how a request's state resolves.

Every test gets a database of its own (`database`, tests/conftest.py). The first state is the committed fixture as
built (version 26.09d, 31 concepts); the second is a synthetic version, the fixture with its `owl:versionInfo` changed.
"""

import asyncio
import hashlib
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

import asyncpg
import pytest

from oncospec import store
from oncospec.store import State
from oncospec.store import StoreError
from tests.ncit_support import association
from tests.ncit_support import build_document
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import role
from tests.ncit_support import write_history
from tests.store_support import FIXTURE_VERSION
from tests.store_support import HISTORY
from tests.store_support import OLD_CATALOGUE
from tests.store_support import STATE_FILES
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import Database
from tests.store_support import build_state
from tests.store_support import build_synthetic_second_version
from tests.store_support import edit_manifest
from tests.store_support import replace_file
from tests.store_support import snapshot

if TYPE_CHECKING:
    from collections.abc import Callable

FIXTURE_CODES: Final = (Path(__file__).parent / 'fixtures' / 'ncit' / 'fixture-codes.txt').read_text().split()


def load(database: Database, state_dir: Path) -> None:
    database.run(lambda connection: store.load(connection, state_dir))


def activate(database: Database, version: str) -> None:
    database.run(lambda connection: store.activate(connection, 'ncit', version))


def resolve(database: Database, version: str, terminology: str = 'ncit') -> State | None:
    return database.run(lambda connection: store.resolve(connection, terminology, version, kind='terminology'))


def resolved(database: Database, version: str) -> State:
    state = resolve(database, version)
    assert state is not None, f'ncit@{version} does not resolve'
    return state


def test_a_test_database_is_utf8_with_the_builtin_c_utf8_locale(database: Database) -> None:
    """A check of the server's setup (compose.yaml), not of store code: the cluster the tests run against gives each
    new database the encoding and locale the store's text ordering and storage rely on. It fails if the server's
    template1 has another encoding, locale provider or locale."""

    async def properties(connection: asyncpg.Connection) -> tuple[str, str, str]:
        query = 'select pg_encoding_to_char(encoding), datlocprovider::text, datlocale from pg_database'
        row = await connection.fetchrow(query + ' where datname = current_database()')
        assert row is not None
        return tuple(row)

    assert database.run(properties) == ('UTF8', 'b', 'C.UTF-8')


def test_the_loaded_fixture_is_a_state_of_its_own_schema_holding_the_built_files(
    database: Database, tmp_path: Path
) -> None:
    """Given the fixture built into a state directory, when it is loaded, then `ncit@26.09d` resolves to a layout 6
    state whose schema `state_<n>` holds exactly the 31 concepts, each document as in concepts.jsonl, and one release
    row equal to release.json. (The loader reads format 4 and writes layout 6.)"""
    state_dir = build_state(tmp_path / 'state')

    load(database, state_dir)

    state = resolved(database, '26.09d')
    assert (state.kind, state.source, state.version, state.layout) == ('terminology', 'ncit', '26.09d', 6)
    assert re.fullmatch(r'state_\d+', state.schema)
    lines = (state_dir / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(lines) == len(FIXTURE_CODES) == 31

    async def contents(connection: asyncpg.Connection) -> tuple[list[Any], list[Any]]:
        concepts = await connection.fetch(f'select code, document from {state.schema}.concepts')  # noqa: S608
        release = await connection.fetch(f'select document from {state.schema}.release')  # noqa: S608
        return concepts, release

    concepts, release = database.run(contents)
    assert {row['code']: json.loads(row['document']) for row in concepts} == {
        json.loads(line)['code']: json.loads(line) for line in lines
    }
    assert sorted(row['code'] for row in concepts) == sorted(FIXTURE_CODES)
    assert [json.loads(row['document']) for row in release] == [
        json.loads((state_dir / 'release.json').read_text(encoding='utf-8'))
    ]


_KINDS_AND_HISTORY: Final = ('kinds', 'history')


@pytest.mark.parametrize('with_history', [True, False], ids=['with history', 'history absent'])
def test_the_kinds_and_history_of_a_state_are_tables_equal_to_their_files(
    database: Database, tmp_path: Path, *, with_history: bool
) -> None:
    """Given a state with two kinds and three history rows, or built without history, when loaded, then its `kinds`
    and `history` tables hold exactly the files' lines, their columns those of the lines."""
    body = role('R100', 'Has_Site') + association('A8') + klass('C900001')
    lines = ['C900001|create|12-Aug-03|null', 'C900001|split|13-Aug-03|C900002', 'C900002|create|13-Aug-03|null']
    history = write_history(tmp_path, *lines) if with_history else None
    state_dir = build_document(tmp_path, document(body), history=history)

    load(database, state_dir)

    state = resolved(database, FIXTURE_VERSION)
    assert state.layout == 6

    async def contents(connection: asyncpg.Connection) -> tuple[list[Any], list[Any]]:
        kinds = await connection.fetch(f'select code, type, document from {state.schema}.kinds')  # noqa: S608
        rows = await connection.fetch(f'select code, position, document from {state.schema}.history')  # noqa: S608
        return kinds, rows

    kinds, rows = database.run(contents)
    written = {
        name: [json.loads(line) for line in (state_dir / f'{name}.jsonl').read_text(encoding='utf-8').splitlines()]
        for name in _KINDS_AND_HISTORY
    }
    assert (len(written['kinds']), len(written['history'])) == (2, 3 if with_history else 0)
    assert {(row['code'], row['type']): json.loads(row['document']) for row in kinds} == {
        (line['code'], line['type']): line for line in written['kinds']
    }
    assert {(row['code'], row['position']): json.loads(row['document']) for row in rows} == {
        (line['code'], line['position']): line for line in written['history']
    }
    assert (len(kinds), len(rows)) == (len(written['kinds']), len(written['history']))


def test_loading_never_activates(database: Database, tmp_path: Path) -> None:
    """Given a loaded state, then `ncit@current` still resolves to nothing."""
    load(database, build_state(tmp_path / 'state'))

    assert resolved(database, FIXTURE_VERSION)
    assert resolve(database, 'current') is None


def test_current_follows_each_activation_and_every_version_keeps_its_own_state(
    database: Database, tmp_path: Path
) -> None:
    """Given two loaded states, when the first, the second and the first again (a rollback) are activated, then
    `current` resolves to each in turn, and each version resolves to its own state throughout."""
    load(database, build_state(tmp_path / 'first'))
    load(database, build_synthetic_second_version(tmp_path / 'second'))
    first, second = resolved(database, FIXTURE_VERSION), resolved(database, SYNTHETIC_VERSION)
    assert first.schema != second.schema
    assert (first.version, second.version) == (FIXTURE_VERSION, SYNTHETIC_VERSION)

    for chosen in (first, second, first):
        activate(database, chosen.version)
        assert resolve(database, 'current') == chosen
        assert resolve(database, FIXTURE_VERSION) == first
        assert resolve(database, SYNTHETIC_VERSION) == second


def _drop_format(manifest: dict[str, Any]) -> None:
    _ = manifest.pop('format', None)


def _empty_version(manifest: dict[str, Any]) -> None:
    manifest['version'] = ''


def _format(value: object) -> Callable[[dict[str, Any]], None]:
    return lambda manifest: manifest.update(format=value)


def _terminology(manifest: dict[str, Any]) -> None:
    manifest['terminology'] = 'snomed'


def _version_current(manifest: dict[str, Any]) -> None:
    manifest['version'] = 'current'  # the store's alias for the state `current` names, never a version of its own


def _version_text(version: str) -> Callable[[dict[str, Any]], None]:
    def change(manifest: dict[str, Any]) -> None:
        manifest['version'] = version

    return change


def _extra_listed(manifest: dict[str, Any]) -> None:
    manifest['files']['extra.json'] = '0' * 64


def _concepts_unlisted(manifest: dict[str, Any]) -> None:
    del manifest['files']['concepts.jsonl']


DERIVED: Final = ('associations.jsonl', 'closure.jsonl', 'names.jsonl', 'parents.jsonl', 'roles.jsonl')
ADDED_BY_FORMAT_THREE: Final = ('history.jsonl', 'kinds.jsonl')


def _as_format_one(state_dir: Path) -> None:
    """The state as format 1 wrote it: three files, the manifest saying format 1 and listing two."""
    _remove_files(state_dir, 1, DERIVED + ADDED_BY_FORMAT_THREE)


def _as_format_two(state_dir: Path) -> None:
    """The state as format 2 wrote it: without kinds and history, the manifest saying format 2."""
    _remove_files(state_dir, 2, ADDED_BY_FORMAT_THREE)


def _as_format_three(state_dir: Path) -> None:
    """The state as format 3 wrote it: its files are format 4's, and release.json lacks the list of semantic types and
    the values outside it. The manifest's checksums hold, so the format alone tells."""
    release = json.loads((state_dir / 'release.json').read_text(encoding='utf-8'))
    del release['semanticTypes'], release['semanticTypesUnlisted']
    replace_file(state_dir, 'release.json', (json.dumps(release) + '\n').encode())
    edit_manifest(state_dir, _format(3))


def _remove_files(state_dir: Path, version: int, names: tuple[str, ...]) -> None:
    for name in names:
        (state_dir / name).unlink(missing_ok=True)

    def older(manifest: dict[str, Any]) -> None:
        manifest['format'] = version
        _ = manifest.pop('history', None)
        for name in names:
            _ = manifest['files'].pop(name, None)

    edit_manifest(state_dir, older)


def _parents_line_without_a_parent(state_dir: Path) -> None:
    replace_file(state_dir, 'parents.jsonl', b'{"code": "C9", "defining": false}\n')


def _release_missing(state_dir: Path) -> None:
    (state_dir / 'release.json').unlink()


def _extra_file(state_dir: Path) -> None:
    _ = (state_dir / 'notes.txt').write_text('extra', encoding='utf-8')


def _no_manifest(state_dir: Path) -> None:
    (state_dir / 'manifest.json').unlink()


def _manifest_not_json(state_dir: Path) -> None:
    _ = (state_dir / 'manifest.json').write_text('not json', encoding='utf-8')


def _manifest_not_an_object(state_dir: Path) -> None:
    _ = (state_dir / 'manifest.json').write_text('[]', encoding='utf-8')


def _altered(name: str, old: bytes, new: bytes) -> Callable[[Path], None]:
    def alter(state_dir: Path) -> None:
        data = (state_dir / name).read_bytes()
        assert old in data
        _ = (state_dir / name).write_bytes(data.replace(old, new, 1))

    return alter


def _manifest_edit(change: Callable[[dict[str, Any]], None]) -> Callable[[Path], None]:
    return lambda state_dir: edit_manifest(state_dir, change)


def _concepts_line(line: bytes) -> Callable[[Path], None]:
    """Put `line` in as line 3 of concepts.jsonl, with the manifest's checksum rewritten: only the line is wrong."""

    def replace(state_dir: Path) -> None:
        lines = (state_dir / 'concepts.jsonl').read_bytes().splitlines(keepends=True)
        lines[2] = line + b'\n'
        replace_file(state_dir, 'concepts.jsonl', b''.join(lines))

    return replace


def _concepts_line_unsealed(line: bytes) -> Callable[[Path], None]:
    """Put `line` in as line 3 of concepts.jsonl and leave the manifest as it was: the file no longer matches."""

    def replace(state_dir: Path) -> None:
        lines = (state_dir / 'concepts.jsonl').read_bytes().splitlines(keepends=True)
        lines[2] = line + b'\n'
        _ = (state_dir / 'concepts.jsonl').write_bytes(b''.join(lines))

    return replace


def _line_two_twice(*, sealed: bool) -> Callable[[Path], None]:
    """Line 3 of concepts.jsonl replaced by a copy of line 2: two rows with one code."""

    def replace(state_dir: Path) -> None:
        lines = (state_dir / 'concepts.jsonl').read_bytes().splitlines(keepends=True)
        lines[2] = lines[1]
        if sealed:
            replace_file(state_dir, 'concepts.jsonl', b''.join(lines))
        else:
            _ = (state_dir / 'concepts.jsonl').write_bytes(b''.join(lines))

    return replace


def _release_a_directory(state_dir: Path) -> None:
    (state_dir / 'release.json').unlink()
    (state_dir / 'release.json').mkdir()


def _release_text(data: bytes) -> Callable[[Path], None]:
    """release.json replaced by `data`, with the manifest's checksum rewritten: only the content is wrong."""
    return lambda state_dir: replace_file(state_dir, 'release.json', data)


def _manifest_with_a_bom(state_dir: Path) -> None:
    data = (state_dir / 'manifest.json').read_bytes()
    _ = (state_dir / 'manifest.json').write_bytes(b'\xef\xbb\xbf' + data)


def _source_bytes_not_a_number(manifest: dict[str, Any]) -> None:
    manifest['source']['bytes'] = float('nan')  # json.dumps writes NaN, which is not JSON


def _history_named(manifest: dict[str, Any]) -> None:
    manifest['history'] = {'name': 'subset_cumulative_history_26.10a.zip'}


HOLDING_NO_RELEASE: Final = 'holds ' + ', '.join(name for name in STATE_FILES if name != 'release.json') + ';'

# What is wrong with the state directory, and the words the one-line reason must hold besides the directory's name.
REFUSALS: Final[dict[str, tuple[Callable[[Path], None], tuple[str, ...]]]] = {
    'format 1': (_as_format_one, ('format 1', 'reads format 4', '`oncospec build ncit`')),
    'no word on the history': (_manifest_edit(lambda manifest: manifest.pop('history')), ('neither which history',)),
    'a history that is null': (_manifest_edit(lambda manifest: manifest.update(history=None)), ('neither which',)),
    'a history that is a list': (
        _manifest_edit(lambda manifest: manifest.update(history=['name'])),
        ('neither which',),
    ),
    'a history named and absent': (
        _manifest_edit(lambda manifest: manifest.update(history={'name': 'x', 'absent': 'x'})),
        ('neither which',),
    ),
    'a history the release lacks': (_manifest_edit(_history_named), ('manifest.json and release.json', 'history')),
    'format 2': (_as_format_two, ('format 2', 'reads format 4')),
    'format 3': (_as_format_three, ('format 3', 'reads format 4')),
    'format true': (_manifest_edit(_format(True)), ('format True',)),
    'format as text': (_manifest_edit(_format('1')), ("format '1'",)),
    'no format': (_manifest_edit(_drop_format), ('no format',)),
    'other terminology': (_manifest_edit(_terminology), ('snomed',)),
    'empty version': (_manifest_edit(_empty_version), ('no version',)),
    'version as a number': (_manifest_edit(lambda manifest: manifest.update(version=5)), ('no version',)),
    'version current': (_manifest_edit(_version_current), ('current',)),
    # `current` is the alias in any case; a version the contract's `v` pattern does not allow cannot be addressed.
    'version Current': (_manifest_edit(_version_text('Current')), ('Current',)),
    'version CURRENT': (_manifest_edit(_version_text('CURRENT')), ('CURRENT',)),
    'version with a space': (_manifest_edit(_version_text('26 09d')), ('26 09d',)),
    'version with a leading hyphen': (_manifest_edit(_version_text('-x')), ('-x',)),
    'version with a slash': (_manifest_edit(_version_text('a/b')), ('a/b',)),
    'extra file listed': (
        _manifest_edit(_extra_listed),
        (
            'manifest.json',
            'lists other files than concepts.jsonl, release.json, parents.jsonl, roles.jsonl, associations.jsonl, '
            + 'closure.jsonl, names.jsonl',
        ),
    ),
    'file unlisted': (_manifest_edit(_concepts_unlisted), ('manifest.json', 'lists other files')),
    'file missing': (
        _release_missing,
        (
            HOLDING_NO_RELEASE,
            'a terminology state holds associations.jsonl, closure.jsonl, concepts.jsonl, history.jsonl, kinds.jsonl, '
            + 'manifest.json, names.jsonl, parents.jsonl, release.json, roles.jsonl',
        ),
    ),
    'extra file': (_extra_file, ('notes.txt',)),
    'no manifest': (_no_manifest, ('manifest.json',)),
    'manifest not json': (_manifest_not_json, ('manifest.json',)),
    'manifest not an object': (_manifest_not_an_object, ('manifest.json is not a JSON object: a JSON list',)),
    'concepts bytes differ': (
        _altered('concepts.jsonl', b'Cellosaurus', b'Cellosaurux'),
        ('concepts.jsonl', 'checksum'),
    ),
    'release bytes differ': (_altered('release.json', b'September', b'Septembex'), ('release.json', 'checksum')),
    'line not json': (_concepts_line(b'not json'), ('concepts.jsonl', 'line 3 ')),
    'line not an object': (_concepts_line(b'[]'), ('concepts.jsonl', 'line 3 ')),
    'line without code': (_concepts_line(b'{"annotations": []}'), ('concepts.jsonl', 'line 3 ')),
    'line code not a string': (_concepts_line(b'{"code": 5}'), ('concepts.jsonl', 'line 3 ')),
    # Lines Python's json reads but PostgreSQL's jsonb does not, or rows the table refuses: one reason, no traceback.
    'line with NaN': (_concepts_line(b'{"code": "C9", "value": NaN}'), ('concepts.jsonl', 'line 3 ')),
    'line with a NUL character': (
        _concepts_line(b'{"code": "C9", "value": "\\u0000"}'),
        ('concepts.jsonl', 'PostgreSQL refused a row'),
    ),
    'line with a lone surrogate': (
        _concepts_line(b'{"code": "C9", "value": "\\ud800"}'),
        ('concepts.jsonl', 'PostgreSQL refused a row'),
    ),
    # A row of a new table is checked as a row of concepts is: PostgreSQL refuses it, the reason names the file.
    'parents line without a parent': (_parents_line_without_a_parent, ('parents.jsonl', 'PostgreSQL refused a row')),
    # PostgreSQL's detail is the part that names the code held twice.
    'a code twice': (_line_two_twice(sealed=True), ('concepts.jsonl', 'PostgreSQL refused a row', 'already exists')),
    # A changed file is reported as changed, whatever its changed line would do to the load.
    'changed line with NaN': (_concepts_line_unsealed(b'{"code": "C9", "value": NaN}'), ('checksum',)),
    'changed to hold a code twice': (_line_two_twice(sealed=False), ('checksum',)),
    'manifest with NaN': (
        _manifest_edit(_source_bytes_not_a_number),
        ('manifest.json is not a JSON object: NaN is not JSON',),
    ),
    'manifest with a BOM': (_manifest_with_a_bom, ('manifest.json',)),
    'line with surrogate bytes': (_concepts_line(b'{"code": "C9", "value": "\xed\xa0\x80"}'), ('line 3 ',)),
    'line with a BOM': (_concepts_line(b'\xef\xbb\xbf{"code": "C9"}'), ('line 3 ',)),
    'release not json': (_release_text(b'not json\n'), ('release.json', 'line 1')),
    'release not an object': (_release_text(b'[]\n'), ('release.json', 'line 1')),
    'release with no row': (_release_text(b''), ('release.json', 'one row')),
    'release with two rows': (
        _release_text(b'{"version": "26.09d"}\n{"version": "26.09d"}\n'),
        ('release.json', 'one row'),
    ),
    'a state file that is a directory': (_release_a_directory, ('release.json',)),
}


def reason_without(error: StoreError, state_dir: Path) -> str:
    return str(error).replace(str(state_dir), '')


@pytest.mark.parametrize('case', REFUSALS)
def test_a_state_directory_that_is_not_a_sound_build_is_refused_and_the_store_is_unchanged(
    database: Database, tmp_path: Path, case: str
) -> None:
    """Given the fixture loaded, when a state directory with this fault (a second version, built, then spoiled) is
    loaded, then `StoreError` names the directory and the fault, and the catalogue, the schemas and every loaded
    table are as before."""
    mend, words = REFUSALS[case]
    load(database, build_state(tmp_path / 'good'))
    before = database.run(snapshot)
    bad = build_synthetic_second_version(tmp_path / 'bad')
    mend(bad)

    with pytest.raises(StoreError) as refused:
        load(database, bad)

    assert bad.name in str(refused.value)
    assert all(word in refused.value.args[0] for word in words)
    assert database.run(snapshot) == before
    assert resolve(database, SYNTHETIC_VERSION) is None
    assert resolved(database, FIXTURE_VERSION)


def test_a_state_whose_manifest_hides_its_history_is_refused(database: Database, tmp_path: Path) -> None:
    """Given a state built with the release's history, whose manifest then says that there is none, then it is not
    loaded: the service would answer that no history was published."""
    state = build_state(tmp_path / 'state')
    edit_manifest(state, lambda manifest: manifest.update(history={'absent': HISTORY.name}))

    with pytest.raises(StoreError, match='disagree on whether there is a history'):
        load(database, state)

    assert resolve(database, FIXTURE_VERSION) is None


def test_a_refused_row_gives_postgresqls_detail_once(database: Database, tmp_path: Path) -> None:
    """Given a concepts.jsonl that holds a code twice (checksum rewritten), then the reason says `already exists` once:
    the driver's message and its detail are not both printed."""
    bad = build_state(tmp_path / 'bad')
    _line_two_twice(sealed=True)(bad)

    with pytest.raises(StoreError) as refused:
        load(database, bad)

    assert str(refused.value).count('already exists') == 1


def test_a_loaded_state_holds_one_row_per_line_of_each_file(database: Database, tmp_path: Path) -> None:
    """Given the fixture built (every derived file holds lines), when it is loaded, then each table holds as many rows
    as its file holds lines."""
    state_dir = build_state(tmp_path / 'state')
    files = {
        'concepts': 'concepts.jsonl',
        'release': 'release.json',
        'parents': 'parents.jsonl',
        'roles': 'roles.jsonl',
        'associations': 'associations.jsonl',
        'closure': 'closure.jsonl',
        'names': 'names.jsonl',
    }
    lines = {table: len((state_dir / name).read_bytes().splitlines()) for table, name in files.items()}
    assert all(lines.values()), f'a file of the built fixture is empty: {lines}'

    load(database, state_dir)
    schema = resolved(database, FIXTURE_VERSION).schema

    async def counts(connection: asyncpg.Connection) -> dict[str, int]:
        return {
            table: await connection.fetchval(f'select count(*) from {schema}.{table}')  # noqa: S608
            for table in files
        }

    assert database.run(counts) == lines


def test_a_name_is_found_by_word_prefix_and_by_phrase_order(database: Database, tmp_path: Path) -> None:
    """Given the fixture loaded, then a tsquery made by cast matches the name 'Ewing Sarcoma/Peripheral Primitive
    Neuroectodermal Tumor' by the prefixes `ew` and `sar` and by the phrase 'ewing' then 'sarcoma', and no name by
    'sarcoma' then 'ewing'."""
    load(database, build_state(tmp_path / 'state'))
    schema = resolved(database, FIXTURE_VERSION).schema
    name = 'Ewing Sarcoma/Peripheral Primitive Neuroectodermal Tumor'

    def matching(query: str) -> set[str]:
        async def texts(connection: asyncpg.Connection) -> set[str]:
            rows = await connection.fetch(
                f"select document->>'text' as text from {schema}.names where tsv @@ $1::tsquery",  # noqa: S608
                query,
            )
            return {row['text'] for row in rows}

        return database.run(texts)

    assert name in matching("'ew':* & 'sar':*")
    assert name in matching("'ewing' <-> 'sarcoma'")
    assert matching("'sarcoma' <-> 'ewing'") == set()


def test_a_name_without_a_word_is_loaded_with_an_empty_tsvector(database: Database, tmp_path: Path) -> None:
    """Given the fixture with a synonym '(+)' added (26.09d has 13 such names, C103202's among them), then its names
    row is loaded, with no lexeme in its tsv, and is found by no query."""
    p108 = '<P108>Ewing Sarcoma/Peripheral Primitive Neuroectodermal Tumor</P108>'
    load(database, build_state(tmp_path / 'state', replace=(p108, f'{p108}\n        <P90>(+)</P90>')))
    schema = resolved(database, FIXTURE_VERSION).schema

    async def wordless(connection: asyncpg.Connection) -> list[tuple[str, str]]:
        rows = await connection.fetch(
            f"select document->>'text' as text, tsv::text as tsv from {schema}.names where document->>'text' = '(+)'"  # noqa: S608
        )
        return [(row['text'], row['tsv']) for row in rows]

    assert database.run(wordless) == [('(+)', '')]


def test_a_cut_short_concepts_file_is_reported_as_changed_not_as_a_bad_line(database: Database, tmp_path: Path) -> None:
    """Given a concepts.jsonl cut short in the middle of a line, its manifest left as built, then the reason says the
    checksum differs and names no line: a changed file is reported as changed."""
    bad = build_state(tmp_path / 'bad')
    data = (bad / 'concepts.jsonl').read_bytes()
    _ = (bad / 'concepts.jsonl').write_bytes(data[: len(data) - 20])

    with pytest.raises(StoreError) as refused:
        load(database, bad)

    reason = reason_without(refused.value, bad)
    assert 'checksum' in reason
    assert 'line' not in reason


def test_with_bad_lines_at_3_and_5_the_reason_names_line_3(database: Database, tmp_path: Path) -> None:
    """Given a concepts.jsonl whose third and fifth lines are both not rows (checksum rewritten), then the reason
    names the first, line 3."""
    bad = build_state(tmp_path / 'bad')
    lines = (bad / 'concepts.jsonl').read_bytes().splitlines(keepends=True)
    lines[2], lines[4] = b'not json\n', b'[]\n'
    replace_file(bad, 'concepts.jsonl', b''.join(lines))

    with pytest.raises(StoreError) as refused:
        load(database, bad)

    reason = reason_without(refused.value, bad)
    assert 'concepts.jsonl line 3 is not a JSON object with a code' in reason
    assert 'line 5' not in reason  # nor the last bad line, 31 if it were taken


def test_the_same_directory_loaded_again_is_refused_as_the_same_build(database: Database, tmp_path: Path) -> None:
    """Given a state loaded, when the same directory is loaded again, then it is refused as the same build already
    loaded, and the state is as it was."""
    state_dir = build_state(tmp_path / 'state')
    load(database, state_dir)
    before = database.run(snapshot)

    with pytest.raises(StoreError, match='same build'):
        load(database, state_dir)

    assert database.run(snapshot) == before


_WAITING = 'select wait_event_type from pg_stat_activity where pid = $1'
_POLLS: Final = 200  # at 50 ms: ten seconds


def test_two_loads_of_one_directory_at_once_into_an_empty_store_load_it_once(
    database: Database, tmp_path: Path
) -> None:
    """Given an empty store and one state directory, when two loads of it overlap (the first still open when the
    second starts, and the second shown to be waiting), then the second is refused as the same build, not with a
    driver error from both creating the catalogue, and the catalogue holds one row."""
    state_dir = build_state(tmp_path / 'state')

    async def overlap(first: asyncpg.Connection) -> None:
        second = await asyncpg.connect()
        racing: asyncio.Task[None] | None = None
        try:
            pid = cast('int', await second.fetchval('select pg_backend_pid()'))
            async with first.transaction():  # the load below is a savepoint in it: its lock is held until the end
                await store.load(first, state_dir)
                racing = asyncio.create_task(store.load(second, state_dir))
                for _ in range(_POLLS):
                    if racing.done() or await first.fetchval(_WAITING, pid) == 'Lock':
                        break
                    await asyncio.sleep(0.05)
                assert not racing.done(), f'the second load finished while the first was open: {racing!r}'
                assert await first.fetchval(_WAITING, pid) == 'Lock', 'the second load never waited for the first'
            with pytest.raises(StoreError, match='same build'):
                await racing
            assert await first.fetchval('select count(*) from oncospec.states') == 1
        finally:
            if racing is not None and not racing.done():
                _ = racing.cancel()
            await second.close()

    database.run(overlap)


def test_another_build_of_a_loaded_version_is_refused_and_the_loaded_state_stays(
    database: Database, tmp_path: Path
) -> None:
    """Given a state loaded, when a build of the same version with one value changed is loaded, then it is refused as
    another build of that version, and the loaded state is as it was."""
    load(database, build_state(tmp_path / 'first'))
    before = database.run(snapshot)
    other = build_state(
        tmp_path / 'other', replace=('<P107>Cellosaurus Disease Terminology</P107>', '<P107>Changed Value</P107>')
    )

    with pytest.raises(StoreError, match='another build'):
        load(database, other)

    assert database.run(snapshot) == before


def test_activating_a_state_that_is_not_loaded_is_refused_and_current_stays(database: Database, tmp_path: Path) -> None:
    """Given the fixture loaded and activated, when `ncit@99.99` is activated, then `StoreError` names it and
    `current` still resolves to the fixture's state."""
    load(database, build_state(tmp_path / 'state'))
    activate(database, FIXTURE_VERSION)
    before = database.run(snapshot)

    with pytest.raises(StoreError, match=r'ncit@99\.99'):
        activate(database, '99.99')

    assert database.run(snapshot) == before
    assert resolve(database, 'current') == resolved(database, FIXTURE_VERSION)


@pytest.mark.parametrize('loaded', [False, True], ids=['empty store', 'fixture loaded'])
@pytest.mark.parametrize(
    ('terminology', 'version'),
    [('snomed', '26.09d'), ('ncit', '99.99')],
    ids=['unknown terminology', 'unknown version'],
)
def test_a_state_that_is_not_there_resolves_to_none(
    database: Database, tmp_path: Path, loaded: bool, terminology: str, version: str
) -> None:
    """Given a store with nothing loaded, or with the fixture loaded, then an unknown terminology and an unknown
    version resolve to None."""
    if loaded:
        load(database, build_state(tmp_path / 'state'))

    assert resolve(database, version, terminology) is None


@pytest.mark.parametrize('field', ['version', 'terminology'])
def test_a_request_naming_sql_resolves_to_none_and_changes_nothing(
    database: Database, tmp_path: Path, field: str
) -> None:
    """Given the fixture loaded, when a request names a version or terminology that is SQL, then it resolves to None,
    and the catalogue and the loaded state are as before."""
    load(database, build_state(tmp_path / 'state'))
    before = database.run(snapshot)
    attack = "26.09d'; drop schema oncospec cascade; --"

    if field == 'version':
        assert resolve(database, attack) is None
    else:
        assert resolve(database, FIXTURE_VERSION, f'ncit{attack}') is None

    assert database.run(snapshot) == before
    assert resolved(database, FIXTURE_VERSION)


def test_a_release_version_that_is_sql_is_refused_on_load_and_nothing_is_loaded(
    database: Database, tmp_path: Path
) -> None:
    """Given a state whose manifest names a version that is SQL (a quote, a semicolon, spaces: outside the contract's
    pattern for a version; the builder refuses to write one), when it is loaded, then `StoreError` names the version and
    the store is as it was: release text is never loaded as a version, let alone read as an identifier."""
    hostile = "26.09d'; drop schema oncospec cascade; --"
    state_dir = build_state(tmp_path / 'state')
    edit_manifest(state_dir, _version_text(hostile))
    before = database.run(snapshot)

    with pytest.raises(StoreError, match='drop schema'):
        load(database, state_dir)

    assert database.run(snapshot) == before


def test_current_of_another_terminology_does_not_resolve_to_a_state_that_is_current_for_ncit(
    database: Database, tmp_path: Path
) -> None:
    """Given the ncit state loaded and activated, then `snomed@current` resolves to None while `ncit@current`
    resolves to the state."""
    load(database, build_state(tmp_path / 'state'))
    activate(database, FIXTURE_VERSION)

    assert resolve(database, 'current', 'snomed') is None
    assert resolve(database, 'current') == resolved(database, FIXTURE_VERSION)


def _ncit_state_id(database: Database) -> int:
    async def read(connection: asyncpg.Connection) -> int:
        return cast('int', await connection.fetchval("select id from oncospec.states where source = 'ncit'"))

    return database.run(read)


def test_the_catalogue_refuses_a_current_row_that_points_at_another_terminologys_state(
    database: Database, tmp_path: Path
) -> None:
    """Contract (D13): the catalogue itself, not only `activate`, keeps `oncospec.current` consistent: a row naming
    `snomed` cannot point at the ncit state."""
    load(database, build_state(tmp_path / 'state'))
    state_id = _ncit_state_id(database)

    async def insert(connection: asyncpg.Connection) -> None:
        _ = await connection.execute("insert into oncospec.current (source, state_id) values ('snomed', $1)", state_id)

    with pytest.raises(asyncpg.ForeignKeyViolationError):
        database.run(insert)
    assert database.run(snapshot)['current'] == []


_CATALOGUE_COLUMNS: Final = """
select table_name::text, column_name::text, data_type::text, is_nullable::text
from information_schema.columns where table_schema = 'oncospec' order by table_name, ordinal_position
"""


def test_the_catalogue_names_each_state_by_kind_and_source(database: Database, tmp_path: Path) -> None:
    """Contract (D13, #32): `oncospec.states` and `oncospec.current` have the design's columns, a state known by its
    `source` and its `kind`, and a loaded NCIt state's row says `terminology` and `ncit`."""
    load(database, build_state(tmp_path / 'state'))

    async def catalogue(connection: asyncpg.Connection) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
        columns = [tuple(row) for row in await connection.fetch(_CATALOGUE_COLUMNS)]
        rows = [tuple(row) for row in await connection.fetch('select to_jsonb(s) from oncospec.states s')]
        return columns, rows

    columns, rows = database.run(catalogue)
    assert columns == [
        ('current', 'source', 'text', 'NO'),
        ('current', 'state_id', 'bigint', 'NO'),
        ('states', 'id', 'bigint', 'NO'),
        ('states', 'kind', 'text', 'NO'),
        ('states', 'source', 'text', 'NO'),
        ('states', 'version', 'text', 'NO'),
        ('states', 'layout', 'integer', 'NO'),
        ('states', 'manifest', 'jsonb', 'NO'),
        ('states', 'manifest_sha256', 'text', 'NO'),
        ('states', 'loaded_at', 'timestamp with time zone', 'NO'),
    ]
    [row] = [json.loads(value) for (value,) in rows]
    assert (row['kind'], row['source'], row['version']) == ('terminology', 'ncit', FIXTURE_VERSION)


def test_the_catalogue_takes_only_a_terminology_or_a_registry_as_a_kind(database: Database, tmp_path: Path) -> None:
    """Contract (D13, #32): the catalogue itself refuses a state of any other kind, takes a registry, and holds one
    state per source and version."""
    load(database, build_state(tmp_path / 'state'))

    async def insert(connection: asyncpg.Connection, kind: str) -> None:
        _ = await connection.execute(
            'insert into oncospec.states (kind, source, version, layout, manifest, manifest_sha256) '
            + "values ($1, $1, '1', 3, '{}', 'x')",
            kind,
        )

    database.run(lambda connection: insert(connection, 'registry'))
    with pytest.raises(asyncpg.CheckViolationError):
        database.run(lambda connection: insert(connection, 'mapping'))
    with pytest.raises(asyncpg.UniqueViolationError):
        database.run(lambda connection: insert(connection, 'registry'))


@pytest.mark.parametrize('operation', ['load', 'activate'])
def test_an_old_catalogue_is_refused_with_the_remedy_and_left_as_it_was(
    database: Database, tmp_path: Path, operation: str
) -> None:
    """Given a database whose catalogue was made before #32 (the column `terminology`), holding one state, when a
    state is loaded or that one activated, then `StoreError` names the directory or the state, the column found and
    the remedy, a new database, and the old catalogue is as it was: the same columns and row, nothing current, no new
    schema."""
    state_dir = build_state(tmp_path / 'state')

    async def old(connection: asyncpg.Connection) -> None:
        _ = await connection.execute(OLD_CATALOGUE)
        _ = await connection.execute(
            'insert into oncospec.states (terminology, version, layout, manifest, manifest_sha256) '
            + "values ('ncit', '25.01a', 2, '{}', 'x')"
        )

    async def kept(connection: asyncpg.Connection) -> tuple[list[tuple[Any, ...]], dict[str, Any]]:
        return [tuple(row) for row in await connection.fetch(_CATALOGUE_COLUMNS)], await snapshot(connection)

    database.run(old)
    before = database.run(kept)

    with pytest.raises(StoreError) as refused:
        if operation == 'load':
            load(database, state_dir)
        else:
            activate(database, '25.01a')

    target = str(state_dir) if operation == 'load' else 'ncit@25.01a'
    assert str(refused.value) == (
        f'{target}: the catalogue in this database is not the one this version writes (oncospec.current has '
        + 'terminology, state_id; oncospec.states has id, terminology, version, layout, manifest, manifest_sha256, '
        + 'loaded_at); load the states into a new database (README, "Run it locally")'
    )
    assert database.run(kept) == before


def test_the_catalogue_row_keeps_the_manifest_and_the_hash_of_its_bytes(database: Database, tmp_path: Path) -> None:
    """Given a loaded state, then its catalogue row holds the parsed manifest.json and the SHA-256 of its bytes."""
    state_dir = build_state(tmp_path / 'state')
    data = (state_dir / 'manifest.json').read_bytes()
    load(database, state_dir)

    async def row(connection: asyncpg.Connection) -> tuple[str, str]:
        found = await connection.fetchrow('select manifest, manifest_sha256 from oncospec.states')
        assert found is not None
        return found['manifest'], found['manifest_sha256']

    manifest, digest = database.run(row)
    assert json.loads(manifest) == json.loads(data)
    assert digest == hashlib.sha256(data).hexdigest()


_COLUMNS = """
select table_name, column_name, data_type, is_nullable, is_generated
from information_schema.columns where table_schema = $1 order by table_name, ordinal_position
"""
_STORED = """
select c.relname, a.attname, a.attgenerated::text
from pg_attribute a join pg_class c on c.oid = a.attrelid join pg_namespace n on n.oid = c.relnamespace
where n.nspname = $1 and a.attnum > 0 and not a.attisdropped and c.relkind = 'r' order by 1, 2
"""
_PRIMARY_KEYS = """
select c.relname, array_agg(a.attname::text order by a.attname::text)
from pg_index i join pg_class c on c.oid = i.indrelid join pg_namespace n on n.oid = c.relnamespace
join pg_attribute a on a.attrelid = c.oid and a.attnum = any(i.indkey)
where n.nspname = $1 and i.indisprimary group by 1 order by 1
"""
_INDEXES = """
select tablename::text, replace(indexdef, format('%I.', schemaname), '')
from pg_indexes where schemaname = $1 order by 1, 2
"""
# Column statistics come from ANALYZE alone; `pg_class.reltuples` would not do, since building an index sets it too.
_ANALYSED = 'select distinct tablename::text from pg_stats where schemaname = $1 order by 1'


def test_a_loaded_state_has_the_tables_of_layout_six(database: Database, tmp_path: Path) -> None:
    """Contract (D8): layout 6 is one table per file in the state's schema, each with the line as `document jsonb` and
    the columns a reader queries generated from it (so PostgreSQL types them), `names` with its `tsv`, `concepts`
    and `kinds` keyed by `code`, `history` by (code,
    position) and `closure` by (ancestor, depth, descendant), the indexes the store functions read, and the
    planner's statistics taken in the load (so the first query is planned on them); beside them
    the tables derived from the concepts (`oncospec.maps`); the state says layout 6 and
    readers choose their queries by it."""
    load(database, build_state(tmp_path / 'state'))
    state = resolved(database, FIXTURE_VERSION)

    async def shape(connection: asyncpg.Connection) -> list[list[tuple[Any, ...]]]:
        return [
            [tuple(row) for row in await connection.fetch(query, state.schema)]
            for query in (_COLUMNS, _PRIMARY_KEYS, _INDEXES, _ANALYSED)
        ]

    columns, primary_keys, indexes, analysed = database.run(shape)
    assert state.layout == 6
    assert columns == [
        ('associations', 'document', 'jsonb', 'NO', 'NEVER'),
        ('associations', 'code', 'text', 'NO', 'ALWAYS'),
        ('associations', 'association', 'text', 'NO', 'ALWAYS'),
        ('associations', 'target', 'text', 'NO', 'ALWAYS'),
        ('closure', 'document', 'jsonb', 'NO', 'NEVER'),
        ('closure', 'ancestor', 'text', 'NO', 'ALWAYS'),
        ('closure', 'descendant', 'text', 'NO', 'ALWAYS'),
        ('closure', 'depth', 'integer', 'NO', 'ALWAYS'),
        ('concepts', 'document', 'jsonb', 'NO', 'NEVER'),
        ('concepts', 'code', 'text', 'NO', 'ALWAYS'),
        ('history', 'document', 'jsonb', 'NO', 'NEVER'),
        ('history', 'code', 'text', 'NO', 'ALWAYS'),
        ('history', 'position', 'integer', 'NO', 'ALWAYS'),
        ('kinds', 'document', 'jsonb', 'NO', 'NEVER'),
        ('kinds', 'code', 'text', 'NO', 'ALWAYS'),
        ('kinds', 'type', 'text', 'NO', 'ALWAYS'),
        ('map_sets', 'id', 'text', 'NO', 'NEVER'),
        ('map_sets', 'target', 'text', 'NO', 'NEVER'),
        ('map_sets', 'target_version', 'text', 'YES', 'NEVER'),
        ('map_sets', 'rows', 'integer', 'NO', 'NEVER'),
        ('mappings', 'set_id', 'text', 'NO', 'NEVER'),
        ('mappings', 'position', 'integer', 'NO', 'NEVER'),
        ('mappings', 'source_code', 'text', 'NO', 'NEVER'),
        ('mappings', 'target_code', 'text', 'YES', 'NEVER'),
        ('mappings', 'target_name', 'text', 'NO', 'NEVER'),
        ('mappings', 'name_plain', 'text', 'NO', 'NEVER'),
        ('mappings', 'name_key', 'text', 'NO', 'NEVER'),
        ('mappings', 'relation', 'text', 'YES', 'NEVER'),
        ('mappings', 'term_type', 'text', 'YES', 'NEVER'),
        ('maps_left_out', 'target', 'text', 'YES', 'NEVER'),
        ('maps_left_out', 'target_version', 'text', 'YES', 'NEVER'),
        ('maps_left_out', 'rows', 'integer', 'NO', 'NEVER'),
        ('maps_left_out', 'why', 'text', 'NO', 'NEVER'),
        ('names', 'document', 'jsonb', 'NO', 'NEVER'),
        ('names', 'code', 'text', 'NO', 'ALWAYS'),
        ('names', 'kind', 'text', 'NO', 'ALWAYS'),
        ('names', 'position', 'integer', 'NO', 'ALWAYS'),
        ('names', 'tsv', 'tsvector', 'NO', 'ALWAYS'),
        ('parents', 'document', 'jsonb', 'NO', 'NEVER'),
        ('parents', 'code', 'text', 'NO', 'ALWAYS'),
        ('parents', 'parent', 'text', 'NO', 'ALWAYS'),
        ('parents', 'defining', 'boolean', 'NO', 'ALWAYS'),
        ('past_concepts', 'code', 'text', 'NO', 'NEVER'),
        ('past_concepts', 'stage', 'text', 'NO', 'NEVER'),
        ('release', 'document', 'jsonb', 'NO', 'NEVER'),
        ('roles', 'document', 'jsonb', 'NO', 'NEVER'),
        ('roles', 'code', 'text', 'NO', 'ALWAYS'),
        ('roles', 'role', 'text', 'NO', 'ALWAYS'),
        ('roles', 'target', 'text', 'NO', 'ALWAYS'),
    ]
    assert primary_keys == [
        ('closure', ['ancestor', 'depth', 'descendant']),
        ('concepts', ['code']),
        ('history', ['code', 'position']),
        ('kinds', ['code']),
        ('map_sets', ['id']),
        ('mappings', ['position', 'set_id']),
        ('past_concepts', ['code']),
    ]
    assert indexes == [
        ('associations', 'CREATE INDEX associations_code_idx ON associations USING btree (code)'),
        ('associations', 'CREATE INDEX associations_target_idx ON associations USING btree (target)'),
        ('closure', 'CREATE INDEX closure_descendant_idx ON closure USING btree (descendant)'),
        ('closure', 'CREATE UNIQUE INDEX closure_pkey ON closure USING btree (ancestor, depth, descendant)'),
        ('concepts', 'CREATE UNIQUE INDEX concepts_pkey ON concepts USING btree (code)'),
        (
            'history',
            "CREATE INDEX history_expr_idx ON history USING btree (((document ->> 'reference'::text))) "
            + "WHERE ((document ->> 'action'::text) = 'merge'::text)",
        ),
        ('history', 'CREATE UNIQUE INDEX history_pkey ON history USING btree (code, "position")'),
        ('kinds', 'CREATE UNIQUE INDEX kinds_pkey ON kinds USING btree (code)'),
        ('map_sets', 'CREATE UNIQUE INDEX map_sets_pkey ON map_sets USING btree (id)'),
        ('mappings', 'CREATE INDEX mappings_set_id_name_key_idx ON mappings USING btree (set_id, name_key)'),
        ('mappings', 'CREATE INDEX mappings_set_id_source_code_idx ON mappings USING btree (set_id, source_code)'),
        ('mappings', 'CREATE INDEX mappings_set_id_target_code_idx ON mappings USING btree (set_id, target_code)'),
        ('mappings', 'CREATE UNIQUE INDEX mappings_pkey ON mappings USING btree (set_id, "position")'),
        ('names', 'CREATE INDEX names_code_idx ON names USING btree (code)'),
        ('names', 'CREATE INDEX names_tsv_idx ON names USING gin (tsv)'),
        ('parents', 'CREATE INDEX parents_code_idx ON parents USING btree (code)'),
        ('parents', 'CREATE INDEX parents_parent_idx ON parents USING btree (parent)'),
        ('past_concepts', 'CREATE UNIQUE INDEX past_concepts_pkey ON past_concepts USING btree (code)'),
        ('roles', 'CREATE INDEX roles_code_idx ON roles USING btree (code)'),
        ('roles', 'CREATE INDEX roles_target_idx ON roles USING btree (target)'),
    ]
    assert analysed == [
        (name,)
        for name in (
            'associations',
            'closure',
            'concepts',
            'history',
            'history_expr_idx',  # the statistics of the indexed expression stand under the index's name
            'kinds',
            'map_sets',  # the fixture holds no `Maps_To`, so no mapping and nothing left out to analyse
            'names',
            'parents',
            'past_concepts',
            'roles',
        )
    ]


def test_resolving_in_an_empty_store_leaves_the_callers_transaction_usable(database: Database) -> None:
    """Given a database that holds no catalogue yet, when `resolve` runs inside the caller's transaction, then it
    gives None and the transaction can go on: a reader may resolve and read in one snapshot."""

    async def resolve_then_read(connection: asyncpg.Connection) -> tuple[State | None, int]:
        async with connection.transaction():
            state = await store.resolve(connection, 'ncit', 'current', kind='terminology')
            return state, cast('int', await connection.fetchval('select 1'))

    assert database.run(resolve_then_read) == (None, 1)
