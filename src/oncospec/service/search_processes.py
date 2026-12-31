"""The processes the searches run in (#178, D41): Python's own process pool, one limit on the searches at once, and what
happens when a search does not end or its process does.

A search takes a processor for itself, so the searches of one process take turns; each process here opens the index
files read-only, answers one search at a time, and holds no connection of the store. A place is free again when the
search has ended in its process, not when its request has.
"""

import asyncio
from concurrent.futures import BrokenExecutor
from concurrent.futures import ProcessPoolExecutor
from contextlib import suppress
import gc
import multiprocessing
import os
import signal
import threading
from typing import TYPE_CHECKING
from typing import Final
from typing import final

from oncospec.search import Index
from oncospec.search import SearchError
from oncospec.search import opened
from oncospec.service.tracing import LOG

if TYPE_CHECKING:
    from concurrent.futures import Future
    from multiprocessing.synchronize import Barrier
    from pathlib import Path

    from oncospec.search import Found

_START: Final = 60.0
"""The longest the processes wait for each other at the start, in seconds, so that none waits for ever."""

# --- in a search process ---

_indexes: Final[dict[Path, Index]] = {}
_barriers: Final[list[Barrier]] = []


def _begin(together: Barrier) -> None:
    """What a new search process does first. A Ctrl-C of the terminal is the service's to act on, and a service that was
    killed cannot end its processes, so each watches it."""
    _ = signal.signal(signal.SIGINT, signal.SIG_IGN)
    _ = signal.signal(signal.SIGALRM, _late)
    threading.Thread(target=_end_with_the_service, daemon=True).start()
    _barriers.append(together)


def _late(_signal_number: int, _frame: object) -> None:
    raise TimeoutError


def _end_with_the_service() -> None:
    service = multiprocessing.parent_process()
    if service is not None:
        service.join()
        os._exit(1)


def _open(paths: list[Path]) -> None:
    """Open the indexes and wait until every process has, so that each process takes exactly one of these calls."""
    [together] = _barriers
    try:
        _indexes.update({path: opened(path) for path in paths})
    except SearchError:
        together.abort()
        raise
    _ = together.wait(_START)


def _search(path: Path, text: str, page: tuple[int, int], seconds: float) -> Found:
    """The search, a page of limit and offset, ended with TimeoutError after `seconds`."""
    _ = signal.setitimer(signal.ITIMER_REAL, max(seconds, 0.001))
    try:
        limit, offset = page
        return _indexes[path].search(text, limit=limit, offset=offset)
    finally:
        _ = signal.setitimer(signal.ITIMER_REAL, 0)


# --- in the service ---


class ProcessEndedError(SearchError):
    """The process a search ran in has ended; the log says so once."""


def _started(number: int, paths: list[Path]) -> ProcessPoolExecutor:
    """A pool of `number` processes that all have the indexes of `paths` open; else SearchError, and none is left."""
    context = multiprocessing.get_context('spawn')
    pool = ProcessPoolExecutor(number, mp_context=context, initializer=_begin, initargs=(context.Barrier(number),))
    try:
        errors = [ready.exception() for ready in [pool.submit(_open, paths) for _ in range(number)]]
    except BrokenExecutor as error:
        errors = [error]
    if not any(errors):
        return pool
    _end(pool)
    reasons = [error for error in errors if isinstance(error, SearchError)]
    raise reasons[0] if reasons else SearchError('a search process ended while it was starting')


def _end(pool: ProcessPoolExecutor) -> None:
    """End the processes at once, also one that is searching: they only read."""
    pool.kill_workers()
    pool.shutdown()


@final
class SearchProcesses:
    """`number` search processes over the index files `paths`, and a place for each."""

    def __init__(self, number: int, paths: list[Path]) -> None:
        self._number: Final = number
        self._paths: Final = paths
        self._free: Final = asyncio.Semaphore(number)
        self._pool: asyncio.Task[ProcessPoolExecutor] = self._start()

    def _start(self) -> asyncio.Task[ProcessPoolExecutor]:
        return asyncio.create_task(asyncio.to_thread(_started, self._number, self._paths))

    async def ready(self) -> None:
        """Wait until every process can search; SearchError where one cannot."""
        _ = await self._pool

    async def search(self, path: Path, text: str, page: tuple[int, int], begin_by: float, until: float) -> Found:
        """The search of `text` in the index at `path`, a page of limit and offset, begun by `begin_by` and ended by
        `until` on the loop's clock; else TimeoutError. ProcessEndedError where its process ended meanwhile."""
        async with asyncio.timeout_at(begin_by):
            _ = await self._free.acquire()
        pool = self._pool
        try:
            running = await self._begun(pool, path, text, page, begin_by, until)
            return await asyncio.wrap_future(running)
        except BrokenExecutor as error:
            self._start_anew(pool)
            raise ProcessEndedError('its search process has ended') from error
        except SearchError:
            if pool.exception() is not None:  # new processes could not start; the next search tries again
                self._start_anew(pool)
            raise

    async def _begun(  # noqa: PLR0913, PLR0917 - the pool, the search's three parts and its two times
        self,
        pool: asyncio.Task[ProcessPoolExecutor],
        path: Path,
        text: str,
        page: tuple[int, int],
        begin_by: float,
        until: float,
    ) -> Future[Found]:
        """The search handed to a process, with the place it keeps until it has ended there."""
        loop = asyncio.get_running_loop()
        try:
            async with asyncio.timeout_at(begin_by):
                processes = await asyncio.shield(pool)
            running = processes.submit(_search, path, text, page, until - loop.time())
        except BaseException:
            self._free.release()
            raise

        def ended(_search: Future[Found]) -> None:
            with suppress(RuntimeError):  # the loop is closed: the service has stopped before the search did
                _ = loop.call_soon_threadsafe(self._free.release)

        running.add_done_callback(ended)
        return running

    def _start_anew(self, pool: asyncio.Task[ProcessPoolExecutor]) -> None:
        """Start new processes in place of `pool`'s, once, however many searches find that they have ended."""
        if self._pool is pool:
            LOG.warning('a search process has ended; the searches that ran have no answer, and new processes start')
            self._pool = self._start()

    async def close(self) -> None:
        pool = self._pool
        del self._pool
        with suppress(SearchError):
            _end(await pool)
        del pool
        _ = gc.collect()  # gives the pool's semaphores back now: a service that SIGTERM ends does not come to it
