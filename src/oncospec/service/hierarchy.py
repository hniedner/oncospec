"""The hierarchy routes (A4): a concept's parents, children, ancestors and descendants in NCIt's own hierarchy, paged
by cursor (X4).

A list's answer names its content state (X1), carries the licence statement (X8) and its total, and names the next
page by a path pinned to the release read and by the bare cursor, both null on the last page. A cursor is bound to its
list, its concept and the release read: the base64url, without padding, of the JSON array [list, terminology,
version, code, the last code served].
"""

import base64
import json
import re
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import Literal
from typing import cast

from fastapi import Path
from fastapi import Query
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import queries
from oncospec import store
from oncospec.service.answers import CURRENT_CACHE
from oncospec.service.answers import PINNED_CACHE
from oncospec.service.answers import check_query
from oncospec.service.answers import max_length
from oncospec.service.answers import pattern
from oncospec.service.answers import tagged
from oncospec.service.problems import ProblemError
from oncospec.service.reads import Store
from oncospec.service.reads import readable
from oncospec.service.reads import release_date
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.terminology import TERMINOLOGY
from oncospec.service.terminology import concept_view
from oncospec.service.terminology import license_of

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable

PAGE: Final = 100
"""The fixed page size of every A4 list."""

type _List = Literal['parents', 'children']
_READS: Final[dict[_List, Callable[..., Awaitable[queries.RelatedPage]]]] = {
    'parents': queries.parents,
    'children': queries.children,
}
_QUERY: Final = frozenset({'cursor'})
_CODE: Final = re.compile(pattern('code'))

_Terminology = Annotated[str, Path(pattern=pattern('terminology'))]
_Version = Annotated[str, Path(pattern=pattern('version'))]
_Code = Annotated[str, Path(pattern=pattern('code'))]
_Cursor = Annotated[str | None, Query(pattern=pattern('cursor'), max_length=max_length('cursor'))]


def _cursor(name: _List, state: store.State, code: str, after: str) -> str:
    text = json.dumps([name, state.source, state.version, code, after], separators=(',', ':'))
    return base64.urlsafe_b64encode(text.encode()).rstrip(b'=').decode()


def _after(cursor: str, name: _List, state: store.State, code: str, answer: dict[str, str]) -> str:
    """The last code served before, from a cursor of this list, concept and release; else the problem saying why."""
    try:
        decoded = cast('object', json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4))))
    except ValueError:  # not base64 (binascii.Error), not UTF-8 or not JSON: each a ValueError
        decoded = None
    parts = cast('list[object]', decoded) if isinstance(decoded, list) else []
    if not (
        len(parts) == 5  # noqa: PLR2004 - the cursor's five parts
        and all(isinstance(part, str) for part in parts)
        and _CODE.fullmatch(cast('str', parts[4]))
    ):
        raise ProblemError('invalid-request', 'the cursor is not one this service issued', answer)
    issued, terminology, version, of, after = cast('list[str]', parts)
    if (issued, of) != (name, code):
        raise ProblemError(
            'invalid-request', f'the cursor continues the {issued} of {of}, not the {name} of {code}', answer
        )
    if (terminology, version) != (state.source, state.version):
        raise ProblemError(
            'invalid-request',
            f'the cursor continues {terminology}@{version}, not {state.source}@{state.version}',
            answer,
        )
    return after


class Hierarchy:
    """The hierarchy routes over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_parents(
        self, request: Request, t: _Terminology, v: _Version, code: _Code, cursor: _Cursor = None
    ) -> Response:
        """A4: a page of the parents of `code` in the state `t@v`."""
        return await self._page(request, 'parents', (t, v, code), cursor)

    async def get_children(
        self, request: Request, t: _Terminology, v: _Version, code: _Code, cursor: _Cursor = None
    ) -> Response:
        """A4: a page of the children of `code` in the state `t@v`."""
        return await self._page(request, 'children', (t, v, code), cursor)

    async def get_ancestors(
        self, request: Request, t: _Terminology, v: _Version, code: _Code, cursor: _Cursor = None
    ) -> Response:
        """A4: a page of the ancestors of `code` in the state `t@v`."""
        del request, t, v, code, cursor
        raise NotImplementedError

    async def get_descendants(  # noqa: PLR0913 - the request, the path's three parts and the query's two
        self,
        request: Request,
        t: _Terminology,
        v: _Version,
        code: _Code,
        *,
        max_depth: Annotated[int | None, Query(alias='maxDepth', ge=1)] = None,
        cursor: _Cursor = None,
    ) -> Response:
        """A4: a page of the descendants of `code` in the state `t@v`, within `max_depth` if given."""
        del request, t, v, code, max_depth, cursor
        raise NotImplementedError

    async def _page(self, request: Request, name: _List, read_of: tuple[str, str, str], cursor: str | None) -> Response:
        check_query(request, _QUERY)
        terminology, version, code = read_of
        async with within(self.reads, 'A4') as read:
            state = readable(
                await store.resolve(read.connection, terminology, version, kind=TERMINOLOGY), terminology, version
            )
            read.state = state_answer(state)
            answer = state_answer(state, await release_date(read.connection, state))
            after = None if cursor is None else _after(cursor, name, state, code, answer)
            try:
                page = await _READS[name](read.connection, state, code, after=after, limit=PAGE)
            except queries.QueryError as error:
                raise ProblemError(
                    'unknown-concept', f'{state.source}@{state.version} holds no concept {code}', answer
                ) from error
        following = None if page.after is None else _cursor(name, state, code, page.after)
        pinned = f'/terminology/{terminology}@{state.version}/concepts/{code}/{name}'
        body = {
            'state': answer,
            'license': license_of(answer),
            'code': code,
            name: [
                {
                    **(concept_view(item.document, 'summary') if item.document else {'code': item.code}),
                    'edges': list(item.edges),
                }
                for item in page.related
            ],
            'total': page.total,
            'next': None if following is None else f'{pinned}?cursor={following}',
            'nextCursor': following,
        }
        headers: dict[str, str] = {}
        if version == 'current':
            query = f'?{request.url.query}' if request.url.query else ''
            headers['Content-Location'] = f'{pinned}{query}'
        headers['Cache-Control'] = CURRENT_CACHE if version == 'current' else PINNED_CACHE
        return tagged(request, body, headers)
