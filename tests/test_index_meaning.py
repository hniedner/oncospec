# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON)
"""Behaviour of `oncospec index-meaning` and `oncospec serve --meaning` (S1, #42): what the command makes of a loaded
state, what it refuses, what a stopped build leaves, which indexes do not fit, and with which ones
the service does not start.

The commands run through `oncospec.cli.main`. The model is the tests' own (tests/meaning_support.py), put in the place
of `oncospec.model.Model`, whose files are not in this repository; `serve` is run up to the start of uvicorn, which is
replaced, and the app it would have served is asked.
"""

from contextlib import AbstractContextManager
from contextlib import contextmanager
from contextlib import nullcontext
import json
import signal
import sys
from typing import TYPE_CHECKING
from typing import Final

import asyncpg
from fastapi.testclient import TestClient
import pytest
import schemathesis
from terminology_semantic_index.collection import Collection
import uvicorn

from oncospec import cli
from oncospec.cli import main
from oncospec.service import create_app
from tests.meaning_support import NEAREST_STEPS
from tests.meaning_support import WordModel
from tests.meaning_support import build_release
from tests.meaning_support import main_release
from tests.meaning_support import make_index_without_filter_attributes
from tests.meaning_support import meaning_schemas
from tests.meaning_support import semantic
from tests.ncit_support import DEPRECATED
from tests.ncit_support import association
from tests.ncit_support import klass
from tests.ncit_support import link
from tests.service_support import CONTRACT
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import cursor_of
from tests.service_support import sql
from tests.store_support import FIXTURE_VERSION
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Generator
    from collections.abc import Iterable
    from collections.abc import Sequence
    from pathlib import Path

    from starlette.types import ASGIApp

    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

URL: Final = semantic('pole')


@pytest.fixture(scope='module')
def release(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return main_release(tmp_path_factory.mktemp('meaning') / 'main')


@pytest.fixture
def loaded_release(database: Database, reader: Reader, release: Path) -> State:
    del reader
    return load_current(database, release)


@contextmanager
def the_model(model: WordModel) -> Generator[list[Path]]:
    """`model` in the place of the model read from files, until the block ends: the folders it was asked for."""
    asked: list[Path] = []

    def read(directory: Path, *, cores: int = 1) -> WordModel:
        assert cores >= 1
        asked.append(directory)
        return model

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr('oncospec.model.Model', read)
        yield asked


@pytest.fixture(autouse=True)
def the_signals() -> Generator[None]:
    """A stopped build leaves its signals blocked in the calling thread; the test's are restored."""
    before = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    yield
    _ = signal.pthread_sigmask(signal.SIG_SETMASK, before)


def index_command(state_dir: Path, folder: Path, model: WordModel | None = None) -> int:
    with the_model(model or WordModel()):
        return main(['index-meaning', str(state_dir), str(folder)])


def served(monkeypatch: pytest.MonkeyPatch, model: WordModel, folder: Path) -> tuple[int, list[ASGIApp]]:
    """`oncospec serve --meaning` up to uvicorn: its exit status and the app it would have served."""
    apps: list[ASGIApp] = []

    def run(app: ASGIApp, **_options: object) -> None:
        apps.append(app)

    monkeypatch.setattr(uvicorn, 'run', run)
    with the_model(model):
        return main(['serve', '--meaning', str(folder)]), apps


# --- the command ---


def test_index_meaning_makes_the_index_that_serve_then_searches(
    loaded_release: State, release: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a loaded state, when `index-meaning` is run on its folder and then `serve --meaning`, then both succeed and
    the service answers a search from the index."""
    del loaded_release
    assert index_command(release, tmp_path) == 0

    status, [app] = served(monkeypatch, WordModel(), tmp_path)

    assert status == 0
    with TestClient(app, follow_redirects=False) as running:
        body = answered(running, URL)
    assert [hit['code'] for hit in body['hits']] == NEAREST_STEPS[:20]


def test_the_index_keeps_what_the_filters_read_of_each_concept(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a retired concept that a value set lists, with a property value of 200 characters and one of 201, a concept
    only marked deprecated and one with nothing of the kind, when the index is made, then each record holds the stage,
    the statuses, the property codes with each `CODE:value` of at most 200 characters, and the value sets with `*`."""
    del reader
    short, long = 'd' * 200, 'e' * 201
    properties = f'<P363>Malignant</P363><P363>{short}</P363><P364>{long}</P364>'
    body = (
        klass('C1', '<P108>set</P108>')
        + klass('C2', '<P108>eye</P108>', '<P310>Retired_Concept</P310>', properties, link('A8', 'C1'))
        + klass('C3', '<P108>ear</P108>', DEPRECATED)
    )
    declared = association('P364', 'Long_Value')
    built = build_release(tmp_path / 'sets', declared + body, FIXTURE_VERSION)
    _ = load_current(database, built)
    assert index_command(built, tmp_path) == 0

    query = f'select attributes from {_records(database)} where key = $1'  # noqa: S608
    kept: dict[str, dict[str, list[str]]] = {}
    for code in ('C1', 'C2', 'C3'):
        stored = json.loads(database.run(lambda connection, code=code: connection.fetchval(query, code)))
        kept[code] = {name: sorted(values) for name, values in stored.items() if values}

    assert kept['C2'] == {
        'stage': ['retired'],
        'status': ['Retired_Concept'],
        'property': sorted(
            [
                *('P108', 'P108:eye', 'P310', 'P310:Retired_Concept'),
                *('P363', 'P363:Malignant', f'P363:{short}', 'P364'),
            ]
        ),
        'valueSet': ['*', 'C1'],
    }
    assert kept['C1'] == {'stage': ['active'], 'property': ['P108', 'P108:set']}
    assert kept['C3']['stage'] == ['retired']


@pytest.mark.parametrize('other', ['never loaded', 'another build'])
def test_index_meaning_refuses_a_folder_that_is_not_what_is_loaded(  # noqa: PLR0913, PLR0917 - fixtures
    database: Database,
    reader: Reader,
    release: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    other: str,
) -> None:
    """Given a folder whose state is not loaded, or was built anew since, when `index-meaning` is run on it, then it
    ends with 1, says so, and makes nothing."""
    del reader
    if other == 'another build':
        _ = load_current(database, release)
    folder = build_release(tmp_path / 'other', klass('C1', '<P108>neoplasm</P108>'), FIXTURE_VERSION)

    status = index_command(folder, tmp_path)

    assert status == 1
    assert 'is not loaded, or was loaded from another build' in capsys.readouterr().err
    assert meaning_schemas(database) == []


def test_index_meaning_says_that_the_server_has_no_pgvector(
    loaded_release: State,
    release: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Given a server without the extension (its refusal of `create extension` is put in its place), when
    `index-meaning` is run, then it ends with 1 and names pgvector."""
    del loaded_release
    execute = asyncpg.Connection.execute

    async def refused(connection: asyncpg.Connection, query: str, *args: object) -> str:
        if query.startswith('create extension'):
            raise asyncpg.FeatureNotSupportedError('extension "vector" is not available')
        return await execute(connection, query, *args)

    monkeypatch.setattr(asyncpg.Connection, 'execute', refused)

    assert index_command(release, tmp_path) == 1
    assert 'pgvector' in capsys.readouterr().err


def test_index_meaning_without_the_right_to_add_pgvector_ends_with_the_reason(  # noqa: PLR0913, PLR0917 - fixtures
    database: Database,
    loaded_release: State,
    release: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Given a loader that may read the catalogue and not create the extension `vector` (no trusted one), when
    `index-meaning` is run, then it ends with 1 and the server's reason on stderr, as a refused `load` does, and not
    with a traceback."""
    del loaded_release
    name = f'oncospec_test_role_{database.name[-8:]}_loader'
    sql(database, f"create role {name} login password 'pw'")
    try:
        sql(database, f'grant connect on database "{database.name}" to {name}')
        sql(database, f'grant usage on schema oncospec to {name}')
        sql(database, f'grant select on all tables in schema oncospec to {name}')
        with monkeypatch.context() as as_loader:
            as_loader.setenv('PGUSER', name)
            as_loader.setenv('PGPASSWORD', 'pw')

            status = index_command(release, tmp_path)
    finally:
        sql(database, f'drop owned by {name}')
        sql(database, f'drop role {name}')

    assert status == 1
    assert 'vector' in capsys.readouterr().err


def test_index_meaning_as_the_reader_ends_with_the_reason(  # noqa: PLR0913, PLR0917 - fixtures
    loaded_release: State,
    reader: Reader,
    release: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Given the service's role in place of the loader's, when `index-meaning` is run, then it ends with 1 and one
    line, as `load` does."""
    del loaded_release
    with monkeypatch.context() as as_reader:
        as_reader.setenv('PGUSER', reader.user)
        as_reader.setenv('PGPASSWORD', reader.password)

        assert index_command(release, tmp_path) == 1

    said = capsys.readouterr().err
    assert said.startswith(f'{release}: ReadOnlySQLTransactionError: ')
    assert said.count('\n') == 1


def test_index_meaning_with_a_missing_folder_of_the_model_ends_with_the_reason(
    loaded_release: State, database: Database, release: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    del loaded_release

    status = main(['index-meaning', str(release), str(tmp_path / 'nothing')])

    assert status == 1
    assert f'the model cannot be read: {tmp_path / "nothing" / "model.onnx"}' in capsys.readouterr().err
    assert meaning_schemas(database) == []


def test_without_the_extra_the_search_by_meaning_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, 'oncospec.model', None)

    assert main(['serve', '--meaning', str(tmp_path)]) == 1

    assert 'oncospec[meaning]' in capsys.readouterr().err


def test_a_long_build_says_how_far_it_is(
    loaded_release: State,
    release: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Given that every moment counts as long since the last word, when the index is made, then stderr says how many
    concepts are done."""
    del loaded_release
    monkeypatch.setattr(cli, '_SAY_EVERY', -1.0)
    # The package says how far a build is after many thousand concepts: here after each batch of ten.
    monkeypatch.setattr('terminology_semantic_index.building._BATCH', 10)
    monkeypatch.setattr('terminology_semantic_index.building._REPORT', 1)

    assert index_command(release, tmp_path) == 0

    assert ' concepts done\n' in capsys.readouterr().err


def _interrupted() -> WordModel:
    """The model, with Ctrl-C arriving while the texts that hold `n50` are computed."""
    model = WordModel()
    computed = model.embed

    def embed(texts: Iterable[str]) -> Sequence[Sequence[float]]:
        given = list(texts)
        if 'step n50' in given:
            signal.raise_signal(signal.SIGINT)
        return computed(given)

    model.embed = embed
    return model


def test_a_build_stopped_halfway_leaves_the_former_index_served(
    loaded_release: State, release: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given an index and a cursor of it, when a second build is stopped halfway, then a service started afterwards
    serves the former index: the cursor continues it."""
    del loaded_release
    assert index_command(release, tmp_path) == 0
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        cursor = cursor_of(running, URL)

    assert index_command(release, tmp_path, _interrupted()) == 128 + signal.SIGINT

    assert 'stopped by SIGINT' in capsys.readouterr().err
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        assert [hit['code'] for hit in answered(running, semantic('pole', cursor=cursor))['hits']] == NEAREST_STEPS[
            20:40
        ]


def test_a_first_build_stopped_halfway_leaves_the_release_without_an_index(
    loaded_release: State, release: Path, tmp_path: Path
) -> None:
    """Given a release that never had an index, when its first build is stopped halfway ("nothing left half done"), then
    the service still starts with the model and the search of that release is `search-not-built`."""
    del loaded_release
    assert index_command(release, tmp_path, _interrupted()) == 128 + signal.SIGINT

    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        _ = assert_problem(running.get(URL), '/problems/search-not-built')


def test_an_index_made_again_is_taken_by_the_next_service_while_the_running_one_keeps_the_old(
    loaded_release: State, release: Path, tmp_path: Path
) -> None:
    """Given a service over an index, when the index is made again, then that service answers from the old one (its
    cursor continues) and a service started afterwards answers from the new one, which refuses that cursor."""
    del loaded_release
    assert index_command(release, tmp_path) == 0
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        cursor = cursor_of(running, URL)

        assert index_command(release, tmp_path) == 0

        assert running.get(semantic('pole', cursor=cursor)).status_code == 200
        with TestClient(create_app(model=WordModel()), follow_redirects=False) as next_one:
            _ = assert_problem(next_one.get(semantic('pole', cursor=cursor)), '/problems/invalid-request')
            assert next_one.get(URL).status_code == 200


def _records(database: Database) -> str:
    """The table of the concepts in the one index by meaning of the database."""
    [schema] = meaning_schemas(database)
    [row] = database.run(
        lambda connection: connection.fetch(
            "select tablename from pg_tables where schemaname = $1 and tablename like 'records%'", schema
        )
    )
    return f'"{schema}"."{row["tablename"]}"'


def _builds(database: Database) -> list[str]:
    """The states of all builds that the one index by meaning in the database knows of, in alphabetical order."""
    [schema] = meaning_schemas(database)
    [row] = database.run(lambda connection: connection.fetch(f'select document from "{schema}".catalog'))  # noqa: S608
    return sorted(build['state'] for build in json.loads(row['document'])['builds'].values())


def _as_it_is(*_: object) -> AbstractContextManager[None]:
    return nullcontext()


def _killed(model: WordModel) -> WordModel:
    """The model, with the command ending while the texts that hold `n50` are computed."""
    computed = model.embed

    def embed(texts: Iterable[str]) -> Sequence[Sequence[float]]:
        given = list(texts)
        if 'step n50' in given:
            raise SystemExit(9)
        return computed(given)

    model.embed = embed
    return model


def test_what_a_killed_build_left_is_removed_by_the_next_one(
    database: Database, loaded_release: State, release: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a build that was killed and so left an unfinished index (5 GB for a whole release), when `index-meaning`
    is run to its end, then only the new index is there."""
    del loaded_release
    with monkeypatch.context() as killed, pytest.raises(SystemExit):
        killed.setattr(Collection, 'giving_up', _as_it_is)
        _ = index_command(release, tmp_path, _killed(WordModel()))
    assert _builds(database) == ['building']

    assert index_command(release, tmp_path) == 0

    assert _builds(database) == ['complete']


def test_a_second_index_meaning_of_the_same_release_is_refused_while_the_first_runs(
    database: Database, loaded_release: State, release: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a build that runs, when `index-meaning` is run for the same release, then it ends with 1 and says so, and
    the first comes to its end: two of them would also take the index from a service that runs."""
    del loaded_release
    model = WordModel()
    computed = model.embed
    second: list[int] = []

    def embed(texts: Iterable[str]) -> Sequence[Sequence[float]]:
        if not second:
            second.append(0)
            second[0] = index_command(release, tmp_path)
        return computed(texts)

    model.embed = embed

    assert index_command(release, tmp_path, model) == 0

    assert second == [1]
    assert f'the index by meaning of ncit@{FIXTURE_VERSION} is being made' in capsys.readouterr().err
    assert _builds(database) == ['complete']


def test_a_service_whose_index_is_gone_says_in_the_log_to_start_it_again(
    loaded_release: State, release: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Given a service over an index, when the index is made again twice, which removes the one it serves, then a search
    is unavailable and the log says what the operator has to do."""
    del loaded_release
    assert index_command(release, tmp_path) == 0
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        assert index_command(release, tmp_path) == 0
        assert index_command(release, tmp_path) == 0

        _ = assert_problem(running.get(URL), '/problems/search-unavailable')

    assert f'the index by meaning of ncit@{FIXTURE_VERSION} was made again: start the service again' in caplog.text


@pytest.mark.parametrize(('asked', 'found'), [('heart', 'words-and-meaning'), ('pole', 'meaning')])
def test_a_found_concept_that_the_release_lacks_stands_with_its_code_alone_among_the_others(  # noqa: PLR0913, PLR0917
    database: Database,
    loaded_release: State,
    release: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    asked: str,
    found: str,
) -> None:
    """Given an index in which a concept's code was changed, which the start does not notice, when that concept is
    found, by a word of the question or without one, then it stands at its place with its code and what was found, the
    other hits are as before, and the log says to make the index again."""
    del loaded_release
    assert index_command(release, tmp_path) == 0
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        before = answered(running, semantic(asked))['hits']
    at, lost = next((at, hit) for at, hit in enumerate(before) if hit['found'] == found)
    sql(database, f"update {_records(database)} set key = 'C99999999' where key = '{lost['code']}'")  # noqa: S608

    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        response = running.get(semantic(asked))

    assert response.status_code == 200, response.text
    _ = schemathesis.openapi.from_path(CONTRACT)['/semantic/search']['GET'].validate_response(response)
    hits = response.json()['hits']
    alone = {'code': 'C99999999', **{name: lost[name] for name in ('type', 'found', 'matched', 'text')}}
    assert hits == [*before[:at], alone, *before[at + 1 :]]
    assert f'the index by meaning of ncit@{FIXTURE_VERSION} names C99999999, which the release does not' in caplog.text


def test_a_loaded_release_without_an_index_is_named_in_the_log(
    loaded_release: State, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    del loaded_release

    said = _served_by_words_alone(monkeypatch, caplog, WordModel(), tmp_path)

    assert f'ncit@{FIXTURE_VERSION} has no index by meaning' in said


# --- an index that does not fit ---


def _served_by_words_alone(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, model: WordModel, folder: Path
) -> str:
    """`serve --meaning` starts, its release is not offered for the search by meaning and a search by it says that none
    is built; what the log says of it."""
    status, apps = served(monkeypatch, model, folder)
    assert status == 0
    [app] = apps
    with TestClient(app, follow_redirects=False) as running:
        _ = assert_problem(running.get(URL), '/problems/search-not-built')
        [release] = answered(running, '/platform/states')['states']
    assert 'meaning' not in release['searches']
    return caplog.text


@pytest.mark.parametrize(
    'other',
    [WordModel(revision='r2'), WordModel(name='other words')],
    ids=['another revision', 'another model'],
)
def test_a_release_with_an_index_by_another_model_is_served_without_it(  # noqa: PLR0913, PLR0917 - fixtures, the case
    loaded_release: State,
    release: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    other: WordModel,
) -> None:
    """Given an index, when the service is started with another model, then it starts, says in the log that the index
    was made by another one, and searches by meaning again once the index is made by the model it has."""
    del loaded_release
    assert index_command(release, tmp_path) == 0

    said = _served_by_words_alone(monkeypatch, caplog, other, tmp_path)

    assert f'ncit@{FIXTURE_VERSION} was made by another model: make it again' in said
    assert index_command(release, tmp_path, other) == 0
    with TestClient(create_app(model=other), follow_redirects=False) as running:
        assert running.get(URL).status_code == 200


def test_a_release_with_an_index_of_another_build_is_served_without_it(  # noqa: PLR0913, PLR0917 - fixtures
    database: Database,
    loaded_release: State,
    release: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Given an index, when the store is made anew with a corrected build of the same release, which gets the same
    schema names, then `serve --meaning` starts without that index and says to make it again."""
    del loaded_release
    assert index_command(release, tmp_path) == 0
    schemas = meaning_schemas(database)
    corrected = build_release(tmp_path / 'again', klass('C1', '<P108>neoplasm</P108>'), FIXTURE_VERSION)
    sql(database, 'drop schema oncospec cascade')
    sql(database, 'drop schema state_1 cascade')
    state = load_current(database, corrected)
    assert meaning_schemas(database) == schemas, state

    said = _served_by_words_alone(monkeypatch, caplog, WordModel(), tmp_path)

    assert 'another build of that release' in said


def test_a_release_with_an_index_made_before_the_filters_is_served_without_it(  # noqa: PLR0913, PLR0917 - fixtures
    database: Database,
    loaded_release: State,
    release: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Given an index by meaning that keeps only `status` and `valueSet`, when `serve --meaning` starts, then it serves
    the release without that search and logs that the index must be made again; once made again, it is searched."""
    del loaded_release
    make_index_without_filter_attributes(database, release, WordModel())

    said = _served_by_words_alone(monkeypatch, caplog, WordModel(), tmp_path)

    assert f'ncit@{FIXTURE_VERSION}' in said
    assert 'make it again' in said
    assert index_command(release, tmp_path) == 0
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        assert running.get(URL).status_code == 200


# --- refusals to start ---


def _refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], model: WordModel, folder: Path
) -> str:
    status, apps = served(monkeypatch, model, folder)
    assert (status, apps) == (1, []), 'the service started'
    return capsys.readouterr().err


def test_serve_refuses_an_index_that_is_damaged(  # noqa: PLR0913, PLR0917 - fixtures
    database: Database,
    loaded_release: State,
    release: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    del loaded_release
    assert index_command(release, tmp_path) == 0
    table = _records(database)
    sql(database, f'delete from {table} where ctid = (select min(ctid) from {table})')  # noqa: S608

    said = _refused(monkeypatch, capsys, WordModel(), tmp_path)

    assert f'the index by meaning of ncit@{FIXTURE_VERSION}' in said
    assert 'make it again' in said


def test_serve_refuses_where_the_reader_cannot_use_pgvector(  # noqa: PLR0913, PLR0917 - fixtures
    database: Database,
    loaded_release: State,
    release: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Given an index, when the reader may not look into the schema `public`, where the type `vector` is, then `serve
    --meaning` refuses to start and says so."""
    del loaded_release
    assert index_command(release, tmp_path) == 0
    sql(database, 'revoke usage on schema public from public')

    said = _refused(monkeypatch, capsys, WordModel(), tmp_path)

    assert 'vector' in said
    assert f'ncit@{FIXTURE_VERSION}' in said


def test_serve_with_a_missing_folder_of_the_model_refuses_to_start(
    loaded_release: State, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    del loaded_release

    def run(_app: object, **_options: object) -> None:
        pytest.fail('the service started')

    monkeypatch.setattr(uvicorn, 'run', run)

    assert main(['serve', '--meaning', str(tmp_path / 'nothing')]) == 1

    assert 'the model cannot be read' in capsys.readouterr().err
