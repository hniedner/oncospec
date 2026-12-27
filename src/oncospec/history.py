"""The read store's query for a code's history (A7) over a loaded state of `store.TERMINOLOGY_LAYOUT`, beside
`value_sets` and `queries`.

The rows are those of the release's own history file, as the builder read them (`oncospec.ncit_history`); the state's
manifest names that file, or the one the state was built without. The query refuses a state of another table layout
than `store.TERMINOLOGY_LAYOUT` and is one round trip: it reads the code's rows, which the builder bounds
(`ncit_history.MAX_ROWS`), and the concepts they refer to.
"""

from dataclasses import dataclass
import json
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from oncospec.queries import quoted
from oncospec.queries import readable

if TYPE_CHECKING:
    from oncospec.queries import Connection
    from oncospec.store import State

_HISTORY: Final = """
select state.manifest->'history', case when coalesce(event.position, 0) = 0 then held.document end,
    event.document, referred.document
from oncospec.states state
left join {schema}.concepts held on held.code = $3
left join {schema}.history event on event.code = $3
left join {schema}.concepts referred on referred.code = event.document->>'reference'
where state.source = $1 and state.version = $2
order by event.position
"""
# The history file's record in the manifest, the concept $3's document (on the first row alone, not once per event),
# and each row of $3 with the document of the concept it refers to. A code without rows is one row without an event.


class NoHistoryFileError(LookupError):
    """The state was built without the release's history file, whose name this carries."""


@dataclass(frozen=True)
class Event:
    """A row of the history file: its action, its ISO date, and what it refers to: a code with its stored document
    (None where the state holds no concept of it), a text that is no code, or nothing."""

    action: str
    date: str
    reference: str | None
    document: dict[str, object] | None
    text: str | None


@dataclass(frozen=True)
class History:
    """A code's history: the name of the file it is from, the code's stored document (None where the state holds no
    concept of it), and its rows in the file's order."""

    file: str
    document: dict[str, object] | None
    events: list[Event]


def _document(value: str | None) -> dict[str, object] | None:
    return None if value is None else cast('dict[str, object]', json.loads(value))


async def history(connection: Connection, state: State, code: str) -> History | None:
    """The history of `code`, or None where the state holds neither a concept nor a history row of it; a state built
    without the history file is refused (`NoHistoryFileError`), whatever the code."""
    readable(state, 1)
    rows = await connection.fetch(_HISTORY.format(schema=quoted(state)), state.source, state.version, code)
    found = [cast('tuple[str, str | None, str | None, str | None]', tuple(row)) for row in rows]
    file = cast('dict[str, str]', json.loads(found[0][0]))
    if 'absent' in file:
        raise NoHistoryFileError(file['absent'])
    document = _document(found[0][1])
    events = [_event(event, _document(referred)) for _, _, event, referred in found if event is not None]
    return History(file['name'], document, events) if events or document is not None else None


def _event(stored: str, referred: dict[str, object] | None) -> Event:
    row = cast('dict[str, str]', json.loads(stored))
    return Event(row['action'], row['date'], row.get('reference'), referred, row.get('referenceText'))
