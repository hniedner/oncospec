"""What every route's answer shares (D17): the path parameters and the cursor, the query check, and the strong `ETag`
with its 304 to a matching `If-None-Match` (X11, D40). The parameters' patterns and lengths come from the contract."""

import hashlib
import re
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final

from fastapi import Path
from fastapi import Query
from fastapi.responses import JSONResponse
from fastapi.responses import Response

from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.service.problems import ProblemError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fastapi import Request

_TAG: Final = r'(?:W/)?("[\x21\x23-\x7e\x80-\xff]*")'  # an entity-tag, its opaque-tag a group (RFC 9110, 8.8.3)
_ENTITY_TAG: Final = re.compile(_TAG)
_TAG_LIST: Final = re.compile(rf'[ \t]*(?:,[ \t]*)*{_TAG}(?:[ \t]*,(?:[ \t]*{_TAG})?)*[ \t]*')  # 5.6.1's list


# The path parameters, of the contract's patterns and lengths: one past its length is refused by its form, unread.
TerminologyParam = Annotated[str, Path(pattern=pattern('terminology'), max_length=max_length('terminology'))]
VersionParam = Annotated[str, Path(pattern=pattern('version'), max_length=max_length('version'))]
CodeParam = Annotated[str, Path(pattern=pattern('code'), max_length=max_length('code'))]
CursorParam = Annotated[str | None, Query(pattern=pattern('cursor'), max_length=max_length('cursor'))]


_NONE: Final[frozenset[str]] = frozenset()


def check_query(request: Request, allowed: frozenset[str], repeated: frozenset[str] = _NONE) -> None:
    """A problem unless the query names only `allowed` parameters, each at most once but the `repeated` ones, and has
    no empty part (`?&`): each is one URL more for the same answer."""
    names = [name for name, _value in request.query_params.multi_items()]
    empty = request.url.query != '' and '' in request.url.query.split('&')
    if empty or set(names) - allowed or any(names.count(name) > 1 for name in set(names) - repeated):
        once = f'each at most once{f" but {', '.join(sorted(repeated))}" if repeated else ""}'
        takes = f'only {", ".join(sorted(allowed))}, {once}' if allowed else 'no parameters'
        raise ProblemError('invalid-request', f'the query takes {takes}')


def read_headers(request: Request, asked: str, pinned: str) -> dict[str, str]:
    """The headers of a read of one release: `pinned` is its path with the release's version, which a `current` read
    (`asked`) names as its `Content-Location`, with the request's query."""
    if asked != 'current':
        return {}
    query = f'?{request.url.query}' if request.url.query else ''
    return {'Content-Location': f'{pinned}{query}'}


def tagged(request: Request, body: Mapping[str, object], headers: Mapping[str, str] | None = None) -> Response:
    """`body` with `headers` and its strong tag (X11): 304 without a body when `If-None-Match` names the tag. A browser
    asks before each use (`no-cache`, D40): the address can answer another build of its release, or another release."""
    return tagged_answer(request, JSONResponse(body), {**(headers or {}), 'Cache-Control': 'no-cache'})


def tagged_answer(request: Request, answer: Response, headers: dict[str, str]) -> Response:
    """`answer` as `tagged` gives it, whatever its media type."""
    headers['ETag'] = f'"{hashlib.sha256(answer.body).hexdigest()}"'
    if _matches(request.headers.getlist('if-none-match'), headers['ETag']):
        return Response(status_code=304, headers=headers)
    answer.headers.update(headers)
    return answer


def _matches(conditions: list[str], tag: str) -> bool:
    """Whether `If-None-Match` (its field lines) names `tag`: `*`, or the tag among its entity tags, weak or strong
    (RFC 9110, 13.1.2). A value that does not parse names nothing."""
    condition = ', '.join(conditions)
    if condition.strip() == '*':
        return True
    return _TAG_LIST.fullmatch(condition) is not None and tag in _ENTITY_TAG.findall(condition)
