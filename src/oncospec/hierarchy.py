"""The read store's queries for NCIt's own hierarchy (A4) over a loaded state of `store.TERMINOLOGY_LAYOUT`, beside
`queries`: parents and children, ancestors and descendants, the paths up to a root, the top concepts (A17), and the
concepts one step away from several (A18).

Each function refuses a state of another table layout than `store.TERMINOLOGY_LAYOUT` and a limit below one, and is one
round trip to PostgreSQL.
"""

from dataclasses import dataclass
import json
from typing import TYPE_CHECKING
from typing import Literal
from typing import cast

from oncospec.queries import DEEPEST
from oncospec.queries import QueryError
from oncospec.queries import checked
from oncospec.queries import quoted
from oncospec.queries import readable

if TYPE_CHECKING:
    from collections.abc import Sequence

    from oncospec.queries import Connection
    from oncospec.store import State


@dataclass(frozen=True)
class Reached:
    """A concept an ancestors or descendants list reaches: its code, its depth (the fewest parent edges, over both
    kinds) and its stored document (None where the state holds no concept of that code)."""

    code: str
    depth: int
    document: dict[str, object] | None


@dataclass(frozen=True)
class ReachedPage:
    """A page of ancestors or descendants, `total` the number in the whole list (within the depth), `after` the
    (depth, code) to pass for the next page (None on the last)."""

    total: int
    reached: list[Reached]
    after: tuple[int, str] | None


@dataclass(frozen=True)
class PathPage:
    """A page of the paths from a concept up to a root: `total` the number of paths, `paths` each path's codes from
    the concept up, `documents` every code on the page with its stored document (None where the state holds no
    concept of it), `after` the number of paths served through this page, for the next page (None on the last), and
    `below` the `total` of the children list of each concept on the page that the state holds."""

    total: int
    paths: list[tuple[str, ...]]
    documents: dict[str, dict[str, object] | None]
    after: int | None
    below: dict[str, int]


type Edge = Literal['stated', 'defining']


EDGES: tuple[Edge, ...] = ('stated', 'defining')
"""The kinds of parent edge, in the order a related concept lists them: `rdfs:subClassOf` a named class, and a named
class in the `owl:equivalentClass` intersection (the builder's `defining`)."""


@dataclass(frozen=True)
class Related:
    """A concept a parent edge links to: its code, the kinds of edge in `EDGES` order, its stored document and the
    `total` of its own children list (both None where the state holds no concept of that code)."""

    code: str
    edges: tuple[Edge, ...]
    document: dict[str, object] | None
    children: int | None


@dataclass(frozen=True)
class RelatedPage:
    """A page of parents or children, `total` the number of related concepts, `after` the last code to pass for the
    next page (None on the last)."""

    total: int
    related: list[Related]
    after: str | None


@dataclass(frozen=True)
class Top:
    """A concept: its code, its stored document and the `total` of its children list, both None where the state holds no
    concept of the code."""

    code: str
    document: dict[str, object] | None
    children: int | None


type Step = Literal['parents', 'children', 'siblings']


STEPS: tuple[Step, ...] = ('parents', 'children', 'siblings')
"""How a concept one step away is reached; one reached in several ways counts as the first."""


type _NearbyRow = tuple[list[str], int, int, str, str | None, str | None, int]


class UnknownCodeError(QueryError):
    """A code asked for, `code`, for which the state has no concept."""

    def __init__(self, code: str) -> None:
        super().__init__(f'code {code!r}: the state has no such concept')
        self.code: str = code


@dataclass(frozen=True)
class Nearby:
    """A concept one step away: its code, the first of the codes asked for that it is reached `of`, its stored document
    and the `total` of its children list (both None where the state holds no concept of that code)."""

    code: str
    of: str
    document: dict[str, object] | None
    children: int | None


@dataclass(frozen=True)
class NearbyGroup:
    """The first concepts of one step, `total` the number in the whole group."""

    total: int
    concepts: list[Nearby]


async def parents(
    connection: Connection, state: State, code: str, *, after: str | None = None, limit: int
) -> RelatedPage:
    """A4: the concepts `code` has a parent edge to, each once with its edges, by code number (the code's length,
    then its characters; the builder refuses a code with a leading zero); `after` is the previous page's last code
    (keyset). A code the state has no concept for is refused (`QueryError`), an `after` that is no row of the list
    too (`UnlistedKeyError`)."""
    return await _related(connection, state, code, ('code', 'parent'), after=after, limit=limit)


async def children(
    connection: Connection, state: State, code: str, *, after: str | None = None, limit: int
) -> RelatedPage:
    """A4: the concepts with a parent edge to `code`, as `parents` orders and pages them."""
    return await _related(connection, state, code, ('parent', 'code'), after=after, limit=limit)


async def _related(  # noqa: PLR0913 - the code, the edge's direction and the page: each a parameter of its own
    connection: Connection, state: State, code: str, columns: tuple[str, str], *, after: str | None, limit: int
) -> RelatedPage:
    """One page of the concepts linked to `code` by a parent edge whose column `columns[0]` is `code`; they are in
    `columns[1]`."""
    readable(state, limit)
    of, to = columns
    query = _RELATED.format(schema=quoted(state), of=of, to=to)
    rows = await connection.fetch(query, code, after or '', limit + 1)
    found = [cast('tuple[int, bool, bool, str | None, list[bool] | None, str | None, int]', tuple(row)) for row in rows]
    total = checked(code, *found[0][:3])
    related = [
        Related(
            near,
            tuple(EDGES[int(kind)] for kind in kinds),
            None if document is None else json.loads(document),
            None if document is None else below,
        )
        for _, _, _, near, kinds, document, below in found[:limit]
        if near is not None and kinds is not None
    ]
    return RelatedPage(total, related, related[-1].code if len(rows) > limit else None)


async def top_codes(connection: Connection, state: State) -> tuple[str, ...]:
    """A17: the codes of the state's concepts without a parent edge of either kind, by code number. It reads every
    concept's code and every edge, so a caller asks once for a state, which never changes."""
    readable(state, 1)
    rows = await connection.fetch(_TOP_CODES.format(schema=quoted(state)))
    return tuple(cast('str', row[0]) for row in rows)


async def counted(connection: Connection, state: State, codes: Sequence[str]) -> list[Top]:
    """The concepts of `codes`, one for each, in their order, with the number of their children."""
    rows = await connection.fetch(_COUNTED.format(schema=quoted(state)), codes)
    found = [cast('tuple[str, str | None, int]', tuple(row)) for row in rows]
    return [
        Top(code, None, None) if document is None else Top(code, cast('dict[str, object]', json.loads(document)), below)
        for code, document, below in found
    ]


async def nearby(connection: Connection, state: State, codes: Sequence[str], *, limit: int) -> dict[Step, NearbyGroup]:
    """A18: the parents, children and siblings (the other children of a parent) of `codes`, over both kinds of edge,
    without `codes` themselves. A concept stands once: in the first of `STEPS` that reaches it, by the first of `codes`.
    A group lists the concepts of the first code first, each code's by code number, and at most `limit`. A code the
    state has no concept for is refused (`UnknownCodeError`)."""
    readable(state, limit)
    rows = await connection.fetch(_NEARBY.format(schema=quoted(state)), codes, limit)
    found = [cast('_NearbyRow', tuple(row)) for row in rows]
    unknown = [code for code in codes if code not in found[0][0]]
    if unknown:
        raise UnknownCodeError(unknown[0])
    groups: dict[Step, NearbyGroup] = {step: NearbyGroup(0, []) for step in STEPS}
    for _, step, total, of, code, document, below in found:
        if code is not None:
            known = document is not None
            concept = Nearby(code, of, json.loads(document) if known else None, below if known else None)
            groups[STEPS[step]] = NearbyGroup(total, [*groups[STEPS[step]].concepts, concept])
    return groups


async def descendants(  # noqa: PLR0913 - the code, its depth and the page: each a parameter of its own
    connection: Connection,
    state: State,
    code: str,
    *,
    max_depth: int | None = None,
    after: tuple[int, str] | None = None,
    limit: int,
) -> ReachedPage:
    """A4: the descendants of `code` over both kinds of parent edge, each once at its shortest depth, within
    `max_depth` if given, ordered by depth, then code number (the code's length, then its characters); `after` is the
    previous page's last (depth, code). A code the state has no concept for is refused (`QueryError`), an `after`
    that is no row of the list within `max_depth` too (`UnlistedKeyError`)."""
    return await _reached(connection, state, code, ('ancestor', 'descendant'), max_depth, after=after, limit=limit)


async def ancestors(
    connection: Connection, state: State, code: str, *, after: tuple[int, str] | None = None, limit: int
) -> ReachedPage:
    """A4: the ancestors of `code`, as `descendants` orders and pages its descendants."""
    return await _reached(connection, state, code, ('descendant', 'ancestor'), None, after=after, limit=limit)


async def paths(connection: Connection, state: State, code: str, *, offset: int = 0, limit: int) -> PathPage:
    """A4: the paths from `code` up to a root, over both kinds of parent edge (a pair held by both is one step),
    ordered step by step by code number from `code` up, but the first path through each direct parent before all others
    (D46); `offset` paths are skipped. A path ends at a concept without parents or at a parent the state holds no
    concept of. A code the state has no concept for is refused (`QueryError`); an offset at or past the total gives a
    page without paths."""
    readable(state, limit)
    rows = await connection.fetch(_PATHS.format(schema=quoted(state)), code, offset, limit)
    total, known, listed, documents, counts = cast('tuple[int, bool, str, str, str]', tuple(rows[0]))
    if not known:
        raise QueryError(f'code {code!r}: the state has no such concept')
    found = [tuple(codes) for codes in cast('list[list[str]]', json.loads(listed))]
    held = cast('dict[str, dict[str, object] | None]', json.loads(documents))
    below = cast('dict[str, int]', json.loads(counts))
    return PathPage(total, found, held, offset + limit if offset + limit < total else None, below)


async def _reached(  # noqa: PLR0913 - the code, the closure's direction, the depth and the page
    connection: Connection,
    state: State,
    code: str,
    columns: tuple[str, str],
    max_depth: int | None,
    *,
    after: tuple[int, str] | None,
    limit: int,
) -> ReachedPage:
    """One page of the closure's rows whose column `columns[0]` is `code`; the concepts reached are in `columns[1]`."""
    readable(state, limit)
    of, to = columns
    depth, code_after = after or (0, '')
    query = _REACHED.format(schema=quoted(state), of=of, to=to)
    # A depth past the closure's deepest row bounds nothing, so one beyond PostgreSQL's integer is the same as none.
    bound = None if max_depth is None or max_depth > DEEPEST else max_depth
    rows = await connection.fetch(query, code, bound, depth, code_after, limit + 1)
    found = [cast('tuple[int, bool, bool, str | None, int | None, str | None]', tuple(row)) for row in rows]
    total = checked(code, *found[0][:3])
    reached = [
        Reached(near, near_depth, None if document is None else json.loads(document))
        for _, _, _, near, near_depth, document in found[:limit]
        if near is not None and near_depth is not None
    ]
    following = (reached[-1].depth, reached[-1].code) if len(rows) > limit else None
    return ReachedPage(total, reached, following)


_PATHS = """
with recursive walk (head, codes, numbers) as (
    select $1::text, array[$1::text], array[]::integer[]
    union all
    select edge.parent, walk.codes || edge.parent, walk.numbers || substr(edge.parent, 2)::integer
    from walk cross join lateral (select distinct parent from {schema}.parents where code = walk.head) edge
),
ended as (
    select codes, numbers from walk where not exists (select from {schema}.parents where code = walk.head)
),
ranked as (
    select codes, numbers, row_number() over (partition by codes[2] order by numbers) > 1 as further from ended
),
page as (
    select codes, numbers, further from ranked order by further, numbers offset $2 limit $3
),
listed as (
    select distinct unnest(codes) as code from page
)
select (select count(*) from ended) as total, exists (select from {schema}.concepts where code = $1) as known,
    (select coalesce(jsonb_agg(to_jsonb(codes) order by further, numbers), '[]') from page)::text as paths,
    (select coalesce(jsonb_object_agg(listed.code, concept.document), '{{}}')
        from listed left join {schema}.concepts concept on concept.code = listed.code)::text as documents,
    (select coalesce(jsonb_object_agg(listed.code, (
            select count(distinct edge.code) from {schema}.parents edge where edge.parent = listed.code
        )), '{{}}') from listed join {schema}.concepts concept on concept.code = listed.code)::text as below
"""
# The paths up from the code $1 over the distinct (code, parent) pairs, a path ending where its head has no parent
# row; ordered by the numbers of its parents in turn (every path starts at $1, which need not be a code at all), but
# the first path through each direct parent before all others (D46); offset $2, the page size $3. The builder refuses a
# cycle, so the walk ends. `below` counts the children of the page's concepts alone, by an index of the edges.


_RELATED = """
select (select count(distinct {to}) from {schema}.parents where {of} = $1) as total,
    exists (select from {schema}.concepts where code = $1) as known,
    ($2 = '' or exists (select from {schema}.parents where {of} = $1 and {to} = $2)) as held,
    page.near, page.kinds, page.document,
    (select count(distinct below.code) from {schema}.parents below where below.parent = page.near) as below
from (select) as one left join lateral (
    select edge.near, edge.kinds, concept.document from (
        select {to} as near, array_agg(distinct defining order by defining) as kinds from {schema}.parents
        where {of} = $1 and (length({to}), {to}) > (length($2), $2)
        group by {to}
    ) edge left join {schema}.concepts concept on concept.code = edge.near
    order by length(edge.near), edge.near limit $3
) page on true
"""
# Parents or children of the code $1 after the code $2 ('' for the first page; `held` looks it up by an index of
# the edges), the page size plus one $3. The edges of a pair are its rows' `defining` in order, false (stated) first.
# `below` counts the children of a concept of the page alone, by an index of the edges.


_TOP_CODES = """
select concept.code from {schema}.concepts concept
where not exists (select from {schema}.parents edge where edge.code = concept.code)
order by length(concept.code), concept.code
"""

_COUNTED = """
select asked.code, concept.document,
    (select count(distinct below.code) from {schema}.parents below where below.parent = asked.code) as below
from unnest($1::text[]) with ordinality as asked (code, place) left join {schema}.concepts concept using (code)
order by asked.place
"""


_NEARBY = """
with asked as (
    select code, place from unnest($1::text[]) with ordinality as asked (code, place)
),
near as (
    select edge.parent as code, 0 as step, place from asked join {schema}.parents edge on edge.code = asked.code
    union all
    select edge.code, 1, place from asked join {schema}.parents edge on edge.parent = asked.code
    union all
    select beside.code, 2, place from asked join {schema}.parents above on above.code = asked.code
        join {schema}.parents beside on beside.parent = above.parent
),
once as (
    select distinct on (code) code, step, place from near where code <> all($1) order by code, step, place
),
listed as (
    select *, count(*) over (partition by step) as total,
        row_number() over (partition by step order by place, length(code), code) as row
    from once
)
select (select coalesce(array_agg(code), '{{}}') from {schema}.concepts where code = any($1)) as held,
    page.step, page.total, page.of, page.code, page.document,
    (select count(distinct below.code) from {schema}.parents below where below.parent = page.code) as below
from (select) as one left join lateral (
    select listed.step, listed.total, listed.row, ($1::text[])[listed.place] as of, listed.code, concept.document
    from listed left join {schema}.concepts concept on concept.code = listed.code where listed.row <= $2
) page on true
order by page.step, page.row
"""
# The parents (step 0), children (1) and siblings (2) of the codes $1, the first $2 of each step. It reads the edges of
# every sibling once, for the total; documents and `below` are read for the listed concepts alone.


_REACHED = """
select (select count(*) from {schema}.closure where {of} = $1 and depth <= coalesce($2, 2147483647)) as total,
    exists (select from {schema}.concepts where code = $1) as known,
    ($4 = '' or exists (select from {schema}.closure where {of} = $1 and depth = $3 and {to} = $4
        and depth <= coalesce($2, 2147483647))) as held,
    page.near, page.depth, page.document
from (select) as one left join lateral (
    select edge.{to} as near, edge.depth, concept.document from {schema}.closure edge
    left join {schema}.concepts concept on concept.code = edge.{to}
    where edge.{of} = $1 and edge.depth <= coalesce($2, 2147483647)
        and (edge.depth, length(edge.{to}), edge.{to}) > ($3, length($4), $4)
    order by edge.depth, length(edge.{to}), edge.{to} limit $5
) page on true
"""
# Ancestors or descendants of the code $1 within the depth $2 (null: every depth), after the (depth, code) $3, $4
# ((0, '') for the first page), the page size plus one $5. The closure holds one row per pair, at the fewest edges;
# `held`: ($3, $4) is a row, one lookup by an index of the closure.
