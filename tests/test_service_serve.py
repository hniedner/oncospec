# pyright: reportAny=false
"""Behaviour of `oncospec serve` as a command: what its access log says about a request, whatever the request holds
(#85), and what `--search` serves and refuses to start with (#42). The process tests start the command, send bytes over
a socket and read what it wrote.
"""

from contextlib import contextmanager
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
from typing import TYPE_CHECKING
from typing import Final

import pytest
import uvicorn

from oncospec import search
from oncospec.cli import main
from tests.service_support import free_port
from tests.service_support import serving_process
from tests.store_support import build_synthetic_second_version
from tests.test_service_problems import locked_table

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Generator
    from pathlib import Path

    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

FORWARDED: Final = '203.0.113.7'
"""An address of the documentation range (RFC 5737), which no connection here comes from."""


@contextmanager
def served() -> Generator[tuple[int, list[bytes]]]:
    """`oncospec serve` on a free port, in an environment that would trust forwarded headers from any peer: its port,
    and, once the block has ended and the process has stopped, the lines it wrote."""
    port = free_port()
    command = [sys.executable, '-c', 'from oncospec.cli import main; raise SystemExit(main())']
    env = os.environ | {'FORWARDED_ALLOW_IPS': '*'}
    with serving_process([*command, 'serve', '--port', str(port)], env) as lines:
        yield port, lines


def send(port: int, target: bytes, *headers: bytes) -> bytes:
    """A GET of the raw `target` with `headers`; the status line answered."""
    head = b''.join(header + b'\r\n' for header in (b'Host: localhost', b'Connection: close', *headers))
    with socket.create_connection(('127.0.0.1', port), timeout=10) as connection:
        connection.sendall(b'GET ' + target + b' HTTP/1.1\r\n' + head + b'\r\n')
        answer = b''
        while data := connection.recv(65536):
            answer += data
    return answer.split(b'\r\n', 1)[0]


def access_line(lines: list[bytes], marker: bytes) -> bytes:
    found = [line for line in lines if marker in line]
    assert len(found) == 1, f'one access line with {marker!r}: {lines}'
    return found[0].rstrip(b'\n')


@pytest.mark.parametrize('header', [b'X-Forwarded-For', b'x-forwarded-for'])
def test_the_access_log_names_the_connections_address_whatever_forwarded_header_the_request_carries(
    loaded: State, reader: Reader, header: bytes
) -> None:
    """Given a request from 127.0.0.1 with `X-Forwarded-For`, when the command serves it, then its access log line
    names 127.0.0.1 and not the address in the header, even with `FORWARDED_ALLOW_IPS=*` in the environment."""
    del loaded, reader

    with served() as (port, lines):
        status = send(port, b'/platform/limits?', header + b': ' + FORWARDED.encode())

    assert status == b'HTTP/1.1 200 OK'
    line = access_line(lines, b'/platform/limits')
    assert b'127.0.0.1:' in line, line
    assert FORWARDED.encode() not in line, line


LOGGED: Final = """
import logging
import logging.config

import uvicorn

from oncospec.cli import main


def run(app, **options):
    logging.config.dictConfig(options['log_config'])
    path = '/before' + chr(27) + '[31m' + ''.join(map(chr, range(0x7F, 0x100))) + chr(10) + 'after'
    logging.getLogger('uvicorn.access').info('%s - "%s %s HTTP/%s" %d', '127.0.0.1:1', 'GET', path, '1.1', 200)


uvicorn.run = run
raise SystemExit(main(['serve']))
"""
"""`oncospec serve` with `uvicorn.run` replaced by one access log record, written through the logging configuration the
command passes to uvicorn."""


def test_the_access_log_writes_no_unprintable_character_of_a_path_raw(loaded: State, reader: Reader) -> None:
    """Given the access log as `oncospec serve` configures it, when it logs a path holding an ANSI escape, DEL, the
    characters 0x80 to 0xFF and a line break, then it writes one line of printable ASCII that keeps the text around
    them. A process's configuration is tested: the server's HTTP parser refuses such a request before it is logged."""
    del loaded, reader

    done = subprocess.run(  # noqa: S603
        [sys.executable, '-c', LOGGED], capture_output=True, timeout=30, check=False
    )

    assert done.returncode == 0, done.stderr
    written = done.stdout.removesuffix(b'\n')
    assert not set(written) - set(range(0x20, 0x7F)), written
    assert b'before' in written, written
    assert b'after' in written, written


def test_serve_with_search_answers_from_the_index_in_the_directory(
    loaded: State, reader: Reader, tmp_path: Path
) -> None:
    del loaded, reader
    _ = search.build(tmp_path / 'state', tmp_path / 'index')
    port = free_port()
    command = [sys.executable, '-c', 'from oncospec.cli import main; raise SystemExit(main())']
    command += ['serve', '--port', str(port), '--search', str(tmp_path / 'index')]

    with serving_process(command, dict(os.environ)):
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
        try:
            connection.request('GET', '/terminology/ncit@26.09d/concepts:search?q=neoplasm&match=any')
            response = connection.getresponse()
            status, body = response.status, response.read()
        finally:
            connection.close()

    assert status == 200, body
    assert json.loads(body)['total'] > 0


def _no_directory(directory: Path, _index: Path, _other: Path) -> str:
    shutil.rmtree(directory)
    return str(directory)


def _a_file(directory: Path, _index: Path, _other: Path) -> str:
    shutil.rmtree(directory)
    _ = directory.write_bytes(b'')
    return str(directory)


def _damaged(_directory: Path, index: Path, _other: Path) -> str:
    data = index.read_bytes()
    _ = index.write_bytes(data[: len(data) // 2])
    return index.name


def _no_digest(_directory: Path, index: Path, _other: Path) -> str:
    index.with_name(f'{index.name}.sha256').unlink()
    return index.name


def _of_another_state(_directory: Path, index: Path, other: Path) -> str:
    """The index of another state, with its digest, under this state's name."""
    _ = other.replace(index)
    digest = other.with_name(f'{other.name}.sha256').read_text(encoding='ascii').split()[0]
    _ = index.with_name(f'{index.name}.sha256').write_text(f'{digest}  {index.name}\n', encoding='ascii')
    return index.name


def _unreadable_file(_directory: Path, index: Path, _other: Path) -> str:
    index.chmod(0o000)
    return index.name


def _unreadable_directory(directory: Path, _index: Path, _other: Path) -> str:
    directory.chmod(0o000)
    return str(directory)


REFUSED: Final[dict[str, Callable[[Path, Path, Path], str]]] = {
    'the directory does not exist': _no_directory,
    'the directory is a file': _a_file,
    'an index is cut short': _damaged,
    'an index has no digest': _no_digest,
    "an index holds another state's names": _of_another_state,
    'an index may not be read': _unreadable_file,
    'the directory may not be read': _unreadable_directory,
}


@pytest.mark.parametrize('spoil', REFUSED.values(), ids=REFUSED.keys())
def test_serve_refuses_to_start_with_a_search_directory_it_cannot_serve_from(
    loaded: State,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    spoil: Callable[[Path, Path, Path], str],
) -> None:
    """Given a loaded state and a `--search` that is missing, or whose index is damaged, another state's or unreadable,
    when `oncospec serve` runs, then it returns 1 with one line on stderr naming the directory or the file, and no
    server is started."""
    del loaded

    def started(*_args: object, **_kwargs: object) -> None:
        raise AssertionError('a server was started')

    monkeypatch.setattr(uvicorn, 'run', started)
    directory = tmp_path / 'index'
    index = search.build(tmp_path / 'state', directory)
    other = search.build(build_synthetic_second_version(tmp_path / 'synthetic'), tmp_path / 'other')
    named = spoil(directory, index, other)
    try:
        status = main(['serve', '--port', '0', '--search', str(directory)])
    finally:
        for path in (directory, index):  # the directory first, so that the file in it can be reached
            if path.exists():
                path.chmod(0o755)

    assert status == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1, err
    assert named in err
    assert 'Traceback' not in err


def test_serve_with_search_refuses_to_start_where_the_store_does_not_list_its_states(
    loaded: State, database: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a catalogue that answers no reader, then exit status 1 and one line that says what is away, as for a store
    that cannot be connected to."""
    del loaded
    (tmp_path / 'index').mkdir()

    with locked_table(database, 'oncospec.states'):
        status = main(['serve', '--port', '0', '--search', str(tmp_path / 'index')])

    assert status == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1, err
    assert 'PostgreSQL' in err
