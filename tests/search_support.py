"""Helpers for the tests of searches in processes of their own (#178).

Signals go only to processes that are the test's own: the search processes of an app started in the test's process
(`multiprocessing.active_children()`), and a service the test started with what that service started (its process
group, which is new for each). No process is looked up by its name.
"""

from contextlib import contextmanager
from contextlib import suppress
from dataclasses import dataclass
import http.client
import multiprocessing
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from typing import final

from tests.service_support import free_port

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Generator
    from multiprocessing.process import BaseProcess
    from typing import IO

    import pytest

PATIENCE: Final = 30.0
"""The longest any wait here lasts; no passing test reaches it."""
_PROBE: Final = Path(__file__).parent / 'search_probe'


def waited_for(true: Callable[[], object], seconds: float = PATIENCE) -> bool:
    """Whether `true` came to hold within `seconds`."""
    until = time.monotonic() + seconds
    while not true():
        if time.monotonic() > until:
            return False
        time.sleep(0.002)
    return True


def search_processes() -> list[BaseProcess]:
    """The processes this test's process started through `multiprocessing` and that still run."""
    return multiprocessing.active_children()


def pids() -> set[int]:
    return {process.pid for process in search_processes() if process.pid is not None}


def _state_of(pid: int) -> str:
    command = ['ps', '-o', 'stat=', '-p', str(pid)]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=PATIENCE).stdout.strip()  # noqa: S603


def stop(pid: int) -> None:
    """SIGSTOP the process and see it stopped. macOS can lose a stop sent to a process that is still starting its
    program, so it is sent again until the process shows it."""

    def held() -> bool:
        os.kill(pid, signal.SIGSTOP)
        return _state_of(pid).startswith('T')

    assert waited_for(held), f'process {pid} did not stop: {_state_of(pid)!r}'


@contextmanager
def stopped(expected: int, beside: set[int] | None = None) -> Generator[None]:
    """The `expected` search processes stopped (SIGSTOP) until the block ends: a search sent to one stays running.
    Those of `beside`, another service's, are left alone."""
    processes = [process for process in search_processes() if process.pid not in (beside or set[int]())]
    assert len(processes) == expected, f'{len(processes)} search processes run, not {expected}'
    try:
        for process in processes:
            stop(cast_pid(process))
        yield
    finally:
        go_on(processes)


def cast_pid(process: BaseProcess) -> int:
    assert process.pid is not None
    return process.pid


def go_on(processes: list[BaseProcess]) -> None:
    for process in processes:
        if process.exitcode is None:
            with suppress(ProcessLookupError):
                os.kill(cast_pid(process), signal.SIGCONT)


@final
class Probe:
    """The searches in search processes started after this was made, watched and held (tests/search_probe)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
        folder.mkdir()
        self._folder: Final = folder
        path = os.environ.get('PYTHONPATH')
        monkeypatch.setenv('PYTHONPATH', f'{_PROBE}{os.pathsep}{path}' if path else str(_PROBE))
        monkeypatch.setenv('ONCOSPEC_TEST_PROBE', str(folder))

    def _said(self) -> list[str]:
        log = self._folder / 'searches'
        return log.read_text(encoding='ascii').split() if log.exists() else []

    @property
    def began(self) -> int:
        return self._said().count('began')

    @property
    def most(self) -> int:
        """The most searches that ran at the same moment."""
        running = most = 0
        for word in self._said():
            running += 1 if word == 'began' else -1
            most = max(most, running)
        return most

    def wait_began(self, count: int) -> bool:
        return waited_for(lambda: self.began >= count, 15)

    def hold(self) -> None:
        (self._folder / 'hold').touch()

    def release(self) -> None:
        (self._folder / 'hold').unlink(missing_ok=True)

    @contextmanager
    def holding(self) -> Generator[None]:
        """Every search held until released; all are released when the block ends."""
        self.hold()
        try:
            yield
        finally:
            self.release()


@contextmanager
def locked_index(path: Path) -> Generator[None]:
    """The index file locked by the test's own connection: a search of it runs, and does not end, until the block
    does (SQLite's own wait, a minute at most)."""
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        _ = connection.execute('begin exclusive')
        yield
    finally:
        connection.close()


@dataclass(frozen=True)
class Process:
    """A process of a started service's group."""

    pid: int
    parent: int
    command: str


def group_of(leader: int) -> list[Process]:
    """The processes that run in the group `leader` leads; ended ones that nobody has collected yet do not count."""
    command = ['ps', '-A', '-ww', '-o', 'pid=,ppid=,pgid=,stat=,args=']
    listed = str(subprocess.run(command, capture_output=True, text=True, check=True, timeout=PATIENCE).stdout)  # noqa: S603
    found: list[Process] = []
    for line in listed.splitlines():
        pid, parent, group, state, command = [*line.split(maxsplit=4), ''][:5]
        if int(group) == leader and not state.startswith('Z'):
            found.append(Process(int(pid), int(parent), command))
    return found


def searchers_of(service: int) -> list[int]:
    """The search processes of the started service: its children that `multiprocessing` spawned."""
    return [
        process.pid
        for process in group_of(service)
        if process.parent == service and '--multiprocessing-fork' in process.command
    ]


@final
class Service:
    """`oncospec serve` as a process that leads a group of its own, with what it has written."""

    def __init__(self, arguments: list[str]) -> None:
        self.port: Final = free_port()
        command = [sys.executable, '-c', 'from oncospec.cli import main; raise SystemExit(main())']
        self.process: Final = subprocess.Popen(  # noqa: S603
            [*command, 'serve', '--port', str(self.port), *arguments],
            env=os.environ | {'PYTHONUNBUFFERED': '1'},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self.written: Final[list[bytes]] = []
        self.running: Final = threading.Event()
        self._reader: Final = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in cast('IO[bytes]', self.process.stdout):
            self.written.append(line)
            if b'Uvicorn running on' in line:
                self.running.set()

    @property
    def output(self) -> bytes:
        return b''.join(self.written)

    def wait_running(self) -> None:
        assert waited_for(lambda: self.running.is_set() or self.process.poll() is not None), self.output
        assert self.running.is_set(), f'the service did not start: {self.output!r}'

    def get(self, path: str) -> int:
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=PATIENCE)
        try:
            connection.request('GET', path)
            response = connection.getresponse()
            _ = response.read()
            return response.status
        finally:
            connection.close()

    def end(self) -> None:
        """Kill whatever of the group still runs, and collect the service."""
        with suppress(ProcessLookupError, PermissionError):  # PermissionError: macOS, where only zombies are left
            os.killpg(self.process.pid, signal.SIGKILL)
        _ = self.process.wait(PATIENCE)
        self._reader.join(PATIENCE)


@contextmanager
def service(*arguments: str) -> Generator[Service]:
    """A `Service` with `arguments`, not waited for; its whole group is gone when the block ends."""
    started = Service(list(arguments))
    try:
        yield started
    finally:
        started.end()
