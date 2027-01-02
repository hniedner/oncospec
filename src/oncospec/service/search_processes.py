"""The processes the searches run in (#178, D41): Python's own process pool, one limit on the searches at once, and what
happens when a search does not end or its process does.

A search takes a processor for itself, so the searches of one process take turns; each process here opens the index
files and only reads them, answers one search at a time, and holds no connection of the store. A place is free again
when the search has ended in its process, not when its request has.
"""

import asyncio
from concurrent.futures import BrokenExecutor
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures import wait
from contextlib import suppress
import gc
import multiprocessing
import os
import signal
import threading
import time
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from typing import final

from oncospec.search import Index
from oncospec.search import SearchError
from oncospec.search import opened
from oncospec.service.tracing import LOG

if TYPE_CHECKING:
    from concurrent.futures import Future
    from multiprocessing.synchronize import Barrier
    from pathlib import Path

    from oncospec.search import Filters
    from oncospec.search import Found
    from oncospec.search import WordMatch

_START: Final = 60.0
"""The longest a start of the processes takes, in seconds: none waits for ever, nor does the service for one."""
_LOOK: Final = 0.1
"""How often a start looks whether it was called off or its time is over, in seconds."""
_OVERDUE: Final = 10.0
"""How long after its time a search may still run, in seconds: by then its process hangs, and is ended."""

# --- in a search process ---

# `no cover`: a search process is killed at its end, so the coverage of a test run cannot see what ran in it. The tests
# hold it from outside; D41 says how far they reach.

_indexes: Final[dict[Path, Index]] = {}
_barriers: Final[list[Barrier]] = []
_searching: Final = threading.Event()


class _OutOfTimeError(Exception):
    """The time of a search is over. No OSError, as TimeoutError is: the package reads one as a fault of the file."""


def _begin(together: Barrier) -> None:  # pragma: no cover
    """What a new search process does first. A Ctrl-C of the terminal is the service's to act on, and a service that was
    killed cannot end its processes, so each watches it."""
    _ = signal.signal(signal.SIGINT, signal.SIG_IGN)
    _ = signal.signal(signal.SIGALRM, _late)
    threading.Thread(target=_end_with_the_service, daemon=True).start()
    _barriers.append(together)


def _late(_signal_number: int, _frame: object) -> None:  # pragma: no cover
    if _searching.is_set():  # else the search ended as its time did, and the error would end the process
        raise _OutOfTimeError


def _end_with_the_service() -> None:  # pragma: no cover
    service = multiprocessing.parent_process()
    if service is not None:
        service.join()
        os._exit(1)


def _open(builds: dict[Path, str]) -> None:  # pragma: no cover
    """Open the indexes, each of the build the service checked, and wait until every process has, so that each process
    takes exactly one of these calls. A process that starts later may find another file in an index's place."""
    [together] = _barriers
    try:
        for path, build in builds.items():
            _indexes[path] = opened(path)
            if _indexes[path].build_id != build:
                raise SearchError(f'{path} is not the index the service opened at its start')
    except SearchError:
        together.abort()
        raise
    _ = together.wait(_START)


def _search(  # noqa: PLR0913, PLR0917 - the index and the search's five parts, handed to a process
    path: Path, text: str, page: tuple[int, int], until: float, filters: Filters | None, match: WordMatch
) -> Found:  # pragma: no cover
    """The search, a page of limit and offset, ended with TimeoutError at `until`, on the clock all processes share: a
    process that takes it late has only what is left, and does not begin it when nothing is."""
    limit, offset = page
    if (left := until - time.monotonic()) <= 0:
        raise TimeoutError
    try:
        try:
            _searching.set()
            _ = signal.setitimer(signal.ITIMER_REAL, max(left, 0.001))  # one of 0 sets none
            return _indexes[path].search(text, limit=limit, offset=offset, filters=filters, match=match)
        finally:
            _searching.clear()
            _ = signal.setitimer(signal.ITIMER_REAL, 0)
    except _OutOfTimeError:
        raise TimeoutError from None


# --- in the service ---


class ProcessEndedError(SearchError):
    """The process a search ran in has ended; the log says so once."""


def _errors(opening: list[Future[None]], called_off: threading.Event) -> list[BaseException | None]:
    """What each process says of its start, once all have; one error where the start is called off or takes too long."""
    until = time.monotonic() + _START
    while wait(opening, _LOOK).not_done:
        if called_off.is_set() or time.monotonic() > until:
            return [SearchError(f'not every one was ready within {_START:g} s')]
    return [ready.exception() for ready in opening]


def _started(number: int, builds: dict[Path, str], called_off: threading.Event) -> ProcessPoolExecutor:
    """A pool of `number` processes that all have the indexes open, `builds` by their files; else SearchError, and none
    is left."""
    context = multiprocessing.get_context('spawn')
    pool: ProcessPoolExecutor | None = None
    try:
        together = context.Barrier(number)
        pool = ProcessPoolExecutor(number, mp_context=context, initializer=_begin, initargs=(together,))
        opening = [pool.submit(_open, builds) for _ in range(number)]
        # The pool watches a new process from its next task on: without one, nobody saw the last process die here.
        _ = pool.submit(int)
        errors = _errors(opening, called_off)
    except (RuntimeError, OSError) as error:  # the system has no process, thread, file or semaphore for it
        errors = [error]
    if pool is not None and not any(errors):
        return pool
    if pool is not None:
        pool.kill_workers()
    # A broken pool or barrier, each a RuntimeError of its own kind, only says that a process has ended.
    reasons = [error for error in errors if isinstance(error, SearchError | OSError) or type(error) is RuntimeError]
    raise SearchError(
        f'no search process can start: {reasons[0]}' if reasons else 'a search process ended at its start'
    )


@final
class SearchProcesses:
    """`number` search processes over index files, given with the build of each, and a place for each."""

    def __init__(self, number: int, builds: dict[Path, str]) -> None:
        self._number: Final = number
        self._builds: Final = builds
        self._called_off: Final = threading.Event()
        self._free: Final = asyncio.Semaphore(number)
        self._pool: asyncio.Task[ProcessPoolExecutor] | None = self._start()

    def _start(self) -> asyncio.Task[ProcessPoolExecutor]:
        return asyncio.create_task(self._launched())

    async def _launched(self) -> ProcessPoolExecutor:
        try:
            return await asyncio.to_thread(_started, self._number, self._builds, self._called_off)
        except RuntimeError as error:  # the system has no thread to start them in
            raise SearchError(f'no search process can start: {error}') from error

    async def ready(self) -> None:
        """Wait until every process can search; SearchError where one cannot. A start whose waiter is cancelled
        goes on until `close` calls it off: only then is it known what there is to end."""
        _ = await asyncio.shield(cast('asyncio.Task[ProcessPoolExecutor]', self._pool))

    async def search(  # noqa: PLR0913 - the search's four parts and its two times
        self,
        path: Path,
        text: str,
        page: tuple[int, int],
        begin_by: float,
        until: float,
        *,
        filters: Filters | None = None,
        match: WordMatch = 'any',
    ) -> Found:
        """The search of `text` in the index at `path` by `match`, narrowed by `filters`, a page of limit and offset,
        begun by `begin_by` and ended by `until` on the loop's clock; else TimeoutError. ProcessEndedError where its
        process ended meanwhile."""
        async with asyncio.timeout_at(begin_by):
            _ = await self._free.acquire()
        pool = cast('asyncio.Task[ProcessPoolExecutor]', self._pool)
        try:
            running = await self._begun(pool, path, text, page, begin_by, until, filters, match)
            return await asyncio.wrap_future(running)
        except BrokenExecutor as error:
            self._start_anew(pool, 'a search process has ended; the searches that ran have no answer')
            raise ProcessEndedError('its search process has ended') from error
        except SearchError as error:
            if pool.exception() is not None:  # the next search tries it again
                self._start_anew(pool, str(error))
                raise ProcessEndedError(str(error)) from error
            raise

    async def _begun(  # noqa: PLR0913, PLR0917 - the pool, the search's four parts and its two times
        self,
        pool: asyncio.Task[ProcessPoolExecutor],
        path: Path,
        text: str,
        page: tuple[int, int],
        begin_by: float,
        until: float,
        filters: Filters | None,
        match: WordMatch,
    ) -> Future[Found]:
        """The search handed to a process, with the place it keeps until it has ended there."""
        loop = asyncio.get_running_loop()
        try:
            async with asyncio.timeout_at(begin_by):
                processes = await asyncio.shield(pool)
            running = processes.submit(_search, path, text, page, until, filters, match)
        except BaseException:
            self._free.release()
            raise

        overdue = loop.call_at(until + _OVERDUE, self._end_stuck, pool)

        def over() -> None:
            overdue.cancel()
            self._free.release()

        def ended(_search: Future[Found]) -> None:
            with suppress(RuntimeError):  # the loop is closed: the service has stopped before the search did
                _ = loop.call_soon_threadsafe(over)

        running.add_done_callback(ended)
        return running

    def _end_stuck(self, pool: asyncio.Task[ProcessPoolExecutor]) -> None:
        """End `pool`'s processes, one of which hangs with a search, and with them the searches that keep places."""
        self._start_anew(pool, f'a search did not end within {_OVERDUE:g} s of its time')
        pool.result().kill_workers()

    def _start_anew(self, pool: asyncio.Task[ProcessPoolExecutor], reason: str) -> None:
        """Start new processes in place of `pool`'s, once, however many searches find that they have ended."""
        if self._pool is pool:
            LOG.warning('%s; new search processes start', reason)
            self._pool = self._start()

    async def close(self) -> None:
        """End the processes at once, also one that is searching or not ready yet: they only read."""
        self._called_off.set()
        pool, self._pool = cast('asyncio.Task[ProcessPoolExecutor]', self._pool), None
        with suppress(SearchError):
            (await pool).kill_workers()
        del pool
        _ = gc.collect()  # gives the pool's semaphores back now: a service that SIGTERM ends does not come to it
