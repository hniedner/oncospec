"""`oncospec`: `build ncit <source.owl> <state-dir> (--history <zip> | --without-history)`,
`build cadsr <export.zip> <state-dir>`, `load <state-dir>`, `activate <source@version>`, `serve`.

A source is a terminology (`ncit`) or a registry (`cadsr`); `load` and `activate` take a state of either.

`load` and `activate` reach PostgreSQL through the standard libpq variables (`PGHOST`, `PGPORT`, `PGUSER`,
`PGPASSWORD`, `PGDATABASE`), which asyncpg reads itself.
"""

import argparse
import asyncio
import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING

import asyncpg

from oncospec import cadsr
from oncospec import ncit
from oncospec import service
from oncospec import store
from oncospec.states import BuildError

if TYPE_CHECKING:
    from collections.abc import Sequence


class _Arguments(argparse.Namespace):
    command: str = ''
    terminology: str = ''
    source: Path = Path()
    state_dir: Path = Path()
    history: Path | None = None
    without_history: bool = False
    state: tuple[str, str] = ('', '')
    host: str = ''
    port: int = 0


def _state(text: str) -> tuple[str, str]:
    """`source@version` as its two non-empty parts."""
    source, at, version = text.partition('@')
    if not (at and source and version):
        raise argparse.ArgumentTypeError(f'{text!r} is not <source>@<version>')
    return source, version


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='oncospec')
    commands = parser.add_subparsers(required=True)
    builder = commands.add_parser('build', help='build a content state from a release file')
    builder.set_defaults(command='build')
    _ = builder.add_argument('terminology', choices=['ncit', 'cadsr'])
    _ = builder.add_argument('source', type=Path)
    _ = builder.add_argument('state_dir', type=Path)
    choice = builder.add_mutually_exclusive_group()
    _ = choice.add_argument('--history', type=Path, help="ncit: the release's subset_cumulative_history_<v>.zip")
    _ = choice.add_argument('--without-history', action='store_true', help='ncit: a release without that file')
    loader = commands.add_parser('load', help='load a built content state into PostgreSQL')
    loader.set_defaults(command='load')
    _ = loader.add_argument('state_dir', type=Path)
    activator = commands.add_parser('activate', help='make a loaded content state the current one')
    activator.set_defaults(command='activate')
    _ = activator.add_argument('state', type=_state, metavar='source@version')
    server = commands.add_parser('serve', help='serve the loaded content states over HTTP')
    server.set_defaults(command='serve')
    _ = server.add_argument('--host', default='127.0.0.1')
    _ = server.add_argument('--port', type=int, default=8000)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; 0 on success, 1 with the reason on stderr when it is refused or PostgreSQL cannot be reached."""
    args = _parser().parse_args(argv, namespace=_Arguments())
    try:
        if args.command == 'build':
            _build(args)
        elif args.command == 'serve':
            service.serve(args.host, args.port)
        else:
            asyncio.run(_store(args))
    except (BuildError, store.StoreError, service.ServiceError) as error:
        _ = sys.stderr.write(f'{error}\n')
        return 1
    return 0


def _build(args: _Arguments) -> None:
    """Build a state; NCIt needs exactly one history choice, which is never guessed, and caDSR takes none."""
    chosen = args.history is not None or args.without_history
    if args.terminology == 'cadsr':
        if chosen:
            flag = '--history' if args.history is not None else '--without-history'
            raise BuildError(f'build cadsr: {flag} is for ncit only; a caDSR export has no history file')
        cadsr.build(args.source, args.state_dir)
    elif not chosen:
        raise BuildError("build ncit: give --history <the release's history zip> or --without-history")
    else:
        ncit.build(args.source, args.state_dir, history=args.history)


async def _store(args: _Arguments) -> None:
    connection = await _connect()
    target = str(args.state_dir) if args.command == 'load' else '@'.join(args.state)
    try:
        if args.command == 'load':
            await store.load(connection, args.state_dir)
        else:
            await store.activate(connection, *args.state)
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError) as error:  # the server's, or a read cut short
        raise store.StoreError(f'{target}: {type(error).__name__}: {" ".join(str(error).split())}') from error
    finally:
        await connection.close()


async def _connect() -> asyncpg.Connection:
    try:
        return await asyncpg.connect()
    except (OSError, ValueError, asyncpg.PostgresError) as error:  # ValueError: a PG* variable it cannot use
        server = f'{os.environ.get("PGHOST", "localhost")}:{os.environ.get("PGPORT", "5432")}'
        raise store.StoreError(f'cannot connect to PostgreSQL at {server}: {error}') from error
