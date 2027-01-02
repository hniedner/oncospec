"""The keys a batch route reads from its body (A3, and A7's replacements): one set of rules, bounds and
refusals for both, and the result of a key that finds nothing. The questions of S5 share the rules of the body and its
parts (`posted`, `only`).

The checks run in the contract's order, the first that fails answering: the media type, the body's size (counted as it
is read, so a body past the limit is never read whole), then the body's form and keys. A key sent twice is refused, so
no answer holds more results than the bound; the bounds on the keys and the body are refused, never clamped (D26).
"""

import json
import re
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from oncospec import contract
from oncospec.contract import pattern
from oncospec.service.problems import ProblemError

if TYPE_CHECKING:
    from fastapi import Request

_CODES: Final = cast(
    'dict[str, dict[str, dict[str, dict[str, dict[str, object]]]]]', contract.document()['components']
)['schemas']['BatchRequest']['properties']['codes']
MAX_ITEMS: Final = cast('int', _CODES['maxItems'])
"""The most keys a batch may send (`maxItems`)."""
MAX_KEY: Final = cast('dict[str, int]', _CODES['items'])['maxLength']
"""The longest key, in code points (`maxLength`)."""
MAX_BODY: Final = cast('dict[str, dict[str, dict[str, int]]]', contract.document()['paths'])[
    '/terminology/{t}@{v}/concepts:batchGet'
]['post']['x-maxBodyBytes']
"""The most bytes a body may have, as sent (`x-maxBodyBytes`)."""

_CODE: Final = re.compile(f'(?=.{{0,{contract.max_length("code")}}}\\Z){pattern("code")}')
"""A2's code form: the contract's pattern, within its length."""
_JSON: Final = 'application/json'


def invalid(detail: str) -> ProblemError:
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
        raise invalid('the body gives a member twice')
    return members


def _parsed(body: bytes) -> object:
    """The body as JSON in UTF-8 (RFC 8259, 8.1), never in another encoding `json.loads` would detect."""
    try:
        return cast('object', json.loads(body.decode('utf-8'), object_pairs_hook=_members))
    except (ValueError, RecursionError) as error:  # not UTF-8 or not JSON; nested or a number past what Python parses
        raise invalid('the body is not one JSON value in UTF-8') from error


def _codes(body: object) -> list[str]:
    """The body's `codes`: a list of 1 to `MAX_ITEMS` strings and no other member; else a problem naming the fault."""
    codes = only(body, ('codes',), of='the body')['codes']
    if not isinstance(codes, list) or not all(isinstance(key, str) for key in cast('list[object]', codes)):
        raise invalid("the body's codes is not a list of strings")
    keys = cast('list[str]', codes)
    if not 1 <= len(keys) <= MAX_ITEMS:
        raise invalid(f"the body's codes holds {len(keys)} keys; it takes 1 to {MAX_ITEMS}")
    _check_keys(keys)
    return keys


def only(value: object, names: tuple[str, ...], *, of: str) -> dict[str, object]:
    """`value`, a JSON object with the members `names` and no other; else a problem naming the fault and its place."""
    if not isinstance(value, dict):
        raise invalid(f'{of} is not a JSON object')
    members = cast('dict[str, object]', value)
    for name in names:
        if name not in members:
            raise invalid(f'{of} has no member {name}')
    if len(members) > len(names):
        raise invalid(f'{of} takes no member but {" and ".join(names)}')
    return members


def _check_keys(keys: list[str]) -> None:
    """A problem naming the position, never the text, of the first key that cannot be echoed, is too long or repeats
    an earlier key (with the earlier key's position): a key is answered once, so the answer is bounded by the bound."""
    seen: dict[str, int] = {}
    for position, key in enumerate(keys):
        if len(key) > MAX_KEY:
            raise invalid(f"the body's key at position {position} is longer than {MAX_KEY} characters")
        if not key.isprintable():
            raise invalid(f"the body's key at position {position} is not printable text")
        if key in seen:
            raise invalid(f"the body's key at position {position} repeats the key at position {seen[key]}")
        seen[key] = position


async def posted(request: Request) -> object:
    """The request's body as JSON, its media type and its size checked first; else the problem of the first check that
    fails."""
    _check_media_type(request)
    return _parsed(await _body(request))


async def posted_keys(request: Request) -> list[str]:
    """The keys of the request's body, checked in the contract's order; else the problem of the first check that
    fails."""
    return _codes(await posted(request))


def code_keys(keys: list[str]) -> list[str]:
    """Those of `keys` of A2's code form: no other can be held."""
    return [key for key in keys if _CODE.fullmatch(key)]


def unfound(key: str) -> dict[str, object]:
    """The result of a key the state holds nothing of."""
    return {'key': key, 'outcome': 'not-found' if _CODE.fullmatch(key) else 'malformed'}
