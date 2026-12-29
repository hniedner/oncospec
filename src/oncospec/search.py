"""Finding a concept by the words of its names (A8): one index file of `terminology-semantic-index` for each state.

The package builds, checks and searches; here is only which names go in, which file belongs to which state, and that a
file is served as the package's docs/operations.md says: a published copy with its digest beside it, checked at the
start, and every search bound to its build. The package publishes and checks a file itself from 1.1.0 on; the lines for
that then go.

The package builds no index for words alone yet, so the build is of its kind `sample` with vectors of its own stand-in
for a model. They are never searched: a search here is always by words.
"""

from contextlib import closing
from dataclasses import dataclass
import hashlib
from importlib.metadata import version
from itertools import groupby
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from typing import final

from terminology_semantic_index.catalog import Pin
from terminology_semantic_index.embeddings import HashingEmbeddingProvider
from terminology_semantic_index.engine import SemanticIndex
from terminology_semantic_index.errors import SemanticIndexError
from terminology_semantic_index.ingest import SourceRecord
from terminology_semantic_index.ingest import SourceRelease
from terminology_semantic_index.profile import Profile
from terminology_semantic_index.profile import TextKind
from terminology_semantic_index.profile import TextPolicy
from terminology_semantic_index.sqlite_store import SqliteStore

from oncospec import store

if TYPE_CHECKING:
    from collections.abc import Iterable
    from collections.abc import Iterator

_PACKAGE: Final = 'terminology-semantic-index'
_KINDS: Final = (TextKind(name='P108', exact=True), TextKind(name='P90', exact=True))
"""The preferred name before the synonyms: the kind that a hit names where a text stands as both."""


class SearchError(Exception):
    """An index cannot be built, opened or searched; the message names the file or directory and the reason."""


@dataclass(frozen=True)
class Match:
    """A concept found, and the kind of its name that matched best: P108 (preferred name) or P90 (synonym)."""

    code: str
    kind: str


@dataclass(frozen=True)
class Found:
    """A page of the concepts with at least one of the words in one of their names, best first; `total` counts all."""

    total: int
    hits: tuple[Match, ...]


@final
class Index:
    """The index file of one loaded state."""

    def __init__(self, path: Path) -> None:
        self._path: Final = path
        self._index: Final = SemanticIndex(SqliteStore(path))
        self._manifest: Final = self._index.verify_active().manifest
        self.build_id: Final = self._manifest.build_id
        self.ranking: Final = (
            f'{_PACKAGE} {version(_PACKAGE)}, any word, {self._index.store.ranking}, {self._manifest.words}'
        )

    def holds(self, source: str, release: str, digest: str) -> bool:
        """Whether the index was made from the names of this very state."""
        releases = [(one.source, one.version) for one in self._manifest.releases]
        return releases == [(source, release)] and self._manifest.profile == _profile(source, digest)

    def search(self, text: str, *, limit: int, offset: int) -> Found:
        """The concepts with any of the words of `text` in one of their names. SearchError where the file is not the one
        that was opened."""
        try:
            page = self._index.search_page(
                text, mode='lexical', limit=limit, offset=offset, pin=Pin(build_id=self.build_id)
            )
        except SemanticIndexError as error:
            raise SearchError(f'{self._path}: {error}') from error
        return Found(page.total, tuple(Match(hit.record.key, hit.matched_on) for hit in page.hits))


def build(state_dir: Path, directory: Path) -> Path:
    """Write the index of the names in the built state `state_dir` into `directory`, with its SHA-256 beside it."""
    try:
        state, rows = store.built(state_dir, 'names.jsonl')
        path = _path(directory, state)
        if path.exists():
            raise SearchError(f'{path} is there already: an index is never written over')
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory, prefix='.index-') as made:
            _publish(_built(Path(made) / 'build.sqlite3', state, rows), Path(made) / 'copy.sqlite3', path)
    except (store.StoreError, SemanticIndexError, sqlite3.Error) as error:
        raise SearchError(f'{state_dir}: {error}') from error
    return path


def open_index(directory: Path, state: store.Loaded) -> Index | None:
    """The index of a loaded state, or None where `directory` holds no file for it. SearchError where the file is
    damaged or holds another state."""
    path = _path(directory, store.Built(state.state.source, state.state.version, state.manifest_sha256))
    if not path.exists():
        return None
    try:
        if _digest_file(path).read_text(encoding='ascii').split()[0] != _sha256(path):
            raise SearchError(f'{path} is not the file that was written: its SHA-256 is another one')
        index = Index(path)
    except (SemanticIndexError, OSError, ValueError, IndexError) as error:
        raise SearchError(f'{path}: {error}') from error
    if not index.holds(state.state.source, state.state.version, state.manifest_sha256):
        raise SearchError(f'{path} holds the names of another state than its own name says')
    return index


def _path(directory: Path, state: store.Built) -> Path:
    return directory / f'{state.source}@{state.version}-{state.manifest_sha256[:16]}.sqlite3'


def _digest_file(path: Path) -> Path:
    return path.with_name(f'{path.name}.sha256')


def _sha256(path: Path) -> str:
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def _profile(source: str, digest: str) -> Profile:
    return Profile(kinds=_KINDS, policies={source: TextPolicy(name='names', digest=digest)})


def _built(path: Path, state: store.Built, rows: Iterable[dict[str, object]]) -> Path:
    index = SemanticIndex(SqliteStore(path), HashingEmbeddingProvider(2))
    release = SourceRelease(state.source, state.version)
    profile = _profile(state.source, state.manifest_sha256)
    manifest = index.build(_records(rows), [release], profile, kind='sample')
    _ = index.activate(manifest.build_id)
    return path


def _records(rows: Iterable[dict[str, object]]) -> Iterator[SourceRecord]:
    """One record for each concept; its rows stand together in the file."""
    for code, names in groupby(rows, key=lambda row: cast('str', row['code'])):
        yield SourceRecord(code, tuple((cast('str', name['kind']), cast('str', name['text'])) for name in names))


def _publish(made: Path, copy: Path, path: Path) -> None:
    """A copy of `made` that can be served from where nothing may be written, under a name nobody has: the digest's file
    is made first, so that of two builds at once one is refused."""
    with closing(sqlite3.connect(made)) as connection:
        _ = connection.execute('vacuum into ?', (str(copy),))
    try:
        with _digest_file(path).open('x', encoding='ascii') as digest:
            _ = digest.write(f'{_sha256(copy)}  {path.name}\n')
    except FileExistsError as error:
        raise SearchError(f'{path} is there already or being written: an index is never written over') from error
    try:
        os.link(copy, path)
    except BaseException:
        _digest_file(path).unlink()
        raise
