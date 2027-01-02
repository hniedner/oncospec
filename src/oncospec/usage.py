# pyright: reportAny=false, reportExplicitAny=false
"""S4's join of a registry state's uses of NCIt's codes with a terminology state's hierarchy (#34, #230, D56): the data
elements that use a concept or one below it, and every such use in one of them.

Counted are the references to NCIt alone (`ncit`, D4, D52). A use is a concept, its role and the item that holds it; a
value meaning gives one for each permissible value of the data element's domain that it stands for. Each use comes once,
however often the registry repeats it: those of the concept asked for first, then by the code's number, the role in
`ROLES` order, the item's id and version and the value.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

from oncospec.queries import QueryError
from oncospec.queries import UnlistedKeyError
from oncospec.queries import quoted
from oncospec.queries import readable
from oncospec.store import REGISTRY_LAYOUT
from oncospec.store import ROLES

if TYPE_CHECKING:
    from collections.abc import Iterable

    import asyncpg
    from asyncpg.pool import PoolConnectionProxy

    from oncospec.store import State

    type Connection = asyncpg.Connection | PoolConnectionProxy

ALL_ROLES: Final = frozenset(ROLES)


@dataclass(frozen=True)
class Asked:
    """Whose uses: of the concept `code` and, with `descendants`, of every concept below it, in one of `roles`. Of data
    elements with one of the statuses given: none given keeps all, None among them those without a status."""

    code: str
    descendants: bool
    roles: frozenset[str] = ALL_ROLES
    workflow: tuple[str | None, ...] = ()
    registration: tuple[str | None, ...] = ()


@dataclass(frozen=True)
class Use:
    """A concept a data element uses: its code, the role, the (public id, version) of the object class, property,
    representation or value meaning it is used through, and the permissible value of a value meaning."""

    code: str
    role: str
    item: tuple[str, str]
    value: str | None = None


@dataclass(frozen=True)
class UsageEntry:
    """A data element version, its first matching uses and how many there are; `stated` holds those of its long name,
    workflow status and registration status that the export writes, `domain` is its value domain's id and version."""

    data_element: tuple[str, str]
    uses: list[Use]
    total: int
    stated: dict[str, str]
    domain: tuple[str, str] | None


@dataclass(frozen=True)
class UsagePage:
    """A page of usage, `total` the number of data element versions the whole query matches, `after` the last entry's
    data element to pass for the next page (None on the last)."""

    total: int
    entries: list[UsageEntry]
    after: tuple[str, str] | None


async def usage(  # noqa: PLR0913 - the two states, what is asked and the page: each a parameter of its own
    connection: Connection,
    terminology: State,
    registry: State,
    asked: Asked,
    *,
    after: tuple[str, str] | None = None,
    limit: int,
    most: int,
) -> UsagePage:
    """The data element versions with a use that `asked` names, each with its first `most` uses, ordered by the public
    id as a number, then the version as the decimal number it is, then as text (D37: 2 < 2.1 < 2.10 < 2.9 < 10). `after`
    is the previous page's last data element (keyset).

    Refused (`QueryError`): a role not in `ROLES`, no role, a limit below one, a state in another layout than is read
    here and, as in A4, a code the terminology state has no concept for; an `after` that is no data element of the list
    (`UnlistedKeyError`)."""
    places = _places(terminology, registry, asked, limit)
    statuses = [list(kept) or None for kept in (asked.workflow, asked.registration)]
    query = _over(terminology, registry, _PAGE.replace('{kept}', _KEPT if any(statuses) else _WHOLE))
    key = after or (None, None)
    rows = await connection.fetch(query, asked.code, asked.descendants, places, *statuses, *key, limit + 1, most)
    found = [dict(row) for row in rows]
    _refuse(asked.code, known=found[0]['known'], listed=found[0]['listed'])
    entries: dict[int, list[dict[str, Any]]] = {}
    for row in found:
        if row['element'] is not None:
            entries.setdefault(row['element'], []).append(row)
    page = [_entry(each) for each in entries.values()]
    return UsagePage(found[0]['total'], page[:limit], page[limit - 1].data_element if len(page) > limit else None)


async def element_uses(  # noqa: PLR0913 - the two states, what is asked and the page: each a parameter of its own
    connection: Connection,
    terminology: State,
    registry: State,
    asked: Asked,
    data_element: tuple[str, str],
    *,
    after: int = 0,
    limit: int,
) -> UsageEntry | None:
    """The uses that `asked` names in one data element, whatever its statuses: at most `limit` of them after the first
    `after`, with their whole number; None where the registry state has no such data element. Refused as in `usage`; an
    `after` of one or more that leaves none (`UnlistedKeyError`)."""
    places = _places(terminology, registry, asked, limit)
    query = _over(terminology, registry, _ELEMENT)
    rows = await connection.fetch(query, asked.code, asked.descendants, places, *data_element, after, limit)
    found = [dict(row) for row in rows]
    _refuse(asked.code, known=found[0]['known'], listed=after == 0 or found[0]['n'] is not None)
    return None if found[0]['element'] is None else _entry(found)


async def preferred_names(connection: Connection, terminology: State, codes: Iterable[str]) -> dict[str, str]:
    """The preferred name of each of `codes` that the terminology state states one for."""
    rows = await connection.fetch(_NAMES.format(terminology=quoted(terminology)), list(codes))
    return dict(cast('tuple[str, str]', tuple(row)) for row in rows)


def _places(terminology: State, registry: State, asked: Asked, limit: int) -> list[int]:
    """The roles asked for as `used_by` holds them, once the two states and the page can be read."""
    readable(terminology, limit)
    if registry.layout != REGISTRY_LAYOUT:
        layout = f'table layout {registry.layout}; S4 reads {REGISTRY_LAYOUT}'
        raise QueryError(f'state {registry.source}@{registry.version}: {layout}')
    if not asked.roles:
        raise QueryError('roles: none given; a usage query names at least one of ' + ', '.join(ROLES))
    if unknown := sorted(asked.roles - ALL_ROLES):
        raise QueryError(f'role {unknown[0]!r}: not one of ' + ', '.join(ROLES))
    return [place for place, role in enumerate(ROLES, 1) if role in asked.roles]


def _over(terminology: State, registry: State, query: str) -> str:
    """`query` with the parts that both reads share, over the two states' tables."""
    whole = query.replace('{uses}', _USES).replace('{shown}', _SHOWN)
    return whole.format(terminology=quoted(terminology), registry=quoted(registry))


def _refuse(code: str, *, known: bool, listed: bool) -> None:
    if not known:
        raise QueryError(f'code {code!r}: the state has no such concept')
    if not listed:
        raise UnlistedKeyError(f'after: no entry of the uses of {code!r}')


def _entry(rows: list[dict[str, Any]]) -> UsageEntry:
    """A data element from its rows, one for each use; a row without a use holds none."""
    head = rows[0]
    uses = [
        Use(row['code'], ROLES[cast('int', row['place']) - 1], (row['item'], row['item_version']), row['value'])
        for row in rows
        if row['code'] is not None
    ]
    stated = {name: head[name] for name in ('longName', 'workflowStatus', 'registrationStatus') if head[name]}
    domain = None if head['domain_id'] is None else (head['domain_id'], head['domain_version'])
    return UsageEntry((head['public_id'], head['version']), uses, head['uses'] or 0, stated, domain)


# In both reads: the code $1, with those below it $2, the places of the roles in `ROLES`, from 1, $3.
# The uses in the data elements of `page`, each with its number `n` among those of its data element and how many `uses`
# there are. Whether a code is below the one asked for is looked up for each use, as a page has few; the value domains
# are read once each, as many data elements of a page can share one.
_USES: Final = """named as materialized (
    select page.element, page.domain, u.code, array_position(array[ROLES], u.role) as place,
        u.document->'item'->>0 as item, u.document->'item'->>1 as item_version
    from page join {registry}.concept_usage u on u.data_element_id = page.public_id
        and u.data_element_version = page.version
    where u.ncit and array_position(array[ROLES], u.role) = any($3::smallint[])
        and (u.code = $1 or $2::boolean and exists (
            select from {terminology}.closure c where c.descendant = u.code and c.ancestor = $1
        ))
),
held as materialized (
    select d.domain, p.value_meaning_id as item, p.value_meaning_version as item_version,
        p.document->>'VALIDVALUE' as value
    from {registry}.related_domains d join {registry}.permissible_values p
        on p.value_domain_id = d.public_id and p.value_domain_version = d.version
    where d.domain in (select domain from named where place = VALUES)
),
placed as (
    select *, count(*) over (partition by element) as uses, row_number() over (
        partition by element order by code <> $1, substr(code, 2)::integer, place, item::bigint, item_version::numeric,
            item_version collate "C", value collate "C"
    ) as n
    from (
        select distinct named.element, named.code, named.place, named.item, named.item_version, held.value
        from named left join held on named.place = VALUES and held.domain = named.domain and held.item = named.item
            and held.item_version = named.item_version
    ) as each
)""".replace('ROLES', ', '.join(f"'{role}'" for role in ROLES)).replace('VALUES', str(len(ROLES)))
_SHOWN: Final = """page.element, page.public_id, page.version, page.long_name as "longName",
    page.workflow_status as "workflowStatus", page.registration_status as "registrationStatus",
    d.public_id as domain_id, d.version as domain_version,
    placed.code, placed.place, placed.item, placed.item_version, placed.value, placed.uses, placed.n"""
# The statuses kept $4 and $5 (null for any; a null in them for those without one), the keyset $6 and $7 (the id, the
# version; null for the first page), the page size plus one $8 and the uses shown of each $9. The data elements are
# found by the index of `used_by` alone, and their numbers there are the list's order.
_PAGE: Final = """
with codes as materialized (
    select code from {terminology}.concepts where code = $1
    union select descendant from {terminology}.closure where $2::boolean and ancestor = $1
),
found as materialized (
    select distinct element from {registry}.used_by
    where code = any(array(select code from codes)) and role = any($3::smallint[])
),
kept as materialized (
    {kept}
),
start as materialized (
    select element from {registry}.related_elements where public_id = $6::text and version = $7::text
),
page as materialized (
    select e.* from (
        select element from kept where element > coalesce((select element from start), 0) order by element limit $8
    ) as next join {registry}.related_elements e using (element)
),
{uses}
select (select count(*) from kept) as total, exists (select from codes where code = $1) as known,
    $6::text is null or exists (select from kept join start using (element)) as listed,
    {shown}
from (select) as one left join (
    page join placed on placed.element = page.element and placed.n <= $9
    left join {registry}.related_domains d on d.domain = page.domain
) on true
order by page.element, placed.n
"""
_WHOLE: Final = 'select element from found where $4::text[] is null and $5::text[] is null'
_KEPT: Final = """select element from found join (
        select e.element from {registry}.related_elements e
        where ($4::text[] is null or e.workflow_status = any($4)
                or e.workflow_status is null and array_position($4, null) is not null)
            and ($5::text[] is null or e.registration_status = any($5)
                or e.registration_status is null and array_position($5, null) is not null)
        offset 0  -- read at once: joined row by row, a broad concept took twice the time
    ) as stated using (element)"""
# The data element's id $4 and version $5, the uses before the page $6 and the page size $7.
_ELEMENT: Final = """
with page as materialized (
    select * from {registry}.related_elements where public_id = $4 and version = $5
),
{uses}
select exists (select from {terminology}.concepts where code = $1) as known,
    {shown}
from (select) as one left join (
    page left join {registry}.related_domains d on d.domain = page.domain
    left join placed on placed.n > $6::bigint and placed.n <= $6::bigint + $7::bigint
) on true
order by placed.n
"""
_NAMES: Final = "select code, document->>'text' from {terminology}.names where kind = 'P108' and code = any($1)"
