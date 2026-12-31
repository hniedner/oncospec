"""The service's failures: every one is an RFC 9457 problem of one of the contract's types, with
`Cache-Control: no-store` (X2, `docs/DECISIONS.md`, D16). A problem raised once the request's state is resolved names
that state, except `internal`, which says nothing beyond its type. `payload-too-large` closes the connection, so a
kept-alive one does not read the refused body to its end."""

from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from fastapi.responses import JSONResponse

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fastapi import Request
    from fastapi.exceptions import RequestValidationError
    from starlette.exceptions import HTTPException

# The problem types (D16): status and fixed title of each; the contract's `ProblemType` lists the same names.
_PROBLEMS: Final = {
    'invalid-request': (400, 'Invalid request'),
    'unknown-route': (404, 'Unknown route'),
    'unknown-state': (404, 'Unknown content state'),
    'unknown-concept': (404, 'Unknown concept'),
    'unknown-value-set': (404, 'Unknown value set'),
    'unknown-registry-item': (404, 'Unknown registry item'),
    'history-not-published': (404, 'History not published'),
    'search-not-built': (404, 'Search not built'),
    'method-not-allowed': (405, 'Method not allowed'),
    'payload-too-large': (413, 'Payload too large'),
    'unsupported-media-type': (415, 'Unsupported media type'),
    'internal': (500, 'Internal error'),
    'unreadable-layout': (501, 'Unreadable content state'),
    'filter-not-built': (501, 'Filter not built'),
    'store-unavailable': (503, 'Store unavailable'),
    'search-unavailable': (503, 'Search unavailable'),
}


class ProblemError(Exception):
    """Answer the request with this problem."""

    def __init__(
        self,
        name: str,
        detail: str | None = None,
        state: dict[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(name)
        self.name: Final = name
        self.detail: Final = detail
        self.state: Final = state
        self.headers: Final = headers


def problem(error: ProblemError, headers: Mapping[str, str] | None = None) -> JSONResponse:
    status, title = _PROBLEMS[error.name]
    body: dict[str, object] = {'type': f'/problems/{error.name}', 'title': title, 'status': status}
    if error.detail is not None:
        body['detail'] = error.detail
    if error.state is not None:
        body['state'] = error.state
    closing = {'Connection': 'close'} if error.name == 'payload-too-large' else {}  # the refused body is never read
    return JSONResponse(
        body,
        status_code=status,
        media_type='application/problem+json',
        headers={'Cache-Control': 'no-store', **closing, **(error.headers or {}), **(headers or {})},
    )


def _invalid(error: RequestValidationError) -> str:
    return '; '.join(
        f'{" ".join(str(part) for part in cast("tuple[object, ...]", item["loc"]))}: {item["msg"]}'
        for item in cast('list[dict[str, object]]', error.errors())
    )


async def on_problem(_request: Request, error: Exception) -> JSONResponse:
    return problem(cast('ProblemError', error))


async def on_invalid(_request: Request, error: Exception) -> JSONResponse:
    return problem(ProblemError('invalid-request', _invalid(cast('RequestValidationError', error))))


async def on_routing(_request: Request, error: Exception) -> JSONResponse:
    routing = cast('HTTPException', error)
    name = {404: 'unknown-route', 405: 'method-not-allowed'}[routing.status_code]
    return problem(ProblemError(name), headers=routing.headers)
