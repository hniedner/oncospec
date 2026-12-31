# pyright: reportAny=false
"""Behaviour of the processes that searches run in (#178): how many, when the service is ready, what a search process
holds, what happens when one dies or a search does not end, and that none is left behind.

What a search answers, its limit on searches at once and its time limit at the service's side are in
test_service_search.py. What a test may signal, and how, is in tests/search_support.py. A search is made to stay
running by locking the index file, or in the search process by `Probe`.

The releases are the committed NCIt fixture and its synthetic second version.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait
from concurrent.futures.process import _ExecutorManagerThread  # pyright: ignore[reportPrivateUsage]
from contextlib import contextmanager
from contextlib import nullcontext
import errno
import logging
from multiprocessing.process import BaseProcess
import os
import signal
import subprocess
import time
from typing import TYPE_CHECKING
from typing import Final

from fastapi.testclient import TestClient
import pytest
import uvicorn

from oncospec import search
from oncospec import service
from oncospec import store
from oncospec.cli import main
from oncospec.service import create_app
from oncospec.service import search_processes as searching_in
from oncospec.service.reads import Store
from tests.search_support import PATIENCE
from tests.search_support import Probe
from tests.search_support import cast_pid
from tests.search_support import go_on
from tests.search_support import group_of
from tests.search_support import locked_index
from tests.search_support import pids
from tests.search_support import search_processes
from tests.search_support import searchers_of
from tests.search_support import service as started_service
from tests.search_support import stop
from tests.search_support import stopped
from tests.search_support import waited_for
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import build_synthetic_second_version

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Generator
    from concurrent.futures import Future
    from pathlib import Path

    from fastapi import FastAPI
    from httpx2 import Response

    from oncospec.store import State
    from tests.store_support import Database

pytestmark = pytest.mark.usefixtures('no_search_process_left')

SEARCH: Final = f'/terminology/ncit@{FIXTURE_VERSION}/concepts:search?match=any&q='
FOUND: Final = f'{SEARCH}neoplasm'
CONCEPT: Final = concept_path('C2991')
FEW: Final = 20.0
"""The longest a service may take to end. SQLite waits a minute for a locked file, so a stop that waits for a search
to end does not pass."""


@pytest.fixture
def index(loaded: State, tmp_path: Path) -> Path:
    """The loaded fixture's index file, in a directory of its own."""
    del loaded
    return search.build(tmp_path / 'state', tmp_path / 'index')


def _app(index: Path, processes: int | None = None) -> FastAPI:
    if processes is None:
        return create_app(search=index.parent)
    return create_app(search=index.parent, search_processes=processes)


def _limit(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    monkeypatch.setitem(service.TIME_LIMITS, 'A8', seconds)


def _unavailable(response: Response) -> None:
    body = assert_problem(response, '/problems/search-unavailable')
    assert body['state']['version'] == FIXTURE_VERSION
    assert response.headers.get('retry-after', '').isdigit()


def _answers_again(client: TestClient) -> None:
    """A search is answered 200 before long; one that is refused meanwhile is asked again."""
    statuses: list[int] = []

    def found() -> bool:
        response = client.get(FOUND)
        statuses.append(response.status_code)
        assert response.status_code in {200, 503}, response.text
        return response.status_code == 200

    assert waited_for(found), f'no search was answered again: {statuses[-5:]}'


# --- how many ---


@pytest.mark.parametrize(('asked', 'started'), [(None, 4), (2, 2)], ids=['default', '2'])
def test_the_app_starts_as_many_search_processes_as_asked(index: Path, asked: int | None, started: int) -> None:
    with TestClient(_app(index, asked), follow_redirects=False) as running:
        assert len(search_processes()) == started
        assert answered(running, FOUND)['total'] > 0
        assert len(search_processes()) == started


@pytest.mark.parametrize('held', ['no --search', 'a directory without an index'])
def test_no_search_process_is_started_where_nothing_can_be_searched(loaded: State, tmp_path: Path, held: str) -> None:
    del loaded
    directory = None if held == 'no --search' else tmp_path
    app = create_app(search=directory, search_processes=2)

    with TestClient(app, follow_redirects=False) as running:
        assert search_processes() == []
        _ = assert_problem(running.get(FOUND), '/problems/search-not-built')


@pytest.mark.parametrize('number', ['0', '17', '-1', 'two', '1.5', ''])
def test_serve_refuses_a_number_of_search_processes_outside_1_to_16(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], number: str
) -> None:
    def started(*_args: object, **_kwargs: object) -> None:
        raise AssertionError('a server was started')

    monkeypatch.setattr(uvicorn, 'run', started)

    with pytest.raises(SystemExit) as refused:
        _ = main(['serve', '--search-processes', number])

    message = capsys.readouterr().err.splitlines()[-1]
    assert refused.value.code == 2
    assert 'unrecognized' not in message
    assert '--search-processes' in message


@pytest.mark.parametrize('number', ['1', '16'])
def test_serve_accepts_a_number_of_search_processes_from_1_to_16_also_without_search(
    loaded: State, monkeypatch: pytest.MonkeyPatch, number: str
) -> None:
    del loaded
    served: list[object] = []

    def run(app: object, **_options: object) -> None:
        served.append(app)

    monkeypatch.setattr(uvicorn, 'run', run)

    assert main(['serve', '--search-processes', number]) == 0

    assert len(served) == 1


@pytest.mark.parametrize(('arguments', 'started'), [([], 4), (['--search-processes', '2'], 2)], ids=['default', '2'])
def test_the_command_is_ready_with_the_number_of_search_processes_it_is_given(
    index: Path, arguments: list[str], started: int
) -> None:
    with started_service('--search', str(index.parent), *arguments) as served:
        served.wait_running()

        assert len(searchers_of(served.process.pid)) == started
        assert served.get(FOUND) == 200


# --- the start ---


def _appeared(before: set[int]) -> BaseProcess:
    """The first search process that starts beyond `before`."""
    found: list[BaseProcess] = []

    def new() -> bool:
        found.extend(process for process in search_processes() if process.pid not in before)
        return bool(found)

    assert waited_for(new, 15), 'no search process was started'
    return found[0]


@contextmanager
def _entering(app: FastAPI) -> Generator[tuple[TestClient, Future[TestClient], ThreadPoolExecutor]]:
    """`app` being started on the one thread of the pool: the client, the start and the pool, whose next task runs once
    the start has ended. A start that succeeded is ended with the block."""
    client = TestClient(app, follow_redirects=False)
    with ThreadPoolExecutor(1) as pool:
        start = pool.submit(client.__enter__)
        try:
            yield client, start, pool
        finally:
            if start.exception(PATIENCE) is None:
                pool.submit(client.__exit__, None, None, None).result(PATIENCE)


@contextmanager
def _starting(app: FastAPI) -> Generator[tuple[BaseProcess, TestClient, Future[TestClient], ThreadPoolExecutor]]:
    """`_entering`, with the first search process stopped as soon as it exists; it goes on when the block ends, at the
    latest."""
    before = pids()
    with _entering(app) as (client, start, pool):
        first = _appeared(before)
        stop(cast_pid(first))
        try:
            yield first, client, start, pool
        finally:
            go_on([first])


def test_the_service_is_not_ready_before_every_search_process_is(index: Path) -> None:
    """Given one of two search processes stopped before it is ready, then the start does not end; once it goes on, it
    does, and a search is answered. A process that starts takes far longer than the test takes to stop it."""
    with _starting(_app(index, 2)) as (first, client, _start, pool):
        ready = pool.submit(lambda: None)  # runs when the start, which holds the pool's one thread, has ended
        done, _ = wait([ready], timeout=6)
        assert not done, 'the service was ready while a search process was stopped'
        go_on([first])
        ready.result(PATIENCE)
        assert answered(client, FOUND)['total'] > 0


def test_a_search_process_that_dies_at_the_start_refuses_the_start(index: Path) -> None:
    before = pids()
    with _entering(_app(index, 2)) as (_client, start, _pool):
        _appeared(before).kill()
        error = start.exception(PATIENCE)

    assert isinstance(error, service.ServiceError), repr(error)
    assert 'process' in str(error), str(error)
    assert waited_for(lambda: pids() == before, FEW), 'search processes of a refused start run on'


@pytest.mark.parametrize('spoiled', [FIXTURE_VERSION, SYNTHETIC_VERSION], ids=['current', 'other'])
def test_a_search_process_that_cannot_open_an_index_refuses_the_start_naming_it(
    database: Database, index: Path, tmp_path: Path, spoiled: str
) -> None:
    """Given two loaded states with an index each, when one of the files is cut short while a search process has not
    opened it yet, then the start fails with a ServiceError that names the file."""
    second = build_synthetic_second_version(tmp_path / 'synthetic')
    database.run(lambda connection: store.load(connection, second))
    other = search.build(second, index.parent)
    spoil = index if spoiled == FIXTURE_VERSION else other

    with _starting(_app(index, 1)) as (first, _client, start, _pool):
        with spoil.open('r+b') as file:
            _ = file.truncate(spoil.stat().st_size // 2)
        go_on([first])
        error = start.exception(PATIENCE)

    assert isinstance(error, service.ServiceError), repr(error)
    assert spoil.name in str(error)


def test_the_command_ends_where_a_search_process_dies_at_its_start(index: Path) -> None:
    with started_service('--search', str(index.parent), '--search-processes', '2') as served:
        found: list[int] = []

        def new() -> bool:
            found.extend(searchers_of(served.process.pid))
            return bool(found) or served.process.poll() is not None

        assert waited_for(new), 'no search process was started'
        assert found, f'no search process was started: {served.output!r}'
        os.kill(found[0], signal.SIGKILL)

        assert waited_for(lambda: served.process.poll() is not None, FEW), 'the command did not end'

    assert served.process.returncode != 0
    assert b'Uvicorn running on' not in served.output


# --- what a search process holds ---


def _sockets(pid: int) -> str:
    """The TCP sockets the process holds, as `lsof` lists them."""
    command = ['lsof', '-nP', '-a', '-p', str(pid), '-iTCP']
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=PATIENCE).stdout  # noqa: S603


def test_a_search_process_holds_no_connection(index: Path) -> None:
    """Given a ready service that has searched, then its own process holds connections to PostgreSQL and no search
    process holds a TCP socket. A connection that was closed again before this looks is not seen."""
    with TestClient(_app(index, 2), follow_redirects=False) as running:
        assert answered(running, FOUND)['total'] > 0
        assert f':{os.environ.get("PGPORT", "5432")}' in _sockets(os.getpid()), 'lsof does not show the pool'
        processes = search_processes()
        assert len(processes) == 2

        assert [_sockets(cast_pid(process)) for process in processes] == ['', '']


# --- a search that does not end in its process ---


def test_a_search_that_outlasts_the_limit_is_ended_in_its_process_which_takes_the_next(
    index: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Given one search process and a search that hangs in it (for two minutes, in Python), then it is 503 at the
    limit, and the next search is answered by the same process. A search that hangs inside SQLite is not seen here."""
    _ = Probe(monkeypatch, tmp_path / 'probe')

    with TestClient(_app(index, 1), follow_redirects=False) as running:
        before = pids()
        assert len(before) == 1
        _limit(monkeypatch, 1.5)
        _unavailable(running.get(f'{SEARCH}zzhang'))
        _limit(monkeypatch, 16.0)

        assert answered(running, FOUND)['total'] > 0
        assert pids() == before


# --- a search process that dies ---


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]


def test_searches_whose_process_dies_are_unavailable_with_one_warning_and_searches_go_on(
    index: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Given two searches running in two stopped search processes, when one process is killed, then both searches are
    503, the log has one warning naming a process and not the searched text, a concept is read, and new processes,
    two again, answer searches without a restart."""
    _limit(monkeypatch, 16.0)

    with TestClient(_app(index, 2), follow_redirects=False) as running, ThreadPoolExecutor(3) as pool:
        with stopped(2):
            old = pids()
            asked = [pool.submit(running.get, f'{SEARCH}zzsecretzz') for _ in range(3)]
            refused, held = wait(asked, timeout=15, return_when='FIRST_COMPLETED')
            assert (len(refused), len(held)) == (1, 2), 'two searches were to run and a third to be refused'
            caplog.clear()

            search_processes()[0].kill()

            done, _ = wait(held, timeout=8)
            assert len(done) == 2, 'a search of a dead process was not answered'
            for future in done:
                _unavailable(future.result())
            assert running.get(CONCEPT).status_code == 200
        warnings = _warnings(caplog)
        assert len(warnings) == 1, warnings
        assert 'process' in warnings[0]
        assert 'zzsecretzz' not in caplog.text

        _answers_again(running)
        assert waited_for(lambda: len(pids() - old) == 2 and len(pids()) == 2), f'{old} then {pids()}'


def test_a_search_process_that_dies_while_no_search_runs_is_replaced(
    index: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with TestClient(_app(index, 1), follow_redirects=False) as running:
        assert answered(running, FOUND)['total'] > 0
        old = pids()
        [only] = search_processes()
        caplog.clear()

        only.kill()

        _answers_again(running)
        assert len(pids()) == 1
        assert not pids() & old
        warnings = [warning for warning in _warnings(caplog) if 'process' in warning]
        assert len(warnings) == 1, _warnings(caplog)


# --- nothing is left behind ---


def test_the_end_of_the_lifespan_ends_a_search_process_that_is_searching(
    index: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a search that still runs in its process (the index is locked) after its request ended, when the lifespan
    ends, then it ends before long and no search process is left."""
    _limit(monkeypatch, 1.5)
    client = TestClient(_app(index, 1), follow_redirects=False)

    with ThreadPoolExecutor(1) as pool:
        _ = pool.submit(client.__enter__).result(PATIENCE)
        with locked_index(index):
            try:
                _unavailable(pool.submit(client.get, FOUND).result(PATIENCE))
                assert len(search_processes()) == 1
            finally:
                end = pool.submit(client.__exit__, None, None, None)
                ended, _ = wait([end], timeout=FEW)
                for process in search_processes() if not ended else []:
                    process.kill()
        end.result(PATIENCE)

    assert ended, 'the lifespan waited for the search'
    assert search_processes() == []


def _ended(served: subprocess.Popen[bytes]) -> bool:
    return waited_for(lambda: served.poll() is not None and not group_of(served.pid), FEW)


@pytest.mark.parametrize(
    ('sent', 'whole_group', 'searching'),
    [
        (signal.SIGTERM, False, False),
        (signal.SIGTERM, False, True),
        (signal.SIGINT, False, True),
        (signal.SIGINT, True, True),
        (signal.SIGINT, True, False),
    ],
    ids=['TERM', 'TERM while searching', 'INT while searching', 'Ctrl-C while searching', 'Ctrl-C'],
)
def test_the_command_that_is_stopped_leaves_no_search_process(
    index: Path, sent: signal.Signals, whole_group: bool, searching: bool
) -> None:
    """Ctrl-C of a terminal reaches the search processes too; the other stops reach the service alone."""
    with started_service('--search', str(index.parent), '--search-processes', '2') as served:
        served.wait_running()
        assert len(searchers_of(served.process.pid)) == 2
        with locked_index(index) if searching else nullcontext():
            if searching:
                assert served.get(FOUND) == 503

            if whole_group:
                os.killpg(served.process.pid, sent)
            else:
                served.process.send_signal(sent)

            assert _ended(served.process), f'still running: {group_of(served.process.pid)}, {served.output!r}'
    # Python's own warning of semaphores that a stopped service did not give back.
    assert b'leaked' not in served.output
    assert b'Traceback' not in served.output, served.output.decode()


@pytest.mark.parametrize('searching', [False, True], ids=['idle', 'searching'])
def test_the_search_processes_of_a_killed_service_end_by_themselves(index: Path, searching: bool) -> None:
    with started_service('--search', str(index.parent), '--search-processes', '2') as served:
        served.wait_running()
        assert len(searchers_of(served.process.pid)) == 2
        with locked_index(index) if searching else nullcontext():
            if searching:
                assert served.get(FOUND) == 503

            served.process.kill()

            assert _ended(served.process), f'still running: {group_of(served.process.pid)}'


# --- what a fresh reader found ---


def _no_process_starts(_process: object) -> None:
    raise OSError(errno.EAGAIN, 'Resource temporarily unavailable')


def _no_thread_starts(*_: object) -> None:
    raise RuntimeError("can't start new thread")


type Refusal = tuple[object, str, Callable[..., None], str]
NO_PROCESS: Final[Refusal] = (BaseProcess, 'start', _no_process_starts, 'Resource temporarily unavailable')
NO_THREAD: Final[Refusal] = (_ExecutorManagerThread, 'start', _no_thread_starts, "can't start new thread")
NOT_DISPATCHED: Final[Refusal] = (asyncio, 'to_thread', _no_thread_starts, "can't start new thread")


@pytest.mark.parametrize(
    'refused', [NO_PROCESS, NO_THREAD, NOT_DISPATCHED], ids=['no process', 'no thread', 'no thread to start them in']
)
def test_new_search_processes_that_cannot_start_leave_searches_unavailable_until_they_can(
    index: Path, caplog: pytest.LogCaptureFixture, refused: Refusal
) -> None:
    """Given a search process that died and a system that starts no process or thread now, then searches are 503 and
    never 500, other reads answer, and once the system starts them again searches are answered without a restart."""
    with TestClient(_app(index, 1), follow_redirects=False) as running:
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(*refused[:3])
            [only] = search_processes()
            only.kill()
            only.join(FEW)

            for _ in range(3):
                _unavailable(running.get(FOUND))
            assert running.get(CONCEPT).status_code == 200
            assert refused[3] in caplog.text

        _answers_again(running)
        assert waited_for(lambda: len(pids()) == 1), 'a process of a start that failed runs on'


@pytest.mark.parametrize('refused', [NO_PROCESS, NO_THREAD], ids=['no process', 'no thread'])
def test_a_system_that_starts_nothing_refuses_the_start_with_its_reason(
    index: Path, monkeypatch: pytest.MonkeyPatch, refused: Refusal
) -> None:
    monkeypatch.setattr(*refused[:3])

    with (
        pytest.raises(service.ServiceError, match=f'process.*{refused[3]}'),
        TestClient(_app(index, 2)),
    ):
        pass

    assert waited_for(lambda: search_processes() == [], FEW), 'a process of the refused start runs on'


def test_a_time_limit_that_passes_as_the_search_ends_does_not_end_its_process(
    index: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The timer's signal, sent to a search process that has just searched and holds no search."""
    with TestClient(_app(index, 1), follow_redirects=False) as running:
        assert answered(running, FOUND)['total'] > 0
        [only] = before = pids()

        os.kill(only, signal.SIGALRM)

        assert answered(running, FOUND)['total'] > 0
        assert pids() == before
        assert _warnings(caplog) == []


# --- what an outside reader found ---


def test_a_search_process_that_hangs_at_the_start_refuses_the_start(
    index: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given one of two search processes that never gets ready, then the start fails when its time is over, and leaves
    no process."""
    monkeypatch.setattr(searching_in, '_START', 6.0)

    with _starting(_app(index, 2)) as (_first, _client, start, _pool):
        error = start.exception(PATIENCE)

        assert isinstance(error, service.ServiceError), repr(error)
        assert '6 s' in str(error)
        assert waited_for(lambda: search_processes() == [], FEW), 'a process of the refused start runs on'


def test_a_start_that_is_called_off_leaves_no_search_process_and_no_store(
    index: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a service whose start waits for a search process that hangs, when the start is called off, then it ends
    before long, with the processes and the store's connections."""
    closed: list[bool] = []
    close = Store.close

    async def closing(self: Store) -> None:
        await close(self)
        closed.append(True)

    monkeypatch.setattr(Store, 'close', closing)
    app = _app(index, 2)

    async def called_off() -> None:
        start = asyncio.ensure_future(app.router.lifespan_context(app).__aenter__())
        async with asyncio.timeout(PATIENCE):
            while not search_processes():
                assert not start.done(), start
                await asyncio.sleep(0.002)
        stop(cast_pid(search_processes()[0]))
        _ = start.cancel()
        with pytest.raises(asyncio.CancelledError):
            _ = await asyncio.wait_for(asyncio.shield(start), FEW)

    asyncio.run(called_off())

    assert closed == [True]
    assert waited_for(lambda: search_processes() == [], FEW), 'a process of the start runs on'


def test_a_search_whose_time_is_over_before_its_process_takes_it_is_not_begun(
    index: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Given a search handed to a process that hangs until the search's time is over, when the process goes on, then
    it does not search for it, and takes the next search."""
    probe = Probe(monkeypatch, tmp_path / 'probe')

    with TestClient(_app(index, 1), follow_redirects=False) as running:
        _limit(monkeypatch, 1.5)
        with stopped(1):
            _unavailable(running.get(f'{SEARCH}zzhang'))
        _limit(monkeypatch, 16.0)

        assert answered(running, FOUND)['total'] > 0
        assert probe.began == 1


def test_a_new_search_process_does_not_search_another_index_put_in_the_place_of_the_one_the_service_checked(
    index: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Given a running service whose index file is replaced by a sound one of another release, when its search process
    dies, then the new one refuses the file, and searches are 503 and never the other release's hits."""
    other = search.build(build_synthetic_second_version(tmp_path / 'synthetic'), tmp_path / 'other')

    with TestClient(_app(index, 1), follow_redirects=False) as running:
        assert answered(running, FOUND)['total'] > 0
        _ = other.replace(index)
        search_processes()[0].kill()

        def refused() -> bool:
            _unavailable(running.get(FOUND))
            return f'{index.name} is not the index' in caplog.text

        assert waited_for(refused), caplog.text
        _unavailable(running.get(FOUND))


def test_a_search_process_that_never_goes_on_is_replaced_and_its_place_is_free_again(
    index: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Given a service with one search process, which hangs with a search in it, when the search's time has long been
    over, then a new process takes its place without anybody's help, and the log says why, once."""
    monkeypatch.setattr(searching_in, '_OVERDUE', 1.0)

    with TestClient(_app(index, 1), follow_redirects=False) as running:
        [stuck] = pids()
        _limit(monkeypatch, 1.0)
        with stopped(1):
            _unavailable(running.get(FOUND))
            _limit(monkeypatch, 16.0)

            _answers_again(running)

            assert stuck not in pids()
        assert [warning for warning in _warnings(caplog) if 'new search processes start' in warning] == [
            'a search did not end within 1 s of its time; new search processes start'
        ]


def test_a_search_that_ended_in_time_has_its_process_kept(
    index: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Given a search that was answered, when the time passes at which one that hangs would be ended, then its process
    is still there."""
    monkeypatch.setattr(searching_in, '_OVERDUE', 0.1)
    _limit(monkeypatch, 1.0)

    with TestClient(_app(index, 1), follow_redirects=False) as running:
        before = pids()
        assert answered(running, FOUND)['total'] > 0

        time.sleep(1.5)

        assert pids() == before
        assert answered(running, FOUND)['total'] > 0
        assert _warnings(caplog) == []
