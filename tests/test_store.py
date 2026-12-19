# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `oncospec.store`: built NCIt content states loaded into PostgreSQL, which state `current` names, and
how a request's state resolves.

Every test gets a database of its own (`database`, tests/conftest.py). The first state is the committed fixture as
built (version 26.09d, 31 concepts); the second is a synthetic version, the fixture with its `owl:versionInfo` changed.
"""

import json
from pathlib import Path
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

import pytest

from oncospec import store
from oncospec.store import State
from oncospec.store import StoreError
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import Database
from tests.store_support import build_state
from tests.store_support import build_synthetic_second_version
from tests.store_support import edit_manifest
from tests.store_support import replace_file
from tests.store_support import snapshot

if TYPE_CHECKING:
    from collections.abc import Callable

    import asyncpg

FIXTURE_CODES: Final = (Path(__file__).parent / 'fixtures' / 'ncit' / 'fixture-codes.txt').read_text().split()


def load(database: Database, state_dir: Path) -> None:
    database.run(lambda connection: store.load(connection, state_dir))


def activate(database: Database, version: str) -> None:
    database.run(lambda connection: store.activate(connection, 'ncit', version))


def resolve(database: Database, version: str, terminology: str = 'ncit') -> State | None:
    return database.run(lambda connection: store.resolve(connection, terminology, version))


def resolved(database: Database, version: str) -> State:
    state = resolve(database, version)
    assert state is not None, f'ncit@{version} does not resolve'
    return state


def test_a_test_database_is_utf8_with_the_builtin_c_utf8_locale(database: Database) -> None:
    """Contract: the per-test database has the encoding and locale the store's text ordering and storage rely on. It
    would fail if the cluster's template1 had another encoding, locale provider or locale."""

    async def properties(connection: asyncpg.Connection) -> tuple[str, str, str]:
        query = 'select pg_encoding_to_char(encoding), datlocprovider::text, datlocale from pg_database'
        row = await connection.fetchrow(query + ' where datname = current_database()')
        assert row is not None
        return tuple(row)

    assert database.run(properties) == ('UTF8', 'b', 'C.UTF-8')


def test_the_loaded_fixture_is_a_state_of_its_own_schema_holding_the_built_files(
    database: Database, tmp_path: Path
) -> None:
    """Given the fixture built into a state directory, when it is loaded, then `ncit@26.09d` resolves to a layout 1
    state whose schema `state_<n>` holds exactly the 31 concepts, each document as in concepts.jsonl, and one release
    row equal to release.json."""
    state_dir = build_state(tmp_path / 'state')

    load(database, state_dir)

    state = resolved(database, '26.09d')
    assert (state.terminology, state.version, state.layout) == ('ncit', '26.09d', 1)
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
    assert resolve(database, 'current') is None

    for chosen in (first, second, first):
        activate(database, chosen.version)
        assert resolve(database, 'current') == chosen
        assert resolve(database, FIXTURE_VERSION) == first
        assert resolve(database, SYNTHETIC_VERSION) == second


def _drop_format(manifest: dict[str, Any]) -> None:
    _ = manifest.pop('format', None)


def _empty_version(manifest: dict[str, Any]) -> None:
    manifest['version'] = ''


def _format(value: int) -> Callable[[dict[str, Any]], None]:
    return lambda manifest: manifest.update(format=value)


def _terminology(manifest: dict[str, Any]) -> None:
    manifest['terminology'] = 'snomed'


def _extra_listed(manifest: dict[str, Any]) -> None:
    manifest['files']['extra.json'] = '0' * 64


def _concepts_unlisted(manifest: dict[str, Any]) -> None:
    del manifest['files']['concepts.jsonl']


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


def _manifest_with_a_bom(state_dir: Path) -> None:
    data = (state_dir / 'manifest.json').read_bytes()
    _ = (state_dir / 'manifest.json').write_bytes(b'\xef\xbb\xbf' + data)


def _source_bytes_not_a_number(manifest: dict[str, Any]) -> None:
    manifest['source']['bytes'] = float('nan')  # json.dumps writes NaN, which is not JSON


# What is wrong with the state directory, and the words the one-line reason must hold besides the directory's name.
REFUSALS: Final[dict[str, tuple[Callable[[Path], None], tuple[str, ...]]]] = {
    'format 2': (_manifest_edit(_format(2)), ('2', '1')),
    'no format': (_manifest_edit(_drop_format), ('format',)),
    'other terminology': (_manifest_edit(_terminology), ('snomed',)),
    'empty version': (_manifest_edit(_empty_version), ('version',)),
    'extra file listed': (_manifest_edit(_extra_listed), ()),
    'file unlisted': (_manifest_edit(_concepts_unlisted), ()),
    'file missing': (_release_missing, ()),
    'extra file': (_extra_file, ()),
    'no manifest': (_no_manifest, ('manifest.json',)),
    'manifest not json': (_manifest_not_json, ('manifest.json',)),
    'manifest not an object': (_manifest_not_an_object, ('manifest.json', 'object')),
    'concepts bytes differ': (_altered('concepts.jsonl', b'Cellosaurus', b'Cellosaurux'), ('concepts.jsonl',)),
    'release bytes differ': (_altered('release.json', b'September', b'Septembex'), ('release.json',)),
    'line not json': (_concepts_line(b'not json'), ('concepts.jsonl',)),
    'line not an object': (_concepts_line(b'[]'), ('concepts.jsonl',)),
    'line without code': (_concepts_line(b'{"annotations": []}'), ('concepts.jsonl',)),
    'line code not a string': (_concepts_line(b'{"code": 5}'), ('concepts.jsonl',)),
    # Lines Python's json reads but PostgreSQL's jsonb does not, or rows the table refuses: one reason, no traceback.
    'line with NaN': (_concepts_line(b'{"code": "C9", "value": NaN}'), ('concepts.jsonl', 'line 3')),
    'line with a NUL character': (_concepts_line(b'{"code": "C9", "value": "\\u0000"}'), ('concepts.jsonl',)),
    'line with a lone surrogate': (_concepts_line(b'{"code": "C9", "value": "\\ud800"}'), ('concepts.jsonl',)),
    'a code twice': (_line_two_twice(sealed=True), ('concepts.jsonl',)),
    # A changed file is reported as changed, whatever its changed line would do to the load.
    'changed line with NaN': (_concepts_line_unsealed(b'{"code": "C9", "value": NaN}'), ('checksum',)),
    'changed to hold a code twice': (_line_two_twice(sealed=False), ('checksum',)),
    'manifest with NaN': (_manifest_edit(_source_bytes_not_a_number), ('manifest.json',)),
    'manifest with a BOM': (_manifest_with_a_bom, ('manifest.json',)),
    'line with surrogate bytes': (_concepts_line(b'{"code": "C9", "value": "\xed\xa0\x80"}'), ('line 3',)),
    'line with a BOM': (_concepts_line(b'\xef\xbb\xbf{"code": "C9"}'), ('line 3',)),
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


@pytest.mark.parametrize('line', [b'not json', b'[]', b'{"annotations": []}'])
def test_a_bad_concepts_line_is_refused_by_file_and_line_number(
    database: Database, tmp_path: Path, line: bytes
) -> None:
    """Given a concepts.jsonl whose third line is not a JSON object with a string `code` (its checksum rewritten),
    then the reason names the file and line 3, not a driver error, and nothing is loaded."""
    bad = build_state(tmp_path / 'bad')
    _concepts_line(line)(bad)

    with pytest.raises(StoreError) as refused:
        load(database, bad)

    reason = reason_without(refused.value, bad)
    assert 'concepts.jsonl' in reason
    assert re.search(r'\b3\b', reason)
    assert database.run(snapshot)['schemas'] == []
    assert resolve(database, FIXTURE_VERSION) is None


def test_the_same_directory_loaded_again_is_refused_as_the_same_build(database: Database, tmp_path: Path) -> None:
    """Given a state loaded, when the same directory is loaded again, then it is refused as the same build already
    loaded, and the state is as it was."""
    state_dir = build_state(tmp_path / 'state')
    load(database, state_dir)
    before = database.run(snapshot)

    with pytest.raises(StoreError, match='same build'):
        load(database, state_dir)

    assert database.run(snapshot) == before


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
    [('snomed', '26.09d'), ('ncit', '99.99'), ('ncit', 'current')],
    ids=['unknown terminology', 'unknown version', 'current not activated'],
)
def test_a_state_that_is_not_there_resolves_to_none(
    database: Database, tmp_path: Path, loaded: bool, terminology: str, version: str
) -> None:
    """Given a store with nothing loaded, or with the fixture loaded but not activated, then an unknown terminology,
    an unknown version and `current` resolve to None."""
    if loaded:
        load(database, build_state(tmp_path / 'state'))

    assert resolve(database, version, terminology) is None


@pytest.mark.parametrize('field', ['version', 'terminology'])
def test_request_text_never_becomes_an_identifier(database: Database, tmp_path: Path, field: str) -> None:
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


def test_the_table_layout_is_version_one(database: Database, tmp_path: Path) -> None:
    """Contract: a loaded state's layout is 1, and the store writes layout 1; readers choose their queries by it."""
    load(database, build_state(tmp_path / 'state'))

    assert store.LAYOUT == 1
    assert resolved(database, FIXTURE_VERSION).layout == 1


def test_resolving_in_an_empty_store_leaves_the_callers_transaction_usable(database: Database) -> None:
    """Given a database that holds no catalogue yet, when `resolve` runs inside the caller's transaction, then it
    gives None and the transaction can go on: a reader may resolve and read in one snapshot."""

    async def resolve_then_read(connection: asyncpg.Connection) -> tuple[State | None, int]:
        async with connection.transaction():
            state = await store.resolve(connection, 'ncit', 'current')
            return state, cast('int', await connection.fetchval('select 1'))

    assert database.run(resolve_then_read) == (None, 1)
