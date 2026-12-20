# ruff: noqa: ARG001
# pyright: reportUnusedParameter=false
# (the stub ignores its parameters; both lines go with the implementation)
"""The read store's queries over a loaded layout-2 state: completion (A15), search (A8) and descendants (A4).

Each function is one round trip to PostgreSQL. A text is split into words by `oncospec.words.words`, the rule the
builder used for the state's names, and its tsquery is built by cast from those words, never by PostgreSQL's text
parser. A text without a word matches nothing.

Search and completion read the names rows: one per preferred name (P108) and synonym (P90). A result is a concept
with its best row; a concept is never returned twice.

- `prefix`: every query word is a prefix of a word of the same row, in any order;
- `words`: every query word is a word of the same row, in any order;
- `phrase`: the query's words stand in the row consecutively and in that order;
- `exact`: the row's words are the query's words, in order, and no others.

Case and marks are folded as `words` folds them; there is no stemming and no tolerance of typing errors. Each type's
rows include the next stricter type's: exact ⊂ phrase ⊂ words ⊂ prefix.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Literal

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
class Descendant:
    code: str
    depth: int


@dataclass(frozen=True)
class DescendantsPage:
    """A page of descendants, `total` the number within the depth, `after` the (depth, code) to pass for the next page
    (None on the last)."""

    total: int
    descendants: list[Descendant]
    after: tuple[int, str] | None


async def complete(connection: Connection, state: State, text: str, limit: int) -> list[Hit]:
    """A15: the concepts with a row that every word of `text` is a prefix of a word of, at most `limit`.

    A concept's best row, and the order of the concepts, is by: (1) the row's words begin with the typed words, in
    order; (2) every typed word is a whole word of the row; (3) P108 before P90; (4) fewer words; (5) the code's
    number; within a concept, then its position."""
    return []  # stub: the reds fail at their assertions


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
    return SearchPage(0, [], None)  # stub


async def descendants(  # noqa: PLR0913 - the code, its depth and the page: each a parameter of its own
    connection: Connection,
    state: State,
    code: str,
    *,
    max_depth: int | None = None,
    after: tuple[int, str] | None = None,
    limit: int,
) -> DescendantsPage:
    """A4: the descendants of `code` over both kinds of parent edge, each at its shortest depth, within `max_depth`
    if given, ordered by depth and then code (as text, the closure's key order). A code the state has no concept for
    is refused (`QueryError`)."""
    return DescendantsPage(0, [], None)  # stub
