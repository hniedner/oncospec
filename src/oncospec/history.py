"""The read store's queries for A7, a code's history and the replacements of many codes, over a loaded state of
`store.TERMINOLOGY_LAYOUT`, beside `value_sets` and `queries`.

The rows are those of the release's own history file, as the builder read them (`oncospec.ncit_history`); the state's
manifest names the file the state was built without, if it was. Each query refuses a state of another table layout
than `store.TERMINOLOGY_LAYOUT` and is one round trip: it reads the rows of the codes asked for, which the builder
bounds (`ncit_history.MAX_ROWS` a code), and the concepts they refer to; `history` also reads the merges into its code,
which the builder bounds by the same number.
"""

from dataclasses import dataclass
from dataclasses import field
import json
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from oncospec.queries import document_of
from oncospec.queries import quoted
from oncospec.queries import readable

if TYPE_CHECKING:
    from collections.abc import Sequence

    from oncospec.queries import Connection
    from oncospec.store import State

_HISTORY: Final = """
select state.manifest->'history', case when coalesce(event.position, 0) = 0 then held.document end,
    event.document, referred.document,
    case when coalesce(event.position, 0) = 0 then (
        select jsonb_agg(jsonb_build_array(old.document->>'date', old.code, was.document)
            order by old.document->>'date', length(old.code), old.code)
        from {schema}.history old
        left join {schema}.concepts was on was.code = old.code
        -- A scan of the whole table: the index on the reference comes with a later change of the table layout.
        where old.document->>'action' = 'merge' and old.document->>'reference' = $3 and old.code <> $3) end
from oncospec.states state
left join {schema}.concepts held on held.code = $3
left join {schema}.history event on event.code = $3
left join {schema}.concepts referred on referred.code = event.document->>'reference'
where state.source = $1 and state.version = $2
order by event.position
"""
# The history file's record in the manifest, the concept $3's document (on the first row alone, not once per event),
# and each row of $3 with the document of the concept it refers to. A code without rows is one row without an event.
# The first row also carries the merges of other codes into $3, by date and then by the code's number, which is the
# order of length and text.
# The first row is the one at position 0: the builder numbers a code's rows from 0 without a gap.
_REPLACEMENTS: Final = """
select state.manifest->'history', key.code,
    case when row_number() over (partition by key.code order by event.position) = 1 then held.document end,
    exists (select from {schema}.history where code = key.code), event.document, referred.document
from oncospec.states state
left join unnest($3::text[]) key(code) on true
left join {schema}.concepts held on held.code = key.code
left join {schema}.history event on event.code = key.code and event.document->>'action' = 'merge'
    and event.document->>'reference' <> key.code
left join {schema}.concepts referred on referred.code = event.document->>'reference'
where state.source = $1 and state.version = $2
order by key.code, event.position
"""
# As `_HISTORY`, for each code of $3: whether it has a row at all, and its merges into another code alone. Without a
# code in $3 it is one row with the manifest's record.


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
    """A code's history: its stored document (None where the state holds no concept of it), its rows in the file's
    order, and the merges of other codes into it, by date and code, whose `reference` and `document` are the code
    merged and its concept (read by `history` alone)."""

    document: dict[str, object] | None
    events: list[Event]
    predecessors: list[Event] = field(default_factory=list)


async def history(connection: Connection, state: State, code: str) -> History | None:
    """The history of `code`, or None where the state holds neither a concept nor a history row of it; a state built
    without the history file is refused (`NoHistoryFileError`), whatever the code."""
    readable(state, 1)
    rows = await connection.fetch(_HISTORY.format(schema=quoted(state)), state.source, state.version, code)
    found = [cast('tuple[str, str | None, str | None, str | None, str | None]', tuple(row)) for row in rows]
    _check_file(found[0][0])
    document = document_of(found[0][1])
    events = [_event(event, document_of(referred)) for _, _, event, referred, _ in found if event is not None]
    if not events and document is None:
        return None
    merged = cast('list[tuple[str, str, dict[str, object] | None]]', json.loads(found[0][4] or '[]'))
    return History(document, events, [Event('merge', date, old, was, None) for date, old, was in merged])


async def replacements(connection: Connection, state: State, codes: Sequence[str]) -> dict[str, History]:
    """For each of `codes` that the state holds a concept or a history row of, its stored document and, as events, its
    merges into another code; a state built without the history file is refused (`NoHistoryFileError`)."""
    readable(state, 1)
    rows = await connection.fetch(_REPLACEMENTS.format(schema=quoted(state)), state.source, state.version, codes)
    _check_file(cast('str', rows[0][0]))
    found: dict[str, History] = {}
    for row in rows:
        _, code, held, recorded, event, referred = cast(
            'tuple[str, str, str | None, bool, str | None, str | None]', tuple(row)
        )
        if held is None and not recorded:
            continue
        known = found.setdefault(code, History(document_of(held), []))
        if event is not None:
            known.events.append(_event(event, document_of(referred)))
    return found


def _check_file(recorded: str) -> None:
    file = cast('dict[str, str]', json.loads(recorded))
    if 'absent' in file:
        raise NoHistoryFileError(file['absent'])


def _event(stored: str, referred: dict[str, object] | None) -> Event:
    row = cast('dict[str, str]', json.loads(stored))
    return Event(row['action'], row['date'], row.get('reference'), referred, row.get('referenceText'))
