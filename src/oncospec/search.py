"""Finding a concept by the words of its names (A8): one index file of `terminology-semantic-index` for each state.

The package builds, checks, narrows and searches; here is only which names and attributes go in, which file belongs to
which state, and that a file is served in the way of the package's docs/operations.md: a published copy with its digest
beside it, checked at the start, and every search bound to its build. The digest finds a file that was damaged or mixed
up, not one that somebody changed on purpose together with its digest. The package publishes and checks a file itself
from 1.1.0 on; the lines for that then go.

The package builds no index for words alone yet, so the build is of its kind `sample` with vectors of its own stand-in
for a model. They are never searched: a search here is always by words.
"""

from contextlib import closing
from dataclasses import dataclass
from dataclasses import replace
import hashlib
from importlib.metadata import version
from itertools import groupby
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import TYPE_CHECKING
from typing import Final
from typing import Literal
from typing import cast
from typing import final

from terminology_semantic_index.catalog import Pin
from terminology_semantic_index.embeddings import HashingEmbeddingProvider
from terminology_semantic_index.engine import SemanticIndex
from terminology_semantic_index.errors import IndexQueryError
from terminology_semantic_index.errors import SemanticIndexError
from terminology_semantic_index.fusion import Ranking
from terminology_semantic_index.ingest import SourceRecord
from terminology_semantic_index.ingest import SourceRelease
from terminology_semantic_index.profile import Profile
from terminology_semantic_index.profile import TextKind
from terminology_semantic_index.profile import TextPolicy
from terminology_semantic_index.searching import MAX_QUERY_WORDS
from terminology_semantic_index.sqlite_store import SqliteStore
from terminology_semantic_index.store import Filter
from terminology_semantic_index.words import find_words

from oncospec import store
from oncospec.stages import stage
from oncospec.states import BuildError
from oncospec.states import check_outside_states

if TYPE_CHECKING:
    from collections.abc import Iterable
    from collections.abc import Iterator
    from collections.abc import Mapping

_PACKAGE: Final = 'terminology-semantic-index'
_KINDS: Final = (TextKind(name='P108', exact=True), TextKind(name='P90', exact=True))
"""The preferred name before the synonyms: the kind that a hit names where a text stands as both."""
ATTRIBUTES: Final = ('stage', 'status', 'property', 'valueSet')
"""What a search can be narrowed by (#203), under the names of the route's filters."""
RANKING: Final = Ranking(preferred_name_first=True)
"""Of the concepts with a name equal to the text, those whose preferred name it is come first; the package's default
orders them by code alone, which puts "Aspirin Given for Kawasaki Disease" before Aspirin."""
LONGEST_VALUE: Final = 200
"""The most characters of a property's value that can be asked for: longer ones, mostly definitions, are left out."""
_KEPT: Final = (
    'an index is never written over. Where no build of it is running and only one of the .sqlite3 file and its .sha256 '
    'is there, a build was cut off: remove that one'
)


class SearchError(Exception):
    """An index cannot be built, opened or searched; the message names the file or directory and the reason."""


class QueryError(Exception):
    """A search that cannot be answered as it is asked; the message names no file."""


type WordMatch = Literal['any', 'all']
"""Which words of a text a concept has to have in its names: at least one of them in any, or all of them in one."""
_WAYS: Final[dict[WordMatch, str]] = {'any': 'any word', 'all': 'all words in one name'}


type Filters = Mapping[str, tuple[str, ...]]
"""For each filter that is asked, its values: a concept passes with any one of them, and must pass every filter."""


@dataclass(frozen=True)
class Match:
    """A concept found, and the kind of its name that matched best: P108 (preferred name) or P90 (synonym)."""

    code: str
    kind: str


@dataclass(frozen=True)
class Found:
    """A page of the concepts whose names have the words of a text, as the search's `match` asks, best first; `total`
    counts all. The package searches the first 64 words of a text; `words_not_searched` counts the others."""

    total: int
    hits: tuple[Match, ...]
    words_not_searched: int = 0


@final
class Index:
    """The index file of one loaded state."""

    def __init__(self, path: Path) -> None:
        self.path: Final = path
        self._index: Final = SemanticIndex(SqliteStore(path), ranking=RANKING)
        self._manifest: Final = self._index.verify_active().manifest
        self.build_id: Final = self._manifest.build_id
        self.ranking: Final = self.ranking_of('any')

    def ranking_of(self, match: WordMatch) -> str:
        """What finds and orders the concepts of a search by `match`, in words."""
        way = f'{_PACKAGE} {version(_PACKAGE)}, {_WAYS[match]}, preferred name first'
        return f'{way}, {self._index.store.ranking}, {self._manifest.words}'

    def holds(self, source: str, release: str, digest: str) -> bool:
        """Whether the index was made from the names of this very state."""
        releases = [(one.source, one.version) for one in self._manifest.releases]
        return releases == [(source, release)] and self._manifest.profile == _profile(source, digest)

    def lacks_the_filters(self, source: str, digest: str) -> bool:
        """Whether the index was made from this state's names alone, as before a search could be narrowed."""
        return self._manifest.profile == replace(_profile(source, digest), attributes=())

    def search(
        self, text: str, *, limit: int, offset: int, filters: Filters | None = None, match: WordMatch = 'any'
    ) -> Found:
        """The concepts with any of the words of `text` in their names, or with all of them in one name, that pass
        `filters`. SearchError where the file is not the one that was opened, QueryError where the text or the page is
        none that can be searched."""
        if match == 'all':  # the package refuses such a text without saying how many words are too many
            words, too_long = find_words(text)
            if left_out := max(0, len(words) - MAX_QUERY_WORDS) + too_long:
                return Found(0, (), left_out)
        try:
            page = self._index.search_page(
                text,
                mode='lexical',
                limit=limit,
                offset=offset,
                condition=Filter(any_of=filters or {}),
                pin=Pin(build_id=self.build_id),
                word_match=match,
            )
        except IndexQueryError as error:
            raise QueryError(str(error)) from error
        except SemanticIndexError as error:
            raise SearchError(f'{self.path}: {error}') from error
        hits = tuple(Match(hit.record.key, hit.matched_on) for hit in page.hits)
        return Found(page.total, hits, page.words_not_searched)


def build(state_dir: Path, directory: Path) -> Path:
    """Write the index of the names in the built state `state_dir`, and of what a search is narrowed by, into
    `directory`, with its SHA-256 beside it."""
    try:
        state, names = store.built(state_dir, 'names.jsonl')
        path = _path(directory, state)
        check_outside_states(path)
        for name in (path, _digest_file(path)):
            if _is_there(name):
                raise SearchError(f'{name} is there already: {_KEPT}')
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory, prefix='.index-') as made:
            _, concepts = store.built(state_dir, 'concepts.jsonl')
            _, associations = store.built(state_dir, 'associations.jsonl')
            records = _records(state, names, concepts, value_sets_by_concept(associations))
            _publish(_built(Path(made) / 'build.sqlite3', state, records), Path(made) / 'copy.sqlite3', path)
    except (BuildError, store.StoreError) as error:  # each names the state
        raise SearchError(str(error)) from error
    except (SemanticIndexError, sqlite3.Error) as error:
        raise SearchError(f'{state_dir}: {error}') from error
    return path


def opened(path: Path) -> Index:
    """The index file at `path`; SearchError where it cannot be read."""
    try:
        return Index(path)
    except (SemanticIndexError, OSError) as error:
        raise SearchError(f'{path}: {error}') from error


def open_index(directory: Path, state: store.Loaded) -> Index | None:
    """The index of a loaded state, or None where `directory` holds no file for it. SearchError where the file is
    damaged or holds another state, or cannot be read."""
    path = _path(directory, store.Built(state.state.source, state.state.version, state.manifest_sha256))
    try:
        if not _is_there(path) and not _is_there(_digest_file(path)):
            return None
        if _digest_file(path).read_text(encoding='ascii').split()[0] != _sha256(path):
            raise SearchError(f'{path} is not the file that was written: its SHA-256 is another one')
        index = opened(path)
    except (OSError, ValueError, IndexError) as error:
        raise SearchError(f'{path}: {error}') from error
    _require_fit(index, state)
    return index


def _require_fit(index: Index, state: store.Loaded) -> None:
    """SearchError unless the index holds this state, with what a search is narrowed by."""
    if index.lacks_the_filters(state.state.source, state.manifest_sha256):
        reason = 'was made without the filters of a search: remove it and its .sha256, and make it again'
        raise SearchError(f'{index.path} {reason}')
    if not index.holds(state.state.source, state.state.version, state.manifest_sha256):
        raise SearchError(f'{index.path} holds the names of another state than its own name says')


def _path(directory: Path, state: store.Built) -> Path:
    return directory / f'{state.source}@{state.version}-{state.manifest_sha256[:16]}.sqlite3'


def _is_there(path: Path) -> bool:
    """Path.exists() would say no where the folder may not be read."""
    try:
        _ = path.stat()
    except FileNotFoundError:
        return False
    return True


def _digest_file(path: Path) -> Path:
    return path.with_name(f'{path.name}.sha256')


def _sha256(path: Path) -> str:
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def _profile(source: str, digest: str) -> Profile:
    policies = {source: TextPolicy(name='names', digest=digest)}
    return Profile(kinds=_KINDS, policies=policies, attributes=ATTRIBUTES)


def _built(path: Path, state: store.Built, records: Iterable[SourceRecord]) -> Path:
    index = SemanticIndex(SqliteStore(path), HashingEmbeddingProvider(2))
    release = SourceRelease(state.source, state.version)
    profile = _profile(state.source, state.manifest_sha256)
    manifest = index.build(records, [release], profile, kind='sample')
    _ = index.activate(manifest.build_id)
    return path


def value_sets_by_concept(associations: Iterable[dict[str, object]]) -> dict[str, list[str]]:
    """The value sets of each concept that is in one: the targets of its A8 associations."""
    found: dict[str, list[str]] = {}
    for row in associations:
        if row['association'] == 'A8':
            found.setdefault(cast('str', row['code']), []).append(cast('str', row['target']))
    return found


def _records(
    state: store.Built,
    names: Iterable[dict[str, object]],
    concepts: Iterator[dict[str, object]],
    value_sets: dict[str, list[str]],
) -> Iterator[SourceRecord]:
    """One record for each concept with a name. Its rows stand together in `names`, and both files are in one order, so
    neither is held in memory."""
    for code, rows in groupby(names, key=lambda row: cast('str', row['code'])):
        for concept in concepts:
            if concept['code'] == code:
                break
        else:
            reason = f'names.jsonl names {code}, which concepts.jsonl does not hold at its place'
            raise store.StoreError(f'{state.source}@{state.version}: {reason}')
        texts = tuple((cast('str', row['kind']), cast('str', row['text'])) for row in rows)
        yield SourceRecord(code, texts, attributes=attributes_of(concept, value_sets.get(code, [])))
    for _ in concepts:  # a file is held to its SHA-256 at its end
        pass


def attributes_of(concept: dict[str, object], value_sets: list[str]) -> dict[str, tuple[str, ...]]:
    """What the filters read of a concept. A filter keeps the concepts with a value asked, so `*` stands here too, for
    being in any value set."""
    stated = [(one['code'], one['value']) for one in cast('list[dict[str, str]]', concept['annotations'])]
    listed = [(code, value) for code, value in stated if code.startswith('P')]  # all that the filter's form can name
    properties = [code for code, _ in listed]
    properties += [f'{code}:{value}' for code, value in listed if len(value) <= LONGEST_VALUE]
    return {
        'stage': (stage(stated),),
        'status': tuple(dict.fromkeys(value for code, value in stated if code == 'P310')),
        'property': tuple(dict.fromkeys(properties)),
        'valueSet': tuple(dict.fromkeys([*value_sets, '*'])) if value_sets else (),
    }


def _publish(made: Path, copy: Path, path: Path) -> None:
    """A copy of `made` that can be served from where nothing may be written, and its digest, under names nobody has."""
    with closing(sqlite3.connect(made)) as connection:
        _ = connection.execute('vacuum into ?', (str(copy),))
    _ = Index(copy)
    digest = _digest_file(copy)
    _ = digest.write_text(f'{_sha256(copy)}  {path.name}\n', encoding='ascii')
    try:
        _name({digest: _digest_file(path), copy: path})
    except FileExistsError as error:
        raise SearchError(f'{cast("object", error.filename2)} is there already: {_KEPT}') from error


def _name(names: dict[Path, Path]) -> None:
    """Give each file its name, or none of them where anything stops this."""
    try:
        for file, name in names.items():
            os.link(file, name)
    except BaseException:
        for file, name in names.items():
            if _is_there(name) and name.samefile(file):  # another build's stays
                name.unlink()
        raise
