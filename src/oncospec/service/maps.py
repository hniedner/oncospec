"""The maps carried in the NCIt release (A10, D51): a map set, its mappings by source code, target code or term, and a
concept's mappings, 100 a page.

A set's version is the release that carries it, since the release names none of a set. A set withheld at the start of
the service is not listed, its address answers as that of no set, and a concept's maps leave its rows out and say that
a set is withheld; the concept's full view (A2) still holds the release's `Maps_To` values.
"""

import hashlib
import json
import re
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import cast
from urllib.parse import quote
from urllib.parse import urlencode

from fastapi import Path
from fastapi import Query
from fastapi import Request  # (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (as above)

from oncospec import map_queries
from oncospec import maps
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.service.answers import CodeParam
from oncospec.service.answers import CursorParam
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.answers import read_headers
from oncospec.service.answers import tagged
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import PAGE
from oncospec.service.hierarchy import cursor_parts
from oncospec.service.hierarchy import cursor_text
from oncospec.service.hierarchy import item_summary
from oncospec.service.hierarchy import resolved
from oncospec.service.hierarchy import unknown_concept
from oncospec.service.problems import ProblemError
from oncospec.service.reads import within
from oncospec.service.terminology import license_of

if TYPE_CHECKING:
    from oncospec import store
    from oncospec.service.reads import Read
    from oncospec.service.reads import Store

_NCIT: Final = 'ncit'
_EMPTY: Final = 'the release states no mapping of this set'
_NOTES: Final = (
    'The release does not say whether a target value is one to store or a label to show.',
    'The release does not say whether letter case matters in the target system.',
)
"""What a reader of a mapped value has to know and the release leaves open (CRh-EVS-06)."""
_NAME: Final = re.compile(r'[A-Za-z][A-Za-z0-9]{0,31}')  # a parameter's name that a problem may repeat
_VERSION: Final = re.compile(pattern('version'))

_SetParam = Annotated[str, Path(alias='id', pattern=pattern('mapSet'), max_length=max_length('mapSet'))]
_SourceParam = Annotated[str | None, Query(pattern=pattern('code'), max_length=max_length('code'))]
_TargetParam = Annotated[str | None, Query(pattern=pattern('mapTarget'), max_length=max_length('mapTarget'))]
_TermParam = Annotated[
    str | None, Query(alias='targetTerm', pattern=pattern('targetTerm'), max_length=max_length('targetTerm'))
]


def set_item(found: map_queries.MapSet, release: str) -> dict[str, object]:
    version = {} if found.target_version is None else {'targetVersion': found.target_version}
    return {'id': found.id, 'version': release, 'target': found.target, **version, 'rows': found.rows}


def left_out_item(left: map_queries.LeftOut) -> dict[str, object]:
    target = {} if left.target is None else {'target': left.target}
    version = {} if left.target_version is None else {'targetVersion': left.target_version}
    return {**target, **version, 'rows': left.rows, 'why': left.why}


def _sides(found: map_queries.MapSet, release: str) -> dict[str, object]:
    """What each row of a set says of its two sides, so that it can be read alone (CRh-EVS-05)."""
    version = {} if found.target_version is None else {'targetVersion': found.target_version}
    return {'set': found.id, 'setVersion': release, 'target': found.target, **version}


def _item(row: map_queries.Row, sides: dict[str, object]) -> dict[str, object]:
    stated = {
        'targetCode': row.target_code,
        'targetName': row.target_name,
        'relation': row.relation,
        'termType': row.term_type,
    }
    return {
        **sides,
        'concept': item_summary(row.source_code, row.document),
        **{name: value for name, value in stated.items() if value is not None},
    }


def _check(request: Request, allowed: frozenset[str]) -> None:
    """`check_query`, and before it a problem that names a parameter the route does not take, where the name is one."""
    for name in request.query_params:
        if name not in allowed and _NAME.fullmatch(name):
            takes = f'only {", ".join(sorted(allowed))}' if allowed else 'no parameters'
            raise ProblemError('invalid-request', f'{name} is not a parameter of this route; it takes {takes}')
    check_query(request, allowed)


def _digest(*parts: object) -> str:
    """What binds a cursor to what its list was narrowed by, short whatever the length of that."""
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


def _last(cursor: str, name: str, release: str, bound: str, answer: dict[str, str]) -> tuple[object, object]:
    """The last row served, from a cursor of the list `name` of this release narrowed as `bound` says."""
    match cursor_parts(cursor):
        case [str(of), str(version), str(digest), first, int(position)] if of == name and _VERSION.fullmatch(version):
            if version != release:
                detail = f'the cursor continues {_NCIT}@{version}, not {_NCIT}@{release}'
                raise ProblemError('invalid-request', detail, answer)
            if digest != bound:
                raise ProblemError('invalid-request', 'the cursor continues another list', answer)
            if 0 < position < 2**31:
                return first, position
        case _:
            pass
    raise ProblemError('invalid-request', NOT_ISSUED, answer)


def _after(
    cursor: str | None, name: str, release: str, bound: str, answer: dict[str, str]
) -> tuple[object, int] | None:
    """Where the page of `cursor` begins; None for the first."""
    if cursor is None:
        return None
    first, position = _last(cursor, name, release, bound, answer)
    return first, int(str(position))


def _issued(page: map_queries.Page, after: tuple[object, int] | None, answer: dict[str, str]) -> None:
    """A problem where the cursor came after no row of the list, or after its last."""
    if not page.listed or (after is not None and not page.rows):
        raise ProblemError('invalid-request', NOT_ISSUED, answer)


def _following(path: str, filters: dict[str, str | None], cursor: str | None) -> str | None:
    if cursor is None:
        return None
    query = {name: value for name, value in filters.items() if value is not None} | {'cursor': cursor}
    return f'{path}?{urlencode(query, quote_via=quote)}'


class Maps:
    """The map routes over the reader's store; `withheld` names the sets this service does not serve."""

    def __init__(self, reads: Store, withheld: frozenset[str]) -> None:
        self.reads: Final = reads
        self.served: Final = tuple(name for name in maps.SETS if name not in withheld)

    async def _release(self, read: Read, set_id: str, v: str) -> tuple[store.State, dict[str, str]]:
        state, answer = await resolved(read, _NCIT, v)
        if set_id not in self.served:
            withheld = ', or this installation withholds it' if len(self.served) < len(maps.SETS) else ''
            detail = f'{state.source}@{state.version} holds no map set {set_id}{withheld}'
            raise ProblemError('unknown-map-set', detail, answer)
        return state, answer

    async def _sides_of(self, read: Read, state: store.State) -> dict[str, dict[str, object]]:
        stated = (await map_queries.stated(read.connection, [state]))[state.schema]
        return {each.id: _sides(each, state.version) for each in stated.sets}

    async def get_set(self, request: Request, set_id: _SetParam, v: VersionParam) -> Response:
        """A10: the map set `id` of the release `v`."""
        _check(request, frozenset())
        async with within(self.reads, 'A10') as read:
            state, answer = await self._release(read, set_id, v)
            stated = (await map_queries.stated(read.connection, [state]))[state.schema]
        [found] = [each for each in stated.sets if each.id == set_id]
        body = {
            'state': answer,
            'license': license_of(answer),
            'set': set_item(found, state.version),
            'notes': _NOTES,
            **({} if found.rows else {'notice': _EMPTY}),
            'leftOut': [left_out_item(left) for left in stated.left_out],
        }
        return tagged(request, body, read_headers(request, v, f'/terminology/maps/{set_id}@{state.version}'))

    async def get_maps(  # noqa: PLR0913 (one argument for each parameter of the route)
        self,
        request: Request,
        set_id: _SetParam,
        v: VersionParam,
        *,
        source: _SourceParam = None,
        target: _TargetParam = None,
        term: _TermParam = None,
        cursor: CursorParam = None,
    ) -> Response:
        """A10: a page of the mappings of the set `id` of the release `v`, narrowed by source, target or term."""
        _check(request, frozenset({'source', 'target', 'targetTerm', 'cursor'}))
        if source is None and target is None and term is None:
            raise ProblemError('invalid-request', 'the list needs source, target or targetTerm')
        filters = map_queries.Filters(source, target, term)
        bound = _digest(set_id, source, target, None if term is None else maps.plain(term))
        async with within(self.reads, 'A10') as read:
            state, answer = await self._release(read, set_id, v)
            after = _after(cursor, 'maps', state.version, bound, answer)
            if after is not None and after[0] not in {0, 1}:
                raise ProblemError('invalid-request', NOT_ISSUED, answer)
            sides = await self._sides_of(read, state)
            page = await map_queries.set_page(
                read.connection,
                state,
                set_id,
                filters,
                after=cast('tuple[int, int] | None', after),
                limit=PAGE + 1,
            )
        _issued(page, after, answer)
        following = None
        if len(page.rows) > PAGE:
            last = page.rows[PAGE - 1]
            following = cursor_text(['maps', state.version, bound, last.rank, last.position])
        pinned = f'/terminology/maps/{set_id}@{state.version}/maps'
        asked = {'source': source, 'target': target, 'targetTerm': term}
        body = {
            'state': answer,
            'license': license_of(answer),
            'id': set_id,
            'maps': [_item(row, sides[set_id]) for row in page.rows[:PAGE]],
            'total': page.total,
            'next': _following(pinned, asked, following),
            'nextCursor': following,
        }
        return tagged(request, body, read_headers(request, v, pinned))

    async def get_concept_maps(
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
        code: CodeParam,
        cursor: CursorParam = None,
    ) -> Response:
        """A10: a page of the mappings of the concept `code` in every set that is served."""
        _check(request, frozenset({'cursor'}))
        bound = _digest(code, self.served)
        async with within(self.reads, 'A10') as read:
            state, answer = await resolved(read, t, v)
            after = _after(cursor, 'concept-maps', state.version, bound, answer)
            if after is not None and after[0] not in self.served:
                raise ProblemError('invalid-request', NOT_ISSUED, answer)
            sides = await self._sides_of(read, state)
            page = await map_queries.concept_page(
                read.connection,
                state,
                code,
                self.served,
                after=cast('tuple[str, int] | None', after),
                limit=PAGE + 1,
            )
        if not page.held:
            raise unknown_concept(state, code, answer)
        _issued(page, after, answer)
        following = None
        if len(page.rows) > PAGE:
            last = page.rows[PAGE - 1]
            following = cursor_text(['concept-maps', state.version, bound, last.set_id, last.position])
        pinned = f'/terminology/{t}@{state.version}/concepts/{code}/maps'
        body = {
            'state': answer,
            'license': license_of(answer),
            'code': code,
            'maps': [_item(row, sides[row.set_id]) for row in page.rows[:PAGE]],
            'total': page.total,
            'setsWithheld': len(self.served) < len(maps.SETS),
            'next': _following(pinned, {}, following),
            'nextCursor': following,
        }
        return tagged(request, body, read_headers(request, v, pinned))
