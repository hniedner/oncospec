"""The read store's queries for the maps carried in a release (A10, D51) over loaded states of
`store.TERMINOLOGY_LAYOUT`, beside `queries`: the sets and what is left out, a page of a set's mappings and a page of a
concept's. Each is one round trip. A mapping's concept is read beside it; where the state holds no concept of the
code, the mapping stands without a document.

A schema's name is the store's own (`state_<number>`), never a request's text.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from oncospec import maps
from oncospec.queries import document_of
from oncospec.queries import quoted
from oncospec.queries import readable

if TYPE_CHECKING:
    from collections.abc import Sequence

    from oncospec.queries import Connection
    from oncospec.store import State


@dataclass(frozen=True)
class MapSet:
    id: str
    target: str
    target_version: str | None
    rows: int


@dataclass(frozen=True)
class LeftOut:
    """Rows of `Maps_To` in no set: their terminology and version as the release writes them, how many, and why."""

    target: str | None
    target_version: str | None
    rows: int
    why: str


@dataclass(frozen=True)
class Stated:
    """A state's map sets, in the order of their ids, and what it leaves out."""

    sets: list[MapSet]
    left_out: list[LeftOut]


@dataclass(frozen=True)
class Row:
    """A mapping with its place: its set, its rank (0 where the term is written as the one asked for, else 1; 0 where
    no term is asked for) and its position in the set. `document` is the concept's, None where the state has none."""

    set_id: str
    rank: int
    position: int
    source_code: str
    target_code: str | None
    target_name: str
    relation: str | None
    term_type: str | None
    document: dict[str, object] | None


@dataclass(frozen=True)
class Page:
    """A page of mappings: the number in the whole list, and the page's rows. `listed` is whether the row it was to
    come after is one of the list, `held` whether the state holds the concept whose mappings were asked for."""

    total: int
    rows: list[Row]
    listed: bool
    held: bool


@dataclass(frozen=True)
class Filters:
    """What a set's mappings are narrowed by: each exact, but for `term`, one whole written value, letter case apart
    and its blanks trimmed and collapsed."""

    source: str | None = None
    target: str | None = None
    term: str | None = None


_SETS: Final = """
select '{name}', 0, id, target, target_version, rows, null::text from {schema}.map_sets
union all select '{name}', 1, null, target, target_version, rows, why from {schema}.maps_left_out
"""

_ROW: Final = (
    'm.set_id, page.rank, page.position, m.source_code, m.target_code, m.target_name, m.relation, m.term_type,'
    ' case when row_number() over (partition by m.source_code) = 1 then concept.document end'
)
# A concept's document is read with one of its rows alone: the page of a concept with many rows would else read it once
# for each of them.

_SET_PAGE: Final = """
with matched as materialized (
    select {rank} as rank, position from {schema}.mappings where set_id = $1{filters}
), page as (
    select rank, position from matched where (rank, position) > ($2, $3) order by rank, position limit $4
)
select (select count(*) from matched), exists (select from matched where rank = $2 and position = $3), true, {row}
from (select) one
left join page on true
left join {schema}.mappings m on m.set_id = $1 and m.position = page.position
left join {schema}.concepts concept on concept.code = m.source_code
order by page.rank, page.position
"""

_CONCEPT_PAGE: Final = """
with matched as materialized (
    select set_id, position from {schema}.mappings where source_code = $1 and set_id = any($2::text[])
), page as (
    select set_id, 0 as rank, position from matched
    where (set_id collate "C", position) > ($3, $4) order by set_id collate "C", position limit $5
)
select (select count(*) from matched),
    exists (select from matched where set_id = $3 and position = $4),
    exists (select from {schema}.concepts where code = $1), {row}
from (select) one
left join page on true
left join {schema}.mappings m on m.set_id = page.set_id and m.position = page.position
left join {schema}.concepts concept on concept.code = m.source_code
order by page.set_id collate "C", page.position
"""


async def stated(connection: Connection, states: Sequence[State]) -> dict[str, Stated]:
    """What each of `states` states of its maps, by its schema; one round trip for them all."""
    if not states:
        return {}
    for state in states:
        readable(state, 1)
    parts = [_SETS.format(name=state.schema, schema=quoted(state)) for state in states]
    query = (  # every part is the store's own schema name, never a request's text
        f'select * from ({" union all ".join(parts)}) as found (schema, kind, id, target, version, rows, why)'  # noqa: S608
        ' order by schema, kind, id collate "C", target collate "C", version collate "C", why'
    )
    found = {state.schema: Stated([], []) for state in states}
    for row in await connection.fetch(query):
        schema, kind, name, target, version, rows, why = cast(
            'tuple[str, int, str, str, str | None, int, str]', tuple(row)
        )
        if kind == 0:
            found[schema].sets.append(MapSet(name, target, version, rows))
        else:
            found[schema].left_out.append(LeftOut(target, version, rows, why))
    return found


async def set_page(  # noqa: PLR0913 - the state, the set, its filters and the page: each one of its own
    connection: Connection, state: State, name: str, filters: Filters, *, after: tuple[int, int] | None, limit: int
) -> Page:
    """The mappings of the set `name` within `filters` after the (rank, position) `after`, at most `limit`: by rank,
    then position, which is by the concept's code number and then the release's order."""
    readable(state, limit)
    arguments: list[object] = [name, *(after or (-1, 0)), limit]
    clauses, rank = '', '0'
    asked = (
        ('source_code', filters.source),
        ('target_code', filters.target),
        ('name_key', None if filters.term is None else maps.key(filters.term)),
    )
    for column, value in asked:
        if value is not None:
            arguments.append(value)
            clauses += f' and {column} = ${len(arguments)}'
    if filters.term is not None:
        arguments.append(maps.plain(filters.term))
        rank = f'(name_plain <> ${len(arguments)})::integer'
    query = _SET_PAGE.format(schema=quoted(state), filters=clauses, rank=rank, row=_ROW)
    return _page(await connection.fetch(query, *arguments), after is None)


async def concept_page(  # noqa: PLR0913 - the state, the concept, the sets and the page: each one of its own
    connection: Connection,
    state: State,
    code: str,
    sets: Sequence[str],
    *,
    after: tuple[str, int] | None,
    limit: int,
) -> Page:
    """The mappings of the concept `code` in `sets` after the (set, position) `after`, at most `limit`: by set id,
    then position."""
    readable(state, limit)
    query = _CONCEPT_PAGE.format(schema=quoted(state), row=_ROW)
    return _page(await connection.fetch(query, code, list(sets), *(after or ('', 0)), limit), after is None)


def _page(rows: Sequence[object], first: bool) -> Page:
    found = [tuple(cast('tuple[object, ...]', row)) for row in rows]
    total, listed, held = cast('tuple[int, bool, bool]', found[0][:3])
    listed_rows = [row for row in found if row[3] is not None]
    documents = {row[6]: document_of(cast('str', row[-1])) for row in listed_rows if row[-1] is not None}
    page = [
        Row(
            *cast('tuple[str, int, int, str, str | None, str, str | None, str | None]', row[3:-1]),
            documents.get(row[6]),
        )
        for row in listed_rows
    ]
    return Page(total, page, first or listed, held)
