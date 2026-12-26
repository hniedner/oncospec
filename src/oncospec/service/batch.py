"""The batch read (A3): concepts by code, many at once, one result for every key sent, in the order sent.

The checks run in the contract's order, the first that fails answering: the media type, the body's size (counted as it
is read, so a body past the limit is never read whole), the body's form and keys, the query, then the state. `view`
is therefore read here, not by FastAPI, which would check it before the body. A key sent twice is refused, so no
answer holds more concepts than the bound. The keys of code form are read in one query within A3's time limit. Each
result is `found` with A2's concept in the asked view, `not-found`, or `malformed`; nothing is cut, and the bounds on
the keys and the body are refused, never clamped (D26).
"""

import json
import re
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import JSONResponse
from fastapi.responses import Response

from oncospec import contract
from oncospec import store
from oncospec.contract import pattern
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.problems import ProblemError
from oncospec.service.reads import readable
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.terminology import TERMINOLOGY
from oncospec.service.terminology import concept_view
from oncospec.service.terminology import license_of

if TYPE_CHECKING:
    import asyncpg

    from oncospec.service.reads import Store

ROUTE: Final = '/terminology/{t}@{v}/concepts:batchGet'
_CODES: Final = cast(
    'dict[str, dict[str, dict[str, dict[str, dict[str, object]]]]]', contract.document()['components']
)['schemas']['BatchRequest']['properties']['codes']
MAX_ITEMS: Final = cast('int', _CODES['maxItems'])
"""The most keys a batch may send (`maxItems`)."""
MAX_KEY: Final = cast('dict[str, int]', _CODES['items'])['maxLength']
"""The longest key, in code points (`maxLength`)."""
MAX_BODY: Final = cast('dict[str, dict[str, dict[str, int]]]', contract.document()['paths'])[ROUTE]['post'][
    'x-maxBodyBytes'
]
"""The most bytes a body may have, as sent (`x-maxBodyBytes`)."""

_CODE: Final = re.compile(f'(?=.{{0,{contract.max_length("code")}}}\\Z){pattern("code")}')
"""A2's code form: the contract's pattern, within its length."""
_VIEWS: Final = ('summary', 'full')
_QUERY: Final = frozenset({'view'})
_JSON: Final = 'application/json'
_DOCUMENTS: Final = (
    'select (select document->>\'date\' from "{schema}".release),'
    ' array(select document from "{schema}".concepts where code = any($1::text[]))'
)


def _invalid(detail: str) -> ProblemError:
    return ProblemError('invalid-request', detail)


def _check_media_type(request: Request) -> None:
    media_type = request.headers.get('content-type', '').split(';')[0].strip().lower()
    if media_type != _JSON:
        raise ProblemError('unsupported-media-type', f'the body is read only as {_JSON}')


def _declared_over(length: str | None) -> bool:
    """Whether `Content-Length` declares more than the limit. A value that is not a number declares nothing (the server
    refuses it before the route); the body is then counted as it is read."""
    digits = (length or '').strip().lstrip('0')
    return digits.isdecimal() and (len(digits) > len(str(MAX_BODY)) or int(digits) > MAX_BODY)


async def _body(request: Request) -> bytes:
    """The body, refused as soon as it is declared or read past the limit: what lies past the limit is never read."""
    too_large = ProblemError('payload-too-large', f'the body takes at most {MAX_BODY} bytes')
    if _declared_over(request.headers.get('content-length')):
        raise too_large
    body = bytearray()
    async for piece in request.stream():
        body += piece
        if len(body) > MAX_BODY:
            raise too_large
    return bytes(body)


def _members(pairs: list[tuple[str, object]]) -> dict[str, object]:
    members = dict(pairs)
    if len(members) != len(pairs):
        raise _invalid('the body gives a member twice')
    return members


def _parsed(body: bytes) -> object:
    """The body as JSON in UTF-8 (RFC 8259, 8.1), never in another encoding `json.loads` would detect."""
    try:
        return cast('object', json.loads(body.decode('utf-8'), object_pairs_hook=_members))
    except (ValueError, RecursionError) as error:  # not UTF-8 or not JSON; nested or a number past what Python parses
        raise _invalid('the body is not one JSON value in UTF-8') from error


def _codes(body: bytes) -> list[str]:
    """The body's `codes`: a list of 1 to `MAX_ITEMS` strings and no other member; else a problem naming the fault."""
    codes = _only_codes(_parsed(body))
    if not isinstance(codes, list) or not all(isinstance(key, str) for key in cast('list[object]', codes)):
        raise _invalid("the body's codes is not a list of strings")
    keys = cast('list[str]', codes)
    if not 1 <= len(keys) <= MAX_ITEMS:
        raise _invalid(f"the body's codes holds {len(keys)} keys; it takes 1 to {MAX_ITEMS}")
    _check_keys(keys)
    return keys


def _only_codes(value: object) -> object:
    """The member `codes` of a JSON object that has no other; else a problem naming the fault."""
    if not isinstance(value, dict):
        raise _invalid('the body is not a JSON object')
    members = cast('dict[str, object]', value)
    if 'codes' not in members:
        raise _invalid('the body has no member codes')
    if len(members) > 1:
        raise _invalid('the body takes no member but codes')
    return members['codes']


def _check_keys(keys: list[str]) -> None:
    """A problem naming the position, never the text, of the first key that cannot be echoed, is too long or repeats
    an earlier key (with the earlier key's position): a key is answered once, so the answer is bounded by the bound."""
    seen: dict[str, int] = {}
    for position, key in enumerate(keys):
        if len(key) > MAX_KEY:
            raise _invalid(f"the body's key at position {position} is longer than {MAX_KEY} characters")
        if not key.isprintable():
            raise _invalid(f"the body's key at position {position} is not printable text")
        if key in seen:
            raise _invalid(f"the body's key at position {position} repeats the key at position {seen[key]}")
        seen[key] = position


def _view(request: Request) -> str:
    check_query(request, _QUERY)
    view = request.query_params.get('view', 'summary')
    if view not in _VIEWS:
        raise _invalid(f"the query's view is one of {', '.join(_VIEWS)}")
    return view


def _result(key: str, documents: dict[str, dict[str, object]], view: str) -> dict[str, object]:
    if _CODE.fullmatch(key) is None:
        return {'key': key, 'outcome': 'malformed'}
    document = documents.get(key)
    if document is None:
        return {'key': key, 'outcome': 'not-found'}
    return {'key': key, 'outcome': 'found', 'concept': concept_view(document, view)}


class Batch:
    """The batch route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_concepts(
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
    ) -> Response:
        """A3: one result for each key of the body's `codes`, at its position, from the state `t@v`."""
        _check_media_type(request)
        keys = _codes(await _body(request))
        view = _view(request)
        documents, state = await self._read(t, v, sorted(key for key in keys if _CODE.fullmatch(key)))
        body = {
            'state': state,
            'license': license_of(state),
            'view': view,
            'results': [_result(key, documents, view) for key in keys],
        }
        return JSONResponse(body, headers={'Cache-Control': 'no-store'})

    async def _read(
        self, terminology: str, version: str, codes: list[str]
    ) -> tuple[dict[str, dict[str, object]], dict[str, str]]:
        """The stored documents of those of `codes` the state holds, by code, and the answer's state."""
        async with within(self.reads, 'A3') as read:
            state = readable(
                await store.resolve(read.connection, terminology, version, kind=TERMINOLOGY), terminology, version
            )
            read.state = state_answer(state)
            row = cast('asyncpg.Record', await read.connection.fetchrow(_DOCUMENTS.format(schema=state.schema), codes))
        date, stored = cast('tuple[str | None, list[str]]', tuple(row))
        documents = [cast('dict[str, object]', json.loads(document)) for document in stored]
        return {cast('str', document['code']): document for document in documents}, state_answer(state, date)
