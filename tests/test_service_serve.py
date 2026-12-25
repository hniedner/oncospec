# pyright: reportAny=false
"""Behaviour of `oncospec serve` as a process (#85): what its access log says about a request, whatever the request
holds. The test starts the command, sends bytes over a socket and reads what the process wrote.
"""

from contextlib import contextmanager
import os
import socket
import subprocess
import sys
import threading
from typing import TYPE_CHECKING
from typing import Final

import pytest

if TYPE_CHECKING:
    from collections.abc import Generator

    from oncospec.store import State
    from tests.service_support import Reader

FORWARDED: Final = '203.0.113.7'
"""An address of the documentation range (RFC 5737), which no connection here comes from."""


def _free_port() -> int:
    with socket.create_server(('127.0.0.1', 0)) as listener:
        return int(listener.getsockname()[1])


@contextmanager
def served() -> Generator[tuple[int, list[bytes]]]:
    """`oncospec serve` on a free port, in an environment that would trust forwarded headers from any peer: its port,
    and, once the block has ended and the process has stopped, the lines it wrote."""
    port = _free_port()
    command = [sys.executable, '-c', 'from oncospec.cli import main; raise SystemExit(main())']
    lines: list[bytes] = []
    process = subprocess.Popen(  # noqa: S603
        [*command, 'serve', '--port', str(port)],
        env=os.environ | {'FORWARDED_ALLOW_IPS': '*', 'PYTHONUNBUFFERED': '1'},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    watchdog = threading.Timer(30, process.kill)
    watchdog.start()
    try:
        assert process.stdout is not None
        while not (lines and b'Uvicorn running on' in lines[-1]):
            line = process.stdout.readline()
            assert line, f'the service did not start: {b"".join(lines)!r}'
            lines.append(line)
        yield port, lines
    finally:
        process.terminate()
        rest, _ = process.communicate(timeout=20)
        watchdog.cancel()
        lines += rest.splitlines(keepends=True)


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
