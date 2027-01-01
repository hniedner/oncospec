"""The connections of the search by meaning: which are used again, and where they lead."""

from typing import Final
from typing import final

from pg8000 import dbapi
import pytest

from oncospec.connections import Connections


@final
class _Cursor:
    rowcount: Final = 0

    def execute(self, query: str, _values: object) -> None:
        if query == 'wrong':
            raise dbapi.Error('wrong')


@final
class _Connection:
    def __init__(self, *, silent: bool) -> None:
        self.told: Final[list[str]] = []
        self._silent: Final = silent

    def cursor(self) -> _Cursor:
        return _Cursor()

    def rollback(self) -> None:
        self.told.append('rollback')
        if self._silent:
            raise OSError('the server has gone')

    def close(self) -> None:
        self.told.append('close')
        if self._silent:
            raise OSError('the server has gone')


@final
class _Server:
    """Takes the place of the driver: what it was asked for, and the connections it opened."""

    def __init__(self) -> None:
        self.asked: Final[list[dict[str, object]]] = []
        self.opened: Final[list[_Connection]] = []
        self.silent = False

    def connect(self, user: str, **options: object) -> _Connection:
        self.asked.append({'user': user, **options})
        self.opened.append(_Connection(silent=self.silent))
        return self.opened[-1]


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> _Server:
    made = _Server()
    monkeypatch.setattr(dbapi, 'connect', made.connect)
    for name in ('PGHOST', 'PGPORT', 'PGDATABASE'):
        monkeypatch.delenv(name, raising=False)
    return made


def test_a_connection_that_worked_is_used_again_with_nothing_left_open_on_it(server: _Server) -> None:
    connections = Connections('reader', None, {})

    for _ in range(2):
        lent = connections()
        _ = lent.cursor().execute('right', ())
        lent.close()

    assert [one.told for one in server.opened] == [['rollback', 'rollback']]


def test_a_connection_on_which_a_statement_failed_is_closed_with_the_free_ones(server: _Server) -> None:
    connections = Connections('reader', None, {})
    failed, free = connections(), connections()
    free.close()

    with pytest.raises(dbapi.Error):
        _ = failed.cursor().execute('wrong', ())
    failed.close()

    assert [one.told for one in server.opened] == [['close'], ['rollback', 'close']]
    connections().close()
    assert len(server.opened) == 3


def test_a_connection_whose_server_has_gone_is_dropped_without_an_error(server: _Server) -> None:
    connections = Connections('reader', None, {})
    server.silent = True

    connections().close()

    assert server.opened[0].told == ['rollback', 'close']
    connections().close()
    assert len(server.opened) == 2


def test_without_the_variables_of_libpq_the_own_machine_is_asked_as_libpq_does(server: _Server) -> None:
    _ = Connections('reader', 'word', {'jit': 'off'}, silence=3.0)()

    assert server.asked == [
        {
            'user': 'reader',
            'password': 'word',
            'host': 'localhost',
            'port': 5432,
            'unix_sock': None,
            'database': 'reader',
            'timeout': 3.0,
            'startup_params': {'jit': 'off'},
        }
    ]


def test_a_host_that_is_a_folder_is_the_socket_in_it(server: _Server, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {'PGHOST': '/run/postgresql', 'PGPORT': '5433', 'PGDATABASE': 'terms'}.items():
        monkeypatch.setenv(name, value)

    _ = Connections('reader', None, {})()

    [asked] = server.asked
    assert (asked['unix_sock'], asked['port'], asked['database']) == ('/run/postgresql/.s.PGSQL.5433', 5433, 'terms')


@pytest.mark.parametrize('named', [None, 'oncospec'])
def test_the_tests_reach_no_database_but_their_own(monkeypatch: pytest.MonkeyPatch, named: str | None) -> None:
    """Given no name of a database, so that the user's would be taken, or the name of one that the tests did not make,
    then no connection is opened."""
    if named is None:
        monkeypatch.delenv('PGDATABASE', raising=False)
    else:
        monkeypatch.setenv('PGDATABASE', named)

    with pytest.raises(RuntimeError, match="may not write to the database 'oncospec'"):
        _ = Connections('oncospec', None, {})()
