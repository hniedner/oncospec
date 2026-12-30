"""Around the routes (D17): every response carries a W3C `traceparent` (X13, its parsing in `tracing`); a path that
holds an encoded slash is no route; the terminology routes, the contract and the platform routes allow cross-origin
reads (X14), and the batch reads (A3, A7's replacements) a cross-origin POST; what a route raises unhandled is the
`internal` problem."""

from http import HTTPStatus
import re
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from typing import override

from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.routing import Match

from oncospec.service.problems import ProblemError
from oncospec.service.problems import problem
from oncospec.service.tracing import LOG
from oncospec.service.tracing import TRACE
from oncospec.service.tracing import Trace

if TYPE_CHECKING:
    from fastapi.responses import Response
    from starlette.datastructures import Headers
    from starlette.routing import BaseRoute
    from starlette.types import ASGIApp
    from starlette.types import Message
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

# X14 (D17, D19): cross-origin reads on the terminology routes (`/terminology` and every route below it) and on the
# contract and the two platform routes, by their exact paths.
_CORS_ROOT: Final = '/terminology'
_CORS_PATHS: Final = frozenset({'/openapi.json', '/platform/states', '/platform/limits'})
_POSTED: Final = re.compile(r'/terminology/[^/]+/concepts:(?:batchGet|replacements)')
"""The routes that take a POST (A3, A7's replacements), where CORS grants POST alone; the others GET and HEAD alone."""
_BODY_HEADERS: Final = frozenset({'content-length', 'content-type'})
_REFUSED: Final = 'Disallowed CORS '
"""How Starlette's refusal of a preflight begins; the rest names what was refused."""


def _cross_origin(scope: Scope, routes: list[BaseRoute]) -> bool:
    """Whether the request is for one of X14's routes: one of `routes` under the terminology root, or one of the exact
    paths."""
    path = cast('str', scope['path'])
    if path in _CORS_PATHS:
        return True
    if path != _CORS_ROOT and not path.startswith(f'{_CORS_ROOT}/'):
        return False
    return any(route.matches(scope)[0] is not Match.NONE for route in routes)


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


class EncodedSlashes:
    """A path whose raw form holds `%2F` (an encoded slash) is the problem `unknown-route`: the router matches the
    decoded path, where such a slash would stand for a separator of the path."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: Final = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        raw = cast('bytes | None', scope.get('raw_path'))
        if scope['type'] == 'http' and (raw is None or b'%2f' in raw.lower()):
            await problem(ProblemError('unknown-route'))(scope, receive, send)
        else:
            await self.app(scope, receive, send)


class _ProblemCORS(CORSMiddleware):
    """Starlette's CORS with X14's policy for `methods`, with a refused preflight as a problem. Starlette grants the
    CORS-safelisted request headers besides those allowed; `Content-Type` only where the route takes a body."""

    def __init__(self, app: ASGIApp, methods: list[str], *, body: bool) -> None:
        super().__init__(
            app,
            allow_origins=['*'],
            allow_methods=methods,
            allow_headers=['If-None-Match', 'traceparent', 'tracestate'],
            expose_headers=['ETag', 'Content-Location', 'traceparent'],
            max_age=600,
        )
        if not body:
            self.allow_headers: list[str] = [name for name in self.allow_headers if name != 'content-type']
            self.preflight_headers['Access-Control-Allow-Headers'] = ', '.join(self.allow_headers)

    @override
    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        # Starlette refuses in plain text, "Disallowed CORS <what was refused>": the same, in the service's words, as a
        # problem. Its headers (`Vary` among them) stay.
        if response.status_code == HTTPStatus.BAD_REQUEST:
            kept = {name: value for name, value in response.headers.items() if name not in _BODY_HEADERS}
            refused = bytes(response.body).decode().removeprefix(_REFUSED).replace(', ', ' or ')
            detail = f'the preflight is refused: this service does not allow its {refused}'
            return problem(ProblemError('invalid-request', detail), headers=kept)
        return response


class PublicCORS:
    """CORS on the routes X14's rule note names (`_cross_origin`): POST alone, with a JSON body, on a route that takes
    one (`_POSTED`), GET and HEAD alone on the others, so that a preflight grants only what the route offers."""

    def __init__(self, app: ASGIApp, routes: list[BaseRoute]) -> None:
        self.app: Final = app
        self.routes: Final = routes
        self.reads: Final = _ProblemCORS(app, ['GET', 'HEAD'], body=False)
        self.posts: Final = _ProblemCORS(app, ['POST'], body=True)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http' or not _cross_origin(scope, self.routes):
            await self.app(scope, receive, send)
        elif _POSTED.fullmatch(cast('str', scope['path'])):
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
