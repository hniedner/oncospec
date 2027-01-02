"""The HTTP service: the built operations of `spec/operations.yaml` (A1 to A10, A16 to A18, B2 to B4, B6, B7, B14, P1,
P5, S1, S4, S5), as `spec/openapi.yaml` states them.

Its parts: `problems` (every failure an RFC 9457 problem, D16), `middleware` (trace context, encoded slashes, CORS,
internal errors, D17; the trace and the logger in `tracing`), `reads` (the reader role, the time limits, a read within
its limit and the listing of states), `answers` (the parameters, the query check, caching and tags), `keys` (the body of
a batch: its rules and bounds), and the routes by area, `terminology` (A1, A2), `batch` (A3), `hierarchy` (A4, A17,
A18), `relationships` (A5), `kinds` (A6), `history` (A7), `search` (A8), `meaning` (S1), `value_sets` (A9),
`closed_lists` (A16), `maps` (A10), `registry` (B2), `registry_lists` (B7), `registry_parts` (B3), `permissible_values`
(B4), `concept_uses` (B6), `related` (B14), `usage` (S4) and `stored_values` (S5), those from B3 on with `references`
(the concepts an item holds, checked), and `platform` (P1, P5); and `pages`, the web pages' built files, only when asked
for.
"""

import asyncio
from contextlib import asynccontextmanager
import copy
import logging
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from typing import override

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
import uvicorn
from uvicorn.config import LOGGING_CONFIG

from oncospec.maps import SETS as MAP_SETS
from oncospec.service import batch
from oncospec.service import stored_values
from oncospec.service.closed_lists import ClosedLists
from oncospec.service.concept_uses import PATH
from oncospec.service.concept_uses import ConceptUses
from oncospec.service.hierarchy import Hierarchy
from oncospec.service.history import REPLACEMENTS
from oncospec.service.history import Histories
from oncospec.service.kinds import Kinds
from oncospec.service.maps import Maps
from oncospec.service.meaning import Meaning
from oncospec.service.middleware import EncodedSlashes
from oncospec.service.middleware import InternalErrors
from oncospec.service.middleware import PublicCORS
from oncospec.service.middleware import TraceContext
from oncospec.service.pages import add_pages
from oncospec.service.permissible_values import PermissibleValues
from oncospec.service.platform import Platform
from oncospec.service.platform import served_contract
from oncospec.service.problems import ProblemError
from oncospec.service.problems import on_invalid
from oncospec.service.problems import on_problem
from oncospec.service.problems import on_routing
from oncospec.service.reads import TIME_LIMITS
from oncospec.service.reads import ServiceError
from oncospec.service.reads import Store
from oncospec.service.registry import Registry
from oncospec.service.registry_lists import RegistryLists
from oncospec.service.registry_parts import PARTS
from oncospec.service.registry_parts import RegistryParts
from oncospec.service.related import RelatedElements
from oncospec.service.relationships import Relationships
from oncospec.service.search import SEARCH_PROCESSES
from oncospec.service.search import Search
from oncospec.service.terminology import Terminology
from oncospec.service.usage import PATH as USAGE
from oncospec.service.usage import Usage
from oncospec.service.value_sets import ValueSets

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from collections.abc import Callable
    from contextlib import AbstractAsyncContextManager
    from pathlib import Path

    from terminology_semantic_index.embeddings import EmbeddingProvider

__all__ = ['SEARCH_PROCESSES', 'TIME_LIMITS', 'ServiceError', 'create_app', 'serve']

_NO_SETS: Final[frozenset[str]] = frozenset()


def _answer_failures(app: FastAPI) -> None:
    """The problems (D16) and the middleware (D17) around every route of `app`."""
    app.add_exception_handler(ProblemError, on_problem)
    app.add_exception_handler(RequestValidationError, on_invalid)
    app.add_exception_handler(HTTPException, on_routing)
    # Added innermost first: a request passes TraceContext, EncodedSlashes, PublicCORS, then InternalErrors.
    app.add_middleware(InternalErrors)
    app.add_middleware(PublicCORS, routes=app.routes)  # the app's own list, which the routes below are added to
    app.add_middleware(EncodedSlashes)
    app.add_middleware(TraceContext)


def _registry_routes(reads: Store) -> dict[str, Callable[..., object]]:
    """Every registry route (D37), by its path."""
    registry = Registry(reads)
    lists = RegistryLists(reads)
    usage = Usage(reads, lists)
    routes: dict[str, Callable[..., object]] = {
        PATH: ConceptUses(reads, lists).list_uses,
        USAGE: usage.list_usage,
        f'{USAGE}/{{id}}@{{v}}': usage.list_element_uses,
        '/registry/data-elements/{id}@{v}': registry.get_data_element,
        '/registry/data-elements/{id}/versions': registry.list_data_element_versions,
        '/registry/value-domains/{id}@{v}/permissible-values': PermissibleValues(reads).list_values,
    }
    related = RelatedElements(reads)
    routes |= {
        '/registry/data-elements/{id}@{v}/related': related.list_related,
        '/registry/data-elements/{id}@{v}/related-counts': related.count_related,
        '/registry/data-elements/{id}@{v}/related-groups': related.group_related,
    }
    routes |= {
        '/registry/contexts': lists.list_contexts,
        '/registry/workflow-statuses': lists.list_workflow_statuses,
        '/registry/registration-statuses': lists.list_registration_statuses,
        '/registry/classification-schemes': lists.list_classification_schemes,
    }
    for name in PARTS:
        parts = RegistryParts(reads, name)
        item = f'/registry/{name}/{{id}}@{{v}}'
        routes |= {item: parts.get_item, f'{item}/used-by': parts.list_uses}
    return routes


def _lifespan(
    reads: Store, searches: Search, meaning: Meaning
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """From the reader's connections to the searches and back; whatever ends it, all are closed."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        try:
            await reads.open()
            await searches.open()
            await meaning.open()
            await searches.start()
            yield
        finally:
            try:
                await searches.close()
            finally:
                try:
                    await meaning.close()
                finally:
                    await reads.close()

    return lifespan


def create_app(
    pages: Path | None = None,
    search: Path | None = None,
    *,
    search_processes: int = SEARCH_PROCESSES,
    model: EmbeddingProvider | None = None,
    without_maps: frozenset[str] = _NO_SETS,
) -> FastAPI:
    """The service as an ASGI app; its lifespan opens the reader's connection pool and checks the role. With `pages`, it
    also answers the web pages built in that folder; with `search`, it searches by the indexes in that one, as many
    searches at once as there are `search_processes`; with `model`, it also searches by meaning. The map sets named in
    `without_maps` are not served (A10); a name that is no set's is a ServiceError."""
    if unknown := sorted(without_maps - set(MAP_SETS)):
        raise ServiceError(f'{", ".join(unknown)}: no such map set; the sets are {", ".join(MAP_SETS)}')
    reads = Store()
    searches = Search(reads, search, search_processes)
    meaning = Meaning(reads, model)

    terminology = Terminology(reads)
    platform = Platform(reads, {'words': searches.holds, 'meaning': meaning.holds}, without_maps)
    mapped = Maps(reads, without_maps)
    hierarchy = Hierarchy(reads)
    lifespan = _lifespan(reads, searches, meaning)
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False, lifespan=lifespan)
    _answer_failures(app)
    concepts = '/terminology/{t}@{v}/concepts/{code}'
    value_sets = ValueSets(reads)
    lists = ClosedLists(reads)
    histories = Histories(reads)
    reading = {
        '/openapi.json': served_contract,
        '/platform/limits': platform.list_limits,
        '/platform/states': platform.list_states,
        '/semantic/search': meaning.get_concepts,
        '/terminology': terminology.list_terminologies,
        '/terminology/{t}/versions': terminology.list_versions,
        '/terminology/{t}/channels': terminology.list_channels,
        concepts: terminology.get_concept,
        '/terminology/{t}@{v}/concepts:search': searches.get_concepts,
        f'{concepts}/parents': hierarchy.get_parents,
        f'{concepts}/children': hierarchy.get_children,
        f'{concepts}/ancestors': hierarchy.get_ancestors,
        f'{concepts}/descendants': hierarchy.get_descendants,
        f'{concepts}/paths': hierarchy.get_paths,
        f'{concepts}/relationships': Relationships(reads).get_relationships,
        f'{concepts}/history': histories.get_history,
        f'{concepts}/maps': mapped.get_concept_maps,
        '/terminology/maps/{id}@{v}': mapped.get_set,
        '/terminology/maps/{id}@{v}/maps': mapped.get_maps,
        '/terminology/{t}@{v}/top-concepts': hierarchy.get_top_concepts,
        '/terminology/{t}@{v}/concepts:nearby': hierarchy.get_nearby,
        '/terminology/{t}@{v}/relationship-kinds': Kinds(reads).get_relationship_kinds,
        '/terminology/{t}@{v}/concept-statuses': lists.get_concept_statuses,
        '/terminology/{t}@{v}/semantic-types': lists.get_semantic_types,
        '/terminology/{t}@{v}/value-sets/{id}': value_sets.get_value_set,
        '/terminology/{t}@{v}/value-sets/{id}/members': value_sets.get_members,
    }
    for path, route in (reading | _registry_routes(reads)).items():
        app.add_api_route(path, route, methods=['GET', 'HEAD'])
    app.add_api_route(batch.ROUTE, batch.Batch(reads).get_concepts, methods=['POST'])
    app.add_api_route(REPLACEMENTS, histories.get_replacements, methods=['POST'])
    app.add_api_route(stored_values.ROUTE, stored_values.StoredValues(reads).resolve, methods=['POST'])
    if pages is not None:
        add_pages(app, pages)
    return app


async def _check(search: Path | None, model: EmbeddingProvider | None) -> None:
    reads = Store()
    meaning = Meaning(reads, model)
    try:
        await reads.open()
        await Search(reads, search).open()
        await meaning.open()
    finally:
        await meaning.close()
        await reads.close()


def serve(  # noqa: PLR0913 - where it listens, and each part it serves
    host: str,
    port: int,
    pages: Path | None = None,
    search: Path | None = None,
    *,
    search_processes: int = SEARCH_PROCESSES,
    model: EmbeddingProvider | None = None,
    without_maps: frozenset[str] = _NO_SETS,
) -> None:
    """Run the service with uvicorn until it is stopped. Before anything starts, the pages are read, and the reader's
    connection and the search indexes are opened and checked once, so a refusal is a ServiceError to the caller and not
    a failed startup inside uvicorn. Forwarded headers are not read (`FORWARDED_ALLOW_IPS` notwithstanding): the client
    logged is the connection's peer."""
    app = create_app(pages, search, search_processes=search_processes, model=model, without_maps=without_maps)
    asyncio.run(_check(search, model))
    uvicorn.run(app, host=host, port=port, log_config=_log_config(), proxy_headers=False)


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
