"""The read store's queries over a loaded layout-4 state: completion (A15), search (A8), parents, children,
ancestors and descendants (A4), relationships (A5); and S4's join of a layout-3 registry state's concept usage
with it (`usage`).

Each function refuses a state of another table layout than `store.TERMINOLOGY_LAYOUT` and a limit below one, and is one
round trip to PostgreSQL (`search` one more to check its filters when it has any). A text is split into words by
`oncospec.words.words`, the rule the builder used for the state's names, and its tsquery is built by cast from those
words, never by PostgreSQL's text parser. A text without a word matches nothing.

Search and completion read the names rows: one per preferred name (P108) and synonym (P90). A result is a concept
with its best row; a concept is never returned twice.

- `prefix`: every query word is a prefix of a word of the same row, in any order;
- `words`: every query word is a word of the same row, in any order;
- `phrase`: the query's words stand in the row consecutively and in that order;
- `exact`: the row's words are the query's words, in order, and no others.

Case and marks are folded as `words` folds them; there is no stemming and no tolerance of typing errors. Each type's
rows include the next stricter type's: exact ⊂ phrase ⊂ words ⊂ prefix.
"""

from dataclasses import astuple
from dataclasses import dataclass
import json
from typing import TYPE_CHECKING
from typing import Literal
from typing import cast

from oncospec.store import REGISTRY_LAYOUT
from oncospec.store import TERMINOLOGY_LAYOUT as LAYOUT
from oncospec.words import words

if TYPE_CHECKING:
    import asyncpg
    from asyncpg.pool import PoolConnectionProxy

    from oncospec.store import State

    type Connection = asyncpg.Connection | PoolConnectionProxy

type Match = Literal['exact', 'phrase', 'words', 'prefix']
MATCHES: tuple[Match, ...] = ('exact', 'phrase', 'words', 'prefix')
"""The match types, strongest first: a row's strength is the first of them it satisfies."""

ANY_VALUE_SET = '*'
"""`value_set` naming every subset: the concept is the source of at least one A8 association."""


class QueryError(Exception):
    """A query names something the state does not have (a status, a property, a value set, a concept); the message
    names the parameter and the value."""


class UnlistedKeyError(QueryError):
    """A page's `after` is no row of the list asked for, within its filters and depth."""


@dataclass(frozen=True)
class Name:
    """The names row a result matched: `kind` P108 or P90, its `position` among the concept's annotations (where its
    axioms, the term type and source, are) and its `text` as the release writes it."""

    kind: str
    position: int
    text: str


@dataclass(frozen=True)
class Hit:
    """One result: a concept and its best row; `name` is None for a search without a text."""

    code: str
    name: Name | None


@dataclass(frozen=True)
class SearchKey:
    """A result's place in search order, the keyset cursor of the next page: its strength (the index of its best row's
    type in `MATCHES`, 0 without a text), 0 for P108 and 1 for P90, its number of words, and its code's number."""

    strength: int
    kind: int
    size: int
    number: int


@dataclass(frozen=True)
class SearchPage:
    """A page of search results, `total` the number of concepts the whole search matches, `after` the key to pass for
    the next page (None on the last)."""

    total: int
    hits: list[Hit]
    after: SearchKey | None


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
    concept of it), `after` the number of paths served through this page, for the next page (None on the last)."""

    total: int
    paths: list[tuple[str, ...]]
    documents: dict[str, dict[str, object] | None]
    after: int | None


type Edge = Literal['stated', 'defining']
EDGES: tuple[Edge, ...] = ('stated', 'defining')
"""The kinds of parent edge, in the order a related concept lists them: `rdfs:subClassOf` a named class, and a named
class in the `owl:equivalentClass` intersection (the builder's `defining`)."""


@dataclass(frozen=True)
class Related:
    """A concept a parent edge links to: its code, the kinds of edge in `EDGES` order, and its stored document (None
    where the state holds no concept of that code)."""

    code: str
    edges: tuple[Edge, ...]
    document: dict[str, object] | None


@dataclass(frozen=True)
class RelatedPage:
    """A page of parents or children, `total` the number of related concepts, `after` the last code to pass for the
    next page (None on the last)."""

    total: int
    related: list[Related]
    after: str | None


type Direction = Literal['outgoing', 'incoming']
DIRECTIONS: tuple[Direction, ...] = ('outgoing', 'incoming')
"""The directions of a relationship from the concept's side, in the order a list gives them."""

type KindType = Literal['role', 'association']


@dataclass(frozen=True)
class Relationship:
    """One row of the state's roles or associations that links the concept with `other`: its direction, the kind's
    code and type (the table it is in), the other concept's stored document (None where the state holds no concept of
    that code), and for a role its place in the class as stored (`in`, `expression`, `nesting`; None for an
    association)."""

    direction: Direction
    kind: str
    type: KindType
    other: str
    document: dict[str, object] | None
    place: dict[str, object] | None


@dataclass(frozen=True)
class RelationshipPage:
    """A page of relationships, `total` the number in the whole list (within the filters), `after` the key to pass for
    the next page (None on the last): the last row's (direction, type, kind, other, place)."""

    total: int
    relationships: list[Relationship]
    after: tuple[str, str, str, str, str] | None


ROLES = ('object class', 'property', 'representation', 'value meaning')
"""The roles a data element uses a concept in, in the order of an entry's uses."""

ALL_ROLES = frozenset(ROLES)


@dataclass(frozen=True)
class Use:
    """A concept a data element uses: its code, the role, and the (public id, version) of the object class, property,
    representation or value meaning it is used through."""

    code: str
    role: str
    item: tuple[str, str]


@dataclass(frozen=True)
class UsageEntry:
    """A data element version and its matching uses."""

    data_element: tuple[str, str]
    uses: list[Use]


@dataclass(frozen=True)
class UsagePage:
    """A page of usage, `total` the number of data element versions the whole query matches, `after` the last entry's
    data element to pass for the next page (None on the last)."""

    total: int
    entries: list[UsageEntry]
    after: tuple[str, str] | None


async def usage(  # noqa: PLR0913 - the two states, the code, its filters and the page: each a parameter of its own
    connection: Connection,
    terminology: State,
    registry: State,
    code: str,
    *,
    descendants: bool,
    roles: frozenset[str] = ALL_ROLES,
    after: tuple[str, str] | None = None,
    limit: int,
) -> UsagePage:
    """S4: the data element versions of the registry state that use `code` (with `descendants`, `code` or any concept
    below it in the terminology state's closure) in one of `roles`, through a concept usage line that is an NCIt
    reference (`ncit`, D4: a standalone code whose origin is NCI Thesaurus); a line that is not is never joined.

    Each entry holds the data element's matching uses, a use once however often the registry repeats it (D4 keeps a
    line per display order). Entries are ordered by the data element's public id as a number, then its version as its
    numbers (2 < 2.1 < 2.9 < 2.10 < 10); uses by the code's number, the role in `ROLES` order, then the item's id and
    version as numbers. `after` is the previous page's last data element (keyset).

    Refused (`QueryError`): a role not in `ROLES`, no role, a limit below one, a terminology state not in layout 4 or a
    registry state not in layout 3, and, as in A4, a code the terminology state has no concept for. So the uses of a
    code the registry marks as an NCIt reference but the release lacks cannot be read here."""
    _readable(terminology, limit)
    _check_roles(roles)
    if registry.layout != REGISTRY_LAYOUT:
        layout = f'table layout {registry.layout}; S4 reads {REGISTRY_LAYOUT}'
        raise QueryError(f'state {registry.source}@{registry.version}: {layout}')
    key = (int(after[0]), [int(number) for number in after[1].split('.')]) if after is not None else (None, None)
    query = _USAGE.format(terminology=_quoted(terminology), registry=_quoted(registry))
    rows = await connection.fetch(query, code, descendants, sorted(roles), *key, limit + 1, list(ROLES))
    found = [cast('tuple[int, bool, str | None, str | None, str, str, str, str]', tuple(row)) for row in rows]
    total, known = found[0][:2]
    if not known:
        raise QueryError(f'code {code!r}: the state has no such concept')
    entries: dict[tuple[str, str], list[Use]] = {}
    for _, _, element, version, used, role, item, item_version in found:
        if element is not None and version is not None:
            entries.setdefault((element, version), []).append(Use(used, role, (item, item_version)))
    page = [UsageEntry(element, uses) for element, uses in entries.items()]
    return UsagePage(total, page[:limit], page[limit - 1].data_element if len(page) > limit else None)


def _check_roles(roles: frozenset[str]) -> None:
    if not roles:
        raise QueryError('roles: none given; a usage query names at least one of ' + ', '.join(ROLES))
    if unknown := sorted(roles - ALL_ROLES):
        raise QueryError(f'role {unknown[0]!r}: not one of ' + ', '.join(ROLES))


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
    _readable(state, limit)
    of, to = columns
    query = _RELATED.format(schema=_quoted(state), of=of, to=to)
    rows = await connection.fetch(query, code, after or '', limit + 1)
    found = [cast('tuple[int, bool, bool, str | None, list[bool] | None, str | None]', tuple(row)) for row in rows]
    total = _checked(code, *found[0][:3])
    related = [
        Related(near, tuple(EDGES[int(kind)] for kind in kinds), None if document is None else json.loads(document))
        for _, _, _, near, kinds, document in found[:limit]
        if near is not None and kinds is not None
    ]
    return RelatedPage(total, related, related[-1].code if len(rows) > limit else None)


async def relationships(  # noqa: PLR0913 - the code, its two filters and the page: each a parameter of its own
    connection: Connection,
    state: State,
    code: str,
    *,
    kind: str | None = None,
    direction: Direction | None = None,
    after: tuple[str, str, str, str, str] | None = None,
    limit: int,
) -> RelationshipPage:
    """A5: the rows of the state's roles and associations with `code` as subject (outgoing) or target (incoming), within
    `kind` (an R- or A-code, matched in either table) and `direction` if given, ordered by direction (outgoing first),
    type (role first), the kind's number, the other concept's number, and for roles `in`, `expression` and `nesting`
    (as JSON text, each step's `operator` before its `member`); `after` is the previous page's last key (keyset): its
    direction, type, kind, other code and place (a role's `{in, expression, nesting}` as JSON with sorted keys, '' for
    an association). A code the state has no concept for is refused (`QueryError`), an `after` that is no row of the
    list within the filters too (`UnlistedKeyError`)."""
    _readable(state, limit)
    key = _relationship_key(after)
    rows = await connection.fetch(_RELATIONSHIPS.format(schema=_quoted(state)), code, kind, direction, *key, limit + 1)
    found = [
        cast('tuple[int, bool, bool, Direction | None, KindType, str, str, str | None, str | None]', tuple(row))
        for row in rows
    ]
    total = _checked(code, *found[0][:3])
    listed = [
        Relationship(
            way, kind_code, kind_type, other, None if document is None else json.loads(document), _place(place)
        )
        for _, _, _, way, kind_type, kind_code, other, place, document in found[:limit]
        if way is not None
    ]
    last = listed[-1] if len(rows) > limit else None
    following = None if last is None else (last.direction, last.type, last.kind, last.other, _place_text(last.place))
    return RelationshipPage(total, listed, following)


def _place(document: str | None) -> dict[str, object] | None:
    """A role's place as the state stores it, `{in, expression, nesting}`; None for an association."""
    if document is None:
        return None
    stored = cast('dict[str, object]', json.loads(document))
    return {name: stored[name] for name in ('in', 'expression', 'nesting')}


def _place_text(place: dict[str, object] | None) -> str:
    return '' if place is None else json.dumps(place, sort_keys=True, separators=(',', ':'))


def _relationship_key(after: tuple[str, str, str, str, str] | None) -> tuple[object, ...]:
    """The keyset's columns of `after`, as `_RELATIONSHIPS` orders by them, then its kind and place as its row holds
    them; before every row for None."""
    if after is None:
        return (-1, 0, 0, 0, '', '', 0, '', '', None)
    way, kind_type, kind, other, place_text = after
    place_in, expression, nesting = '', 0, ''
    if place_text:
        place = cast('dict[str, object]', json.loads(place_text))
        place_in, expression = cast('str', place['in']), cast('int', place['expression'])
        nesting = _nesting_text(cast('list[dict[str, object]]', place['nesting']))
    return (
        DIRECTIONS.index(cast('Direction', way)),
        0 if kind_type == 'role' else 1,
        int(kind[1:]),
        len(other),
        other,
        place_in,
        expression,
        nesting,
        kind,
        place_text or None,
    )


def _nesting_text(nesting: list[dict[str, object]]) -> str:
    """A role's nesting as the order compares it: compact JSON, each step's `operator` before its `member`."""
    steps = (f'{{"operator":{json.dumps(step["operator"])},"member":{step["member"]}}}' for step in nesting)
    return f'[{",".join(steps)}]'


async def complete(connection: Connection, state: State, text: str, limit: int) -> list[Hit]:
    """A15: the concepts with a row that every word of `text` is a prefix of a word of, at most `limit`.

    A concept's best row, and the order of the concepts, is by: (1) the row's words begin with the typed words, in
    order; (2) every typed word is a whole word of the row; (3) P108 before P90; (4) fewer words; (5) the code's
    number; within a concept, then its position."""
    _readable(state, limit)
    typed = words(text)
    if not typed:
        return []
    rows = await connection.fetch(
        _COMPLETE.format(schema=_quoted(state)),
        typed,
        _tsquery(typed, '&', ':*'),
        _tsquery(typed, '&'),
        limit,
    )
    found = (cast('tuple[str, str, int, str]', tuple(row)) for row in rows)
    return [Hit(code, Name(kind, position, name)) for code, kind, position, name in found]


async def search(  # noqa: PLR0913 - the filters A8's recorded requests use, each a parameter of its own
    connection: Connection,
    state: State,
    *,
    text: str | None,
    match: Match,
    status: str | None = None,
    prop: str | None = None,
    value: str | None = None,
    value_set: str | None = None,
    after: SearchKey | None = None,
    limit: int,
) -> SearchPage:
    """A8: the concepts with a row that matches `text` by `match`, narrowed by every filter given, in `SearchKey`
    order; without a text, every concept the filters keep, in code-number order.

    Filters: `status`, a concept status of the release (P310); `prop` and `value`, a P-code of the release and a value
    one of the concept's annotations of that property has exactly; `value_set`, a concept that is the target of the
    concept's A8 (Concept_In_Subset) association, or `ANY_VALUE_SET`. The population is every concept, active and
    retired. A status, property or value set the release does not have is refused (`QueryError`)."""
    _readable(state, limit)
    await _check_filters(connection, state, status=status, prop=prop, value=value, value_set=value_set)
    filters = (status, prop, value, value_set)
    key = astuple(after or SearchKey(-1, -1, -1, -1))
    if text is None:
        sql, arguments = _UNSEARCHED, (*filters, *key, limit + 1)
    else:
        terms = words(text)
        if not terms:
            return SearchPage(0, [], None)
        phrase = _tsquery(terms, '<->')
        found = {'exact': phrase, 'phrase': phrase, 'words': _tsquery(terms, '&'), 'prefix': _tsquery(terms, '&', ':*')}
        searched = (json.dumps(terms), phrase, found['words'], found[match], match == 'exact')
        sql, arguments = _SEARCHED, (*filters, *key, limit + 1, *searched)
    rows = await connection.fetch(sql.format(schema=_quoted(state), page=_PAGE), *arguments)
    # Each row: the total, then a hit's code, kind, position, text and key; one row of nulls but the total if none.
    found = [cast('_SearchRow', tuple(row)) for row in rows]
    hits = [
        Hit(code, None if kind is None or position is None or name is None else Name(kind, position, name))
        for _, code, kind, position, name, *_ in found[:limit]
        if code is not None
    ]
    following = SearchKey(*cast('tuple[int, int, int, int]', found[limit - 1][5:])) if len(found) > limit else None
    return SearchPage(found[0][0], hits, following)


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
    ordered step by step by code number from `code` up; `offset` paths are skipped. A path ends at a concept without
    parents or at a parent the state holds no concept of. A code the state has no concept for is refused
    (`QueryError`); an offset at or past the total gives a page without paths."""
    _readable(state, limit)
    rows = await connection.fetch(_PATHS.format(schema=_quoted(state)), code, offset, limit)
    total, known, listed, documents = cast('tuple[int, bool, str, str]', tuple(rows[0]))
    if not known:
        raise QueryError(f'code {code!r}: the state has no such concept')
    found = [tuple(codes) for codes in cast('list[list[str]]', json.loads(listed))]
    held = cast('dict[str, dict[str, object] | None]', json.loads(documents))
    return PathPage(total, found, held, offset + limit if offset + limit < total else None)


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
    _readable(state, limit)
    of, to = columns
    depth, code_after = after or (0, '')
    query = _REACHED.format(schema=_quoted(state), of=of, to=to)
    # A depth past the closure's deepest row bounds nothing, so one beyond PostgreSQL's integer is the same as none.
    bound = None if max_depth is None or max_depth > DEEPEST else max_depth
    rows = await connection.fetch(query, code, bound, depth, code_after, limit + 1)
    found = [cast('tuple[int, bool, bool, str | None, int | None, str | None]', tuple(row)) for row in rows]
    total = _checked(code, *found[0][:3])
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
page as (
    select codes, numbers from ended order by numbers offset $2 limit $3
)
select (select count(*) from ended) as total, exists (select from {schema}.concepts where code = $1) as known,
    (select coalesce(jsonb_agg(to_jsonb(codes) order by numbers), '[]') from page)::text as paths,
    (select coalesce(jsonb_object_agg(listed.code, concept.document), '{{}}')
        from (select distinct unnest(codes) as code from page) listed
        left join {schema}.concepts concept on concept.code = listed.code)::text as documents
"""
# The paths up from the code $1 over the distinct (code, parent) pairs, a path ending where its head has no parent
# row; ordered by the numbers of its parents in turn (every path starts at $1, which need not be a code at all);
# offset $2, the page size $3. The builder refuses a cycle, so the walk ends.

_COMPLETE = """
with rows as (
    select n.code, n.kind, n.position, n.document->>'text' as text,
        not (jsonb_array_length(n.document->'words') >= cardinality($1::text[]) and not exists (
            select from unnest($1::text[]) with ordinality as typed (word, i)
            where not starts_with(n.document->'words'->>(typed.i::integer - 1), typed.word)
        )) as unordered,
        not (n.tsv @@ $3::tsquery) as partial,
        n.kind <> 'P108' as synonym,
        jsonb_array_length(n.document->'words') as size
    from {schema}.names n
    where n.tsv @@ $2::tsquery
),
best as (
    select distinct on (code) * from rows order by code, unordered, partial, synonym, size, position
)
select code, kind, position, text from best
order by unordered, partial, synonym, size, substr(code, 2)::integer
limit $4
"""
_RELATED = """
select (select count(distinct {to}) from {schema}.parents where {of} = $1) as total,
    exists (select from {schema}.concepts where code = $1) as known,
    ($2 = '' or exists (select from {schema}.parents where {of} = $1 and {to} = $2)) as held,
    page.near, page.kinds, page.document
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
DEEPEST = 2**31 - 1
"""The largest depth PostgreSQL's `integer` holds; the closure's depths are integers."""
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
_RELATIONSHIPS = """
with linked as (
    select 0 as way, 0 as type, role as kind, target as other, document as place from {schema}.roles where code = $1
    union all
    select 1, 0, role, code, document from {schema}.roles where target = $1
    union all
    select 0, 1, association, target, null from {schema}.associations where code = $1
    union all
    select 1, 1, association, code, null from {schema}.associations where target = $1
),
kept as (
    select linked.*, substr(kind, 2)::integer as number, coalesce(place->>'in', '') as place_in,
        coalesce((place->'expression')::integer, 0) as expression,
        case when place is null then '' else coalesce((
            select '[' || string_agg(
                format('{{"operator":%s,"member":%s}}', to_jsonb(step->>'operator')::text, step->>'member'), ','
                order by position
            ) || ']'
            from jsonb_array_elements(place->'nesting') with ordinality as steps (step, position)
        ), '[]') end as nesting
    from linked
    where ($2::text is null or kind = $2) and ($3::text is null or way = case $3 when 'outgoing' then 0 else 1 end)
)
select (select count(*) from kept) as total, exists (select from {schema}.concepts where code = $1) as known,
    ($4 < 0 or ($2::text is null or $12 = $2) and ($3::text is null or $4 = case $3 when 'outgoing' then 0 else 1 end)
        and exists (
            select from {schema}.roles where $5 = 0 and role = $12 and code = case $4 when 0 then $1 else $8 end
                and target = case $4 when 0 then $8 else $1 end and $13::jsonb = jsonb_build_object(
                    'in', document->'in', 'expression', document->'expression', 'nesting', document->'nesting')
            union all
            select from {schema}.associations where $5 = 1 and association = $12
                and code = case $4 when 0 then $1 else $8 end and target = case $4 when 0 then $8 else $1 end
        )) as held,
    page.direction, page.kind_type, page.kind, page.other, page.place, page.document
from (select) as one left join lateral (
    select case picked.way when 0 then 'outgoing' else 'incoming' end as direction,
        case picked.type when 0 then 'role' else 'association' end as kind_type, picked.kind, picked.other,
        picked.place::text as place, concept.document::text as document
    from (
        select * from kept
        where (
            kept.way, kept.type, kept.number, length(kept.other), kept.other, kept.place_in, kept.expression,
            kept.nesting
        ) > ($4, $5, $6, $7, $8, $9, $10, $11)
        order by kept.way, kept.type, kept.number, length(kept.other), kept.other, kept.place_in, kept.expression,
            kept.nesting
        limit $14
    ) picked left join {schema}.concepts concept on concept.code = picked.other
    order by picked.way, picked.type, picked.number, length(picked.other), picked.other, picked.place_in,
        picked.expression, picked.nesting
) page on true
"""
# Relationships of the code $1 within the kind $2 and the direction $3 (null: every one), after the keyset $4 to $11
# (way, type, kind number, other code's length and text, a role's in, expression and nesting text; `_relationship_key`),
# whose kind $12 and place $13 (null for an association) `held` looks up by an index on the subject's code; the page
# size plus one $14. An association's place is ('', 0, ''), so only rows of one type ever compare it. The
# page is picked and ordered first, and only its rows are joined with their concepts.
# Usage: the code $1, with descendants $2, the roles $3, the keyset $4 and $5 (the id, the version's numbers; null for
# the first page), the page size plus one $6 and `ROLES` $7. The codes are concepts of the terminology state (so a code
# the registry marks as NCIt's that is none, such as a compound one, joins nothing and is refused). The data elements
# are found by the code index (the codes as
# an array), and only a page's are read for their uses (the codes as a hashed set). A page's rows are its data elements'
# uses, in order.
_USAGE = """
with codes as materialized (
    select code from {terminology}.concepts where code = $1
    union select descendant from {terminology}.closure where $2::boolean and ancestor = $1
),
elements as (
    select u.data_element_id as element, u.data_element_version as version,
        u.data_element_id::bigint as number, string_to_array(u.data_element_version, '.')::integer[] as numbers
    from {registry}.concept_usage u
    where u.code = any(array(select code from codes)) and u.ncit and u.role = any($3::text[])
    group by u.data_element_id, u.data_element_version
),
page as (
    select * from elements where $4::bigint is null or (number, numbers) > ($4::bigint, $5::integer[])
    order by number, numbers limit $6
)
select (select count(*) from elements) as total,
    exists (select from {terminology}.concepts where code = $1) as known,
    shown.element, shown.version, shown.code, shown.role, shown.item, shown.item_version
from (select) as one left join lateral (
    select page.number, page.numbers, page.element, page.version, used.* from page cross join lateral (
        select distinct u.code, u.role, u.document->'item'->>0 as item, u.document->'item'->>1 as item_version
        from {registry}.concept_usage u
        where (u.data_element_id, u.data_element_version) = (page.element, page.version)
            and u.code in (select code from codes) and u.ncit and u.role = any($3::text[])
    ) as used
) as shown on true
order by shown.number, shown.numbers, substr(shown.code, 2)::integer, array_position($7::text[], shown.role),
    shown.item::bigint, string_to_array(shown.item_version, '.')::integer[]
"""
type _SearchRow = tuple[
    int, str | None, str | None, int | None, str | None, int | None, int | None, int | None, int | None
]

# Search: the filters are $1 to $4 (status, property, value, value set; null for none), the keyset $5 to $8, the page
# size plus one $9; with a text, its words as JSON $10, its phrase, words and match tsqueries $11 to $13, and whether
# the match is exact $14. `{code}` is the concept code column the filters test.
_KEPT = """
($1::text is null or exists (
    select from {schema}.concepts held where held.code = {code}
    and held.document->'annotations' @> jsonb_build_array(jsonb_build_object('code', 'P310', 'value', $1::text))
))
and ($2::text is null or exists (
    select from {schema}.concepts held where held.code = {code}
    and held.document->'annotations' @> jsonb_build_array(jsonb_build_object('code', $2::text, 'value', $3::text))
))
and ($4::text is null or exists (
    select from {schema}.associations link
    where link.code = {code} and link.association = 'A8' and ($4 = '*' or link.target = $4)
))
"""
_PAGE = """
select (select count(*) from hits) as total, page.* from (select) as one left join lateral (
    select * from hits where (strength, kind_rank, size, number) > ($5, $6, $7, $8)
    order by strength, kind_rank, size, number limit $9
) as page on true
"""
_UNSEARCHED = """
with hits as materialized (
    select c.code, null::text as kind, null::integer as position, null::text as text,
        0 as strength, 0 as kind_rank, 0 as size, substr(c.code, 2)::integer as number
    from {schema}.concepts c where {kept}
)
{page}
""".replace('{kept}', _KEPT.replace('{code}', 'c.code'))
_SEARCHED = """
with hits as materialized (
    select distinct on (code) * from (
        select n.code, n.kind, n.position, n.document->>'text' as text,
            case when n.document->'words' = $10::jsonb then 0
                when n.tsv @@ $11::tsquery then 1
                when n.tsv @@ $12::tsquery then 2 else 3 end as strength,
            (n.kind <> 'P108')::integer as kind_rank,
            jsonb_array_length(n.document->'words') as size,
            substr(n.code, 2)::integer as number
        from {schema}.names n
        where n.tsv @@ $13::tsquery and (not $14::boolean or n.document->'words' = $10::jsonb) and {kept}
    ) as rows order by code, strength, kind_rank, size, position
)
{page}
""".replace('{kept}', _KEPT.replace('{code}', 'n.code'))
_CHECK = """
select $1::text is null or coalesce(r.document->'conceptStatuses' ? $1, false) as status,
    $2::text is null or (starts_with($2, 'P') and coalesce(r.document->'annotationProperties' ? $2, false)) as prop,
    $3::text is null or $3 = '*' or exists (select from {schema}.concepts c where c.code = $3) as value_set
from {schema}.release r
"""


async def _check_filters(  # noqa: PLR0913 - the four filters of `search`
    connection: Connection,
    state: State,
    *,
    status: str | None,
    prop: str | None,
    value: str | None,
    value_set: str | None,
) -> None:
    """Refuse a filter the state does not have, naming it; one round trip, none without a filter."""
    if (prop is None) != (value is None):
        raise QueryError(f'prop {prop!r} and value {value!r}: a property filter needs both')
    if status is None and prop is None and value_set is None:
        return
    row = await connection.fetchrow(_CHECK.format(schema=_quoted(state)), status, prop, value_set)
    row = cast('asyncpg.Record', row)  # a loaded state has its one release row
    for name, given in (('status', status), ('prop', prop), ('value_set', value_set)):
        if not row[name]:
            raise QueryError(f'{name} {given!r}: the release has no such {_WHAT[name]}')


_WHAT = {'status': 'concept status', 'prop': 'annotation property (P-code)', 'value_set': 'concept'}


def _checked(code: str, total: int, known: bool, held: bool) -> int:
    """A page's `total`, once its row says the state has a concept `code` and the list a row `after`."""
    if not known:
        raise QueryError(f'code {code!r}: the state has no such concept')
    if not held:
        raise UnlistedKeyError(f'after: no row of the list of {code!r}')
    return total


def _readable(state: State, limit: int) -> None:
    """Refuse a state these queries cannot read and a page that could hold nothing."""
    if state.layout != LAYOUT:
        raise QueryError(
            f'state {state.source}@{state.version}: table layout {state.layout}; these queries read {LAYOUT}'
        )
    if limit < 1:
        raise QueryError(f'limit {limit}: a page holds at least one result')


def _quoted(state: State) -> str:
    return f'"{state.schema}"'


def _tsquery(terms: list[str], operator: str, suffix: str = '') -> str:
    """A tsquery's text from words, which hold letters and digits only (`words`), so quoting each is enough."""
    return f' {operator} '.join(f"'{term}'{suffix}" for term in terms)
