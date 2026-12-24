"""Around the routes (D17): every response carries a W3C `traceparent` (X13); the terminology routes, the contract and
the platform routes allow cross-origin reads (X14); what a route raises unhandled is the `internal` problem."""

from contextvars import ContextVar
from dataclasses import dataclass
from http import HTTPStatus
import logging
import re
import secrets
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from typing import override

from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware

from oncospec.service.problems import ProblemError
from oncospec.service.problems import problem

if TYPE_CHECKING:
    from fastapi.responses import Response
    from starlette.datastructures import Headers
    from starlette.types import ASGIApp
    from starlette.types import Message
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

LOG: Final = logging.getLogger('oncospec.service')
"""The service's one logger: its warnings and errors, each with the request's trace."""

# X14 (D17, D19): cross-origin reads on the terminology routes (`/terminology` and every path below it) and on the
# contract and the two platform routes, by their exact paths.
_CORS_ROOT: Final = '/terminology'
_CORS_PATHS: Final = frozenset({'/openapi.json', '/platform/states', '/platform/limits'})
_BODY_HEADERS: Final = frozenset({'content-length', 'content-type'})

# X13 (D17): W3C Trace Context, Level 1, section 3.2.
_TRACEPARENT: Final = re.compile(r'([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(-.*)?')


@dataclass(frozen=True)
class _Trace:
    """The trace context of one request: the trace-id kept or started, this request's span-id, the flags."""

    trace_id: str
    span_id: str
    flags: str

    @classmethod
    def of(cls, values: list[str]) -> _Trace:
        """The trace of a request whose `traceparent` headers are `values`: a single valid one keeps its trace-id and
        flags; anything else starts a new trace, never refused (Trace Context, 3.2 and 4.3)."""
        span = secrets.token_hex(8)
        if len(values) == 1 and (match := _TRACEPARENT.fullmatch(values[0])):
            version, trace_id, parent_id, flags, rest = match.groups()
            if version != 'ff' and not (version == '00' and rest) and int(trace_id, 16) and int(parent_id, 16):
                return cls(trace_id, span, f'{int(flags, 16) & 1:02x}')  # 3.2.2.5.2: other flags to zero
        return cls(secrets.token_hex(16), span, '00')

    def header(self) -> str:
        return f'00-{self.trace_id}-{self.span_id}-{self.flags}'

    @override
    def __str__(self) -> str:
        return f'trace {self.trace_id}, span {self.span_id}'


TRACE: Final[ContextVar[_Trace]] = ContextVar('trace')
"""The trace of the request being answered, for the log lines."""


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
        trace = _Trace.of(values)
        _ = TRACE.set(trace)

        async def traced(message: Message) -> None:
            if message['type'] == 'http.response.start':
                MutableHeaders(scope=message).append('traceparent', trace.header())
            await send(message)

        await self.app(scope, receive, traced)


class PublicCORS(CORSMiddleware):
    """Starlette's CORS on the routes X14's rule note names (`_cross_origin`), with a refused preflight as a problem."""

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] == 'http' and _cross_origin(cast('str', scope['path'])):
            await super().__call__(scope, receive, send)
        else:
            await self.app(scope, receive, send)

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
