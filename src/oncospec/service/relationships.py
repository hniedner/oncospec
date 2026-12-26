"""The relationships route (A5): a concept's roles and associations, outgoing and incoming, paged by cursor (X4) as
A4's lists are, and answered as they are (`hierarchy.list_answer`).

An item names its direction, its kind's code and type (the table its row is in: roles or associations), the concept at
the other end as an A4 item holds it, and for a role its place in the class as the state stores it. Roles are those
stated on the subject itself; inherited roles are not included.

A cursor is bound to the concept, the release read and the filters: the JSON array ['relationships', terminology,
version, code, [kind or null, direction or null], the last key served], the key being the last row's [direction,
type, kind, other code, place] (`queries.relationships`), each part checked by form before any is echoed. As A4's, a
cursor is followed only as this service writes it, a role's place included, with a key that is a row of the list within
its filters and a row after it.
"""

import json
import re
from typing import Annotated
from typing import Final
from typing import cast

from fastapi import Query
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import kinds
from oncospec import queries
from oncospec import store
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.service.answers import CodeParam
from oncospec.service.answers import CursorParam
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import PAGE
from oncospec.service.hierarchy import Listed
from oncospec.service.hierarchy import cursor_parts
from oncospec.service.hierarchy import cursor_text
from oncospec.service.hierarchy import item_summary
from oncospec.service.hierarchy import list_answer
from oncospec.service.hierarchy import resolved
from oncospec.service.hierarchy import unknown_concept
from oncospec.service.problems import ProblemError
from oncospec.service.reads import Read
from oncospec.service.reads import Store
from oncospec.service.reads import within

type _Key = tuple[str, str, str, str, str]

_NAME: Final = 'relationships'
_QUERY: Final = frozenset({'kind', 'direction', 'cursor'})
_TEXT_FORMS: Final = (
    re.compile('parents|children|ancestors|descendants|relationships'),
    re.compile(pattern('terminology')),
    re.compile(pattern('version')),
    re.compile(pattern('code')),
)
_KIND: Final = re.compile(pattern('kind'))
_CODE: Final = re.compile(pattern('code'))
_TYPES: Final = ('role', 'association')
_INS: Final = ('subClassOf', 'equivalentClass')
_OPERATORS: Final = ('intersectionOf', 'unionOf')
_CURSOR_PARTS: Final = 6
_FILTERS: Final = 2
_KEY_PARTS: Final = 5


def _whole(value: object) -> bool:
    """Whether `value` is a whole number PostgreSQL's `integer` holds."""
    return type(value) is int and 0 <= value <= queries.DEEPEST


def _step(step: object) -> bool:
    if not isinstance(step, dict):
        return False
    fields = cast('dict[str, object]', step)
    return set(fields) == {'operator', 'member'} and fields['operator'] in _OPERATORS and _whole(fields['member'])


def _place(text: str, kind_type: str) -> bool:
    """Whether `text` is a key's place for a row of `kind_type`: '' for an association, a role's place as JSON."""
    if kind_type == 'association':
        return not text
    try:
        place = cast('object', json.loads(text))
    except ValueError:
        return False
    if not isinstance(place, dict) or json.dumps(place, sort_keys=True, separators=(',', ':')) != text:
        return False  # a place is followed only as `queries` writes it
    fields = cast('dict[str, object]', place)
    nesting = fields.get('nesting')
    return (
        set(fields) == {'in', 'expression', 'nesting'}
        and fields['in'] in _INS
        and _whole(fields['expression'])
        and isinstance(nesting, list)
        and all(_step(step) for step in cast('list[object]', nesting))
    )


def _key(part: object) -> _Key | None:
    """A cursor's key, if it has the form a row's key has."""
    if not isinstance(part, list) or len(cast('list[object]', part)) != _KEY_PARTS:
        return None
    way, kind_type, kind, other, place = cast('list[object]', part)
    texts = all(isinstance(value, str) for value in (way, kind_type, kind, other, place))
    if not texts or way not in queries.DIRECTIONS or kind_type not in _TYPES:
        return None
    if not _KIND.fullmatch(cast('str', kind)) or int(cast('str', kind)[1:]) > queries.DEEPEST:
        return None
    if not _CODE.fullmatch(cast('str', other)):
        return None
    return cast('_Key', tuple(cast('list[str]', part))) if _place(cast('str', place), cast('str', kind_type)) else None


def _filters(part: object) -> tuple[str | None, str | None] | None:
    if not isinstance(part, list) or len(cast('list[object]', part)) != _FILTERS:
        return None
    kind, way = cast('list[object]', part)
    if not (kind is None or (isinstance(kind, str) and _KIND.fullmatch(kind))):
        return None
    if not (way is None or way in queries.DIRECTIONS):
        return None
    return kind, cast('str | None', way)


def _decoded(cursor: str, code: str, answer: dict[str, str]) -> tuple[list[str], tuple[str | None, str | None], _Key]:
    """A relationships cursor's texts, filters and key, each checked by form; else the problem saying why."""
    parts = cursor_parts(cursor) or []
    texts = len(parts) == _CURSOR_PARTS and all(
        isinstance(part, str) and form.fullmatch(part) for part, form in zip(parts[:4], _TEXT_FORMS, strict=True)
    )
    if not texts:
        raise ProblemError('invalid-request', NOT_ISSUED, answer)
    name, _, _, of = cast('list[str]', parts[:4])
    if name != _NAME:
        raise ProblemError(
            'invalid-request', f'the cursor continues the {name} of {of}, not the {_NAME} of {code}', answer
        )
    issued = _filters(parts[4])
    key = _key(parts[5]) if issued is not None else None
    if issued is None or key is None:
        raise ProblemError('invalid-request', NOT_ISSUED, answer)
    return cast('list[str]', parts[:4]), issued, key


def _walk(filters: tuple[str | None, str | None]) -> str:
    """A walk of relationships, by its `kind` and `direction`, as a detail names it."""
    kind, direction = filters
    return f'a walk of {"every kind" if kind is None else f"kind {kind}"}, {direction or "both directions"}'


def _after(
    cursor: str,
    code: str,
    filters: tuple[str | None, str | None],
    state: store.State,
    answer: dict[str, str],
) -> _Key:
    """The last key served before, from a cursor of this concept, release and filters; else the problem saying why."""
    (_, terminology, version, of), issued, key = _decoded(cursor, code, answer)
    if of != code:
        detail = f'the cursor continues the relationships of {of}, not of {code}'
    elif (terminology, version) != (state.source, state.version):
        detail = f'the cursor continues {terminology}@{version}, not {state.source}@{state.version}'
    elif issued != filters:
        detail = f'the cursor continues {_walk(issued)}, not one {_walk(filters).removeprefix("a walk ")}'
    else:
        return key
    raise ProblemError('invalid-request', detail, answer)


def _item(row: queries.Relationship) -> dict[str, object]:
    return {
        'direction': row.direction,
        'kind': {'code': row.kind, 'type': row.type},
        'concept': item_summary(row.other, row.document),
        **(row.place or {}),
    }


async def _check_kind(read: Read, state: store.State, kind: str | None, answer: dict[str, str]) -> None:
    """A problem where the release declares no `kind` (A6 lists those it does)."""
    if kind is not None and not await kinds.declared(read.connection, state, kind):
        detail = f'kind: {state.source}@{state.version} declares no relationship kind {kind}'
        raise ProblemError('invalid-request', detail, answer)


class Relationships:
    """The relationships route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_relationships(  # noqa: PLR0913 - the request, the path's three parts and the query's three
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
        code: CodeParam,
        *,
        kind: Annotated[str | None, Query(pattern=pattern('kind'), max_length=max_length('kind'))] = None,
        direction: Annotated[queries.Direction | None, Query()] = None,
        cursor: CursorParam = None,
    ) -> Response:
        """A5: a page of the relationships of `code` in the state `t@v`, within `kind` and `direction` if given."""
        check_query(request, _QUERY)
        filters = (kind, direction)
        async with within(self.reads, 'A5') as read:
            state, answer = await resolved(read, t, v)
            await _check_kind(read, state, kind, answer)
            after = None if cursor is None else _after(cursor, code, filters, state, answer)
            try:
                page = await queries.relationships(
                    read.connection, state, code, kind=kind, direction=direction, after=after, limit=PAGE
                )
            except queries.UnlistedKeyError as error:
                raise ProblemError('invalid-request', NOT_ISSUED, answer) from error
            except queries.QueryError as error:
                raise unknown_concept(state, code, answer) from error
        if after is not None and not page.relationships:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        following = None
        if page.after is not None:
            following = cursor_text([_NAME, state.source, state.version, code, list(filters), list(page.after)])
        given: dict[str, object] = {
            name: value for name, value in (('kind', kind), ('direction', direction)) if value is not None
        }
        listed = Listed(t, v, code, _NAME, given)
        return list_answer(
            request, listed, (state, answer), ([_item(row) for row in page.relationships], page.total), following
        )
