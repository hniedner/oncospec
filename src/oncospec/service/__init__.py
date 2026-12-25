"""The HTTP service: the built operations of `spec/operations.yaml` (A1, A2, A4 but its paths, A5, P1, P5), as
`spec/openapi.yaml` states them.

Its parts: `problems` (every failure an RFC 9457 problem, D16), `middleware` (trace context, encoded slashes, CORS,
internal errors, D17; the trace and the logger in `tracing`), `reads` (the reader role, the time limits, a read within
its limit and the listing of states), `answers` (the parameters, the query check, caching and tags), and the routes by
area, `terminology` (A1, A2), `hierarchy` (A4) and `platform` (P1, P5).
"""

import asyncio
from contextlib import asynccontextmanager
import copy
import logging
from typing import TYPE_CHECKING
from typing import cast
from typing import override

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
import uvicorn
from uvicorn.config import LOGGING_CONFIG

from oncospec.service.hierarchy import Hierarchy
from oncospec.service.middleware import EncodedSlashes
from oncospec.service.middleware import InternalErrors
from oncospec.service.middleware import PublicCORS
from oncospec.service.middleware import TraceContext
from oncospec.service.platform import Platform
from oncospec.service.platform import served_contract
from oncospec.service.problems import ProblemError
from oncospec.service.problems import on_invalid
from oncospec.service.problems import on_problem
from oncospec.service.problems import on_routing
from oncospec.service.reads import TIME_LIMITS
from oncospec.service.reads import ServiceError
from oncospec.service.reads import Store
from oncospec.service.relationships import Relationships
from oncospec.service.terminology import Terminology

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

__all__ = ['TIME_LIMITS', 'ServiceError', 'create_app', 'serve']


def create_app() -> FastAPI:
    """The service as an ASGI app; its lifespan opens the reader's connection pool and checks the role."""
    reads = Store()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        try:
            await reads.open()
            yield
        finally:
            await reads.close()

    terminology = Terminology(reads)
    platform = Platform(reads)
    hierarchy = Hierarchy(reads)
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False, lifespan=lifespan)
    app.add_exception_handler(ProblemError, on_problem)
    app.add_exception_handler(RequestValidationError, on_invalid)
    app.add_exception_handler(HTTPException, on_routing)
    # Added innermost first: a request passes TraceContext, EncodedSlashes, PublicCORS, then InternalErrors.
    app.add_middleware(InternalErrors)
    app.add_middleware(PublicCORS, routes=app.routes)  # the app's own list, which the routes below are added to
    app.add_middleware(EncodedSlashes)
    app.add_middleware(TraceContext)
    app.add_api_route('/openapi.json', served_contract, methods=['GET', 'HEAD'])
    app.add_api_route('/platform/limits', platform.list_limits, methods=['GET', 'HEAD'])
    app.add_api_route('/platform/states', platform.list_states, methods=['GET', 'HEAD'])
    app.add_api_route('/terminology', terminology.list_terminologies, methods=['GET', 'HEAD'])
    app.add_api_route('/terminology/{t}/versions', terminology.list_versions, methods=['GET', 'HEAD'])
    app.add_api_route('/terminology/{t}/channels', terminology.list_channels, methods=['GET', 'HEAD'])
    app.add_api_route('/terminology/{t}@{v}/concepts/{code}', terminology.get_concept, methods=['GET', 'HEAD'])
    concepts = '/terminology/{t}@{v}/concepts/{code}'
    lists = {
        'parents': hierarchy.get_parents,
        'children': hierarchy.get_children,
        'ancestors': hierarchy.get_ancestors,
        'descendants': hierarchy.get_descendants,
        'paths': hierarchy.get_paths,
        'relationships': Relationships(reads).get_relationships,
    }
    for name, route in lists.items():
        app.add_api_route(f'{concepts}/{name}', route, methods=['GET', 'HEAD'])
    return app


async def _check() -> None:
    reads = Store()
    try:
        await reads.open()
    finally:
        await reads.close()


def serve(host: str, port: int) -> None:
    """Run the service with uvicorn until it is stopped. Before anything starts, the reader's connection is opened and
    checked once, so a refusal is a ServiceError to the caller and not a failed startup inside uvicorn. Forwarded
    headers are not read (`FORWARDED_ALLOW_IPS` notwithstanding): the client logged is the connection's peer."""
    asyncio.run(_check())
    uvicorn.run(create_app(), host=host, port=port, log_config=_log_config(), proxy_headers=False)


class _Printable(logging.Filter):
    """Writes each text of an access log record as printable ASCII: a request's path cannot start a line of its own or
    send a terminal a control sequence."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                arg.encode('unicode_escape').decode('ascii') if isinstance(arg, str) else arg for arg in record.args
            )
        return True


def _log_config() -> dict[str, object]:
    """uvicorn's logging, with the service's logger on uvicorn's handler, so its lines carry their level as uvicorn's
    own do, and the access log's texts escaped (`_Printable`)."""
    config = copy.deepcopy(LOGGING_CONFIG)
    loggers = cast('dict[str, object]', config['loggers'])
    loggers['oncospec'] = {'handlers': ['default']}  # its lines are warnings and errors
    config['filters'] = {'printable': {'()': _Printable}}
    cast('dict[str, dict[str, object]]', config['handlers'])['access']['filters'] = ['printable']
    return config
