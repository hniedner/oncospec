# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `GET /semantic/search` (S1, #42) when searches are many or slow and when the server or the store fails
under them, and what holds of the connections it searches on.

A search is held by the model (`WordModel.holding`): it has then taken its place and does not end until released. The
server is made silent, or its connections closed, by a relay that knows the search's connections from the reader's
others (tests/meaning_support.py). Every wait is bounded.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait
import time
from typing import TYPE_CHECKING
from typing import Final

import asyncpg
from fastapi.testclient import TestClient
import pytest

from oncospec import service
from oncospec.connections import SEARCHING
from oncospec.connections import Connections
from oncospec.service import create_app
from tests.meaning_support import PATIENCE
from tests.meaning_support import Relay
from tests.meaning_support import WordModel
from tests.meaning_support import main_release
from tests.meaning_support import make_index
from tests.meaning_support import meaning_schemas
from tests.meaning_support import semantic
from tests.search_support import waited_for
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import made_role
from tests.store_support import load_current
from tests.test_service_problems import lock_waiters
from tests.test_service_problems import locked_table
from tests.test_service_problems import wait_for_lock_waiters

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Generator
    from collections.abc import Iterator
    from pathlib import Path

    from httpx2 import Response

    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

PLACES: Final = 4
URL: Final = semantic('neoplasm')
LONG: Final = 60.0
"""A time limit that no passing test reaches."""


@pytest.fixture(scope='module')
def release(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return main_release(tmp_path_factory.mktemp('meaning') / 'main')


@pytest.fixture
def indexed(database: Database, reader: Reader, release: Path) -> State:
    del reader
    state = load_current(database, release)
    make_index(database, release, WordModel())
    return state


@pytest.fixture
def model() -> WordModel:
    return WordModel()


@pytest.fixture
def client(indexed: State, model: WordModel) -> Iterator[TestClient]:
    del indexed
    with TestClient(create_app(model=model), follow_redirects=False) as running:
        yield running


def _many(pool: ThreadPoolExecutor, client: TestClient, number: int = PLACES) -> list[Callable[[], Response]]:
    futures = [pool.submit(client.get, URL) for _ in range(number)]
    return [lambda future=future: future.result(PATIENCE) for future in futures]


def _all_places_are_free(client: TestClient, model: WordModel) -> None:
    """Four searches begin while all are held, and each is then answered."""
    before = model.began
    with ThreadPoolExecutor(PLACES) as pool, model.holding():
        asked = _many(pool, client)
        began = model.wait_began(before + PLACES)
        model.release()
        statuses = [result().status_code for result in asked]
    assert began, f'only {model.began - before} of {PLACES} searches began'
    assert statuses == [200] * PLACES


def test_a_fifth_search_is_refused_after_a_quarter_of_the_limit_without_having_run(
    client: TestClient, model: WordModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given four searches held, under a limit of 8 seconds, when a fifth is asked, then it is 503
    `search-unavailable` with `Retry-After` while the four still wait for their answer (so before the whole limit), the
    model has seen only four, and the concept read answers meanwhile."""
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', 8.0)
    with ThreadPoolExecutor(PLACES) as pool, model.holding():
        held = [pool.submit(client.get, URL) for _ in range(PLACES)]
        assert model.wait_began(PLACES)
        asked = time.monotonic()
        fifth = client.get(URL)
        refused_after = time.monotonic() - asked
        still_waiting = sum(not future.done() for future in held)
        other = client.get(concept_path('C1')).status_code
        model.release()
        _ = wait(held, PATIENCE)

    body = assert_problem(fifth, '/problems/search-unavailable')
    assert int(fifth.headers['retry-after']) > 0
    assert body['state']['version'] == '26.09d'
    assert (still_waiting, other) == (PLACES, 200)
    assert 1.5 < refused_after < 6.0  # a quarter of the limit is 2 seconds
    assert model.began == PLACES


def test_a_fifth_search_waits_for_a_place_and_no_more_than_four_run_at_once(
    client: TestClient, model: WordModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given four searches held under a long limit, when a fifth has asked for a place and the four are let go, then
    all five are answered, and never more than four ran."""
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', LONG)
    asked_for_a_place: list[None] = []
    fifth_waits = asyncio.Semaphore.acquire

    async def counted(places: asyncio.Semaphore) -> bool:
        asked_for_a_place.append(None)
        if len(asked_for_a_place) == PLACES + 1:
            model.release()
        return await fifth_waits(places)

    monkeypatch.setattr(asyncio.Semaphore, 'acquire', counted)
    with ThreadPoolExecutor(PLACES + 1) as pool, model.holding():
        held = _many(pool, client)
        assert model.wait_began(PLACES)
        fifth = pool.submit(client.get, URL)
        statuses = [result().status_code for result in held] + [fifth.result(PATIENCE).status_code]

    assert statuses == [200] * (PLACES + 1)
    assert model.most == PLACES


def test_a_search_past_the_limit_is_unavailable_and_keeps_its_place_until_it_ends(
    client: TestClient, model: WordModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given four searches held, when each passes the limit of one second, then each is 503 `search-unavailable`, a
    further one is refused without running because they still do, and once they end four can run at once again."""
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', 1.0)
    with ThreadPoolExecutor(PLACES) as pool, model.holding():
        late = [result() for result in _many(pool, client)]
        further = client.get(URL)
        began = model.began
        model.release()
        assert model.wait_idle()

    bodies = [assert_problem(response, '/problems/search-unavailable') for response in (*late, further)]
    said = [body['detail'] for body in bodies]
    too_long = 'the search took too long; try fewer or rarer words, or again later'
    assert said == [too_long] * PLACES + ['the search has no answer now; try again later']
    assert [body['state']['version'] for body in bodies] == ['26.09d'] * (PLACES + 1)
    assert began == PLACES
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', LONG)
    _all_places_are_free(client, model)
    assert model.began == 2 * PLACES, 'the search that was refused ran after all'


@pytest.mark.parametrize('locked', ['oncospec.states', 'release', 'concepts'])
def test_where_the_content_store_is_the_one_waited_for_the_problem_says_so(
    database: Database, indexed: State, client: TestClient, monkeypatch: pytest.MonkeyPatch, locked: str
) -> None:
    """Given a table of the content store held locked (the catalogue and the release, read before the search; the
    concepts, read after it), when a search passes its limit there, then 503 `store-unavailable`."""
    table = locked if '.' in locked else f'"{indexed.schema}".{locked}'
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', 1.0)

    with locked_table(database, table):
        response = client.get(URL)

    _ = assert_problem(response, '/problems/store-unavailable')
    assert client.get(URL).status_code == 200


def test_one_limit_covers_the_reads_before_and_after_the_search(
    database: Database, indexed: State, model: WordModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a search begun under a limit of one second, with the limit raised far while it computes, when the concepts
    are locked, then it is still 503 after the one second it began with: no later read gets a time of its own."""
    computed = model.embed_query

    def raised(text: str) -> object:
        monkeypatch.setitem(service.TIME_LIMITS, 'S1', LONG)
        return computed(text)

    monkeypatch.setattr(model, 'embed_query', raised)
    monkeypatch.setitem(service.TIME_LIMITS, 'P1', LONG)  # so the pool's own timeout, the longest limit, is far off

    with TestClient(create_app(model=model), follow_redirects=False) as running:
        monkeypatch.setitem(service.TIME_LIMITS, 'S1', 1.0)
        with locked_table(database, f'"{indexed.schema}".concepts'):
            response = running.get(URL)

    assert assert_problem(response, '/problems/store-unavailable')['state']['version'] == '26.09d'


def test_the_server_stops_a_searchs_statement_at_the_limit(
    database: Database, reader: Reader, indexed: State, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a service started with a limit of one second and the index's vectors held locked by another session,
    when a search passes the limit, then it is 503 and, while the lock is still held, no session of the reader waits on
    it any more: the server ended the statement itself."""
    del indexed
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', 1.0)
    [schema] = meaning_schemas(database)
    [vectors] = database.run(
        lambda connection: connection.fetch(
            "select tablename from pg_tables where schemaname = $1 and tablename like 'vectors%'", schema
        )
    )
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        with (
            locked_table(database, f'"{schema}"."{vectors["tablename"]}"'),
            ThreadPoolExecutor(1) as pool,
        ):
            asked = pool.submit(running.get, URL)
            waited = wait_for_lock_waiters(database, reader, 1)
            response = asked.result(PATIENCE)
            gone = waited_for(lambda: lock_waiters(database, reader) == 0, 5)  # the lock itself is held for longer
        after = running.get(URL).status_code

    _ = assert_problem(response, '/problems/search-unavailable')
    assert waited, 'no statement of the search waited for the lock, so the test shows nothing'
    assert gone, 'the statement still waits for the lock'
    assert after == 200


def test_a_start_waits_for_a_slow_server_longer_than_a_search_may(
    database: Database, reader: Reader, indexed: State, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a limit of half a second for a search and an index that cannot be read for two (as on a server that has
    just started and reads it all from the disk), when the service starts, then it waits and searches."""
    del indexed
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', 0.5)
    [schema] = meaning_schemas(database)
    vectors = database.run(
        lambda connection: connection.fetchval(
            "select tablename from pg_tables where schemaname = $1 and tablename like 'vectors%'", schema
        )
    )

    def started() -> int:
        with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
            monkeypatch.setitem(service.TIME_LIMITS, 'S1', LONG)
            return running.get(URL).status_code

    with ThreadPoolExecutor(1) as pool:
        with locked_table(database, f'"{schema}"."{vectors}"') as release_lock:
            starting = pool.submit(started)
            waited = wait_for_lock_waiters(database, reader, 1)
            time.sleep(2)
            still = not starting.done()
            release_lock()
        status = starting.result(PATIENCE)

    assert waited, 'the start did not wait for the lock, so the test shows nothing'
    assert still, 'the start gave up'
    assert status == 200


def test_a_server_that_ends_the_readers_sessions_is_searched_again_by_the_next(
    database: Database, reader: Reader, client: TestClient, model: WordModel
) -> None:
    """Given a service that has searched on four connections, when the server ends every session of the reader (as a
    restart does), then after a few refusals at most the searches are answered again."""
    _all_places_are_free(client, model)
    ended = database.run(
        lambda connection: connection.fetch(
            'select pg_terminate_backend(pid, 5000) as gone from pg_stat_activity where usename = $1', reader.user
        )
    )
    assert ended
    assert all(row['gone'] for row in ended)

    statuses = [client.get(URL).status_code for _ in range(3 * PLACES)]

    assert statuses[-PLACES:] == [200] * PLACES, statuses


@pytest.fixture
def relayed(indexed: State, model: WordModel) -> Iterator[tuple[TestClient, Relay]]:
    """A service that reaches PostgreSQL through a relay, which is closed before the service is: nothing that hangs
    then keeps the test from ending."""
    del indexed
    relay = Relay()
    try:
        with pytest.MonkeyPatch.context() as environment:
            environment.setenv('PGHOST', '127.0.0.1')
            environment.setenv('PGPORT', str(relay.port))
            with TestClient(create_app(model=model), follow_redirects=False) as running:
                try:
                    yield running, relay
                finally:
                    model.release()
                    relay.close()
    finally:
        relay.close()


def test_a_server_that_goes_silent_is_unavailable_and_the_places_and_new_connections_come_back(
    relayed: tuple[TestClient, Relay], model: WordModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a service that has searched on four connections, when the server says nothing more on them, then searches
    are 503 `search-unavailable` while the concept read answers; when it speaks to new connections again, four
    searches run at once and are answered, on connections opened since."""
    client, relay = relayed
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', LONG)
    _all_places_are_free(client, model)
    opened = relay.searching
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', 2.0)
    relay.silence()

    with ThreadPoolExecutor(PLACES) as pool:
        silent = [result() for result in _many(pool, client)]
    other = client.get(concept_path('C1')).status_code
    relay.speak()

    for response in silent:
        _ = assert_problem(response, '/problems/search-unavailable')
    assert other == 200
    # A search that got no answer ends once its connection has been silent long enough, not when its request did.
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', LONG)
    _all_places_are_free(client, model)
    assert relay.searching > opened


def test_a_server_that_cannot_be_reached_is_unavailable(relayed: tuple[TestClient, Relay]) -> None:
    client, relay = relayed
    relay.close()

    response = client.get(URL)

    _ = assert_problem(response, '/problems/store-unavailable')


def test_the_settings_for_searching_hold_on_the_searchs_connections_and_on_no_other(
    database: Database, reader: Reader, relayed: tuple[TestClient, Relay], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a service that has read a concept and searched, then each connection it searches on was opened read-only,
    with two parallel workers and its `work_mem`, none of the reader's other connections asked for those, and the role
    itself holds no such setting."""
    client, relay = relayed
    monkeypatch.setitem(service.TIME_LIMITS, 'S1', LONG)  # the first search may be slow on a busy machine
    assert client.get(URL).status_code == 200
    assert client.get(concept_path('C1')).status_code == 200

    searching = [parameters for parameters in relay.started if 'work_mem' in parameters]
    others = [parameters for parameters in relay.started if 'work_mem' not in parameters]

    assert searching
    assert others
    for parameters in searching:
        assert {name: parameters.get(name) for name in SEARCHING} == SEARCHING
        assert parameters['user'] == reader.user
    assert not any('max_parallel_workers_per_gather' in parameters for parameters in others)
    held = database.run(
        lambda connection: connection.fetchval(
            """select coalesce(string_agg(setconfig::text, ' '), '') from pg_db_role_setting s
            join pg_roles r on r.oid = s.setrole where r.rolname = $1""",
            reader.user,
        )
    )
    assert 'work_mem' not in held
    assert 'max_parallel' not in held


def test_a_connection_for_searching_has_its_settings_in_its_session(indexed: State, reader: Reader) -> None:
    del indexed
    connections = Connections(reader.user, reader.password, SEARCHING)
    lent = connections()
    cursor = lent.cursor()
    found = {}
    for name in SEARCHING:
        _ = cursor.execute('select current_setting(%s)', (name,))
        [found[name]] = cursor.fetchone() or [None]
    lent.rollback()
    lent.close()
    connections.close()

    assert found == SEARCHING
    assert found['default_transaction_read_only'] == 'on'


@pytest.fixture
def writing_reader(database: Database, release: Path) -> Generator[Reader]:
    """A reader whose sessions are not read-only, so that only its privileges keep it from writing."""
    with made_role(database, read_only=False) as role:
        _ = load_current(database, release)
        make_index(database, release, WordModel())
        yield role


def test_the_reader_cannot_write_to_the_index(database: Database, writing_reader: Reader) -> None:
    """Given an index, when the reader, in a session that is not read-only, creates, inserts into, changes, empties or
    drops something of its schema, then PostgreSQL refuses each for want of the privilege."""
    [schema] = meaning_schemas(database)
    tables = database.run(
        lambda connection: connection.fetch('select tablename from pg_tables where schemaname = $1', schema)
    )
    statements = [f'create table "{schema}".added (a int)', f'drop schema "{schema}" cascade']
    for row in tables:
        table = f'"{schema}"."{row["tablename"]}"'
        statements += [f'insert into {table} default values', f'delete from {table}', f'truncate {table}']  # noqa: S608
        statements += [f'drop table {table}']

    async def refused() -> list[str]:
        connection = await asyncpg.connect(user=writing_reader.user, password=writing_reader.password)
        done: list[str] = []
        try:
            for statement in statements:
                try:
                    async with connection.transaction():
                        _ = await connection.execute(statement)
                except asyncpg.InsufficientPrivilegeError:
                    continue
                done.append(statement)
        finally:
            await connection.close()
        return done

    assert tables
    assert asyncio.run(refused()) == []
