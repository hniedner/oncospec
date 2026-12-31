"""PostgreSQL connections for the search by meaning (S1): its package takes those of a blocking driver, one for each of
its transactions.

They reach the server by the libpq variables that asyncpg reads for all other connections (`PGHOST`, `PGPORT`,
`PGDATABASE`), without TLS. What a search needs of the server is set on these connections alone, never on the reader
role, whose other reads would else start helpers too.
"""

from collections import deque
from contextlib import suppress
import os
from typing import TYPE_CHECKING
from typing import Final
from typing import final

from pg8000 import dbapi

if TYPE_CHECKING:
    from terminology_semantic_index.postgres_connection import Cursor

SEARCHING: Final = {
    'default_transaction_read_only': 'on',
    'max_parallel_workers_per_gather': '2',
    'work_mem': '4MB',
}
"""The settings of a connection that searches: two helpers beside each search, the fastest for four at once (D44)."""


@final
class Connections:
    """Connections of `user`, opened as they are asked for and kept open. `silence` is the longest the server may say
    nothing, in seconds: a connection it was silent on for longer is dropped, so its search ends."""

    def __init__(
        self, user: str, password: str | None, settings: dict[str, str], *, silence: float | None = None
    ) -> None:
        self._user: Final = user
        self._password: Final = password
        self._settings: Final = settings
        self._silence: Final = silence
        self._free: Final[deque[dbapi.Connection]] = deque()

    def __call__(self) -> Lent:
        try:
            return Lent(self._free.pop(), self._free)
        except IndexError:
            return Lent(self._opened(), self._free)

    def _opened(self) -> dbapi.Connection:
        host = os.environ.get('PGHOST', 'localhost')
        port = os.environ.get('PGPORT', '5432')
        return dbapi.connect(
            self._user,
            host=host,
            port=int(port),
            unix_sock=f'{host}/.s.PGSQL.{port}' if host.startswith('/') else None,
            database=os.environ.get('PGDATABASE', self._user),
            password=self._password,
            timeout=self._silence,
            startup_params=self._settings,
        )

    def close(self) -> None:
        """Close those that are free. One that is lent is closed by nobody: the caller has ended its searches before."""
        while self._free:
            _closed(self._free.pop())


@final
class Lent:
    """A connection of `Connections`, as the package uses it; `close` gives it back, unless it no longer answers."""

    def __init__(self, connection: dbapi.Connection, free: deque[dbapi.Connection]) -> None:
        self._connection: Final = connection
        self._free: Final = free

    def cursor(self) -> Cursor:
        return self._connection.cursor()

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        try:
            self._connection.rollback()
        except dbapi.Error, OSError:
            _closed(self._connection)
        else:
            self._free.append(self._connection)


def _closed(connection: dbapi.Connection) -> None:
    with suppress(dbapi.Error, OSError):  # what no longer answers cannot say goodbye
        connection.close()
