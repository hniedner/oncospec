"""`oncospec`: `build ncit <source.owl> <state-dir> (--history <zip> | --without-history)`,
`build cadsr <export.zip> <state-dir>`, `load <state-dir>`, `index <state-dir> <directory>`,
`index-meaning <state-dir> <model-dir>`, `activate <source@version>`, `serve`.

A source is a terminology (`ncit`) or a registry (`cadsr`); `load` and `activate` take a state of either.

`load`, `index-meaning` and `activate` reach PostgreSQL through the standard libpq variables (`PGHOST`, `PGPORT`,
`PGUSER`, `PGPASSWORD`, `PGDATABASE`).
"""

import argparse
import asyncio
import getpass
import os
from pathlib import Path
import signal
import sys
import time
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

import asyncpg

from oncospec import cadsr
from oncospec import maps
from oncospec import meaning
from oncospec import ncit
from oncospec import search
from oncospec import service
from oncospec import store
from oncospec.connections import Connections
from oncospec.service.terminology import TERMINOLOGY
from oncospec.states import BuildError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from terminology_semantic_index.embeddings import EmbeddingProvider


_MOST_PROCESSES: Final = 16
_WITHOUT_MAPS: Final = 'ONCOSPEC_WITHOUT_MAPS'
_SAY_EVERY: Final = 60.0
"""How often a long build says how far it is, in seconds."""


class _Arguments(argparse.Namespace):
    command: str = ''
    terminology: str = ''
    source: Path = Path()
    state_dir: Path = Path()
    directory: Path = Path()
    history: Path | None = None
    without_history: bool = False
    state: tuple[str, str] = ('', '')
    host: str = ''
    port: int = 0
    pages: Path | None = None
    search: Path | None = None
    search_processes: int = 0
    model: Path | None = None
    without_maps: list[str] | None = None


def _state(text: str) -> tuple[str, str]:
    """`source@version` as its two non-empty parts."""
    source, at, version = text.partition('@')
    if not (at and source and version):
        raise argparse.ArgumentTypeError(f'{text!r} is not <source>@<version>')
    return source, version


def _processes(text: str) -> int:
    if not text.isdecimal() or not 1 <= int(text) <= _MOST_PROCESSES:
        raise argparse.ArgumentTypeError(f'{text!r} is not a number from 1 to {_MOST_PROCESSES}')
    return int(text)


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
    indexer = commands.add_parser('index', help="write the search index of a built terminology state's names")
    indexer.set_defaults(command='index')
    _ = indexer.add_argument('state_dir', type=Path)
    _ = indexer.add_argument('directory', type=Path, help='a folder the service may read and not write')
    nearer = commands.add_parser(
        'index-meaning', help='make the index of a loaded terminology state to search by meaning'
    )
    nearer.set_defaults(command='index-meaning')
    _ = nearer.add_argument('state_dir', type=Path)
    _ = nearer.add_argument('model', type=Path, help="the folder of the model's two files (README)")
    activator = commands.add_parser('activate', help='make a loaded content state the current one')
    activator.set_defaults(command='activate')
    _ = activator.add_argument('state', type=_state, metavar='source@version')
    _add_serve(commands.add_parser('serve', help='serve the loaded content states over HTTP'))
    return parser


def _add_serve(server: argparse.ArgumentParser) -> None:
    server.set_defaults(command='serve')
    _ = server.add_argument(
        '--host',
        default='127.0.0.1',
        help="""the address to listen on (default: %(default)s, only this computer); another one opens the service,
        without a login and unencrypted, to everybody in that network""",
    )
    _ = server.add_argument('--port', type=int, default=8000)
    _ = server.add_argument('--pages', type=Path, help='also answer the web pages built in this folder (web/build)')
    _ = server.add_argument('--search', type=Path, help='also search, with the index files (`index`) in this folder')
    _ = server.add_argument(
        '--search-processes',
        type=_processes,
        default=service.SEARCH_PROCESSES,
        help='with --search: how many searches run at once, each in a process of its own (default: %(default)s)',
    )
    _ = server.add_argument(
        '--meaning', type=Path, dest='model', help='also search by meaning, with the model in this folder'
    )
    _ = server.add_argument(
        '--without-maps',
        action='append',
        metavar='SET',
        help=(
            f'do not serve this map set, once for each ({", ".join(maps.SETS)}; also {_WITHOUT_MAPS}, separated by '
            "commas): A10's reads, the list of states and the pages leave it out; a concept's full view does not"
        ),
    )


def _withheld(options: list[str] | None) -> frozenset[str]:
    """The map sets the option and the variable name, together: neither takes a set back that the other withholds."""
    named = os.environ.get(_WITHOUT_MAPS, '').split(',')
    return frozenset(name for name in (*(options or []), *(each.strip() for each in named)) if name)


_STOPS: Final = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
"""The signals that stop a build so that it removes its temporary directory: a closed terminal, Ctrl-C, a stop by
`timeout`, a service manager or a container. QUIT and KILL stop it at once, and can leave that directory."""


class _Stopped(BaseException):
    """A build sent one of `_STOPS`: raised in it, so that it unwinds and removes its temporary directory."""


def _stop(signal_number: int, _frame: object) -> None:
    for stop in _STOPS:  # the first stop only: a second one must not interrupt the removal it starts
        _ = signal.signal(stop, _stopping)
    raise _Stopped(signal_number)


def _stopping(_signal_number: int, _frame: object) -> None:
    """A stop while a build already unwinds from one: nothing (a Python function, not SIG_IGN, so that a signal that
    arrived with the first is passed over quietly)."""


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; 0 on success, 1 with the reason on stderr when it is refused, PostgreSQL cannot be reached or
    the system refuses a file, and 128 plus the signal's number, with one line, when INT or TERM stops it. After a
    stopped build, HUP, INT and TERM stay blocked in the calling thread, and a process it starts later inherits that."""
    args = _parser().parse_args(argv, namespace=_Arguments())
    try:
        _run(args)
    except (BuildError, store.StoreError, search.SearchError, service.ServiceError) as error:
        _ = sys.stderr.write(f'{error}\n')
        return 1
    except OSError as error:  # the system's refusal of a file, at the command's edge: its path and its reason
        named = cast('tuple[object, object]', (error.filename, error.filename2))
        paths = ' -> '.join(str(path) for path in named if path is not None)
        _ = sys.stderr.write(f'{paths or args.command}: {error.strerror or error}\n')
        return 1
    except (KeyboardInterrupt, _Stopped) as stop:  # KeyboardInterrupt: Ctrl-C of a command other than build
        number = cast('int', stop.args[0]) if isinstance(stop, _Stopped) else signal.SIGINT
        _ = sys.stderr.write(f'{args.command}: stopped by {signal.Signals(number).name}, nothing left half done\n')
        return 128 + number
    return 0


def _run(args: _Arguments) -> None:
    if args.command in {'build', 'index', 'index-meaning'}:
        _stoppable(args)
    elif args.command == 'serve':
        model = None if args.model is None else _model(args.model, cores=1)
        service.serve(
            args.host,
            args.port,
            args.pages,
            args.search,
            search_processes=args.search_processes,
            model=model,
            without_maps=_withheld(args.without_maps),
        )
    else:
        asyncio.run(_store(args))


def _stoppable(args: _Arguments) -> None:
    """A build, of a state or of its index, that one of `_STOPS` ends with its temporary directory removed."""
    callers = {stop: signal.signal(stop, _stop) for stop in _STOPS}
    try:
        if args.command == 'index':
            _ = sys.stdout.write(f'{search.build(args.state_dir, args.directory)}\n')
        elif args.command == 'index-meaning':
            _index_meaning(args.state_dir, cast('Path', args.model))
        else:
            _build(args)
    except _Stopped:  # a further stop is held back until the process ends: the caller's handlers must not take it
        _ = signal.pthread_sigmask(signal.SIG_BLOCK, _STOPS)
        raise
    finally:  # the build's removal of its temporary directory has run by now; the caller's handlers come back
        for stop, handler in callers.items():
            _ = signal.signal(stop, handler)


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


def _model(directory: Path, *, cores: int) -> EmbeddingProvider:
    """The model of the search by meaning, whose libraries are an extra that only this search needs."""
    try:
        from oncospec.model import Model  # noqa: PLC0415
    except ImportError as error:
        raise search.SearchError(f'the search by meaning needs the extra oncospec[meaning]: {error}') from error
    return Model(directory, cores=cores)


def _index_meaning(state_dir: Path, model_dir: Path) -> None:
    """Make the index by meaning on all cores but two, and say every minute or so how far it is."""
    model = _model(model_dir, cores=max(1, (os.cpu_count() or 1) - 2))
    state = asyncio.run(_prepared(state_dir))
    user = os.environ.get('PGUSER', getpass.getuser())
    connections = Connections(user, os.environ.get('PGPASSWORD'), {})
    told = time.monotonic()

    def tell(done: int) -> None:
        nonlocal told
        if time.monotonic() - told > _SAY_EVERY:
            told = time.monotonic()
            _ = sys.stderr.write(f'{done} concepts done\n')

    try:
        with meaning.alone(connections, state.state):
            meaning.build(state_dir, state, model, meaning.tables_of(state.state, connections, user), tell)
    finally:
        connections.close()


async def _prepared(state_dir: Path) -> store.Loaded:
    connection = await _connect()
    try:
        return await meaning.prepared(connection, state_dir)
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError) as error:
        raise _refused(str(state_dir), error) from error
    finally:
        await connection.close()


async def _store(args: _Arguments) -> None:
    connection = await _connect()
    target = str(args.state_dir) if args.command == 'load' else '@'.join(args.state)
    try:
        if args.command == 'load':
            await store.load(connection, args.state_dir, say=lambda line: sys.stderr.write(f'{line}\n'))
            source, version = store.named(args.state_dir)
        else:
            source, version = args.state
            await store.activate(connection, source, version)
        database = cast('str', await connection.fetchval('select current_database()'))
        states = await store.loaded(connection)
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError) as error:  # the server's, or a read cut short
        raise _refused(target, error) from error
    finally:
        await connection.close()
    _ = sys.stdout.write(f'{_done(args.command, source, version, database, states)}\n')


def _done(command: str, source: str, version: str, database: str, states: Sequence[store.Loaded]) -> str:
    """The one line of a `load` or `activate` that succeeded: what was done, where, and what is current now."""
    did = 'loaded into' if command == 'load' else 'activated in'
    of_source = [entry for entry in states if entry.state.source == source]
    current = next((f'current is {source}@{entry.state.version}' for entry in of_source if entry.current), None)
    where = f'the database {database} on {_server()}'
    line = f'{source}@{version} {did} {where}; {current or f"no {source} release is current"}'
    searched = any(entry.state.kind == TERMINOLOGY for entry in of_source)
    if command == 'activate' and searched:  # a running service opened its search indexes at its start
        line += '. A service that was started before this release was loaded and indexed does not search it: '
        line += 'start it again.'
    return line


def _server() -> str:
    return f'{os.environ.get("PGHOST", "localhost")}:{os.environ.get("PGPORT", "5432")}'


def _refused(target: str, error: Exception) -> store.StoreError:
    return store.StoreError(f'{target}: {type(error).__name__}: {" ".join(str(error).split())}')


async def _connect() -> asyncpg.Connection:
    try:
        return await asyncpg.connect()
    except (OSError, ValueError, asyncpg.PostgresError) as error:  # ValueError: a PG* variable it cannot use
        raise store.StoreError(f'cannot connect to PostgreSQL at {_server()}: {error}') from error
