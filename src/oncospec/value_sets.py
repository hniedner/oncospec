"""The read store's queries for value sets (A9) over a loaded layout-2 state, beside `queries` (which holds A4's, A5's
and A8's, and is at its module length).

A value set is a concept that is the target of at least one `A8` (Concept_In_Subset) association, or that holds `P372`
(Publish_Value_Set) `Yes`. Its direct members are the codes whose `A8` association targets it. Each function refuses a
state of another table layout than `store.TERMINOLOGY_LAYOUT` and a limit below one, and is one round trip.
"""

from dataclasses import dataclass
import json
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from oncospec.queries import quoted
from oncospec.queries import readable

if TYPE_CHECKING:
    import asyncpg

    from oncospec.queries import Connection
    from oncospec.store import State

_PUBLISH: Final = 'P372'

_VALUE_SET: Final = """
select concept.document,
    (select count(*) from {schema}.associations where target = $1 and association = 'A8') as members
from (select) as one left join {schema}.concepts concept on concept.code = $1
"""
# The concept $1's document (null where the state holds none) and the number of A8 rows that target it.
_MEMBERS: Final = """
select (select count(*) from {schema}.associations where target = $1 and association = 'A8') as total,
    page.code, page.document
from (select) as one left join lateral (
    select member.code, concept.document from (
        select code from {schema}.associations
        where target = $1 and association = 'A8' and (length(code), code) > (length($2), $2)
        order by length(code), code limit $3
    ) member left join {schema}.concepts concept on concept.code = member.code
    order by length(member.code), member.code
) page on true
"""
# The members of $1 after the code $2 ('' for the first page), the page size plus one $3. The page is picked before
# the documents are joined.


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


def _published(document: dict[str, object]) -> bool:
    entries = cast('list[dict[str, str]]', document['annotations'])
    return any(entry['code'] == _PUBLISH and entry['value'] == 'Yes' for entry in entries)


async def value_set(connection: Connection, state: State, code: str) -> tuple[dict[str, object], int] | None:
    """The stored document of the value set `code` and the number of its direct members, or None where `code` is no
    value set of the state."""
    readable(state, 1)
    row = await connection.fetchrow(_VALUE_SET.format(schema=quoted(state)), code)
    stored, members_count = cast('tuple[str | None, int]', tuple(cast('asyncpg.Record', row)))  # one row, always
    if stored is None:
        return None
    document = cast('dict[str, object]', json.loads(stored))
    return (document, members_count) if members_count or _published(document) else None


async def members(
    connection: Connection, state: State, code: str, *, after: str | None = None, limit: int
) -> MemberPage:
    """A page of the direct members of `code`, by code number, after the code `after` (keyset), each with its stored
    document."""
    readable(state, limit)
    rows = await connection.fetch(_MEMBERS.format(schema=quoted(state)), code, after or '', limit + 1)
    found = [cast('tuple[int, str | None, str | None]', tuple(row)) for row in rows]
    page = [
        Member(member, None if document is None else cast('dict[str, object]', json.loads(document)))
        for _, member, document in found[:limit]
        if member is not None
    ]
    return MemberPage(found[0][0], page, page[-1].code if len(found) > limit else None)
