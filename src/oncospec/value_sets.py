"""The read store's queries for value sets (A9) over a loaded state of `store.TERMINOLOGY_LAYOUT`, beside `queries`
(which holds A4's, A5's and A8's, and is at its module length).

A value set is a concept that is the target of at least one `A8` (Concept_In_Subset) association, or that holds `P372`
(Publish_Value_Set) `Yes`. Its direct members are the codes whose `A8` association targets it. Each function refuses a
state of another table layout than `store.TERMINOLOGY_LAYOUT` and a limit below one, and is one round trip.
"""

from dataclasses import dataclass
import json
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from oncospec.queries import UnlistedKeyError
from oncospec.queries import quoted
from oncospec.queries import readable

if TYPE_CHECKING:
    import asyncpg

    from oncospec.queries import Connection
    from oncospec.store import State

_VALUE_SET: Final = """
with counted as (select count(*) as members from {schema}.associations where target = $1 and association = 'A8')
select held.document, counted.members
from counted left join {schema}.concepts held on held.code = $1
    and (counted.members > 0 or held.document->'annotations' @> '[{{"code": "P372", "value": "Yes"}}]')
"""
# The concept $1's document where it is a value set (an A8 target, or a concept holding P372 Yes), else null; and the
# number of A8 rows that target it.
_MEMBERS: Final = """
with counted as (select count(*) as members from {schema}.associations where target = $1 and association = 'A8')
select counted.members as total, held.code is not null as known,
    ($2 = '' or exists (
        select from {schema}.associations where code = $2 and target = $1 and association = 'A8'
    )) as listed,
    page.code, page.document
from counted left join {schema}.concepts held on held.code = $1
    and (counted.members > 0 or held.document->'annotations' @> '[{{"code": "P372", "value": "Yes"}}]')
left join lateral (
    select member.code, concept.document from (
        select code from {schema}.associations
        where target = $1 and association = 'A8' and (length(code), code) > (length($2), $2)
        order by length(code), code limit $3
    ) member left join {schema}.concepts concept on concept.code = member.code
    order by length(member.code), member.code
) page on true
"""
# The members of $1 after the code $2 ('' for the first page), the page size plus one $3, with their number and
# whether $1 is a value set, as `_VALUE_SET` tells it: one count, not a second; `listed`: $2 is a member, one lookup by
# the index on the member's code. The page is picked before the documents are joined.


@dataclass(frozen=True)
class Member:
    """A direct member of a value set: its code and its stored document (None where the state holds no concept of that
    code)."""

    code: str
    document: dict[str, object] | None


@dataclass(frozen=True)
class MemberPage:
    """A page of a value set's direct members, `total` the number of them, `after` the last code to pass for the next
    page (None on the last)."""

    total: int
    members: list[Member]
    after: str | None


async def value_set(connection: Connection, state: State, code: str) -> tuple[dict[str, object], int] | None:
    """The stored document of the value set `code` and the number of its direct members, or None where `code` is no
    value set of the state."""
    readable(state, 1)
    row = await connection.fetchrow(_VALUE_SET.format(schema=quoted(state)), code)
    stored, members_count = cast('tuple[str | None, int]', tuple(cast('asyncpg.Record', row)))  # one row, always
    return None if stored is None else (cast('dict[str, object]', json.loads(stored)), members_count)


async def members(
    connection: Connection, state: State, code: str, *, after: str | None = None, limit: int
) -> MemberPage | None:
    """A page of the direct members of `code`, by code number, after the code `after` (keyset), each with its stored
    document; None where `code` is no value set of the state. An `after` that is no member is refused
    (`UnlistedKeyError`)."""
    readable(state, limit)
    rows = await connection.fetch(_MEMBERS.format(schema=quoted(state)), code, after or '', limit + 1)
    found = [cast('tuple[int, bool, bool, str | None, str | None]', tuple(row)) for row in rows]
    total, known, listed = found[0][:3]
    if not known:
        return None
    if not listed:
        raise UnlistedKeyError(f'after: no row of the list of {code!r}')
    page = [
        Member(member, None if document is None else cast('dict[str, object]', json.loads(document)))
        for _, _, _, member, document in found[:limit]
        if member is not None
    ]
    return MemberPage(total, page, page[-1].code if len(found) > limit else None)
