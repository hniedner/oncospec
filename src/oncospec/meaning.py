"""Finding a concept by the meaning of a text and by its words together (S1): one index of `terminology-semantic-index`
in PostgreSQL for each loaded terminology state, in a schema of its own beside the state's.

The package builds, checks, compares and ranks; here is only which texts go in, which schema belongs to which state, and
that an index is served only with the model that made it. Every vector is compared, so the answers are exact and the
same question gives the same pages.
"""

from collections.abc import Callable  # noqa: TC003
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.metadata import version
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from typing import final

import asyncpg
from terminology_semantic_index.catalog import Pin
from terminology_semantic_index.engine import SemanticIndex
from terminology_semantic_index.errors import IndexCompatibilityError
from terminology_semantic_index.errors import IndexCursorError
from terminology_semantic_index.errors import IndexQueryError
from terminology_semantic_index.errors import IndexStorageError
from terminology_semantic_index.errors import NoActiveIndexError
from terminology_semantic_index.errors import SemanticIndexError
from terminology_semantic_index.ingest import SourceRecord
from terminology_semantic_index.ingest import SourceRelease
from terminology_semantic_index.postgres_store import PostgresStore
from terminology_semantic_index.profile import Profile
from terminology_semantic_index.profile import TextKind
from terminology_semantic_index.profile import TextPolicy
from terminology_semantic_index.searching import MAX_QUERY_WORDS
from terminology_semantic_index.words import is_blank
from terminology_semantic_index.words import split_words

from oncospec import store
from oncospec.search import QueryError
from oncospec.search import SearchError

if TYPE_CHECKING:
    from collections.abc import Generator
    from collections.abc import Iterable
    from collections.abc import Iterator
    from pathlib import Path

    from asyncpg.pool import PoolConnectionProxy
    from terminology_semantic_index.catalog import Manifest
    from terminology_semantic_index.embeddings import EmbeddingProvider
    from terminology_semantic_index.postgres_connection import Connect
    from terminology_semantic_index.results import Readiness

    from oncospec.connections import Connections

_PACKAGE: Final = 'terminology-semantic-index'
type Stated = list[tuple[str, str]]
"""What NCIt states of a concept: the code of each property and its value, in the order of the release."""


@dataclass(frozen=True)
class Recipe:
    """Which texts of a concept go into the index, and how they are cut. An index records the `name` and the `kinds` and
    is served only by the same recipe, so whoever changes what `texts` gives, changes the number in the name too: then
    an index is made anew and never mixed. What the model reads of a long text is the model's (`oncospec.model`)."""

    name: str
    kinds: tuple[TextKind, ...]
    texts: Callable[[Stated], Stated]


def _each_alone(*kinds: str) -> Callable[[Stated], Stated]:
    """Every value of these properties as a text of its own, whole."""
    return lambda stated: [(kind, text) for kind, text in stated if kind in kinds]


RECIPE: Final = Recipe(
    name='names and definitions, version 1',
    kinds=(
        TextKind(name='P108', exact=True),
        TextKind(name='P90', exact=True),
        TextKind(name='P97'),
        TextKind(name='P325'),
    ),
    texts=_each_alone('P108', 'P90', 'P97', 'P325'),
)
"""The preferred name, the synonyms, and the definitions by NCI and by others. A text that stands as several of them
counts as the first."""
_ATTRIBUTES: Final = ('status', 'valueSet')
"""What a later filter will ask for, kept from the start, so that it needs no new index: a concept's statuses (`P310`)
and the value sets that list it (its `A8` associations)."""
_LOCK: Final = 0x6D65616E
"""The advisory locks of those who make an index, one for each schema."""
OFFERED: Final = 100
"""The most concepts a search offers: every concept is near to every text in some degree, so there is no last one."""


class UnfitError(SearchError):
    """The release's index is no fault and no use here: it was never finished, or it was made by another model, by
    another recipe, or of another build of the release. It has to be made again."""


@dataclass(frozen=True)
class Near:
    """A concept found: the property and the text that matched best."""

    code: str
    kind: str
    text: str


@dataclass(frozen=True)
class Nearest:
    """A page of the nearest concepts, best first; `offered` counts all that can be asked for."""

    offered: int
    hits: tuple[Near, ...]


@final
class MeaningIndex:
    """The index by meaning of the loaded state `state`, in `tables`. SearchError where it is damaged or
    cannot be read, UnfitError where it has to be made again."""

    def __init__(
        self, state: store.Loaded, model: EmbeddingProvider, tables: PostgresStore, recipe: Recipe = RECIPE
    ) -> None:
        self.state: Final = state.state
        self.texts: Final = recipe.name
        self._recipe: Final = recipe
        self._index: Final = SemanticIndex(tables, model)
        manifest = self._checked(state)
        self.build_id: Final = manifest.build_id
        self.model: Final = {'name': model.model, 'revision': model.revision or ''}
        self.ranking: Final = (
            f'{_PACKAGE} {version(_PACKAGE)}, words and meaning, {self._index.store.ranking}, {manifest.words}'
        )

    def _checked(self, state: store.Loaded) -> Manifest:
        named = _named(self.state)
        ready = self._ready(named)
        if 'hybrid' not in ready.modes:
            raise SearchError(
                f'{named} cannot be read: the reader does not find the type vector of pgvector in the schema public'
            )
        if ready.manifest.profile != _profile(self.state.source, state.manifest_sha256, self._recipe):
            raise UnfitError(
                f'{named} holds the texts of another build of that release, or not {self.texts}: make it again'
            )
        return ready.manifest

    def _ready(self, named: str) -> Readiness:
        try:
            return self._index.verify_active()
        except NoActiveIndexError as error:
            raise UnfitError(f'{named} is not finished') from error
        except IndexCompatibilityError as error:
            raise UnfitError(f'{named} was made by another model: make it again ({error})') from error
        except SemanticIndexError as error:
            reason = f'{named}: {error}. If it is damaged, make it again; where that is refused too, README has the way'
            raise SearchError(reason) from error

    def search(self, text: str, *, limit: int, offset: int) -> Nearest:
        """The concepts nearest to `text`. SearchError where the index gives no answer, QueryError where the text is
        none that can be searched."""
        try:
            page = self._index.search_page(
                text,
                limit=min(limit, OFFERED - offset),
                offset=offset,
                pin=Pin(build_id=self.build_id),
                include_matched_text=True,
            )
        except IndexQueryError as error:
            raise QueryError(str(error)) from error
        except IndexCursorError as error:
            raise SearchError(f'{_named(self.state)} was made again: start the service again') from error
        except SemanticIndexError as error:
            raise SearchError(f'{self.state.source}@{self.state.version}: {error}') from error
        hits = tuple(Near(hit.record.key, hit.matched_on, cast('str', hit.matched_text)) for hit in page.hits)
        return Nearest(min(page.total, OFFERED), hits)

    def holds_a_word(self, concept: dict[str, object], text: str) -> bool:
        """Whether a word of `text` stands in any of the concept's texts, by the package's rule for words. Its own score
        for the words does not say that: it is 0 for the weakest match of all, and that of one text alone."""
        asked = set(split_words(text))
        return any(not asked.isdisjoint(split_words(held)) for _, held in self._recipe.texts(_stated(concept)))


def require_searchable(text: str) -> None:
    """QueryError where the package would leave out words of `text`, or has nothing to compare."""
    if is_blank(text):
        raise QueryError('it shows no character')
    if len(split_words(text)) > MAX_QUERY_WORDS:
        raise QueryError(f'it holds more than {MAX_QUERY_WORDS} words')


def tables_of(state: store.State, connect: Connect, role: str) -> PostgresStore:
    """Where the index by meaning of a loaded state is kept, used with the rights of `role` over what `connect` lends.
    The time limit of a statement is a setting of those connections."""
    return PostgresStore(connect, _schema(state), role=role)


async def has_index(connection: PoolConnectionProxy, state: store.State) -> bool:
    """Whether an index by meaning was begun for the loaded state."""
    return cast('bool', await connection.fetchval('select to_regnamespace($1) is not null', _schema(state)))


async def prepared(connection: asyncpg.Connection, state_dir: Path) -> store.Loaded:
    """The loaded state that was built in `state_dir`, once the database has pgvector; else SearchError."""
    wanted, _ = store.built(state_dir, 'concepts.jsonl')
    loaded = [entry for entry in await store.loaded(connection) if entry.manifest_sha256 == wanted.manifest_sha256]
    if not loaded:
        named = f'{wanted.source}@{wanted.version}'
        raise SearchError(f'{state_dir}: {named} is not loaded, or was loaded from another build')
    try:
        # `public`, or it would land in the loader's own schema, which the reader does not look into.
        _ = await connection.execute('create extension if not exists vector schema public')
    except (asyncpg.FeatureNotSupportedError, asyncpg.InsufficientPrivilegeError) as error:
        reason = f'the search by meaning needs pgvector in the database (README): {error}'
        raise SearchError(reason) from error
    return loaded[0]


@contextmanager
def alone(connect: Connections, state: store.State) -> Generator[None]:
    """Keep every other run from making the index of `state` until the block ends, or this process or its connection
    does; SearchError where another one is at it."""
    held = connect()
    try:
        cursor = held.cursor()
        _ = cursor.execute('select pg_try_advisory_lock(%s::int, hashtext(%s))', [_LOCK, _schema(state)])
        if not all(cursor.fetchone() or [False]):
            raise SearchError(f'{_named(state)} is being made by another run of this command')
        held.commit()
        yield
    finally:
        held.fail()  # closed for good, which frees the lock
        held.close()


def build(  # noqa: PLR0913, PLR0917 - the state's folder and its place, the two that can be exchanged, and the report
    state_dir: Path,
    state: store.Loaded,
    model: EmbeddingProvider,
    tables: PostgresStore,
    tell: Callable[[int], None],
    recipe: Recipe = RECIPE,
) -> None:
    """Make the index of the state built in `state_dir` and loaded as `state`, in place of one it has. `tell` gets the
    number of concepts done so far. The index before is kept, since a service that runs goes on
    with it; the one before that goes. What a killed run left unfinished goes too, so the caller is `alone`."""

    def told(event: str, details: dict[str, object]) -> None:
        if event == 'index_embedding_progress':
            tell(cast('int', details['records']))

    source = state.state.source
    index = SemanticIndex(tables, model, on_event=told)
    try:
        _clear(index)
        _, associations = store.built(state_dir, 'associations.jsonl')
        _, concepts = store.built(state_dir, 'concepts.jsonl')
        manifest = index.build(
            _records(concepts, _value_sets(associations), recipe),
            [SourceRelease(source, state.state.version)],
            _profile(source, state.manifest_sha256, recipe),
            kind='sample',
        )
        _ = index.activate(manifest.build_id)
    except (store.StoreError, SemanticIndexError) as error:
        raise SearchError(f'{state_dir}: {error}') from error


def _clear(index: SemanticIndex) -> None:
    """Remove what a killed run left unfinished."""
    try:
        known = index.list_builds()
    except IndexStorageError as error:
        if error.code != 'no_collection':  # none at all is there before the first one
            raise
        return
    for left in known:
        if left.state == 'building':
            index.discard_build(left.manifest.build_id)


def _named(state: store.State) -> str:
    return f'the index by meaning of {state.source}@{state.version}'


def _schema(state: store.State) -> str:
    return state.schema.replace('state_', 'meaning_')


def _profile(source: str, digest: str, recipe: Recipe) -> Profile:
    policy = TextPolicy(name=recipe.name, digest=digest)
    return Profile(kinds=recipe.kinds, policies={source: policy}, attributes=_ATTRIBUTES)


def _value_sets(associations: Iterable[dict[str, object]]) -> dict[str, list[str]]:
    """The value sets of each concept that is in one."""
    found: dict[str, list[str]] = {}
    for row in associations:
        if row['association'] == 'A8':
            found.setdefault(cast('str', row['code']), []).append(cast('str', row['target']))
    return found


def _stated(concept: dict[str, object]) -> Stated:
    return [(one['code'], one['value']) for one in cast('list[dict[str, str]]', concept['annotations'])]


def _records(
    concepts: Iterable[dict[str, object]], value_sets: dict[str, list[str]], recipe: Recipe
) -> Iterator[SourceRecord]:
    """One record for each concept that has a text by the recipe."""
    for concept in concepts:
        code = cast('str', concept['code'])
        stated = _stated(concept)
        texts = tuple(recipe.texts(stated))
        if texts:
            statuses = tuple(dict.fromkeys(value for kind, value in stated if kind == 'P310'))
            attributes = {'status': statuses, 'valueSet': tuple(dict.fromkeys(value_sets.get(code, ())))}
            yield SourceRecord(code, texts, attributes=attributes)
