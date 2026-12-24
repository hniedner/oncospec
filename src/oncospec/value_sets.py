"""The read store's queries for value sets (A9) over a loaded layout-2 state, beside `queries` (which holds A4's, A5's
and A8's, and is at its module length).

A value set is a concept that is the target of at least one `A8` (Concept_In_Subset) association, or that holds `P372`
(Publish_Value_Set) `Yes`. Its direct members are the codes whose `A8` association targets it. Each function refuses a
state of another table layout than `store.TERMINOLOGY_LAYOUT` and a limit below one, and is one round trip.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from oncospec.queries import Connection
    from oncospec.store import State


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
    del connection, state, code
    raise NotImplementedError


async def members(
    connection: Connection, state: State, code: str, *, after: str | None = None, limit: int
) -> MemberPage:
    """A page of the direct members of `code`, by code number, after the code `after` (keyset), each with its stored
    document; the page is picked before the documents are joined (#38's lesson)."""
    del connection, state, code, after, limit
    raise NotImplementedError
