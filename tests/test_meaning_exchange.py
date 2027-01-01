"""Behaviour of `oncospec.meaning` when the model or the choice of the texts is exchanged (S1, #42): either gives a new
index, two are never mixed, and the way back is open."""

import os
from typing import TYPE_CHECKING
from typing import Final

import pytest
from terminology_semantic_index.embeddings import HashingEmbeddingProvider
from terminology_semantic_index.engine import SemanticIndex
from terminology_semantic_index.profile import TextKind

from oncospec import meaning
from oncospec.connections import Connections
from oncospec.search import SearchError
from tests.meaning_support import WordModel
from tests.meaning_support import main_release
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from terminology_semantic_index.postgres_store import PostgresStore

    from oncospec.store import Loaded
    from tests.service_support import Reader
    from tests.store_support import Database


def _joined(stated: meaning.Stated) -> meaning.Stated:
    """All names of a concept, if it has any, as one text, cut after 60 letters."""
    names = [text for kind, text in stated if kind in {'P108', 'P90'}]
    return [('P108', '; '.join(names)[:60])] if names else []


JOINED: Final = meaning.Recipe('all names as one text of 60 letters, version 1', (TextKind(name='P108'),), _joined)


@pytest.fixture(name='release')
def _release(tmp_path: Path) -> Path:
    return main_release(tmp_path / 'main')


@pytest.fixture(name='loaded')
def _loaded(database: Database, reader: Reader, release: Path) -> Loaded:
    del reader
    _ = load_current(database, release)
    return database.run(lambda connection: meaning.prepared(connection, release))


@pytest.fixture(name='tables')
def _tables(loaded: Loaded) -> Iterator[PostgresStore]:
    user = os.environ['PGUSER']
    connections = Connections(user, os.environ.get('PGPASSWORD'), {})
    yield meaning.tables_of(loaded.state, connections, user)
    connections.close()


def _answer(index: meaning.MeaningIndex) -> meaning.Nearest:
    return index.search('pole', limit=20, offset=0)


def test_another_model_and_another_choice_of_texts_come_in_and_go_out_again(
    release: Path, loaded: Loaded, tables: PostgresStore
) -> None:
    """Given an index with vectors of 13 numbers over each name and definition, when one is made with another model, of
    5 numbers, over the names joined, then it is served with exactly those two and refused with either alone; and when
    it is withdrawn, the first index answers as it did before."""
    first, other = WordModel(), HashingEmbeddingProvider(5)
    meaning.build(release, loaded, first, tables, lambda _done: None)
    before = meaning.MeaningIndex(loaded, first, tables)
    answer = _answer(before)

    meaning.build(release, loaded, other, tables, lambda _done: None, JOINED)
    second = meaning.MeaningIndex(loaded, other, tables, JOINED)
    joined = _answer(second).hits

    assert (second.model['name'], second.texts) == ('hashing-5', JOINED.name)
    assert {hit.kind for hit in joined} == {'P108'}
    assert any('; ' in hit.text for hit in joined)
    assert answer.hits
    assert _answer(before) == answer  # a service that runs on goes on with the first index
    with pytest.raises(SearchError, match='words'):
        _ = meaning.MeaningIndex(loaded, first, tables, JOINED)
    with pytest.raises(
        SearchError, match='of other texts than names and definitions, version 1, or without the filters: make it again'
    ):
        _ = meaning.MeaningIndex(loaded, other, tables)

    _ = SemanticIndex(tables, other).rollback(second.build_id)

    again = meaning.MeaningIndex(loaded, first, tables)
    assert (again.build_id, again.texts) == (before.build_id, meaning.RECIPE.name)
    assert _answer(again) == answer
    with pytest.raises(SearchError):
        _ = meaning.MeaningIndex(loaded, other, tables, JOINED)
