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
    from collections.abc import Callable
    from collections.abc import Sequence

    from terminology_semantic_index.postgres_connection import Cursor

SEARCHING: Final = {
    'default_transaction_read_only': 'on',
    'max_parallel_workers_per_gather': '2',
    'work_mem': '4MB',
    'jit': 'off',
    'enable_parallel_hash': 'off',
}
"""The settings of a connection that searches (D44): two helpers beside each search, the fastest for four at once; and
without compiling the query, which takes 0.3 s of a search that takes 0.35.

`enable_parallel_hash` stands here for a time only, until the package compares before it joins: for one word that 10,000
to 20,000 texts hold, such as "disease", PostgreSQL would else write all vectors to the disk, 3 GB, and the reader may
not (`temp_file_limit`)."""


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
            return Lent(self._free.pop(), self)
        except IndexError:
            return Lent(self._opened(), self)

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

    def back(self, connection: dbapi.Connection) -> None:
        """Take back a connection that works."""
        self._free.append(connection)

    def drop(self, connection: dbapi.Connection) -> None:
        """Close a connection on which something failed, and the free ones: what ended it, such as a server that was
        started anew, has most likely ended them too."""
        _closed(connection)
        self.close()

    def close(self) -> None:
        """Close those that are free. One that is lent is closed by nobody: the caller has ended its searches before."""
        while self._free:
            _closed(self._free.pop())


@final
class Lent:
    """A connection of `Connections`, as the package uses it; `close` gives it back, unless a statement failed on it:
    the driver does not say whether the connection still works, and a new one costs little."""

    def __init__(self, connection: dbapi.Connection, owner: Connections) -> None:
        self._connection: Final = connection
        self._owner: Final = owner
        self._failed = False

    def cursor(self) -> Cursor:
        return _Cursor(self._connection.cursor(), self.fail)

    def fail(self) -> None:
        self._failed = True

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        if not self._failed:
            try:
                self._connection.rollback()
            except dbapi.Error, OSError:
                self._failed = True
        if self._failed:
            self._owner.drop(self._connection)
        else:
            self._owner.back(self._connection)


@final
class _Cursor:
    """A cursor that tells when a statement failed."""

    def __init__(self, cursor: dbapi.Cursor, failed: Callable[[], None]) -> None:
        self._cursor: Final = cursor
        self._failed: Final = failed

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    def execute(self, query: str, values: Sequence[object], /) -> object:
        try:
            return self._cursor.execute(query, values)
        except BaseException:
            self._failed()
            raise

    def fetchone(self) -> Sequence[object] | None:
        return self._cursor.fetchone()

    def fetchall(self) -> Sequence[Sequence[object]]:
        return self._cursor.fetchall()


def _closed(connection: dbapi.Connection) -> None:
    with suppress(dbapi.Error, OSError):  # what no longer answers cannot say goodbye
        connection.close()
