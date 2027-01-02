# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour every registry route shares (D37): its addresses, the unknown item, the current export, its table layout,
the store away, the time limit, the headers, `HEAD` and 304, cross-origin, methods, the query, the NCIt release a
request names and the contract's names. Each rule is asserted once, over the routes of B2 (#161), B4 (#162), B3
(#163), B14 (#171) and B7 (#164), through the service over the fixture export of 1 July 2026. The rules of an address
that names an item hold only for the routes that have one; B7's lists have none.

`ROUTES` is the list of them; a registry route added to the service is added here.
"""

from dataclasses import dataclass
import hashlib
import os
import re
from typing import TYPE_CHECKING
from typing import Final
import zipfile

import pytest

from oncospec import cadsr
from oncospec import service
from oncospec import store
from tests.service_support import administer
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import contract
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import load_fixture_state
from tests.service_support import load_registry_state
from tests.service_support import parts_of
from tests.service_support import sql
from tests.service_support import trace_of
from tests.service_support import with_query
from tests.store_support import CADSR_FIXTURE
from tests.store_support import FIXTURE_VERSION
from tests.store_support import REGISTRY_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.test_service_permissible_values import activate
from tests.test_service_permissible_values import load_releases
from tests.test_service_problems import BACKSTOP
from tests.test_service_problems import locked_table
from tests.test_service_registry import STATE
from tests.test_service_registry import running_service

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from fastapi.testclient import TestClient

    from tests.service_support import Reader
    from tests.store_support import Database


@dataclass(frozen=True)
class Route:
    """One registry route: its path in the contract, a real item of the fixture it answers, the catalogue's operation,
    the kind a missing item is called, the table it cannot answer without, and the operation ids of GET and HEAD."""

    name: str
    template: str
    ref: str
    operation: str
    kind: str
    table: str
    get_id: str
    head_id: str
    checked: bool = False
    """It takes `terminology=`: its answer holds NCIt references."""
    query: str = ''
    """The parameters it cannot answer without."""

    def at(self, public_id: str, version: str = '1') -> str:
        return self.template.replace('{id}', public_id).replace('{v}', version)

    @property
    def names_an_item(self) -> bool:
        return '{id}' in self.template

    @property
    def path(self) -> str:
        public_id, _, version = self.ref.partition('@')
        return self.at(public_id, version) + (f'?{self.query}' if self.query else '')

    @property
    def versioned(self) -> bool:
        return '{v}' in self.template


def _parts(plural: str, ref: str, kind: str, single: str, *, checked: bool = False) -> tuple[Route, Route]:
    """The two routes of B3 for one kind: the item and where it is used."""
    table = plural.replace('-', '_')
    item = f'/registry/{plural}/{{id}}@{{v}}'
    uses = f'{single}Uses'
    return (
        Route(kind, item, ref, 'B3', kind, table, f'get{single}', f'head{single}', checked),
        Route(f'uses of a {kind}', f'{item}/used-by', ref, 'B3', kind, table, f'list{uses}', f'head{uses}'),
    )


ELEMENT: Final = Route(
    'data element',
    '/registry/data-elements/{id}@{v}',
    '2178126@1',
    'B2',
    'data element',
    'data_elements',
    'getDataElement',
    'headDataElement',
)
ELEMENT_VERSIONS: Final = Route(
    'versions of a data element',
    '/registry/data-elements/{id}/versions',
    '2178126',
    'B2',
    'data element',
    'data_elements',
    'listDataElementVersions',
    'headDataElementVersions',
)
PERMISSIBLE_VALUES: Final = Route(
    'permissible values',
    '/registry/value-domains/{id}@{v}/permissible-values',
    '3292828@1',
    'B4',
    'value domain',
    'permissible_values',
    'listPermissibleValues',
    'headPermissibleValues',
    checked=True,
)
B3_ROUTES: Final = (
    *_parts('value-domains', '2018550@1', 'value domain', 'ValueDomain', checked=True),
    *_parts('data-element-concepts', '2178125@1', 'data element concept', 'DataElementConcept'),
    *_parts('object-classes', '7318107@1', 'object class', 'ObjectClass', checked=True),
    *_parts('properties', '7318108@1', 'property', 'Property', checked=True),
    *_parts('value-meanings', '4339094@1', 'value meaning', 'ValueMeaning', checked=True),
)
RELATED: Final = Route(
    'related data elements',
    '/registry/data-elements/{id}@{v}/related',
    '2178126@2',
    'B14',
    'data element',
    'data_elements',
    'listRelatedDataElements',
    'headRelatedDataElements',
    checked=True,
)
RELATED_COUNTS: Final = Route(
    'counts of related data elements',
    '/registry/data-elements/{id}@{v}/related-counts',
    '2178126@2',
    'B14',
    'data element',
    'data_elements',
    'countRelatedDataElements',
    'headRelatedDataElementCounts',
    checked=True,
)
RELATED_GROUPS: Final = Route(
    'groups of related data elements',
    '/registry/data-elements/{id}@{v}/related-groups',
    '2178126@2',
    'B14',
    'data element',
    'data_elements',
    'groupRelatedDataElements',
    'headRelatedDataElementGroups',
    checked=True,
)
CONCEPT_USES: Final = Route(
    'data elements that use a concept',
    '/registry/data-elements',
    '',
    'B6',
    '',
    'concept_usage',
    'listDataElementsByConcept',
    'headDataElementsByConcept',
    checked=True,
    query='concept=C12410',
)
B7_ROUTES: Final = tuple(
    Route(name, f'/registry/{plural}', '', 'B7', '', 'data_elements', f'list{single}', f'headList{single}')
    for name, plural, single in (
        ('contexts', 'contexts', 'Contexts'),
        ('workflow statuses', 'workflow-statuses', 'WorkflowStatuses'),
        ('registration statuses', 'registration-statuses', 'RegistrationStatuses'),
        ('classification schemes', 'classification-schemes', 'ClassificationSchemes'),
    )
)
ROUTES: Final = (
    ELEMENT,
    ELEMENT_VERSIONS,
    PERMISSIBLE_VALUES,
    *B3_ROUTES,
    RELATED,
    RELATED_COUNTS,
    RELATED_GROUPS,
    CONCEPT_USES,
    *B7_ROUTES,
)
USAGE_ROUTES: Final = (
    Route(
        'use of a concept',
        '/semantic/usage',
        '',
        'S4',
        '',
        'used_by',
        'listUsage',
        'headUsage',
        checked=True,
        query='concept=C900001',
    ),
    Route(
        'uses in a data element',
        '/semantic/usage/{id}@{v}',
        '2178126@1',
        'S4',
        'data element',
        'concept_usage',
        'listUsesInDataElement',
        'headUsesInDataElement',
        checked=True,
        query='concept=C900001',
    ),
)
"""The routes that answer from the export and a release together, and so have no answer without a release."""
ITEM_ROUTES: Final = tuple(route for route in ROUTES if route.names_an_item)
CHECKED_ROUTES: Final = tuple(route for route in ROUTES if route.checked)


def _named(route: Route) -> str:
    return route.name


every_route = pytest.mark.parametrize('route', ROUTES, ids=_named)
every_checked_route = pytest.mark.parametrize('route', (*CHECKED_ROUTES, *USAGE_ROUTES), ids=_named)
every_route_and_use = pytest.mark.parametrize('route', (*ROUTES, *USAGE_ROUTES), ids=_named)


@pytest.fixture
def registry(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the fixture export, loaded and current; no terminology is loaded."""
    del reader
    _ = load_registry_state(database, tmp_path)
    with running_service() as running:
        yield running


@pytest.fixture
def released(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the fixture export and two synthetic NCIt releases, 26.09d current."""
    del reader
    load_releases(database, tmp_path)
    _ = load_registry_state(database, tmp_path)
    with running_service() as running:
        yield running


# --- addresses, items, queries -------------------------------------------------------------------------------------

BAD_IDS: Final = ['0', '02178126', '12345678901', 'abc', '-1', '1.5', 'latest', 'current', '2178126%20']
BAD_VERSIONS: Final = ['latest', 'current', '12345', '1.12345', '1.', '.1', '1.2.3', 'v1', '-1', '1%20']


@pytest.mark.parametrize(
    'path',
    [
        *(route.at(public_id) for route in ITEM_ROUTES for public_id in BAD_IDS),
        *(
            route.at(route.ref.partition('@')[0], version)
            for route in ITEM_ROUTES
            if route.versioned
            for version in BAD_VERSIONS
        ),
    ],
)
def test_an_address_outside_the_forms_is_an_invalid_request(registry: TestClient, path: str) -> None:
    _ = assert_problem(registry.get(path), '/problems/invalid-request')


def _absent(route: Route) -> list[tuple[str, str]]:
    """Addresses of `route` naming what the fixture lacks, each with the item the problem names."""
    held = route.ref.partition('@')[0]
    if not route.versioned:
        return [(route.at(public_id), public_id) for public_id in ('999', '9999999999')]
    refs = [(held, '3'), (held, '1.0'), (held, '01'), (f'9{held}', '1'), ('9999999999', '9999.9999')]
    return [(route.at(*ref), '@'.join(ref)) for ref in refs]


@pytest.mark.parametrize(
    ('route', 'path', 'item'),
    [(route, path, item) for route in ITEM_ROUTES for path, item in _absent(route)],
    ids=[f'{route.name}: {item}' for route in ITEM_ROUTES for _, item in _absent(route)],
)
def test_an_item_the_export_lacks_is_an_unknown_registry_item_naming_kind_item_and_export(
    registry: TestClient, route: Route, path: str, item: str
) -> None:
    body = assert_problem(registry.get(path), '/problems/unknown-registry-item')

    assert body['state'] == STATE
    for named in (route.kind, item, REGISTRY_VERSION):
        assert named in body['detail']


def _refused_queries(route: Route) -> list[str]:
    """Queries `route` does not take. `view` is the data element's own, and `cursor` a list's."""
    queries = ['color=blue', 'color=', '=', '&', 'a=1&a=1']
    if route is not ELEMENT:
        queries.append('view=full')
    if not route.checked:
        queries.append('terminology=ncit')
        queries.append(f'terminology=ncit@{FIXTURE_VERSION}')
    else:
        queries += [
            'terminology=',
            'terminology=ncit',
            'terminology=ncit@',
            f'terminology=@{FIXTURE_VERSION}',
            f'terminology={FIXTURE_VERSION}',
            f'terminology=NCIT@{FIXTURE_VERSION}',
            f'terminology=ncit@{FIXTURE_VERSION}@x',
            f'terminology=ncit@{FIXTURE_VERSION}&terminology=ncit@{FIXTURE_VERSION}',
            f'terminology=cadsr@{REGISTRY_VERSION}',
            'terminology=cadsr@current',
        ]
    unpaged = route in {RELATED_COUNTS, RELATED_GROUPS} or route.operation == 'B7'
    if unpaged or (route.operation == 'B3' and not route.template.endswith('/used-by')):
        queries.append('cursor=AAAA')
    return queries


@pytest.mark.parametrize(
    ('route', 'query'),
    [(route, query) for route in ROUTES for query in _refused_queries(route)],
    ids=[f'{route.name}: {query}' for route in ROUTES for query in _refused_queries(route)],
)
def test_a_query_the_route_does_not_take_is_an_invalid_request(released: TestClient, route: Route, query: str) -> None:
    _ = assert_problem(released.get(with_query(route.path, query)), '/problems/invalid-request')


@every_checked_route
def test_a_release_that_is_not_loaded_is_an_unknown_state(released: TestClient, route: Route) -> None:
    body = assert_problem(released.get(with_query(route.path, 'terminology=ncit@99.99z')), '/problems/unknown-state')

    assert 'ncit@99.99z' in body['detail']


# --- refused cursors ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Listing:
    """A route that pages by cursor: an item of the fixture with more than one entry, another the export holds, how a
    cursor writes a place no list reaches, and where among its parts it holds the NCIt release (None: it has none)."""

    path: str
    other: str
    past: object
    release: int | None = None


LISTINGS: Final = {
    'permissible values': Listing(PERMISSIBLE_VALUES.path, PERMISSIBLE_VALUES.at('2018550'), 999_999, release=3),
    'uses of a value domain': Listing(
        '/registry/value-domains/2018550@1/used-by', '/registry/value-domains/3292828@1/used-by', '999999999@1'
    ),
    'related data elements': Listing(RELATED.at('2006895'), RELATED.at('2178126'), '999999999@1', release=4),
}


def _rewritten(cursor: str, place: int, held: object) -> str:
    parts = parts_of(cursor)
    parts[place] = held
    return cursor_holding(parts)


# Each way a cursor is refused: the address it is sent to, the cursor sent, and what the detail says of it.
REFUSALS: Final[dict[str, Callable[[Listing, str], tuple[str, str]]]] = {
    'no cursor at all': lambda listing, _: (f'{listing.path}?cursor=AAAA', 'not one this service issued'),
    'of another kind of list': lambda listing, cursor: (
        f'{listing.path}?cursor={_rewritten(cursor, 0, "members")}',
        'not one this service issued',
    ),
    'at a place the list lacks': lambda listing, cursor: (
        f'{listing.path}?cursor={_rewritten(cursor, -1, listing.past)}',
        'not one this service issued',
    ),
    'of another item': lambda listing, cursor: (f'{listing.other}?cursor={cursor}', ', not of '),
    'of another export': lambda listing, cursor: (
        f'{listing.path}?cursor={_rewritten(cursor, 1, "2026-06-30")}',
        'cadsr@2026-06-30',
    ),
}
RELEASE_REFUSALS: Final[dict[str, Callable[[Listing, str], tuple[str, str]]]] = {
    'with another release named': lambda listing, cursor: (
        f'{listing.path}?terminology=ncit@{SYNTHETIC_VERSION}&cursor={cursor}',
        f'not ncit@{SYNTHETIC_VERSION}',
    ),
    'of a release the store does not hold': lambda listing, cursor: (
        f'{listing.path}?cursor={_rewritten(cursor, listing.release or 0, "ncit@99.99z")}',
        'ncit@99.99z, which is no longer loaded',
    ),
}
FILTER_REFUSAL: Final[Callable[[Listing, str], tuple[str, str]]] = lambda listing, cursor: (  # noqa: E731
    f'{listing.path}?retired=include&cursor={cursor}',
    'other filters',
)
REFUSED: Final = [
    *((name, refusal) for name in LISTINGS for refusal in REFUSALS.items()),
    *(
        (name, refusal)
        for name, listing in LISTINGS.items()
        if listing.release is not None
        for refusal in RELEASE_REFUSALS.items()
    ),
    ('related data elements', ('with other filters', FILTER_REFUSAL)),
]


@pytest.mark.parametrize(
    ('name', 'refusal'),
    [(name, refusal) for name, (_, refusal) in REFUSED],
    ids=[f'{name}: {way}' for name, (way, _) in REFUSED],
)
def test_a_refused_cursor_is_an_invalid_request_that_says_why_and_names_the_export(
    released: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    refusal: Callable[[Listing, str], tuple[str, str]],
) -> None:
    for module in ('permissible_values', 'registry_parts', 'related'):
        monkeypatch.setattr(f'oncospec.service.{module}.PAGE', 1)
    listing = LISTINGS[name]
    url, why = refusal(listing, cursor_of(released, listing.path))

    body = assert_problem(released.get(url), '/problems/invalid-request')

    assert body['state'] == STATE
    assert 'cursor' in body['detail']
    assert why in body['detail']


# --- the export that is read, its layout, the store -----------------------------------------------------------------


@every_route
@pytest.mark.parametrize('loaded_as', ['nothing', 'a terminology alone', 'an export never activated'])
def test_without_a_current_export_the_route_is_an_unknown_state(
    database: Database, reader: Reader, tmp_path: Path, loaded_as: str, route: Route
) -> None:
    del reader
    if loaded_as == 'a terminology alone':
        _ = load_fixture_state(database, tmp_path)
    elif loaded_as == 'an export never activated':
        _ = load_registry_state(database, tmp_path, activate=False)

    with running_service() as client:
        body = assert_problem(client.get(route.path), '/problems/unknown-state')

    assert 'state' not in body


@every_route_and_use
@pytest.mark.parametrize('layout', [5, 6, 8], ids=['two earlier', 'the one before', 'a later one'])
def test_an_export_in_another_table_layout_is_not_implemented(
    registry: TestClient, database: Database, route: Route, layout: int
) -> None:
    """The service reads caDSR states of table layout 7."""
    sql(database, f'update oncospec.states set layout = {layout}')  # noqa: S608

    body = assert_problem(registry.get(route.path), '/problems/unreadable-layout')

    assert body['state'] == STATE


@every_checked_route
def test_a_release_in_another_table_layout_is_not_implemented(
    released: TestClient, database: Database, route: Route
) -> None:
    sql(database, "update oncospec.states set layout = 3 where kind = 'terminology'")

    _ = assert_problem(released.get(route.path), '/problems/unreadable-layout')


@every_route
def test_a_store_that_goes_away_is_unavailable(
    registry: TestClient, database: Database, reader: Reader, route: Route
) -> None:
    _ = answered(registry, route.path)
    administer(f'alter database "{database.name}" allow_connections false')
    try:
        administer(
            f"select pg_terminate_backend(pid, 5000) from pg_stat_activity where datname = '{database.name}'"  # noqa: S608
            + f" and usename = '{reader.user}'"
        )
        response = registry.get(route.path)
    finally:
        administer(f'alter database "{database.name}" allow_connections true')

    body = assert_problem(response, '/problems/store-unavailable')
    assert os.environ['PGHOST'] not in body['detail']


@every_route
def test_a_read_past_the_limit_of_its_operation_is_unavailable_with_its_state(
    registry: TestClient, database: Database, monkeypatch: pytest.MonkeyPatch, route: Route
) -> None:
    """Given a table the route reads held locked, its operation's limit half a second and every other far past the
    lock's end, then 503 naming the current export; once the lock is let go the read is answered."""
    state = database.run(lambda connection: store.resolve(connection, 'cadsr', REGISTRY_VERSION, kind='registry'))
    assert state is not None
    with locked_table(database, f'"{state.schema}".{route.table}'), monkeypatch.context() as patch:
        for operation in service.TIME_LIMITS:
            patch.setitem(service.TIME_LIMITS, operation, BACKSTOP * 6)
        patch.setitem(service.TIME_LIMITS, route.operation, 0.5)
        response = registry.get(route.path)

    body = assert_problem(response, '/problems/store-unavailable')
    assert body['state'] == STATE
    _ = answered(registry, route.path)


@pytest.mark.parametrize('operation', ['B2', 'B3', 'B4', 'B6', 'B7', 'B14', 'S4'])
def test_the_limits_list_two_seconds_for_each_registry_operation(registry: TestClient, operation: str) -> None:
    limits = answered(registry, '/platform/limits')['limits']

    assert [each for each in limits if each['operation'] == operation] == [
        {'operation': operation, 'timeLimitSeconds': 2.0}
    ]


# --- headers, methods ----------------------------------------------------------------------------------------------

READS: Final = [(route, '') for route in (*ROUTES, *USAGE_ROUTES)] + [
    (route, f'terminology=ncit@{FIXTURE_VERSION}') for route in (*CHECKED_ROUTES, *USAGE_ROUTES)
]


@pytest.mark.parametrize(
    ('route', 'query'), READS, ids=[f'{route.name}{", named" if query else ""}' for route, query in READS]
)
def test_a_read_is_tagged_asked_again_traced_and_answers_head_and_its_tag(
    released: TestClient, route: Route, query: str
) -> None:
    """Given a release current, when a route is read, then it says `Cache-Control: no-cache`, is tagged with the hash of
    its body and is traced; it names a `Content-Location` only where it chose the release itself; HEAD and a read with
    the tag answer with the same headers, the tag with 304 and no body."""
    path = with_query(route.path, query) if query else route.path
    trace_id = '4bf92f3577b34da6a3ce929d0e0e4736'

    answer = released.get(path, headers={'traceparent': f'00-{trace_id}-00f067aa0ba902b7-01'})

    assert answer.status_code == 200, answer.text
    assert re.fullmatch(r'"[0-9a-f]{64}"', answer.headers['etag'])
    assert answer.headers['etag'] == f'"{hashlib.sha256(answer.content).hexdigest()}"'
    assert answer.headers['cache-control'] == 'no-cache'
    assert ('content-location' in answer.headers) == (route.checked and not query)
    assert trace_of(answer)['trace'] == trace_id
    condition = {'If-None-Match': answer.headers['etag']}
    head = released.head(path)
    not_modified = [released.get(path, headers=condition), released.head(path, headers=condition)]
    assert [head.status_code, *(response.status_code for response in not_modified)] == [200, 304, 304]
    assert not_modified[0].content == b''
    assert head.headers['content-type'] == answer.headers['content-type']
    for response in (head, *not_modified):
        for name in ('etag', 'cache-control'):
            assert response.headers[name] == answer.headers[name]
        assert response.headers.get('content-location') == answer.headers.get('content-location')
        _ = trace_of(response)


def _load_the_fixture_of_another_day(database: Database, directory: Path) -> None:
    """The committed fixture's rows under member names of 3 July 2026, loaded and made current."""
    directory.mkdir()
    with zipfile.ZipFile(directory / 'export.zip', 'w') as archive:
        for path in CADSR_FIXTURE.glob('*.xml'):
            archive.writestr(path.name.replace('_20260701', '_20260703'), path.read_bytes())
    cadsr.build(directory / 'export.zip', directory / 'state')

    async def load(connection: object) -> None:
        await store.load(connection, directory / 'state')  # pyright: ignore[reportArgumentType]
        await store.activate(connection, 'cadsr', '2026-07-03')  # pyright: ignore[reportArgumentType]

    database.run(load)


def test_no_tag_of_one_export_validates_a_read_of_another_that_holds_the_same_items(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given the tags of every route's read, when an export of another day with the same rows is made current, then
    each is answered in full, by GET and HEAD."""
    del reader
    load_releases(database, tmp_path)
    routes = (*ROUTES, *USAGE_ROUTES)
    _ = load_registry_state(database, tmp_path)

    with running_service() as client:
        tags = {route.name: client.get(route.path).headers.get('etag') for route in routes}
        _load_the_fixture_of_another_day(database, tmp_path / 'later')
        after = {
            route.name: [
                client.request(method, route.path, headers={'If-None-Match': tags[route.name] or '"none"'}).status_code
                for method in ('GET', 'HEAD')
            ]
            for route in routes
        }

    assert None not in tags.values(), tags
    assert after == {route.name: [200, 200] for route in routes}


@every_checked_route
def test_the_old_tag_gets_the_answer_in_full_once_another_ncit_release_is_activated(
    released: TestClient, database: Database, route: Route
) -> None:
    tag = released.get(route.path).headers.get('etag', '"none"')

    activate(database, SYNTHETIC_VERSION)
    after = [released.request(method, route.path, headers={'If-None-Match': tag}) for method in ('GET', 'HEAD')]

    assert [response.status_code for response in after] == [200, 200]
    assert after[0].headers['etag'] != tag


def _origin_cases(route: Route) -> list[tuple[str, int]]:
    if not route.names_an_item:
        return [(route.path, 200), (with_query(route.path, 'color=blue'), 400)]
    return [(route.path, 200), (route.at('999'), 404), (route.at('abc'), 400)]


@pytest.mark.parametrize(('path', 'status'), [case for route in ROUTES for case in _origin_cases(route)])
@pytest.mark.parametrize('origin', [{}, {'Origin': 'https://example.org'}], ids=['no origin', 'an origin'])
def test_no_answer_of_a_registry_route_grants_cross_origin_access(
    registry: TestClient, path: str, status: int, origin: dict[str, str]
) -> None:
    response = registry.get(path, headers=origin)

    assert response.status_code == status, response.text
    if status != 200:
        assert response.json()['type'] != '/problems/unknown-route'
    assert [name for name in response.headers if name.startswith('access-control-')] == []


@every_route_and_use
@pytest.mark.parametrize('method', ['OPTIONS', 'POST', 'PUT', 'DELETE'])
def test_a_method_other_than_get_and_head_is_not_allowed_and_no_preflight_is_granted(
    registry: TestClient, route: Route, method: str
) -> None:
    preflight = {'Origin': 'https://example.org', 'Access-Control-Request-Method': 'GET'}

    response = registry.request(method, route.path, headers=preflight)

    _ = assert_problem(response, '/problems/method-not-allowed')
    assert {'GET', 'HEAD'} <= {name.strip() for name in response.headers['allow'].split(',')}
    assert [name for name in response.headers if name.startswith('access-control-')] == []


# --- the contract --------------------------------------------------------------------------------------------------


@every_route_and_use
def test_the_contract_names_the_operations_of_a_registry_route_with_a_key_that_is_switched_off(route: Route) -> None:
    """Given the contract, then each route's GET and HEAD are its operation's under their operation ids, and each takes
    no key or a `registryKey`, an API key in a header: the empty requirement is what switches it off."""
    document = contract()
    assert route.template in document['paths'], f'the contract has no path {route.template}'

    for method, operation_id in {'get': route.get_id, 'head': route.head_id}.items():
        operation = document['paths'][route.template][method]
        assert (operation['operationId'], operation['x-operation']) == (operation_id, route.operation)
        assert operation['security'] == [{}, {'registryKey': []}]
    scheme = document['components']['securitySchemes']['registryKey']
    assert (scheme['type'], scheme['in']) == ('apiKey', 'header')
