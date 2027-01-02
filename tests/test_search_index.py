"""Behaviour of `oncospec.search` (#42): `build` writes one index file for a built NCIt state, `open_index` opens the
file of a loaded state or refuses it, and `Index.search` finds concepts by the words of their names. Nothing here
needs PostgreSQL. The command `oncospec index` is in tests/test_cli.py.
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
from importlib.metadata import version as package_version
import inspect
import json
import os
import re
import shutil
import tempfile
import threading
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

import asyncpg
import pytest
from terminology_semantic_index.embeddings import HashingEmbeddingProvider
from terminology_semantic_index.engine import SemanticIndex
from terminology_semantic_index.errors import IndexCompatibilityError
from terminology_semantic_index.ingest import SourceRecord
from terminology_semantic_index.ingest import SourceRelease
from terminology_semantic_index.profile import Profile
from terminology_semantic_index.profile import TextKind
from terminology_semantic_index.profile import TextPolicy
from terminology_semantic_index.sqlite_store import SqliteStore

from oncospec.search import Found
from oncospec.search import Index
from oncospec.search import QueryError
from oncospec.search import SearchError
from oncospec.search import build
from oncospec.search import open_index
from oncospec.store import Loaded
from oncospec.store import State
from tests.ncit_support import VERSION
from tests.ncit_support import association
from tests.ncit_support import build_document
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.store_support import FIXTURE_VERSION
from tests.store_support import build_registry_state
from tests.store_support import build_state
from tests.store_support import replace_file

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Mapping
    from collections.abc import Sequence
    from pathlib import Path

OTHER_VERSION: Final = '26.10a'
EVERY: Final = 1000
"""A limit past the number of concepts in any state here, so that one page holds every hit."""


def _release(concepts: Mapping[str, Sequence[str]], *, version: str = VERSION) -> str:
    """A synthetic release: each code with its names, the first the preferred name (P108), the others synonyms (P90).
    Every concept is also labelled, so one with no names still has a label."""
    declared = association('P108', 'Preferred_Name') + association('P90', 'FULL_SYN')
    classes = ''.join(
        klass(
            code,
            f'<rdfs:label>Label {code}</rdfs:label>',
            *(f'<{"P90" if position else "P108"}>{name}</{"P90" if position else "P108"}>' for position, name in named),
        )
        for code, named in ((code, list(enumerate(names))) for code, names in concepts.items())
    )
    return document(declared + classes, version=version)


def _state(directory: Path, concepts: Mapping[str, Sequence[str]], *, version: str = VERSION) -> Path:
    directory.mkdir(parents=True)
    return build_document(directory, _release(concepts, version=version))


def _loaded(state_dir: Path, *, version: str = VERSION) -> Loaded:
    """The state as the store lists it once loaded from `state_dir`."""
    digest = hashlib.sha256((state_dir / 'manifest.json').read_bytes()).hexdigest()
    return Loaded(State('terminology', 'ncit', version, 3, 'state_1'), current=True, manifest_sha256=digest)


def _file_name(state_dir: Path, version: str = VERSION) -> str:
    return f'ncit@{version}-{_loaded(state_dir).manifest_sha256[:16]}.sqlite3'


def _both(path: Path) -> list[str]:
    """The index and the file with its SHA-256, which `sha256sum --check` reads."""
    return [path.name, f'{path.name}.sha256']


def _opened(directory: Path, state: Loaded) -> Index:
    index = open_index(directory, state)
    assert index is not None
    return index


def _codes(found: Found) -> list[str]:
    return [hit.code for hit in found.hits]


def _everything(index: Index, text: str) -> Found:
    return index.search(text, limit=EVERY, offset=0)


def _files(directory: Path) -> list[str]:
    """Every entry below `directory`, hidden ones too; none where it was not made."""
    return sorted(str(path.relative_to(directory)) for path in directory.rglob('*'))


# Codes are chosen so that the order of the codes is never the order a search should give.
WORDS: Final[dict[str, tuple[str, ...]]] = {
    'C1': ('Gamma Delta',),
    'C2': ('Alpha Gamma Delta Epsilon',),
    'C3': ('Zeta Eta', 'Beta Gamma Delta Epsilon'),
    'C4': ('Alpha Delta Epsilon Zeta', 'Alpha Theta Eta Zeta', 'Beta Theta Eta Zeta'),
    'C5': ('Eta Iota Kappa',),
    'C9': ('Alpha Beta',),
}
EXACT: Final[dict[str, tuple[str, ...]]] = {
    'C1': ('Pi Omicron',),  # the words of C9's synonym in another order: by words alone C1 is as good, and sorts first
    'C9': ('Sigma Tau', 'Omicron Pi'),
    'C3': ('Phi Upsilon',),
    'C5': ('Upsilon Phi', 'Upsilon Phi'),
    'C6': ('Chi Psi', 'Omega Kappa'),
}


@pytest.fixture(scope='module')
def words_state(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _state(tmp_path_factory.mktemp('words') / 'release', WORDS)


@pytest.fixture(scope='module')
def words_directory(tmp_path_factory: pytest.TempPathFactory, words_state: Path) -> Path:
    directory = tmp_path_factory.mktemp('words-index')
    _ = build(words_state, directory)
    return directory


@pytest.fixture
def words_index(words_state: Path, words_directory: Path) -> Index:
    return _opened(words_directory, _loaded(words_state))


@pytest.fixture(scope='module')
def exact_index(tmp_path_factory: pytest.TempPathFactory) -> Index:
    state = _state(tmp_path_factory.mktemp('exact') / 'release', EXACT)
    directory = tmp_path_factory.mktemp('exact-index')
    _ = build(state, directory)
    return _opened(directory, _loaded(state))


@pytest.fixture(scope='module')
def fixture_state(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_state(tmp_path_factory.mktemp('fixture') / 'state')


@pytest.fixture(scope='module')
def fixture_index(tmp_path_factory: pytest.TempPathFactory, fixture_state: Path) -> Path:
    """The index file of the committed fixture; a test that changes it works on a copy."""
    return build(fixture_state, tmp_path_factory.mktemp('fixture-index'))


# --- build ----------------------------------------------------------------------------------------------------------


def test_build_writes_one_file_named_for_the_state_and_leaves_nothing_else(words_state: Path, tmp_path: Path) -> None:
    directory = tmp_path / 'not' / 'there'

    path = build(words_state, directory)

    assert path == directory / _file_name(words_state)
    assert _files(directory) == _both(path)
    assert (directory / _both(path)[1]).read_text() == f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n'


def test_build_reaches_no_postgresql(words_state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(*_args: object, **_kwargs: object) -> None:
        raise AssertionError('the build connected to PostgreSQL')

    monkeypatch.setattr(asyncpg, 'connect', refused)
    monkeypatch.setattr(asyncpg, 'create_pool', refused)
    monkeypatch.setenv('PGHOST', str(tmp_path / 'no-server'))

    path = build(words_state, tmp_path / 'index')

    assert path.is_file()


def test_build_refuses_where_the_file_exists_and_leaves_it_unchanged(words_state: Path, tmp_path: Path) -> None:
    existing = tmp_path / _file_name(words_state)
    _ = existing.write_bytes(b'someone else wrote this')

    with pytest.raises(SearchError) as refusal:
        _ = build(words_state, tmp_path)

    assert existing.name in str(refusal.value)
    assert existing.read_bytes() == b'someone else wrote this'
    assert _files(tmp_path) == [existing.name]


def test_of_two_builds_of_one_state_at_once_one_writes_the_file_and_one_is_refused(
    words_state: Path, tmp_path: Path
) -> None:
    together = threading.Barrier(2, timeout=30)

    def attempt(_: int) -> Path | SearchError:
        _ = together.wait()
        try:
            return build(words_state, tmp_path)
        except SearchError as refusal:
            return refusal

    with ThreadPoolExecutor(max_workers=2) as threads:
        outcomes = list(threads.map(attempt, range(2), timeout=60))

    assert sorted(type(outcome).__name__ for outcome in outcomes) == sorted(['SearchError', type(tmp_path).__name__])
    assert _files(tmp_path) == _both(tmp_path / _file_name(words_state))
    assert _everything(_opened(tmp_path, _loaded(words_state)), 'alpha').total == 3


@pytest.mark.parametrize('other', [0, 1], ids=['the index', 'the digest'])
def test_a_build_that_another_one_overtakes_at_the_end_is_refused_and_leaves_the_files_of_the_other(
    words_state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other: int
) -> None:
    theirs = tmp_path / _both(tmp_path / _file_name(words_state))[other]
    link = os.link

    def overtaken(new: Path, name: Path) -> None:
        _ = theirs.write_bytes(b'of the other build')
        link(new, name)

    monkeypatch.setattr('oncospec.search.os.link', overtaken)

    with pytest.raises(SearchError, match='never written over') as refusal:
        _ = build(words_state, tmp_path)

    assert str(theirs) in str(refusal.value)
    assert _files(tmp_path) == [theirs.name]
    assert theirs.read_bytes() == b'of the other build'


@pytest.mark.parametrize('below', ['.', 'index', 'not/there'])
def test_build_refuses_a_directory_in_a_published_state_and_leaves_the_state_as_it_was(
    words_state: Path, tmp_path: Path, below: str
) -> None:
    """A file more, and the state could not be loaded any longer."""
    state = tmp_path / 'published'
    _ = shutil.copytree(words_state, state)
    before = _files(state)

    with pytest.raises(SearchError, match='never changed'):
        _ = build(words_state, state / below)

    assert _files(state) == before


def test_build_refuses_beside_the_digest_of_a_build_that_was_cut_off_and_names_it(
    words_state: Path, tmp_path: Path
) -> None:
    """A lost machine can leave the digest without its index: the refusal names the file to remove."""
    path = build(words_state, tmp_path)
    path.unlink()

    with pytest.raises(SearchError) as refusal:
        _ = build(words_state, tmp_path)

    assert f'{path.name}.sha256' in str(refusal.value)
    assert 'remove' in str(refusal.value)


def _names_changed(state_dir: Path) -> None:
    """One letter of one name, after the build: still valid, and only the manifest's SHA-256 tells."""
    data = (state_dir / 'names.jsonl').read_bytes()
    assert b'Gamma' in data
    _ = (state_dir / 'names.jsonl').write_bytes(data.replace(b'Gamma', b'Gammb', 1))


def _not_a_state(state_dir: Path) -> None:
    shutil.rmtree(state_dir)
    state_dir.mkdir()


SPOILED: Final[dict[str, Callable[[Path], object]]] = {
    'names.jsonl changed after the build': _names_changed,
    'an empty directory': _not_a_state,
    'no directory': shutil.rmtree,
}


@pytest.mark.parametrize('case', SPOILED)
def test_build_refuses_what_is_no_intact_ncit_state_and_writes_no_file(
    words_state: Path, tmp_path: Path, case: str
) -> None:
    state = tmp_path / 'spoiled-state'
    _ = shutil.copytree(words_state, state)
    _ = SPOILED[case](state)

    with pytest.raises(SearchError) as refusal:
        _ = build(state, tmp_path / 'index')

    assert state.name in str(refusal.value)
    assert _files(tmp_path / 'index') == []


def test_build_refuses_a_cadsr_state_and_writes_no_file(tmp_path: Path) -> None:
    state = build_registry_state(tmp_path / 'registry-state')

    with pytest.raises(SearchError, match='not a terminology') as refusal:
        _ = build(state, tmp_path / 'index')

    assert state.name in str(refusal.value)
    assert _files(tmp_path / 'index') == []


def test_a_build_that_fails_part_way_leaves_no_file(words_state: Path, tmp_path: Path) -> None:
    """The last name is a lone surrogate, under a matching checksum: every name before it is sound, and no file of
    text can hold it."""
    state = tmp_path / 'unstorable-state'
    _ = shutil.copytree(words_state, state)
    lines = (state / 'names.jsonl').read_bytes().splitlines(keepends=True)
    last = cast('dict[str, object]', json.loads(lines[-1])) | {'text': '\ud800'}
    replace_file(state, 'names.jsonl', b''.join(lines[:-1]) + json.dumps(last).encode() + b'\n')

    with pytest.raises(SearchError):
        _ = build(state, tmp_path / 'index')

    assert _files(tmp_path / 'index') == []


def test_a_row_without_a_code_is_refused_by_its_line(words_state: Path, tmp_path: Path) -> None:
    state = tmp_path / 'codeless-state'
    _ = shutil.copytree(words_state, state)
    names = (state / 'names.jsonl').read_bytes()
    replace_file(state, 'names.jsonl', names + b'{"kind":"P90","text":"Nobody"}\n')

    with pytest.raises(SearchError, match=rf'line {names.count(b"\n") + 1} is not a JSON object with a code'):
        _ = build(state, tmp_path / 'index')

    assert _files(tmp_path / 'index') == []


def test_a_name_of_a_concept_that_the_concepts_file_does_not_hold_is_refused(words_state: Path, tmp_path: Path) -> None:
    state = tmp_path / 'unmatched-state'
    _ = shutil.copytree(words_state, state)
    names = (state / 'names.jsonl').read_bytes()
    replace_file(state, 'names.jsonl', names + b'{"code":"C99","kind":"P90","text":"Nobody"}\n')

    with pytest.raises(SearchError, match=r'names\.jsonl names C99'):
        _ = build(state, tmp_path / 'index')

    assert _files(tmp_path / 'index') == []


def test_an_index_is_made_in_its_own_directory_whose_disk_may_be_another_than_the_systems(
    words_state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file takes its name only on the disk it was written to."""
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path / 'no-such-directory'))

    assert build(words_state, tmp_path / 'index').is_file()


def test_every_name_of_the_fixture_finds_its_concept(fixture_state: Path, fixture_index: Path) -> None:
    index = _opened(fixture_index.parent, _loaded(fixture_state, version=FIXTURE_VERSION))
    lines = (fixture_state / 'names.jsonl').read_text(encoding='utf-8').splitlines()
    names = {(row['code'], row['text']) for row in (cast('dict[str, str]', json.loads(line)) for line in lines)}
    assert len({code for code, _ in names}) > 1

    lost = sorted((code, text) for code, text in names if code not in _codes(_everything(index, text)))

    assert lost == []


ODD_NAMES: Final = {
    'C1': ('5-FU',),
    'C2': ("Ewing's Sarcoma",),
    'C3': ('\u03b1-Fetoprotein',),
    'C4': ('(+)-Catechin',),
    'C5': ('C3',),
    'C6': ('Ménière Disease',),
    'C7': ('AND',),
    'C8': ('NOT OR NEAR',),
}


def test_a_name_with_signs_accents_or_operator_words_finds_its_concept(tmp_path: Path) -> None:
    state = _state(tmp_path / 'release', ODD_NAMES)
    _ = build(state, tmp_path / 'index')
    index = _opened(tmp_path / 'index', _loaded(state))

    lost = {code: name for code, (name,) in ODD_NAMES.items() if code not in _codes(_everything(index, name))}

    assert lost == {}


def test_a_concept_without_a_name_is_not_in_the_index_and_does_not_stop_the_build(tmp_path: Path) -> None:
    state = _state(tmp_path / 'release', {'C1': ('Named Thing',), 'C2': ()})
    _ = build(state, tmp_path / 'index')
    index = _opened(tmp_path / 'index', _loaded(state))

    assert _codes(_everything(index, 'named thing')) == ['C1']
    assert _everything(index, 'label C2') == Found(total=0, hits=())


def test_a_property_value_over_200_characters_is_not_in_the_index_neither_cut_nor_whole(tmp_path: Path) -> None:
    """Given a concept with a short and a long value of a property, when its index is built, then the file holds the
    short one, which a filter asks for, and no part of the long one. The file's bytes are read, whatever its layout."""
    declared = association('P108', 'Preferred_Name') + association('P97', 'DEFINITION')
    held = klass('C1', '<P108>Gamma</P108>', '<P97>Keptvalue</P97>', f'<P97>{"Toolongvalue" * 20}</P97>')
    (tmp_path / 'release').mkdir()
    state = build_document(tmp_path / 'release', document(declared + held))

    data = build(state, tmp_path / 'index').read_bytes()

    assert b'Keptvalue' in data
    assert b'Toolongvalue' not in data


# --- open_index -----------------------------------------------------------------------------------------------------


def _made_without_the_filters(state_dir: Path, directory: Path) -> Path:
    """The index of `state_dir` as it was made before the filters (#203): the names alone, no attribute, under the same
    file name, with its digest."""
    state = _loaded(state_dir)
    made = SemanticIndex(SqliteStore(directory / _file_name(state_dir)), HashingEmbeddingProvider(2))
    names: dict[str, list[tuple[str, str]]] = {}
    for line in (state_dir / 'names.jsonl').read_text(encoding='utf-8').splitlines():
        row = cast('dict[str, str]', json.loads(line))
        names.setdefault(row['code'], []).append((row['kind'], row['text']))
    profile = Profile(
        kinds=(TextKind(name='P108', exact=True), TextKind(name='P90', exact=True)),
        policies={'ncit': TextPolicy(name='names', digest=state.manifest_sha256)},
    )
    records = (SourceRecord(code, tuple(fields)) for code, fields in names.items())
    manifest = made.build(records, [SourceRelease('ncit', VERSION)], profile, kind='sample')
    _ = made.activate(manifest.build_id)
    path = directory / _file_name(state_dir)
    _ = path.with_name(f'{path.name}.sha256').write_text(
        f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n'
    )
    return path


def test_an_index_made_without_the_filters_is_refused_saying_to_make_it_again(
    words_state: Path, tmp_path: Path
) -> None:
    path = _made_without_the_filters(words_state, tmp_path)

    with pytest.raises(SearchError) as refusal:
        _ = open_index(tmp_path, _loaded(words_state))

    said = str(refusal.value)
    assert path.name in said
    assert 'without the filters' in said
    assert 'remove' in said
    assert 'again' in said
    assert 'another state' not in said


def _other_build(directory: Path) -> Path:
    """Another build of the same version: other names, so another manifest digest."""
    return _state(directory, {**WORDS, 'C7': ('Lambda Mu',)})


def _other_version(directory: Path) -> Path:
    return _state(directory, WORDS, version=OTHER_VERSION)


OTHERS: Final = {
    'another build of the same version': (_other_build, VERSION),
    'another version': (_other_version, OTHER_VERSION),
}


@pytest.mark.parametrize('case', OTHERS)
def test_a_state_without_a_file_of_its_own_gets_none_beside_the_file_of_another(
    words_state: Path, tmp_path: Path, case: str
) -> None:
    make, version = OTHERS[case]
    other = make(tmp_path / 'other')
    directory = tmp_path / 'index'
    _ = build(other, directory)

    assert open_index(directory, _loaded(words_state)) is None
    assert open_index(directory, _loaded(other, version=version)) is not None


def test_an_index_whose_digest_is_missing_or_another_is_refused(words_state: Path, tmp_path: Path) -> None:
    path = build(words_state, tmp_path)
    digest = tmp_path / _both(path)[1]
    said = digest.read_text()

    _ = digest.write_text('0' + said[1:] if said[0] != '0' else '1' + said[1:])
    with pytest.raises(SearchError, match='SHA-256'):
        _ = open_index(tmp_path, _loaded(words_state))
    digest.unlink()
    with pytest.raises(SearchError, match='sha256'):
        _ = open_index(tmp_path, _loaded(words_state))


def test_a_file_the_search_package_cannot_read_is_refused_by_name_though_its_digest_is_right(
    words_state: Path, tmp_path: Path
) -> None:
    path = build(words_state, tmp_path)
    path.chmod(0o644)
    _ = path.write_bytes(b'no index of this package')
    digest = tmp_path / _both(path)[1]
    digest.chmod(0o644)
    _ = digest.write_text(f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n')

    with pytest.raises(SearchError, match=re.escape(str(path))):
        _ = open_index(tmp_path, _loaded(words_state))


def test_a_build_that_cannot_put_its_file_in_place_takes_the_digest_away_again(
    words_state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = os.link

    def index_refused(new: Path, name: Path) -> None:
        if name.suffix == '.sqlite3':
            raise PermissionError(1, 'Operation not permitted')
        link(new, name)

    monkeypatch.setattr('oncospec.search.os.link', index_refused)

    with pytest.raises(OSError, match='not permitted'):
        _ = build(words_state, tmp_path)

    assert _files(tmp_path) == []


def test_a_copy_that_cannot_be_opened_is_not_published(
    words_state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(_: Path) -> None:
        raise IndexCompatibilityError('the copy cannot be read')

    monkeypatch.setattr('oncospec.search.Index', refused)

    with pytest.raises(SearchError, match='the copy cannot be read'):
        _ = build(words_state, tmp_path)

    assert _files(tmp_path) == []


def test_a_digest_without_its_index_is_refused(words_state: Path, tmp_path: Path) -> None:
    build(words_state, tmp_path).unlink()

    with pytest.raises(SearchError, match='No such file'):
        _ = open_index(tmp_path, _loaded(words_state))


def test_a_directory_that_may_not_be_read_is_refused_and_not_taken_for_one_without_an_index(
    words_state: Path, tmp_path: Path
) -> None:
    directory = tmp_path / 'index'
    _ = build(words_state, directory)
    directory.chmod(0o000)
    try:
        with pytest.raises(SearchError, match='Permission denied'):
            _ = open_index(directory, _loaded(words_state))
    finally:
        directory.chmod(0o755)


@pytest.mark.parametrize('name', ['empty', 'absent'])
def test_a_directory_without_index_files_gives_none(words_state: Path, tmp_path: Path, name: str) -> None:
    (tmp_path / 'empty').mkdir()

    assert open_index(tmp_path / name, _loaded(words_state)) is None


@pytest.mark.parametrize('case', OTHERS)
def test_a_file_renamed_to_a_state_whose_content_it_does_not_hold_is_refused(
    words_state: Path, tmp_path: Path, case: str
) -> None:
    make, _ = OTHERS[case]
    foreign = build(make(tmp_path / 'other'), tmp_path / 'foreign')
    renamed = foreign.rename(tmp_path / _file_name(words_state))
    _ = foreign.with_name(f'{foreign.name}.sha256').rename(renamed.with_name(f'{renamed.name}.sha256'))

    with pytest.raises(SearchError, match='another state') as refusal:
        _ = open_index(tmp_path, _loaded(words_state))

    assert renamed.name in str(refusal.value)


def _cut_short(data: bytes) -> bytes:
    return data[: len(data) // 2]


def _byte_changed_in_the_middle(data: bytes) -> bytes:
    """The first byte of the middle page, which says what kind of page it is. A byte changed in a page's unused space
    or inside a text goes unnoticed by any check short of a digest of the whole file."""
    page = int.from_bytes(data[16:18]) if data[16:18] != b'\x00\x01' else 65_536
    at = len(data) // page // 2 * page
    assert data[at] in {2, 5, 10, 13}, 'the middle page is no b-tree page, so this would change nothing that is read'
    return data[:at] + bytes([data[at] ^ 0xFF]) + data[at + 1 :]


@pytest.mark.parametrize('damage', [_cut_short, _byte_changed_in_the_middle], ids=['cut short', 'a byte changed'])
def test_a_damaged_file_is_refused(
    fixture_state: Path, fixture_index: Path, tmp_path: Path, damage: Callable[[bytes], bytes]
) -> None:
    for name in _both(fixture_index):
        _ = shutil.copy(fixture_index.with_name(name), tmp_path)
    damaged = tmp_path / fixture_index.name
    assert open_index(tmp_path, _loaded(fixture_state, version=FIXTURE_VERSION)) is not None
    _ = damaged.write_bytes(damage(damaged.read_bytes()))

    with pytest.raises(SearchError, match='SHA-256') as refusal:
        _ = open_index(tmp_path, _loaded(fixture_state, version=FIXTURE_VERSION))

    assert damaged.name in str(refusal.value)


def test_a_file_and_directory_that_may_only_be_read_are_opened_and_searched(words_state: Path, tmp_path: Path) -> None:
    directory = tmp_path / 'index'
    path = build(words_state, directory)
    before = path.read_bytes()
    path.chmod(0o444)
    directory.chmod(0o555)
    try:
        found = _everything(_opened(directory, _loaded(words_state)), 'alpha beta')

        assert found.total == 4
        assert _files(directory) == _both(path)
        assert path.read_bytes() == before
    finally:
        directory.chmod(0o755)
        path.chmod(0o644)


def test_opening_and_searching_leaves_the_file_and_the_directory_as_they_were(
    words_state: Path, tmp_path: Path
) -> None:
    path = build(words_state, tmp_path)
    before = path.read_bytes()

    assert _everything(_opened(tmp_path, _loaded(words_state)), 'alpha').total == 3

    assert _files(tmp_path) == _both(path)
    assert path.read_bytes() == before


def test_the_build_id_names_the_build_that_answers(words_state: Path, tmp_path: Path) -> None:
    """Two builds of one state are two builds; one file opened twice is one."""
    first, second = tmp_path / 'first', tmp_path / 'second'
    _ = build(words_state, first)
    _ = build(words_state, second)
    state = _loaded(words_state)

    ids = [_opened(directory, state).build_id for directory in (first, first, second)]

    assert ids[0]
    assert ids[0] == ids[1]
    assert ids[0] != ids[2]


def test_the_ranking_is_named_with_the_package_version(words_index: Index) -> None:
    release = package_version('terminology-semantic-index')

    assert release in words_index.ranking
    assert words_index.ranking.replace(release, '').strip()


# --- search ---------------------------------------------------------------------------------------------------------


def test_a_concept_with_any_of_the_words_in_any_of_its_names_is_found_and_counted_once(words_index: Index) -> None:
    found = _everything(words_index, 'beta alpha')

    assert sorted(_codes(found)) == ['C2', 'C3', 'C4', 'C9']
    assert found.total == 4


def test_hits_come_best_first_not_in_the_order_of_their_codes(words_index: Index) -> None:
    """C9 has both words in one short name; every other concept found has a longer name with one of them."""
    assert _codes(_everything(words_index, 'beta alpha'))[0] == 'C9'


def test_the_same_text_gives_the_same_order_again_and_from_a_file_opened_anew(
    words_state: Path, words_directory: Path, words_index: Index
) -> None:
    first = _everything(words_index, 'delta gamma eta')
    assert len(first.hits) == 5

    assert _everything(words_index, 'delta gamma eta') == first
    assert _everything(_opened(words_directory, _loaded(words_state)), 'delta gamma eta') == first


@pytest.mark.parametrize('limit', [1, 2, 3, 5])
def test_pages_cut_the_whole_answer_without_a_gap_or_a_repetition(words_index: Index, limit: int) -> None:
    whole = _everything(words_index, 'delta gamma eta')
    assert whole.total == 5

    pages = [words_index.search('delta gamma eta', limit=limit, offset=offset) for offset in range(0, 5, limit)]

    assert [hit for page in pages for hit in page.hits] == list(whole.hits)
    assert [len(page.hits) for page in pages] == [min(limit, 5 - offset) for offset in range(0, 5, limit)]
    assert {page.total for page in pages} == {5}


def test_a_page_past_the_last_hit_is_empty_and_still_tells_the_total(words_index: Index) -> None:
    assert words_index.search('delta gamma eta', limit=2, offset=5) == Found(total=5, hits=())


@pytest.mark.parametrize('text', ['Omicron Pi', 'omicron pi', 'OMICRON PI'])
def test_a_text_that_equals_a_name_case_aside_puts_that_concept_first(exact_index: Index, text: str) -> None:
    found = _everything(exact_index, text)

    assert _codes(found) == ['C9', 'C1']


def test_of_the_concepts_with_a_name_equal_to_the_text_the_one_it_is_the_preferred_name_of_comes_first(
    tmp_path: Path,
) -> None:
    """Aspirin before "Aspirin Given for Kawasaki Disease", which has the synonym Aspirin and a lower code."""
    state = _state(tmp_path / 'release', {'C1': ('Lambda Given', 'Lambda'), 'C2': ('Lambda', 'Mu')})
    _ = build(state, tmp_path / 'index')
    index = _opened(tmp_path / 'index', _loaded(state))

    assert _codes(_everything(index, 'lambda')) == ['C2', 'C1']
    assert index.search('lambda', limit=1, offset=1).hits[0].code == 'C1'
    assert 'preferred name first' in index.ranking


# The text, the concept it should give first, and which of its names matched best.
MATCHED: Final = {
    'equal to the preferred name': ('phi upsilon', 'C3', 'P108'),
    'equal to a synonym': ('omicron pi', 'C9', 'P90'),
    'equal to both, which read alike': ('upsilon phi', 'C5', 'P108'),
    'a word of the preferred name alone': ('chi', 'C6', 'P108'),
    'a word of a synonym alone': ('kappa', 'C6', 'P90'),
}


@pytest.mark.parametrize('case', MATCHED)
def test_a_hit_says_whether_the_preferred_name_or_a_synonym_matched(exact_index: Index, case: str) -> None:
    text, code, kind = MATCHED[case]

    best = {hit.code: hit.kind for hit in _everything(exact_index, text).hits}

    assert best.get(code) == kind


def test_a_text_no_name_holds_a_word_of_finds_nothing(words_index: Index) -> None:
    """A search by meaning would rank every concept against any text."""
    assert _everything(words_index, 'alpha').total == 3

    assert _everything(words_index, 'omega') == Found(total=0, hits=())


@pytest.mark.parametrize(
    ('text', 'limit', 'reason'),
    [('alpha' * 2001, 1, '10000 characters'), ('al\0pha', 1, 'query'), ('alpha', 0, 'positive whole number')],
    ids=['too long', 'a null character', 'an empty page'],
)
def test_a_search_that_cannot_be_asked_is_the_askers_error_and_names_no_file(
    words_index: Index, words_directory: Path, text: str, limit: int, reason: str
) -> None:
    with pytest.raises(QueryError, match=reason) as refusal:
        _ = words_index.search(text, limit=limit, offset=0)

    assert str(words_directory) not in str(refusal.value)


def test_the_words_past_the_64th_are_counted_as_not_searched(words_index: Index) -> None:
    others = ' '.join(f'word{n}' for n in range(63))

    assert _everything(words_index, f'{others} alpha') == Found(total=3, hits=_everything(words_index, 'alpha').hits)
    assert _everything(words_index, f'{others} word63 alpha beta') == Found(total=0, hits=(), words_not_searched=2)


@pytest.mark.parametrize(
    ('text', 'codes'),
    [('gamma delta', ['C1', 'C2', 'C3']), ('eta beta', ['C4']), ('zeta gamma', [])],
    ids=['in several names', 'one concept has them apart', 'only apart'],
)
def test_with_all_only_a_concept_with_every_word_in_one_name_is_found(
    words_index: Index, text: str, codes: list[str]
) -> None:
    """Given a concept that has one word in one name and the other in another, when all words are asked, then it is not
    among those found, though it is among those with any of them."""
    found = words_index.search(text, limit=EVERY, offset=0, match='all')

    assert (sorted(_codes(found)), found.total) == (codes, len(codes))
    assert found.total < _everything(words_index, text).total


def test_with_all_a_sign_separates_the_words_and_the_hit_names_the_name_that_holds_them(tmp_path: Path) -> None:
    names = {'C1': ('Interleukin', 'IL-2 Receptor'), 'C2': ('Two',), 'C3': ('IL', 'Factor 2')}
    state_dir = _state(tmp_path / 'release', names)
    _ = build(state_dir, tmp_path / 'index')
    index = _opened(tmp_path / 'index', _loaded(state_dir))

    found = index.search('IL-2', limit=EVERY, offset=0, match='all')

    assert [(hit.code, hit.kind) for hit in found.hits] == [('C1', 'P90')]


def test_with_all_a_text_of_more_than_64_words_is_not_searched_and_says_how_many_are_too_many(
    words_index: Index,
) -> None:
    text = ' '.join(['alpha'] * 66)

    found = words_index.search(text, limit=EVERY, offset=0, match='all')

    assert (found.total, found.hits, found.words_not_searched) == (0, (), 2)
    assert words_index.search(' '.join(['alpha'] * 64), limit=EVERY, offset=0, match='all').total > 0


def test_the_ranking_says_which_way_the_words_must_match(words_index: Index) -> None:
    assert 'any word' in words_index.ranking_of('any')
    assert words_index.ranking_of('any') == words_index.ranking
    assert 'all words in one name' in words_index.ranking_of('all')
    assert 'any word' not in words_index.ranking_of('all')


def test_a_search_takes_a_text_a_page_and_filters_and_no_way_to_ask_for_meaning() -> None:
    assert list(inspect.signature(Index.search).parameters) == ['self', 'text', 'limit', 'offset', 'filters', 'match']


def _removed(path: Path, _: Path) -> None:
    path.unlink()


def _rebuilt(path: Path, state_dir: Path) -> None:
    """The same state built again, moved over the file: the same name and content, another build."""
    _ = build(state_dir, path.parent / 'again').replace(path)


def _overwritten(path: Path, state_dir: Path) -> None:
    """The index of another build, moved over the file."""
    other = _other_build(path.parent / 'other-release')
    assert other != state_dir
    _ = build(other, path.parent / 'other').replace(path)


@pytest.mark.parametrize('change', [_removed, _rebuilt, _overwritten], ids=['removed', 'rebuilt', 'other content'])
def test_a_search_after_the_file_was_replaced_or_removed_is_refused(
    words_state: Path, tmp_path: Path, change: Callable[[Path, Path], None]
) -> None:
    path = build(words_state, tmp_path)
    index = _opened(tmp_path, _loaded(words_state))
    assert _everything(index, 'alpha').total == 3

    change(path, words_state)

    with pytest.raises(SearchError) as refusal:
        _ = _everything(index, 'alpha')

    assert path.name in str(refusal.value)


def test_searches_from_several_threads_at_once_answer_as_they_do_alone(words_index: Index) -> None:
    texts = ['alpha', 'beta', 'gamma', 'delta eta', 'alpha beta', 'zeta', 'omega', 'theta']
    alone = {text: _everything(words_index, text) for text in texts}
    assert len({tuple(_codes(found)) for found in alone.values()}) > 5
    together = threading.Barrier(len(texts), timeout=30)

    def ask(text: str) -> list[Found]:
        _ = together.wait()
        return [_everything(words_index, text) for _ in range(25)]

    with ThreadPoolExecutor(max_workers=len(texts)) as threads:
        answers = dict(zip(texts, threads.map(ask, texts, timeout=60), strict=True))

    assert answers == {text: [alone[text]] * 25 for text in texts}
