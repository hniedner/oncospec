# pyright: reportAny=false, reportExplicitAny=false
# (compose.yaml and the answers are YAML and JSON: their values are untyped)
"""README.md's examples are true (#87). The commands and the shown answers are read from README.md's fenced blocks.

The fixture sequence and the console requests are run as written; the container's `psql` scripts run with their
programs replaced by recorders, and the recorded calls are then made with asyncpg; the commands on releases that are
not in the repository are only offered to the program's own argument parser. `EXCEPTED` names what is not run. Indented
code blocks and inline code are not read.
"""

import argparse
import asyncio
import contextlib
from contextlib import contextmanager
import importlib
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NoReturn
from typing import cast
from urllib.parse import urlsplit

import asyncpg
from fastapi.testclient import TestClient
import pytest
import yaml

from oncospec import cadsr
from oncospec import cli
from oncospec import ncit
from oncospec import search
from oncospec import service
from oncospec.service import create_app
from tests.readme_support import CONSOLE
from tests.readme_support import SHELL
from tests.readme_support import Command
from tests.readme_support import commands
from tests.readme_support import exchanges
from tests.readme_support import fenced_blocks
from tests.readme_support import fixture_blocks
from tests.readme_support import is_container
from tests.readme_support import writes_env_file
from tests.service_support import ROOT
from tests.service_support import TRACEPARENT
from tests.service_support import administer
from tests.service_support import concept_path
from tests.service_support import free_port
from tests.service_support import serving_process

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Generator
    from collections.abc import Mapping

    from tests.readme_support import Exchange
    from tests.service_support import Reader
    from tests.store_support import Database

ONCOSPEC: Final = str(Path(sys.executable).with_name('oncospec'))
"""The console script `uv run oncospec` runs, from the tests' own environment."""
EXCEPTED: Final = {
    'clones the repository from the network': r'git clone \S+ && cd \S+',
    'installs the locked tools from the network; the tests run inside its result': r'uv sync',
    'starts the server the tests already run on; a test must not restart it': r'docker compose up --detach --wait',
    "every check of the repository, CI's `pre-commit` job": r'uv run pre-commit run --all-files',
    "builds the web pages, as CI's `web` job does": r'cd web && npm ci --ignore-scripts && npm run build && cd \.\.',
    'names the place of the model': r'base=https://huggingface\.co/\S+',
    'fetches the model from the network': r'mkdir -p data/model && curl .*',
    'the same server, started with more memory': r'docker compose -f compose.yaml -f compose.meaning.yaml up .*',
    'the test suite itself': r'uv run --env-file \.env pytest --cov',
    "names nci-sip-mcp's recordings, which are not committed": r'EVS=\S+',
    'lists those recordings': r'ls \$EVS/concepts \| sed .* > data/\S+',
}
"""What no test runs or holds, by why, as the pattern its whole command must match."""
DATABASE_PROGRAMS: Final = ('psql', 'createdb', 'dropdb')
INIT_SCRIPT: Final = ROOT / 'db' / 'init' / '10-reader.sh'
PSQL_VARIABLE: Final = re.compile(r""":(["'])(\w+)\1""")


def held_by(command: Command) -> str | None:
    """Which test holds the command, or why it is excepted; None when nothing does."""
    if command.oncospec is not None:
        return 'run' if command.block in fixture_blocks() else 'parsed'
    if command.script is not None:
        return 'parsed'
    if is_container(command):
        return 'container'
    if writes_env_file(command):
        return 'env file'
    return next((why for why, pattern in EXCEPTED.items() if re.fullmatch(pattern, command.line, re.DOTALL)), None)


def test_every_fenced_block_and_command_of_the_readme_is_run_held_or_excepted_by_name() -> None:
    """Given README.md, when its fenced blocks are read, then each is shell or console, each shell command is run, held
    or excepted by name, each console command is a `curl` request, and each exception still has its command."""
    assert [language for language, _ in fenced_blocks() if language not in (*SHELL, CONSOLE)] == []
    assert [command.line for command in commands() if held_by(command) is None] == []
    assert [shown.command.line for shown in exchanges() if shown.command.words[0] != 'curl'] == []
    assert set(EXCEPTED) - {held_by(command) for command in commands()} == set()


def environment(command: Command) -> dict[str, str]:
    """The test's environment as the command would see it: without `--env-file .env` it has none of the file's
    variables, and its server is a closed port."""
    run = command.uv_run
    if run is not None and run[0]:
        return dict(os.environ)
    kept = {name: value for name, value in os.environ.items() if not name.startswith(('PG', 'ONCOSPEC_'))}
    return kept | {'PGHOST': '127.0.0.1', 'PGPORT': '1'}


def arguments(command: Command, states: Path) -> list[str]:
    """The command's `oncospec` arguments, its state directory under `states` instead of `data/states`."""
    return [re.sub(r'^data/states/', f'{states}/', word) for word in command.oncospec or ()]


def run_to_the_end(command: Command, states: Path) -> None:
    done = subprocess.run(  # noqa: S603
        [ONCOSPEC, *arguments(command, states)],
        cwd=ROOT,
        env=environment(command),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, f'{command.line}\n{done.stderr}'


def serve_address(command: Command) -> str:
    """The `host:port` the `serve` command as written listens on."""
    parsed = cli._parser().parse_args(command.oncospec, namespace=cli._Arguments())  # pyright: ignore[reportPrivateUsage]
    return f'{parsed.host}:{parsed.port}'


def asked(shown: Exchange, address: str, port: int, tags: dict[str, str]) -> tuple[str, dict[str, str], str]:
    """`curl` with the shown arguments against the test's port, a shown tag replaced by the answered one of `tags`:
    the status line, the headers by lower-case name, and the body."""
    words = list(shown.command.words)
    [url] = [word for word in words if word.startswith('http://')]
    assert urlsplit(url).netloc == address, f'{url} is not where `serve` as written listens'
    words[words.index(url)] = url.replace(address, f'127.0.0.1:{port}', 1)
    for number, word in enumerate(words):
        name, colon, value = word.partition(': ')
        if colon and name.lower() == 'if-none-match':
            assert value in tags, f'{value} is not a tag an earlier answer shows'
            words[number] = f'{name}: {tags[value]}'
    curl = shutil.which('curl')
    assert curl is not None
    done = subprocess.run(  # noqa: S603
        [curl, '--max-time', '20', *words[1:]], capture_output=True, timeout=30, check=True
    )
    head, _, body = done.stdout.decode().partition('\r\n\r\n')
    status, *lines = head.split('\r\n')
    headers = {name.lower(): value for name, value in (line.split(': ', 1) for line in lines)}
    return status, headers, body


def assert_answers_as_shown(shown: Exchange, answered: tuple[str, dict[str, str], str]) -> dict[str, str]:
    """The answer's status line, each shown header (`traceparent` by form) and the body's beginning are those shown;
    returns the answer's headers."""
    status, headers, body = answered
    assert status == shown.status, shown.command.line
    for name, value in shown.headers.items():
        if name == 'traceparent':
            assert TRACEPARENT.fullmatch(value), value
            assert TRACEPARENT.fullmatch(headers.get(name, '')), headers
        else:
            assert headers.get(name) == value, f'{name} of {shown.command.line}'
    assert body.startswith(shown.body), body[: len(shown.body) + 40]
    return headers


@pytest.mark.usefixtures('reader')
def test_the_local_run_as_written_answers_the_console_requests_as_shown(database: Database, tmp_path: Path) -> None:
    """Given the first block's `oncospec` commands run as written on the committed fixture (state directory, database
    and port the test's own), when the console block's requests are sent with `curl`, then each answers the shown
    status line, every shown header and the shown beginning of the body; `traceparent`, new each time, by its form; a
    later request's `If-None-Match` carries the tag the earlier answer gave. The tag, the body's SHA-256, is the same on
    every run and compared as shown."""
    del database
    first = min(fixture_blocks())
    sequence = [command for command in commands() if command.block == first and command.oncospec is not None]
    assert [command.words[command.words.index('oncospec') + 1] for command in sequence] == [
        'build',
        'load',
        'activate',
        'serve',
    ]
    *steps, serve = sequence
    for step in steps:
        run_to_the_end(step, tmp_path)
    port = free_port()
    shown_exchanges = exchanges()
    assert shown_exchanges
    tags: dict[str, str] = {}

    command = [ONCOSPEC, *arguments(serve, tmp_path), '--port', str(port)]
    with serving_process(command, environment(serve), cwd=ROOT):
        for shown in shown_exchanges:
            headers = assert_answers_as_shown(shown, asked(shown, serve_address(serve), port, tags))
            if 'etag' in shown.headers:
                tags[shown.headers['etag']] = headers['etag']


def compose_service() -> dict[str, Any]:
    compose = yaml.safe_load((ROOT / 'compose.yaml').read_text(encoding='utf-8'))
    return compose['services']


def env_file_variables(directory: Path) -> dict[str, str]:
    """What the README's command that writes `.env` writes, run in `directory`."""
    [command] = [command for command in commands() if writes_env_file(command)]
    bash = shutil.which('bash')
    assert bash is not None
    _ = subprocess.run([bash, '-euc', command.text], cwd=directory, timeout=30, check=True)  # noqa: S603
    lines = (directory / '.env').read_text(encoding='utf-8').splitlines()
    return dict(line.split('=', 1) for line in lines)


def test_the_env_file_command_writes_a_private_file_with_every_variable_compose_requires(tmp_path: Path) -> None:
    """Given the README's command that writes `.env`, when it runs in an empty directory, then the file is readable by
    its owner alone, names the variables `compose.yaml` requires and the server's host for libpq and no other, each
    with a value."""
    written = env_file_variables(tmp_path)

    required = set(re.findall(r'\$\{(\w+):\?', (ROOT / 'compose.yaml').read_text(encoding='utf-8')))
    assert set(written) == required | {'PGHOST'}
    assert all(written.values()), written
    assert (tmp_path / '.env').stat().st_mode & 0o777 == 0o600


class _Call(argparse.Namespace):
    program: str = ''
    user: str = ''
    database: str = ''
    file: str | None = None
    variable: list[str] | None = None
    set: list[str] | None = None


def database_call(words: list[str]) -> _Call:
    """A recorded `psql`, `createdb` or `dropdb` call; an option these programs are not known to take here fails."""
    program, *rest = words
    parser = argparse.ArgumentParser(prog=program, allow_abbrev=False, exit_on_error=False)
    _ = parser.add_argument('-U', dest='user', required=True)
    if program == 'psql':
        _ = parser.add_argument('-d', dest='database', required=True)
        _ = parser.add_argument('-f', dest='file', required=True)
        _ = parser.add_argument('-v', dest='variable', action='append')
        _ = parser.add_argument('--set', action='append')
    else:
        _ = parser.add_argument('database')
    call, unknown = parser.parse_known_args(rest, namespace=_Call())
    assert not unknown, f'{program} is given {unknown}'
    call.program = program
    return call


def container_calls(command: Command, variables: Mapping[str, str], directory: Path) -> list[_Call]:
    """The database programs the command's script calls, in order, as bash runs it with the compose service's
    variables (from `variables`, an unknown one fails) and nothing on `PATH` but recorders of those programs."""
    service_name = command.words[-4]
    assert command.words[:-4] == ('docker', 'compose', 'exec', '-T')
    assert service_name in compose_service(), f'compose.yaml has no service {service_name}'
    bash = shutil.which('bash')
    assert bash is not None
    log = directory / f'calls-{secrets.token_hex(4)}'
    stubs = directory / 'stubs'
    stubs.mkdir(exist_ok=True)
    for program in DATABASE_PROGRAMS:
        stub = stubs / program
        _ = stub.write_text(f'#!{bash}\nprintf \'%s\\0\' {program} "$@" >> "$CALLS"\nprintf \'\\n\' >> "$CALLS"\n')
        stub.chmod(0o700)
    names = compose_service()[service_name]['environment']
    given = {name: variables[name] for name in names if name in variables}
    done = subprocess.run(  # noqa: S603
        [bash, '-euc', command.words[-1]],
        env=given | {'PATH': str(stubs), 'CALLS': str(log)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    lines = log.read_text(encoding='utf-8').split('\0\n')
    return [database_call(line.split('\0')) for line in lines if line]


def mounted(path: str) -> Path:
    """The repository's file that `compose.yaml` mounts at `path` in the container."""
    volumes = [volume.split(':') for volume in compose_service()['postgres']['volumes']]
    sources = [parts[0] for parts in volumes if parts[1] == path]
    assert len(sources) == 1, f'compose.yaml mounts no file at {path}'
    assert (ROOT / sources[0]).is_file(), sources
    return ROOT / sources[0]


def init_script_files() -> dict[str, str | None]:
    """The SQL files the compose init script runs on a fresh volume, in order, each with the database it connects to
    first (None: the server's main database)."""
    connected: str | None = None
    found: dict[str, str | None] = {}
    for word, value in re.findall(r'^\\(i|connect) (\S+)$', INIT_SCRIPT.read_text(encoding='utf-8'), re.MULTILINE):
        if word == 'connect':
            connected = value
        else:
            found[value] = connected
    return found


CONTAINERS: Final = [command for command in commands() if is_container(command)]
CONTAINER_IDS: Final = [f'block {command.block}' for command in CONTAINERS]
STAND_INS: Final = {'POSTGRES_USER': 'the-loader', 'ONCOSPEC_READER_USER': 'the-reader'}


@pytest.mark.parametrize('command', CONTAINERS, ids=CONTAINER_IDS)
def test_a_container_command_names_what_compose_has_and_runs_the_files_as_the_init_script_does(
    command: Command, tmp_path: Path
) -> None:
    """Given a README command for the compose container, when its script runs with the service's variables, then each
    `psql` runs a mounted `db/` file with exactly the variables that file takes, as the loader, for the reader and for
    the database it connects to, stopping on an error; the files run in the compose init script's order, all of them
    where the role's settings are among them; a database the script creates gets `db/reader.sql`."""
    main_database = env_file_variables(tmp_path)['PGDATABASE']
    calls = container_calls(command, STAND_INS | {'POSTGRES_DB': main_database}, tmp_path)
    assert calls

    init = init_script_files()
    for call in calls:
        assert call.user == STAND_INS['POSTGRES_USER'], call
        if call.file is None:
            continue
        assert list(call.variable or ()) == ['ON_ERROR_STOP=1'], call
        taken = {name for _, name in PSQL_VARIABLE.findall(mounted(call.file).read_text(encoding='utf-8'))}
        values = dict(item.split('=', 1) for item in call.set or [])
        expected = {
            'loader': STAND_INS['POSTGRES_USER'],
            'reader': STAND_INS['ONCOSPEC_READER_USER'],
            'database': call.database,
        }
        assert values == {name: expected[name] for name in taken}, call
        assert (call.database == init[call.file]) or (init[call.file] is None and call.database != 'template1'), call
    created = {call.database for call in calls if call.program == 'createdb'}
    assert created <= {call.database for call in calls if (call.file or '').endswith('/reader.sql')}, calls
    run = list(dict.fromkeys(call.file for call in calls if call.file is not None))
    in_order = [file for file in init if file in run]
    assert run == in_order, run
    if any('reader-role' in file for file in run):
        assert run == list(init)


async def _sql(database: str, statement: str, *, keep: bool = True) -> None:
    connection = await asyncpg.connect(database=database)
    try:
        transaction = connection.transaction()
        await transaction.start()
        _ = await connection.execute(statement)
        await (transaction.commit() if keep else transaction.rollback())
    finally:
        await connection.close()


async def _privileges(database: str, reader: str) -> tuple[bool, bool, bool]:
    """Whether every role may connect to `database` or make temporary tables there, and the reader may connect."""
    connection = await asyncpg.connect(database=database)
    try:
        row = await connection.fetchrow(
            """select has_database_privilege('public', $1, 'connect'),
            has_database_privilege('public', $1, 'temporary'), has_database_privilege($2, $1, 'connect')""",
            database,
            reader,
        )
    finally:
        await connection.close()
    assert row is not None
    return bool(row[0]), bool(row[1]), bool(row[2])


def made(call: _Call, database: str, variables: Mapping[str, str]) -> None:
    """The recorded call on the test server, on `database`; `server.sql`, which changes the whole server, is rolled
    back."""
    if call.file is None:
        administer(f'{"create" if call.program == "createdb" else "drop"} database "{database}"')
        return
    values = dict(item.split('=', 1) for item in call.set or [])
    values |= {'database': database} if 'database' in values else {}
    statement = PSQL_VARIABLE.sub(lambda found: f'"{values[found[2]]}"', mounted(call.file).read_text(encoding='utf-8'))
    assert set(values.values()) <= {database, variables['POSTGRES_USER'], variables['ONCOSPEC_READER_USER']}
    asyncio.run(_sql(database, statement, keep=call.database != 'template1'))


def remake_if_dropped(database: Database) -> None:
    """The test's database again, where a script dropped it and failed before creating it: the fixtures that made the
    role and the database then clean both up."""
    with contextlib.suppress(asyncpg.DuplicateDatabaseError):
        administer(f'create database "{database.name}"')


@contextmanager
def stand_in_databases(calls: list[_Call], main: str, database: Database) -> Generator[dict[str, str]]:
    """The test's own database for each one the calls name: the server's main one is the test database, any other a
    new one, made here unless the calls create it, and dropped at the end. `template1` stands for the test database,
    where what runs there is rolled back."""
    names = {call.database for call in calls} - {main, 'template1'}
    assert 'postgres' not in names
    own = {name: f'oncospec_test_{os.getpid()}_{secrets.token_hex(4)}' for name in sorted(names)}
    try:
        for name, stand_in in own.items():
            if not any(call.program == 'createdb' and call.database == name for call in calls):
                administer(f'create database "{stand_in}"')
        yield own | {main: database.name, 'template1': database.name}
    finally:
        for stand_in in own.values():
            administer(f'drop database if exists "{stand_in}" with (force)')
        remake_if_dropped(database)


def assert_loads_and_serves(block: int, states: Path) -> None:
    """The block's `oncospec` commands run to the end, and the service then serves a concept of the fixture."""
    following = [command for command in commands() if command.block == block and command.oncospec is not None]
    assert following
    for step in following:
        run_to_the_end(step, states)
    with TestClient(create_app()) as client:
        assert client.get(concept_path('C2991')).status_code == 200


@pytest.mark.parametrize('command', CONTAINERS, ids=CONTAINER_IDS)
def test_a_container_command_run_as_written_leaves_each_database_closed_to_all_but_the_reader(
    command: Command, database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given the database calls a README command's script makes, when they are made in order on databases of the test's
    own, then each succeeds and each database `db/reader.sql` ran in lets the reader connect and no other role connect
    or make temporary tables; where the block then builds from the fixture, those commands load it there and the
    service serves it."""
    main_database = env_file_variables(tmp_path)['PGDATABASE']
    variables = {'POSTGRES_USER': os.environ['PGUSER'], 'ONCOSPEC_READER_USER': reader.user}
    calls = container_calls(command, variables | {'POSTGRES_DB': main_database}, tmp_path)

    with stand_in_databases(calls, main_database, database) as own:
        for call in calls:
            made(call, own[call.database], variables)
        granted = [own[call.database] for call in calls if (call.file or '').endswith('/reader.sql')]
        assert [asyncio.run(_privileges(name, reader.user)) for name in granted] == [(False, False, True)] * len(
            granted
        )

    if command.block in fixture_blocks():
        assert_loads_and_serves(command.block, tmp_path)


ONCOSPEC_COMMANDS: Final = [command for command in commands() if command.oncospec is not None]


@pytest.mark.parametrize('command', ONCOSPEC_COMMANDS, ids=lambda command: command.line)
def test_an_oncospec_command_of_the_readme_is_accepted_by_the_program(
    command: Command, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given an `oncospec` command of the README, when its arguments go through the program's `main`, with the build,
    the store and the server replaced, then it is accepted: no usage error and no refusal of the arguments."""
    reached: list[str] = []

    def replaced(name: str) -> Callable[..., None]:
        def called(*_args: object, **_options: object) -> None:
            reached.append(name)

        return called

    async def stored(_args: object) -> None:
        reached.append('store')

    def no_model(_directory: object, *, cores: int) -> None:
        assert cores >= 1

    monkeypatch.setattr(ncit, 'build', replaced('ncit'))
    monkeypatch.setattr(cadsr, 'build', replaced('cadsr'))
    monkeypatch.setattr(search, 'build', replaced('index'))
    monkeypatch.setattr(service, 'serve', replaced('serve'))
    monkeypatch.setattr(cli, '_index_meaning', replaced('index-meaning'))
    monkeypatch.setattr(cli, '_model', no_model)
    monkeypatch.setattr(cli, '_store', stored)

    assert cli.main(command.oncospec) == 0, capsys.readouterr().err
    assert len(reached) == 1


class _Accepted(BaseException):
    """A script's parser took its arguments."""


SCRIPTS: Final = [command for command in commands() if command.script is not None]
WITHOUT_A_PARSER: Final = {'scripts.compare_recordings': 'compare', 'scripts.cut_recordings': 'cut'}
"""Scripts that read `sys.argv` by position, by the function that does their work."""


def write_empty_inputs(words: list[str]) -> None:
    """An empty JSON file for each file among `words`, relative to the current directory."""
    for given in (Path(word) for word in words):
        assert not given.is_absolute()
        given.parent.mkdir(parents=True, exist_ok=True)
        if given.suffix and not given.is_dir():
            _ = given.write_text('{}', encoding='utf-8')


@pytest.mark.parametrize('command', SCRIPTS, ids=lambda command: command.line)
def test_a_script_command_of_the_readme_is_accepted_by_the_script(
    command: Command, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Given a `python` command of the README on a script of this repository, when its arguments reach the script's
    `main`, then the script takes them: its parser accepts them, or, for one that reads them by position, it gets as
    far as its work. The work itself is not run."""
    assert command.script is not None
    name, words = command.script
    variables = {
        key: value for other in commands() if other.block == command.block for key, value in other.assignments.items()
    }
    argv = [re.sub(r'\$(\w+)', lambda found: variables[found[1]], word) for word in words]
    module = importlib.import_module(name)
    parse = argparse.ArgumentParser.parse_args

    def accepted(
        parser: argparse.ArgumentParser, args: list[str] | None = None, namespace: argparse.Namespace | None = None
    ) -> NoReturn:
        _ = parse(parser, args, namespace)
        raise _Accepted

    def worked(*_args: object) -> NoReturn:
        raise _Accepted

    monkeypatch.setattr(argparse.ArgumentParser, 'parse_args', accepted)
    if name in WITHOUT_A_PARSER:
        monkeypatch.setattr(module, WITHOUT_A_PARSER[name], worked)
        monkeypatch.chdir(tmp_path)
        write_empty_inputs(argv[:-1])

    with pytest.raises(_Accepted):
        _ = cast('int', module.main(argv))


def test_every_repository_path_a_command_names_exists() -> None:
    """Given every word of the README's commands that names a path under a committed directory, then it exists."""
    committed = ('db/', 'docs/', 'scripts/', 'spec/', 'src/', 'tests/')
    words = [word for command in commands() for word in command.words if word.startswith(committed)]

    assert words
    assert [word for word in words if not (ROOT / word).exists()] == []


def test_each_database_and_service_address_a_command_names_is_one_the_readme_makes(tmp_path: Path) -> None:
    """Given the README's commands, then each `PGDATABASE=` is `.env`'s database or one a container command creates,
    and each `--base-url` is where `serve` as written listens."""
    main_database = env_file_variables(tmp_path)['PGDATABASE']
    variables = STAND_INS | {'POSTGRES_DB': main_database}
    made_databases = {
        call.database
        for command in CONTAINERS
        for call in container_calls(command, variables, tmp_path)
        if call.program == 'createdb'
    }
    named = [command.assignments['PGDATABASE'] for command in commands() if 'PGDATABASE' in command.assignments]
    assert named
    assert set(named) <= made_databases | {main_database}

    addresses = {serve_address(command) for command in ONCOSPEC_COMMANDS if 'serve' in command.words}
    urls = [
        command.words[command.words.index('--base-url') + 1] for command in commands() if '--base-url' in command.words
    ]
    assert urls
    assert {urlsplit(url).netloc for url in urls} <= addresses
