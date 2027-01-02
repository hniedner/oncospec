"""The hierarchy routes: a concept's parents, children, ancestors, descendants and paths to a root in NCIt's own
hierarchy (A4), and the hierarchy's top concepts (A17), paged by cursor (X4); and the concepts one step away from
several (A18), which are not paged.

A list's answer names its content state (X1), carries the licence statement (X8) and its total, and names the next
page by a path pinned to the release read and by the bare cursor, both null on the last page. An item is A2's summary
of its concept with `active` (true exactly when the release does not mark it `owl:deprecated`, D23), or its code alone
where the state holds no concept of it; parents and children add their edges and, as a top concept does, the number of
their children (`childCount`); ancestors and descendants their depth.
A page of paths holds each path's codes, from the concept up, and every concept on them once, as such an item with
its `childCount`.

A cursor is bound to its list, its concept, the release read and the `maxDepth` asked: the base64url, without padding,
of the JSON array [list, terminology, version, code, maxDepth or null, the last key served] (the code null for the top
concepts, a list of the release), the key being a code for parents, children and top concepts, [depth, code] for
ancestors and descendants, and for paths the number of paths served: a positive multiple of 100, below the total. A
cursor is followed only as this service writes it (`cursor_text`), with a key that is a row of its list within its
depth and a row after it; any other is not one this service issued.
"""

import asyncio
import base64
from dataclasses import dataclass
import json
import re
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import Literal
from typing import cast

from fastapi import Query
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import hierarchy
from oncospec import queries
from oncospec import store
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.service.answers import CodeParam
from oncospec.service.answers import CursorParam
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.answers import read_headers
from oncospec.service.answers import tagged
from oncospec.service.problems import ProblemError
from oncospec.service.reads import Read
from oncospec.service.reads import Store
from oncospec.service.reads import loaded_digest
from oncospec.service.reads import readable
from oncospec.service.reads import release_date
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.terminology import TERMINOLOGY
from oncospec.service.terminology import concept_view
from oncospec.service.terminology import license_of
from oncospec.service.tracing import LOG

if TYPE_CHECKING:
    from asyncpg.pool import PoolConnectionProxy

PAGE: Final = 100
"""The fixed page size of every A4 list."""
NEARBY: Final = 10
"""The most concepts in a group of A18."""

type _List = Literal['parents', 'children', 'ancestors', 'descendants', 'paths', 'top-concepts']
type _Key = str | tuple[int, str] | int
"""A list's keyset: the last code for parents, children and top concepts, the last (depth, code) for ancestors and
descendants; for paths, the number of paths served (an offset: a content state never changes, and a cursor is bound to
its release)."""

_RELATED: Final = frozenset({'parents', 'children'})
_BY_CODE: Final = _RELATED | {'top-concepts'}
_CODE: Final = re.compile(pattern('code'))
# A cursor's parts are checked by form before any is echoed in a problem's detail: one this service did not issue may
# hold any text, a lone surrogate among it, which no answer can carry.
_TEXT_FORMS: Final = (
    re.compile('parents|children|ancestors|descendants|paths|relationships|members|top-concepts'),
    re.compile(pattern('terminology')),
    re.compile(pattern('version')),
)
_FEWEST_PARTS: Final = 5
NOT_ISSUED: Final = 'the cursor is not one this service issued'

# `maxDepth` as the contract writes an integer of at least 1: decimal digits, no sign, space, underscore or leading
# zero (int() would read `1_0` as 10 and ` 01` as 1), at most 20 of them: past any 64-bit integer (2**63 is answered,
# #36), deeper than any hierarchy, and short enough that every cursor it is part of fits the contract's maxLength.
_MaxDepth = Annotated[str | None, Query(alias='maxDepth', pattern=r'^[1-9][0-9]{0,19}$')]
_CodesParam = Annotated[str, Query(alias='codes', pattern=pattern('nearbyCodes'), max_length=max_length('nearbyCodes'))]


@dataclass(frozen=True)
class _Asked:
    """What a request asks for: the list, the state as the path names it, the concept (None for the top concepts) and
    the depth."""

    name: _List
    terminology: str
    version: str
    code: str | None
    max_depth: int | None = None


def item_summary(code: str, document: dict[str, object] | None) -> dict[str, object]:
    """An A4 item's concept: A2's summary or its code alone where the state holds no concept of it."""
    if document is None:
        return {'code': code}
    return concept_view(document, 'summary')


def _counted(children: int | None) -> dict[str, object]:
    """An item's `childCount`, absent where the state holds no concept of its code."""
    return {} if children is None else {'childCount': children}


def counted_item(concept: hierarchy.Top) -> dict[str, object]:
    """A concept as an item with its `childCount`; its code alone where the state does not hold it."""
    return {**item_summary(concept.code, concept.document), **_counted(concept.children)}


def found_items(found: list[hierarchy.Top], index: str) -> list[dict[str, object]]:
    """The items of the concepts a search found in `index`. One the release lacks, as after a fault in the index, stands
    at its place with its code alone, so that the others are still shown; the log says what to do."""
    for concept in found:
        if concept.document is None:
            LOG.warning('%s names %s, which the release does not: make it again', index, concept.code)
    return [counted_item(concept) for concept in found]


async def _page(
    connection: PoolConnectionProxy, state: store.State, asked: _Asked, code: str, after: _Key | None
) -> tuple[list[dict[str, object]], int, _Key | None]:
    """One page of the list asked for, of the concept `code`: its items, the list's total and the key of the next
    page."""
    if asked.name in _RELATED:
        read = hierarchy.parents if asked.name == 'parents' else hierarchy.children
        related = await read(connection, state, code, after=cast('str | None', after), limit=PAGE)
        items = [
            {**item_summary(item.code, item.document), **_counted(item.children), 'edges': list(item.edges)}
            for item in related.related
        ]
        return items, related.total, related.after
    key = cast('tuple[int, str] | None', after)
    if asked.name == 'ancestors':
        reached = await hierarchy.ancestors(connection, state, code, after=key, limit=PAGE)
    else:
        reached = await hierarchy.descendants(connection, state, code, max_depth=asked.max_depth, after=key, limit=PAGE)
    items = [{**item_summary(item.code, item.document), 'depth': item.depth} for item in reached.reached]
    return items, reached.total, reached.after


def _number(code: str) -> tuple[int, str]:
    """A code's place in code-number order: its length, then its characters (the builder refuses leading zeros)."""
    return len(code), code


def _cursor(asked: _Asked, state: store.State, after: _Key) -> str:
    return cursor_text([asked.name, state.source, state.version, asked.code, asked.max_depth, after])


def _key(name: _List, part: object) -> _Key | None:
    """The keyset a cursor holds for the list `name`, if it has that list's form."""
    if name in _BY_CODE:
        return part if isinstance(part, str) and _CODE.fullmatch(part) else None
    if name == 'paths':  # a positive multiple of the page; that it is below the total is checked once that is read
        return part if type(part) is int and 0 < part <= queries.DEEPEST and part % PAGE == 0 else None
    if not isinstance(part, list) or len(cast('list[object]', part)) != 2:  # noqa: PLR2004 - (depth, code)
        return None
    depth, code = cast('list[object]', part)
    if (
        type(depth) is not int
        or not 1 <= depth <= queries.DEEPEST
        or not isinstance(code, str)
        or not _CODE.fullmatch(code)
    ):
        return None
    return depth, code


def _issued(cursor: str) -> tuple[list[str], str | None, list[object]] | None:
    """The parts of a cursor: its list, terminology and version, its code (None for the top concepts) and, not yet
    checked, the rest; None if it does not begin as every cursor this service issues."""
    parts = cursor_parts(cursor) or []
    if len(parts) < _FEWEST_PARTS or not all(
        isinstance(part, str) and form.fullmatch(part) for part, form in zip(parts[:3], _TEXT_FORMS, strict=True)
    ):
        return None
    texts, code = cast('list[str]', parts[:3]), parts[3]
    if not (code is None if texts[0] == 'top-concepts' else isinstance(code, str) and _CODE.fullmatch(code)):
        return None
    return texts, cast('str | None', code), parts[4:]


def continued(cursor: str, name: str, code: str | None, state: store.State, answer: dict[str, str]) -> list[object]:
    """What a cursor of the list `name` of `code` in `state` holds besides, not checked, since its form is each list's
    own: what it was filtered by (but for `members`, which has no such part) and its key. A problem saying why where
    the cursor is another list's, concept's or release's."""
    issued = _issued(cursor)
    if issued is None:
        raise ProblemError('invalid-request', NOT_ISSUED, answer)
    (of_list, terminology, version), of, besides = issued
    if (of_list, of) != (name, code):
        detail = f'the cursor continues {_of(of_list, of)}, not {_of(name, code)}'
    elif (terminology, version) != (state.source, state.version):
        detail = f'the cursor continues {terminology}@{version}, not {state.source}@{state.version}'
    elif len(besides) != (1 if name == 'members' else 2):
        detail = NOT_ISSUED
    else:
        return besides
    raise ProblemError('invalid-request', detail, answer)


def _walk(max_depth: int | None) -> str:
    """A descendants walk, as a detail names it."""
    return 'a walk without maxDepth' if max_depth is None else f'a walk within maxDepth {max_depth}'


def _of(name: str, code: str | None) -> str:
    """A list, as a detail names it."""
    return f'the {name}' if code is None else f'the {name} of {code}'


def _after(cursor: str, asked: _Asked, state: store.State, answer: dict[str, str]) -> _Key:
    """The last key served before, from a cursor of this list, concept, release and depth; else the problem saying
    why."""
    depth, part = continued(cursor, asked.name, asked.code, state, answer)
    key = _key(asked.name, part)
    if key is None or not (depth is None or type(depth) is int):
        raise ProblemError('invalid-request', NOT_ISSUED, answer)
    if depth != asked.max_depth:
        detail = f'the cursor continues {_walk(depth)}, not one {_walk(asked.max_depth).removeprefix("a walk ")}'
        raise ProblemError('invalid-request', detail, answer)
    return key


class Hierarchy:
    """The hierarchy routes over the reader's store. A state's top concepts are found once, by the first request for
    them, and their codes kept: finding them reads every edge of the release, which no small request may ask for again
    and again (D26), and a loaded state never changes. It is known by its manifest's SHA-256: a store made anew can give
    another content the same names."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads
        self._tops: Final[dict[str, tuple[str, ...]]] = {}
        self._finding: Final = asyncio.Lock()

    async def _top_codes(self, read: Read, state: store.State) -> tuple[str, ...]:
        digest = await loaded_digest(read, state, 'the release')
        async with self._finding:  # requests that come together wait for one search, not one each
            if digest not in self._tops:
                codes = await hierarchy.top_codes(read.connection, state)
                _ = await loaded_digest(read, state, 'the release', digest)  # else another content was read
                self._tops[digest] = codes
            return self._tops[digest]

    async def get_parents(
        self, request: Request, t: TerminologyParam, v: VersionParam, code: CodeParam, cursor: CursorParam = None
    ) -> Response:
        """A4: a page of the parents of `code` in the state `t@v`."""
        return await self._answer(request, _Asked('parents', t, v, code), code, cursor)

    async def get_children(
        self, request: Request, t: TerminologyParam, v: VersionParam, code: CodeParam, cursor: CursorParam = None
    ) -> Response:
        """A4: a page of the children of `code` in the state `t@v`."""
        return await self._answer(request, _Asked('children', t, v, code), code, cursor)

    async def get_ancestors(
        self, request: Request, t: TerminologyParam, v: VersionParam, code: CodeParam, cursor: CursorParam = None
    ) -> Response:
        """A4: a page of the ancestors of `code` in the state `t@v`."""
        return await self._answer(request, _Asked('ancestors', t, v, code), code, cursor)

    async def get_descendants(  # noqa: PLR0913 - the request, the path's three parts and the query's two
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
        code: CodeParam,
        *,
        max_depth: _MaxDepth = None,
        cursor: CursorParam = None,
    ) -> Response:
        """A4: a page of the descendants of `code` in the state `t@v`, within `max_depth` if given."""
        depth = None if max_depth is None else int(max_depth)
        return await self._answer(request, _Asked('descendants', t, v, code, depth), code, cursor)

    async def get_paths(
        self, request: Request, t: TerminologyParam, v: VersionParam, code: CodeParam, cursor: CursorParam = None
    ) -> Response:
        """A4: a page of the paths from `code` up to a root in the state `t@v`: each path's codes, and every concept on
        the page once, by code number."""
        check_query(request, frozenset({'cursor'}))
        asked = _Asked('paths', t, v, code)
        async with within(self.reads, 'A4') as read:
            state, answer = await resolved(read, t, v)
            offset = 0 if cursor is None else cast('int', _after(cursor, asked, state, answer))
            try:
                page = await hierarchy.paths(read.connection, state, code, offset=offset, limit=PAGE)
            except queries.QueryError as error:
                raise unknown_concept(state, code, answer) from error
        if offset >= page.total:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        paths: list[dict[str, object]] = [{'codes': list(codes)} for codes in page.paths]
        concepts = [
            {**item_summary(near, page.documents[near]), **_counted(page.below.get(near))}
            for near in sorted(page.documents, key=_number)
        ]
        return list_answer(
            request,
            Listed(t, v, code, 'paths', {}),
            (state, answer),
            (paths, page.total),
            cursor_text_of(asked, state, page.after),
            beside={'concepts': concepts},
        )

    async def get_top_concepts(
        self, request: Request, t: TerminologyParam, v: VersionParam, cursor: CursorParam = None
    ) -> Response:
        """A17: a page of the concepts without a parent in the state `t@v`."""
        check_query(request, frozenset({'cursor'}))
        asked = _Asked('top-concepts', t, v, None)
        async with within(self.reads, 'A17') as read:
            state, answer = await resolved(read, t, v)
            after = None if cursor is None else cast('str', _after(cursor, asked, state, answer))
            codes = await self._top_codes(read, state)
            if after is not None and after not in codes[:-1]:  # no row of the list, or one with none after it
                raise ProblemError('invalid-request', NOT_ISSUED, answer)
            start = 0 if after is None else codes.index(after) + 1
            page = codes[start : start + PAGE]
            found = await hierarchy.counted(read.connection, state, page)
        pinned = f'/terminology/{t}@{state.version}/top-concepts'
        next_cursor = cursor_text_of(asked, state, page[-1] if start + PAGE < len(codes) else None)
        body = {
            'state': answer,
            'license': license_of(answer),
            'topConcepts': [counted_item(it) for it in found],
            'total': len(codes),
            'next': None if next_cursor is None else f'{pinned}?cursor={next_cursor}',
            'nextCursor': next_cursor,
        }
        return tagged(request, body, read_headers(request, v, pinned))

    async def get_nearby(self, request: Request, t: TerminologyParam, v: VersionParam, asked: _CodesParam) -> Response:
        """A18: the parents, children and siblings of the concepts `asked` for in the state `t@v`."""
        check_query(request, frozenset({'codes'}))
        codes = asked.split(',')
        if len(set(codes)) != len(codes):
            raise ProblemError('invalid-request', 'codes takes one to three concept codes, each once')
        async with within(self.reads, 'A18') as read:
            state, answer = await resolved(read, t, v)
            try:
                groups = await hierarchy.nearby(read.connection, state, codes, limit=NEARBY)
            except hierarchy.UnknownCodeError as error:
                raise unknown_concept(state, error.code, answer) from error
        body: dict[str, object] = {
            'state': answer,
            'license': license_of(answer),
            'codes': codes,
            **{
                step: {
                    'total': group.total,
                    'concepts': [
                        {**item_summary(it.code, it.document), **_counted(it.children), 'of': it.of}
                        for it in group.concepts
                    ],
                }
                for step, group in groups.items()
            },
        }
        return tagged(request, body, read_headers(request, v, f'/terminology/{t}@{state.version}/concepts:nearby'))

    async def _answer(self, request: Request, asked: _Asked, code: str, cursor: str | None) -> Response:
        check_query(request, frozenset({'cursor', 'maxDepth'} if asked.name == 'descendants' else {'cursor'}))
        async with within(self.reads, 'A4') as read:
            state, answer = await resolved(read, asked.terminology, asked.version)
            after = None if cursor is None else _after(cursor, asked, state, answer)
            try:
                items, total, following = await _page(read.connection, state, asked, code, after)
            except queries.UnlistedKeyError as error:
                raise ProblemError('invalid-request', NOT_ISSUED, answer) from error
            except queries.QueryError as error:
                raise unknown_concept(state, code, answer) from error
        if after is not None and not items:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        depth: dict[str, object] = {} if asked.max_depth is None else {'maxDepth': asked.max_depth}
        listed = Listed(asked.terminology, asked.version, code, asked.name, depth)
        return list_answer(request, listed, (state, answer), (items, total), cursor_text_of(asked, state, following))


def cursor_text_of(asked: _Asked, state: store.State, following: _Key | None) -> str | None:
    return None if following is None else _cursor(asked, state, following)


async def resolved(read: Read, terminology: str, version: str) -> tuple[store.State, dict[str, str]]:
    """The terminology state `terminology@version` names, readable, and the state its answer names; a problem when
    there is none. The read's problems name the state from then on."""
    state = readable(await store.resolve(read.connection, terminology, version, kind=TERMINOLOGY), terminology, version)
    read.state = state_answer(state)
    return state, state_answer(state, await release_date(read.connection, state))


def unknown_concept(state: store.State, code: str, answer: dict[str, str]) -> ProblemError:
    return ProblemError('unknown-concept', f'{state.source}@{state.version} holds no concept {code}', answer)


@dataclass(frozen=True)
class Listed:
    """A list a request reads: the state as the path names it, the concept, the list's name (its path segment and its
    key in the answer) and the filters the request gave, in their order, as the answer echoes them and `next` keeps
    them; the list hangs under `resource` (a concept's by default, or a value set's), whose code the answer names as
    `key`."""

    terminology: str
    version: str
    code: str
    name: str
    filters: dict[str, object]
    resource: str = 'concepts'
    key: str = 'code'


def list_answer(  # noqa: PLR0913 - the request, the list, the read, the page, its cursor and what goes beside
    request: Request,
    listed: Listed,
    read: tuple[store.State, dict[str, str]],
    page: tuple[list[dict[str, object]], int],
    next_cursor: str | None,
    *,
    beside: dict[str, object] | None = None,
) -> Response:
    """A page's answer (X4): its state and licence, the concept, the filters, the items (and what goes `beside` them)
    and the total, with `next` pinned to the release read and keeping the filters, and `nextCursor`; cached and
    tagged as every read is."""
    state, answer = read
    items, total = page
    pinned = f'/terminology/{listed.terminology}@{state.version}/{listed.resource}/{listed.code}/{listed.name}'
    kept = ''.join(f'{name}={value}&' for name, value in listed.filters.items())
    body = {
        'state': answer,
        'license': license_of(answer),
        listed.key: listed.code,
        **listed.filters,
        listed.name: items,
        **(beside or {}),
        'total': total,
        'next': None if next_cursor is None else f'{pinned}?{kept}cursor={next_cursor}',
        'nextCursor': next_cursor,
    }
    return tagged(request, body, read_headers(request, listed.version, pinned))


def cursor_text(parts: list[object]) -> str:
    """A cursor: the base64url, without padding, of `parts` as compact JSON."""
    return base64.urlsafe_b64encode(json.dumps(parts, separators=(',', ':')).encode()).rstrip(b'=').decode()


def cursor_parts(cursor: str) -> list[object] | None:
    """The JSON list a cursor encodes, if it encodes one and is written as `cursor_text` writes it: one text per
    cursor, so that no other spelling of the same parts is followed."""
    try:
        decoded = cast('object', json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4))))
    except ValueError:  # not base64 (binascii.Error), not UTF-8 or not JSON: each a ValueError
        return None
    if not isinstance(decoded, list):
        return None
    parts = cast('list[object]', decoded)
    return parts if cursor_text(parts) == cursor else None
