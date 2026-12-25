"""What `oncospec.store.load` refuses of a state directory beyond its checksums: a manifest that the state's own files
or the builder contradict, and a file that is not a regular file of the directory. A refusal is a `StoreError` naming
the state directory, and the store is left as it was.
"""

from contextlib import contextmanager
from contextlib import suppress
import json
import os
import shutil
import threading
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

import pytest

from oncospec import store
from oncospec.store import StoreError
from tests.store_support import FIXTURE_VERSION
from tests.store_support import REGISTRY_VERSION
from tests.store_support import VERSION_INFO
from tests.store_support import build_registry_state
from tests.store_support import build_state
from tests.store_support import edit_manifest
from tests.store_support import replace_file
from tests.store_support import snapshot

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Generator
    from pathlib import Path

    from tests.store_support import Database

BUILDS: Final = {'ncit': build_state, 'cadsr': build_registry_state}


def _load(database: Database, state_dir: Path) -> None:
    database.run(lambda connection: store.load(connection, state_dir))


def _refused(database: Database, state_dir: Path, *fragments: str) -> str:
    before = database.run(snapshot)

    with pytest.raises(StoreError) as refusal:
        _load(database, state_dir)

    message = str(refusal.value)
    assert state_dir.name in message
    for fragment in fragments:
        assert fragment in message.replace(str(state_dir), '')
    assert database.run(snapshot) == before
    return message


def _manifest_version(version: str) -> Callable[[Path], None]:
    return lambda state_dir: edit_manifest(state_dir, lambda manifest: manifest.update(version=version))


def _rewrite(name: str, old: str, new: str) -> Callable[[Path], None]:
    """Every `old` in the state file `name` replaced by `new`, and its checksum in the manifest rewritten."""

    def rewrite(state_dir: Path) -> None:
        text = (state_dir / name).read_text(encoding='utf-8')
        assert old in text
        replace_file(state_dir, name, text.replace(old, new).encode('utf-8'))

    return rewrite


def _without_version(state_dir: Path) -> None:
    release = cast('dict[str, object]', json.loads((state_dir / 'release.json').read_bytes()))
    del release['version']
    replace_file(state_dir, 'release.json', (json.dumps(release) + '\n').encode())


def _both(*changes: Callable[[Path], None]) -> Callable[[Path], None]:
    def change(state_dir: Path) -> None:
        for each in changes:
            each(state_dir)

    return change


_LONG_VERSION: Final = '26.09d-' + 'x' * 26  # 33 characters, one past what the builder accepts

# The kind of state, what is changed after the build (every checksum still matches), and the file the reason names.
CONTRADICTIONS: Final[dict[str, tuple[str, Callable[[Path], None], str]]] = {
    'ncit manifest of another version': ('ncit', _manifest_version('26.10a'), 'release.json'),
    'ncit release record of another version': (
        'ncit',
        _rewrite('release.json', f'"version":"{FIXTURE_VERSION}"', '"version":"26.10a"'),
        'release.json',
    ),
    'ncit release record of no version': ('ncit', _without_version, 'release.json'),
    'ncit release record of another terminology': (
        'ncit',
        _rewrite('release.json', '"terminology":"ncit"', '"terminology":"snomed"'),
        'release.json',
    ),
    'cadsr manifest of another day': ('cadsr', _manifest_version('2026-07-02'), 'export.json'),
    'cadsr export record of another day': (
        'cadsr',
        _rewrite('export.json', 'cde_xml_20260701', 'cde_xml_20260702'),
        'export.json',
    ),
    'cadsr export record of members of no caDSR name': (
        'cadsr',
        _rewrite('export.json', 'cde_xml_', 'other_'),
        'export.json',
    ),
    'ncit version longer than the builder accepts': (
        'ncit',
        _both(
            _manifest_version(_LONG_VERSION),
            _rewrite('release.json', f'"version":"{FIXTURE_VERSION}"', f'"version":"{_LONG_VERSION}"'),
        ),
        'manifest.json',
    ),
    'cadsr version that is no calendar day': (
        'cadsr',
        _both(_manifest_version('2026-13-41'), _rewrite('export.json', 'cde_xml_20260701', 'cde_xml_20261341')),
        'manifest.json',
    ),
}


@pytest.mark.parametrize('case', CONTRADICTIONS)
def test_a_state_whose_manifest_its_own_files_or_the_builder_contradict_is_refused(
    database: Database, tmp_path: Path, case: str
) -> None:
    kind, spoil, named = CONTRADICTIONS[case]
    state = BUILDS[kind](tmp_path / 'bad')
    spoil(state)

    _ = _refused(database, state, named)


def test_a_state_of_the_longest_version_the_builder_accepts_is_loaded(database: Database, tmp_path: Path) -> None:
    version = _LONG_VERSION[:-1]
    state = build_state(tmp_path / 'long', replace=(VERSION_INFO, VERSION_INFO.replace(FIXTURE_VERSION, version)))

    _load(database, state)

    found = database.run(lambda connection: store.resolve(connection, 'ncit', version, kind='terminology'))
    assert found is not None


# --- files that are not regular files of the state directory --------------------------------------------------------

FILES: Final = [
    ('ncit', 'manifest.json'),
    ('ncit', 'release.json'),
    ('ncit', 'concepts.jsonl'),
    ('cadsr', 'export.json'),
    ('cadsr', 'data_elements.jsonl'),
]


@pytest.mark.parametrize(('kind', 'name'), FILES)
def test_a_state_holding_a_symlink_in_place_of_a_file_is_refused(
    database: Database, tmp_path: Path, kind: str, name: str
) -> None:
    """The link leads to a copy of the very file, so only its being a link can refuse it."""
    state = BUILDS[kind](tmp_path / 'linked')
    outside = tmp_path / 'outside'
    _ = shutil.copyfile(state / name, outside)
    (state / name).unlink()
    (state / name).symlink_to(outside)

    _ = _refused(database, state, name)


@contextmanager
def _fed_fifo(path: Path) -> Generator[None]:
    """A FIFO at `path` in place of the file there, with a writer that gives any reader the file's bytes: a loader
    that opens it reads a sound file and does not block."""
    data = path.read_bytes()
    path.unlink()
    os.mkfifo(path)

    def feed() -> None:
        with suppress(OSError), path.open('wb') as pipe:
            _ = pipe.write(data)

    writer = threading.Thread(target=feed, daemon=True)
    writer.start()
    try:
        yield
    finally:
        reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)  # releases a writer still waiting for a reader
        os.close(reader)
        writer.join(timeout=30)


@pytest.mark.parametrize(('kind', 'name'), FILES)
def test_a_state_holding_a_fifo_in_place_of_a_file_is_refused(
    database: Database, tmp_path: Path, kind: str, name: str
) -> None:
    state = BUILDS[kind](tmp_path / 'piped')

    with _fed_fifo(state / name):
        _ = _refused(database, state, name)


@pytest.mark.parametrize(('kind', 'name'), FILES)
def test_a_state_holding_a_directory_in_place_of_a_file_is_refused(
    database: Database, tmp_path: Path, kind: str, name: str
) -> None:
    state = BUILDS[kind](tmp_path / 'nested')
    (state / name).unlink()
    (state / name).mkdir()

    _ = _refused(database, state, name)


def test_the_states_these_tests_spoil_load_as_built(database: Database, tmp_path: Path) -> None:
    for kind, build in BUILDS.items():
        _load(database, build(tmp_path / kind))

    assert database.run(lambda connection: store.resolve(connection, 'cadsr', REGISTRY_VERSION, kind='registry'))
    assert database.run(lambda connection: store.resolve(connection, 'ncit', FIXTURE_VERSION, kind='terminology'))


def test_an_export_record_of_no_calendar_day_is_refused_saying_why(database: Database, tmp_path: Path) -> None:
    """Given a caDSR state whose export.json names members of a day that is none (its checksum rewritten), then the
    load is refused naming export.json and the reason, not a version of None."""
    state = BUILDS['cadsr'](tmp_path / 'bad')
    _rewrite('export.json', 'cde_xml_20260701', 'cde_xml_20261341')(state)

    reason = _refused(database, state, 'export.json')

    assert 'None' not in reason
    assert 'calendar day' in reason


def test_a_manifest_that_cannot_be_read_is_refused_naming_it_and_the_reason(database: Database, tmp_path: Path) -> None:
    """Given a manifest that is a regular file the loader may not read (mode 000; the tests do not run as root), then
    the load is refused naming the manifest and the system's reason."""
    state = BUILDS['ncit'](tmp_path / 'unreadable')
    (state / 'manifest.json').chmod(0)

    _ = _refused(database, state, 'cannot read manifest.json: Permission denied')
