"""Around the routes (D17): every response carries a W3C `traceparent` (X13, its parsing in `tracing`); the terminology
routes, the contract and the platform routes allow cross-origin reads (X14), and the batch read (A3) a cross-origin
POST; what a route raises unhandled is the `internal` problem."""

from http import HTTPStatus
import re
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from typing import override

from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware

from oncospec.service.problems import ProblemError
from oncospec.service.problems import problem
from oncospec.service.tracing import LOG
from oncospec.service.tracing import TRACE
from oncospec.service.tracing import Trace

if TYPE_CHECKING:
    from fastapi.responses import Response
    from starlette.datastructures import Headers
    from starlette.types import ASGIApp
    from starlette.types import Message
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

# X14 (D17, D19): cross-origin reads on the terminology routes (`/terminology` and every path below it) and on the
# contract and the two platform routes, by their exact paths.
_CORS_ROOT: Final = '/terminology'
_CORS_PATHS: Final = frozenset({'/openapi.json', '/platform/states', '/platform/limits'})
_POSTED: Final = re.compile(r'/terminology/[^/]+/concepts:batchGet')
"""The routes that take a POST (A3), on which CORS grants POST alone; every other route GET and HEAD alone."""
_BODY_HEADERS: Final = frozenset({'content-length', 'content-type'})


def _cross_origin(path: str) -> bool:
    return path == _CORS_ROOT or path.startswith(f'{_CORS_ROOT}/') or path in _CORS_PATHS


class TraceContext:
    """Outermost: the request's trace context (X13), and its `traceparent` on every response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: Final = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        headers = cast('list[tuple[bytes, bytes]]', scope['headers'])
        values = [value.decode('latin-1') for name, value in headers if name == b'traceparent']
        trace = Trace.of(values)
        _ = TRACE.set(trace)

        async def traced(message: Message) -> None:
            if message['type'] == 'http.response.start':
                MutableHeaders(scope=message).append('traceparent', trace.header())
            await send(message)

        await self.app(scope, receive, traced)


class _ProblemCORS(CORSMiddleware):
    """Starlette's CORS, with a refused preflight as a problem."""

    @override
    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        # Starlette refuses in plain text, "Disallowed CORS <what was refused>": the same, as a problem.
        # Its headers (`Vary` among them) stay.
        if response.status_code == HTTPStatus.BAD_REQUEST:
            kept = {name: value for name, value in response.headers.items() if name not in _BODY_HEADERS}
            detail = f'the preflight is refused: {bytes(response.body).decode()}'
            return problem(ProblemError('invalid-request', detail), headers=kept)
        return response


def _cors(app: ASGIApp, methods: list[str]) -> _ProblemCORS:
    """Any origin, no credentials, the request headers a read sends (Starlette adds the safelisted ones, `Content-Type`
    among them), the headers an answer exposes, and ten minutes for a preflight's answer."""
    return _ProblemCORS(
        app,
        allow_origins=['*'],
        allow_methods=methods,
        allow_headers=['If-None-Match', 'traceparent', 'tracestate'],
        expose_headers=['ETag', 'Content-Location', 'traceparent'],
        max_age=600,
    )


class PublicCORS:
    """CORS on the routes X14's rule note names (`_cross_origin`): POST alone on a route that takes one (`_POSTED`),
    GET and HEAD alone on the others, so that a preflight grants only what the route offers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: Final = app
        self.reads: Final = _cors(app, ['GET', 'HEAD'])
        self.posts: Final = _cors(app, ['POST'])

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = cast('str', scope.get('path', ''))
        if scope['type'] != 'http' or not _cross_origin(path):
            await self.app(scope, receive, send)
        elif _POSTED.fullmatch(path):
            await self.posts(scope, receive, send)
        else:
            await self.reads(scope, receive, send)


class InternalErrors:
    """Innermost: what the routes raise unhandled is logged here, with its traceback and trace, and answered as the
    `internal` problem, inside the other middleware so that it carries `traceparent` and CORS (D17)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: Final = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        except Exception as error:  # every route answers with a complete response, so none has started here
            LOG.error('internal error (%s)', TRACE.get(), exc_info=error)
            await problem(ProblemError('internal'))(scope, receive, send)
