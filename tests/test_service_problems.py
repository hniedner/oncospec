# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of the service's problem answers (RFC 9457; X2): each problem type of the contract, with its status, its
fixed title, its media type, `Cache-Control: no-store` and no key outside the contract's `Problem` (`assert_problem`),
for each way to reach it.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import logging
import os
import threading
import time
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

import asyncpg
from fastapi.testclient import TestClient
import pytest

from oncospec import service
from oncospec.service import create_app
from oncospec.service import reads
from tests.service_support import PROBLEMS
from tests.service_support import Proxy
from tests.service_support import administer
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import contract
from tests.service_support import load_fixture_state
from tests.service_support import rows_read
from tests.service_support import sql
from tests.service_support import trace_of

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Generator
    from pathlib import Path

    from asyncpg.pool import PoolConnectionProxy
    from httpx2 import Response
    from starlette.types import ASGIApp
    from starlette.types import Message
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

C: Final = concept_path('C12578')
VERSIONS: Final = '/terminology/ncit/versions'
STATES: Final = '/platform/states'
LIMITS: Final = '/platform/limits'
PARENTS: Final = C + '/parents'
CHILDREN: Final = C + '/children'
ANCESTORS: Final = C + '/ancestors'
DESCENDANTS: Final = C + '/descendants'
PATHS: Final = C + '/paths'
RELATIONSHIPS: Final = C + '/relationships'
VALUE_SET: Final = '/terminology/ncit@26.09d/value-sets/C126659'
MEMBERS: Final = VALUE_SET + '/members'
"""A value set of the fixture, `P372` `Yes` with three members."""
KINDS: Final = '/terminology/ncit@26.09d/relationship-kinds'
HISTORY: Final = C + '/history'
TOP_CONCEPTS: Final = '/terminology/ncit@26.09d/top-concepts'
NEARBY: Final = '/terminology/ncit@26.09d/concepts:nearby?codes=C12578'
STATUSES: Final = '/terminology/ncit@26.09d/concept-statuses'
TYPES: Final = '/terminology/ncit@26.09d/semantic-types'
SEARCH: Final = '/terminology/ncit@26.09d/concepts:search?q=neoplasm&match=any'
SEMANTIC: Final = '/semantic/search?q=neoplasm&types=concept&mode=hybrid&terminology=ncit@26.09d'
"""A search of the fixture. A service started without `--search` answers it `search-not-built` once nothing else is
wrong with it."""
INVALID: Final = (
    {
        'a code that is not a code (X1)': concept_path('X1'),
        'a code with a leading zero': concept_path('C0123'),
        'a terminology with an at sign': '/terminology/n@x@26.09d/concepts/C12578',
        'a terminology in upper case': '/terminology/NCIT@26.09d/concepts/C12578',
        'a version that starts with a hyphen': concept_path('C12578', '-x'),
        'a view that is not listed': C + '?view=brief',
        'an empty view': C + '?view=',
        'the view twice': C + '?view=full&view=summary',
        'a query parameter the contract does not have': C + '?color=blue',
        'a query parameter on the contract document': '/openapi.json?color=blue',
    }
    | {
        f'{route} {case}': f'{bad}/{route}'
        for route in ('parents', 'children', 'ancestors', 'descendants', 'paths', 'relationships', 'history')
        for case, bad in (
            ('of a code that is not a code', concept_path('X1')),
            ('of a code with a leading zero', concept_path('C0123')),
            ('in a version that starts with a hyphen', concept_path('C12578', '-x')),
            ('in a terminology in upper case', '/terminology/NCIT@26.09d/concepts/C12578'),
        )
    }
    | {
        f'{name} {case}': path.replace(old, new)
        for name, path in (('value set', VALUE_SET), ('members', MEMBERS))
        for case, old, new in (
            ('of an id that is not a code', 'C126659', 'X1'),
            ('of an id with a leading zero', 'C126659', 'C0123'),
            ('in a version that starts with a hyphen', '26.09d', '-x'),
            ('in a terminology in upper case', 'ncit', 'NCIT'),
        )
    }
    | {
        'relationship kinds in a version that starts with a hyphen': KINDS.replace('26.09d', '-x'),
        'relationship kinds in a terminology in upper case': KINDS.replace('ncit', 'NCIT'),
        'relationship kinds with a parameter': f'{KINDS}?color=blue',
        'relationship kinds with a kind': f'{KINDS}?kind=A2',
        'relationship kinds with a cursor': f'{KINDS}?cursor=AAAA',
        'top concepts in a version that starts with a hyphen': TOP_CONCEPTS.replace('26.09d', '-x'),
        'top concepts in a terminology in upper case': TOP_CONCEPTS.replace('ncit', 'NCIT'),
        'top concepts with a parameter': f'{TOP_CONCEPTS}?color=blue',
        'nearby concepts in a version that starts with a hyphen': NEARBY.replace('26.09d', '-x'),
        'nearby concepts in a terminology in upper case': NEARBY.replace('ncit', 'NCIT'),
        'a search in a version that starts with a hyphen': SEARCH.replace('26.09d', '-x'),
        'a search in a terminology in upper case': SEARCH.replace('ncit', 'NCIT'),
    }
    | {
        f'{name} {case}': url
        for name, path in (('concept statuses', STATUSES), ('semantic types', TYPES))
        for case, url in (
            ('in a version that starts with a hyphen', path.replace('26.09d', '-x')),
            ('in a terminology in upper case', path.replace('ncit', 'NCIT')),
            ('with a parameter', f'{path}?color=blue'),
            ('with a cursor', f'{path}?cursor=AAAA'),
        )
    }
)
UNKNOWN_ROUTES: Final = {
    'the root': '/',
    'a trailing slash on a concept path': C + '/',
    'a path below the contract document': '/openapi.json/x',
    'a problem type, which is not a route': '/problems/unknown-concept',
    'the versions of an empty terminology': '/terminology//versions',
    'the channels of an empty terminology': '/terminology//channels',
    'a concept in an empty terminology': '/terminology/@26.09d/concepts/C1',
    'a concept in an empty version': '/terminology/ncit@/concepts/C1',
    'an empty code': '/terminology/ncit@26.09d/concepts/',
    'relationship kinds in an empty terminology': '/terminology/@26.09d/relationship-kinds',
    'relationship kinds in an empty version': '/terminology/ncit@/relationship-kinds',
    'top concepts in an empty terminology': '/terminology/@26.09d/top-concepts',
    'top concepts in an empty version': '/terminology/ncit@/top-concepts',
    'nearby concepts in an empty terminology': '/terminology/@26.09d/concepts:nearby?codes=C1',
    'nearby concepts in an empty version': '/terminology/ncit@/concepts:nearby?codes=C1',
    'concept statuses in an empty terminology': '/terminology/@26.09d/concept-statuses',
    'concept statuses in an empty version': '/terminology/ncit@/concept-statuses',
    'semantic types in an empty terminology': '/terminology/@26.09d/semantic-types',
    'semantic types in an empty version': '/terminology/ncit@/semantic-types',
    'a search in an empty terminology': '/terminology/@26.09d/concepts:search?q=a&match=any',
    'a search in an empty version': '/terminology/ncit@/concepts:search?q=a&match=any',
    'a map set in an empty version': '/terminology/maps/ncit-gdc@',
    'a map set without an id': '/terminology/maps/@26.09d',
    'the maps of a concept in an empty version': '/terminology/ncit@/concepts/C1/maps',
} | {
    f'{route} {case}': f'{bad}/{route}'
    for route in ('parents', 'children', 'ancestors', 'descendants', 'history')
    for case, bad in (
        ('in an empty terminology', '/terminology/@26.09d/concepts/C1'),
        ('in an empty version', '/terminology/ncit@/concepts/C1'),
        ('of an empty code', '/terminology/ncit@26.09d/concepts/'),
    )
}


@pytest.mark.parametrize('path', INVALID.values(), ids=INVALID.keys())
def test_a_request_outside_the_contract_is_an_invalid_request(client: TestClient, path: str) -> None:
    """Given a path or query the contract does not allow, when it is requested, then 400 `invalid-request`."""
    _ = assert_problem(client.get(path), '/problems/invalid-request')


@pytest.mark.parametrize('path', UNKNOWN_ROUTES.values(), ids=UNKNOWN_ROUTES.keys())
def test_a_path_that_is_no_route_is_an_unknown_route_and_is_not_redirected(client: TestClient, path: str) -> None:
    """Given a path that is no route of the contract, a trailing slash or an empty path part included, when it is
    requested, then 404 `unknown-route`, not a redirect."""
    _ = assert_problem(client.get(path), '/problems/unknown-route')


@pytest.mark.parametrize(
    ('path', 'asked'),
    [
        (concept_path('C12578', '99.99z'), 'ncit@99.99z'),
        (concept_path('C12578', '26.09d', 'nope'), 'nope@26.09d'),
        (concept_path('C12578', 'Current'), 'ncit@Current'),
        (concept_path('C12578', '99.99z') + '/parents', 'ncit@99.99z'),
        (concept_path('C12578', '99.99z') + '/children', 'ncit@99.99z'),
        (concept_path('C12578', '99.99z') + '/ancestors', 'ncit@99.99z'),
        (concept_path('C12578', '99.99z') + '/descendants', 'ncit@99.99z'),
        (concept_path('C12578', '99.99z') + '/paths', 'ncit@99.99z'),
        (concept_path('C12578', '99.99z') + '/relationships', 'ncit@99.99z'),
        (VALUE_SET.replace('26.09d', '99.99z'), 'ncit@99.99z'),
        (MEMBERS.replace('26.09d', '99.99z'), 'ncit@99.99z'),
        (KINDS.replace('26.09d', '99.99z'), 'ncit@99.99z'),
        (HISTORY.replace('26.09d', '99.99z'), 'ncit@99.99z'),
        (TOP_CONCEPTS.replace('26.09d', '99.99z'), 'ncit@99.99z'),
        (NEARBY.replace('26.09d', '99.99z'), 'ncit@99.99z'),
        (STATUSES.replace('26.09d', '99.99z'), 'ncit@99.99z'),
        (TYPES.replace('26.09d', '99.99z'), 'ncit@99.99z'),
        (SEARCH.replace('26.09d', '99.99z'), 'ncit@99.99z'),
        (SEMANTIC.replace('26.09d', '99.99z'), 'ncit@99.99z'),
        ('/terminology/maps/ncit-gdc@99.99z', 'ncit@99.99z'),
        ('/terminology/maps/ncit-gdc@99.99z/maps?source=C1', 'ncit@99.99z'),
        (concept_path('C12578', '99.99z') + '/maps', 'ncit@99.99z'),
    ],
    ids=[
        'a version never loaded',
        'a terminology never loaded',
        'Current: the alias is case-sensitive',
        'parents of a version never loaded',
        'children of a version never loaded',
        'ancestors of a version never loaded',
        'descendants of a version never loaded',
        'paths of a version never loaded',
        'relationships of a version never loaded',
        'a value set of a version never loaded',
        'members of a version never loaded',
        'relationship kinds of a version never loaded',
        'history of a version never loaded',
        'top concepts of a version never loaded',
        'nearby concepts of a version never loaded',
        'concept statuses of a version never loaded',
        'semantic types of a version never loaded',
        'a search of a version never loaded',
        'a search by meaning of a version never loaded',
        'a map set of a version never loaded',
        'its mappings of a version never loaded',
        "a concept's maps of a version never loaded",
    ],
)
def test_a_state_that_is_not_loaded_is_an_unknown_state_with_no_state_in_the_body(
    client: TestClient, path: str, asked: str
) -> None:
    """Given the fixture state loaded, when another version, another terminology or `Current` is asked for, then
    404 `unknown-state`, the body names no state (none was resolved), and the detail names the state asked for."""
    body = assert_problem(client.get(path), '/problems/unknown-state')

    assert 'state' not in body
    assert body['detail'] == f'no content state {asked} is loaded'


@pytest.mark.usefixtures('reader')
def test_current_before_any_activation_is_an_unknown_state(database: Database, tmp_path: Path) -> None:
    """Given a state loaded and never activated, when `ncit@current` is read, then 404 `unknown-state`, while the
    pinned version is answered."""
    _ = load_fixture_state(database, tmp_path, activate=False)

    with TestClient(create_app(), follow_redirects=False) as running:
        body = assert_problem(running.get(concept_path('C12578', 'current')), '/problems/unknown-state')
        assert running.get(C).status_code == 200

    assert 'state' not in body


@pytest.mark.usefixtures('reader')
def test_a_database_where_nothing_was_ever_loaded_is_an_unknown_state() -> None:
    """Given a database with no catalogue at all, when a concept is read, then 404 `unknown-state`, not an error."""
    with TestClient(create_app(), follow_redirects=False) as running:
        body = assert_problem(running.get(C), '/problems/unknown-state')

    assert 'state' not in body


@pytest.mark.parametrize(
    ('code', 'below'),
    [
        ('C999999999', ''),
        ('C999999999', '/parents'),
        ('C999999999', '/children'),
        ('C12508', '/children'),
        ('C999999999', '/ancestors'),
        ('C999999999', '/descendants'),
        ('C12508', '/descendants'),
        ('C999999999', '/paths'),
        ('C12508', '/paths'),
        ('C999999999', '/relationships'),
        ('C12508', '/relationships'),
        ('C999999999', '/history'),
        ('C12508', '/history'),
    ],
    ids=[
        'A2',
        'parents',
        'children',
        'children of a code that is only a parent',
        'ancestors',
        'descendants',
        'descendants of a code that is only a parent',
        'paths',
        'paths of a code that is only a parent',
        'relationships',
        'relationships of a code that is only a parent',
        'history',
        'history of a code that is only a parent',
    ],
)
def test_a_code_the_state_does_not_hold_is_an_unknown_concept_in_that_state(
    client: TestClient, code: str, below: str
) -> None:
    """Given a well-formed code that is not a concept of the loaded state (C12508 is named as C12578's parent all the
    same), when it or one of its lists is read, then 404 `unknown-concept`, the body names the state that
    was resolved, and its detail names the code and the state."""
    body = assert_problem(client.get(concept_path(code) + below), '/problems/unknown-concept')

    assert body['state'] == {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}
    assert code in body['detail']
    assert 'ncit@26.09d' in body['detail']


@pytest.mark.parametrize(
    'path',
    [
        '/terminology',
        VERSIONS,
        '/terminology/ncit/channels',
        C,
        PARENTS,
        CHILDREN,
        ANCESTORS,
        DESCENDANTS,
        PATHS,
        RELATIONSHIPS,
        VALUE_SET,
        MEMBERS,
        KINDS,
        HISTORY,
        STATES,
        TOP_CONCEPTS,
        NEARBY,
        STATUSES,
        TYPES,
        SEARCH,
        SEMANTIC,
    ],
    ids=[
        'terminologies',
        'versions',
        'channels',
        'A2',
        'parents',
        'children',
        'ancestors',
        'descendants',
        'paths',
        'relationships',
        'value set',
        'members',
        'relationship kinds',
        'history',
        'P1',
        'top concepts',
        'nearby concepts',
        'concept statuses',
        'semantic types',
        'search',
        'search by meaning',
    ],
)
@pytest.mark.parametrize('method', ['POST', 'PUT', 'DELETE'])
def test_a_method_the_route_does_not_offer_is_not_allowed(client: TestClient, method: str, path: str) -> None:
    """Given a terminology list, a concept read or the states route, when it is requested by POST, PUT or DELETE, then
    405 `method-not-allowed`, naming the methods the route offers, GET and HEAD, in `Allow` (RFC 9110, 15.5.6)."""
    response = client.request(method, path)

    _ = assert_problem(response, '/problems/method-not-allowed')
    allowed = {name.strip() for name in response.headers['allow'].split(',')}
    assert {'GET', 'HEAD'} <= allowed
    assert allowed.isdisjoint({'POST', 'PUT', 'DELETE'})


def test_an_unexpected_failure_is_an_internal_problem_with_no_detail(database: Database, loaded: State) -> None:
    """Given a stored row that is no concept document (no `annotations`), when it is read, then 500 `internal`, the
    body has no `detail` and no `state` (an internal problem says nothing beyond its type), and the next request is
    still answered."""
    sql(database, f'''insert into "{loaded.schema}".concepts (document) values ('{{"code": "C1"}}')''')  # noqa: S608

    with TestClient(create_app(), raise_server_exceptions=False, follow_redirects=False) as running:
        body = assert_problem(running.get(concept_path('C1')), '/problems/internal')
        assert running.get(C).status_code == 200

    assert set(body) == {'type', 'title', 'status'}


def test_an_unexpected_failure_keeps_the_trace_and_the_origin_grant_and_is_logged_once_with_its_trace(
    database: Database, loaded: State, caplog: pytest.LogCaptureFixture
) -> None:
    """Given a stored row that is no concept document, when it is read under `/terminology/` with an `Origin` and a
    valid `traceparent`, then the 500 `internal` is answered inside the app (the exception does not escape it, as the
    default test client would re-raise it), carries the trace-id and `Access-Control-Allow-Origin: *`, and the service
    logs one ERROR record on `oncospec.service` with the KeyError as `exc_info` and the trace-id in its message."""
    sql(database, f'''insert into "{loaded.schema}".concepts (document) values ('{{"code": "C1"}}')''')  # noqa: S608
    trace_id = '4bf92f3577b34da6a3ce929d0e0e4736'
    headers = {'Origin': 'https://example.org', 'traceparent': f'00-{trace_id}-00f067aa0ba902b7-01'}

    with (
        TestClient(create_app(), follow_redirects=False) as running,
        caplog.at_level(logging.ERROR, 'oncospec.service'),
    ):
        response = running.get(concept_path('C1'), headers=headers)

    _ = assert_problem(response, '/problems/internal')
    assert trace_of(response)['trace'] == trace_id
    assert response.headers.get('access-control-allow-origin') == '*'
    [record] = [item for item in caplog.records if item.name == 'oncospec.service' and item.levelno == logging.ERROR]
    assert record.exc_info is not None
    assert record.exc_info[0] is KeyError
    assert trace_id in record.getMessage()
    assert record.getMessage().startswith('internal error (')


@pytest.mark.parametrize(
    'path',
    [
        C,
        PARENTS,
        CHILDREN,
        ANCESTORS,
        DESCENDANTS,
        PATHS,
        RELATIONSHIPS,
        VALUE_SET,
        MEMBERS,
        KINDS,
        HISTORY,
        TOP_CONCEPTS,
        NEARBY,
        STATUSES,
        TYPES,
        SEMANTIC,
    ],
    ids=[
        'A2',
        'parents',
        'children',
        'ancestors',
        'descendants',
        'paths',
        'relationships',
        'value set',
        'members',
        'relationship kinds',
        'history',
        'top concepts',
        'nearby concepts',
        'concept statuses',
        'semantic types',
        'search by meaning',
    ],
)
@pytest.mark.parametrize('layout', [2, 5])
def test_a_state_in_a_layout_the_service_cannot_read_is_not_implemented(
    database: Database, loaded: State, path: str, layout: int
) -> None:
    """Given a catalogue row whose layout is 2, or 5 as loaded before the mappings (the service reads layout 6),
    when it is read, then 501 `unreadable-layout`, and the body names the state and both layouts."""
    sql(database, f'update oncospec.states set layout = {layout}')  # noqa: S608

    with TestClient(create_app(), follow_redirects=False) as running:
        body = assert_problem(running.get(path), '/problems/unreadable-layout')

    assert body['state']['terminology'] == loaded.source
    assert body['state']['version'] == loaded.version
    assert body['detail'] == f'ncit@26.09d has table layout {layout}; this service reads 6'


@pytest.mark.parametrize(
    'path',
    [
        C,
        VERSIONS,
        STATES,
        PARENTS,
        CHILDREN,
        ANCESTORS,
        DESCENDANTS,
        PATHS,
        RELATIONSHIPS,
        VALUE_SET,
        MEMBERS,
        KINDS,
        HISTORY,
        TOP_CONCEPTS,
        NEARBY,
        STATUSES,
        TYPES,
    ],
    ids=[
        'A2',
        'A1',
        'P1',
        'parents',
        'children',
        'ancestors',
        'descendants',
        'paths',
        'relationships',
        'value set',
        'members',
        'relationship kinds',
        'history',
        'top concepts',
        'nearby concepts',
        'concept statuses',
        'semantic types',
    ],
)
def test_a_store_that_goes_away_is_an_unavailable_problem_that_names_nothing_of_it(
    database: Database, reader: Reader, client: TestClient, path: str
) -> None:
    """Given a running service that has answered, when the database refuses connections and its sessions are ended,
    then 503 `store-unavailable`, and the detail names no host, port, user, SQL or exception class."""
    assert client.get(path).status_code == 200
    administer(f'alter database "{database.name}" allow_connections false')
    try:
        administer(
            f"select pg_terminate_backend(pid, 5000) from pg_stat_activity where datname = '{database.name}'"  # noqa: S608
            + f" and usename = '{reader.user}'"
        )
        response = client.get(path)
    finally:
        administer(f'alter database "{database.name}" allow_connections true')

    body = assert_problem(response, '/problems/store-unavailable')
    detail = body.get('detail', '')
    assert detail == 'the content store cannot be reached; try again later'
    for leak in (reader.user, os.environ['PGHOST'], os.environ['PGPORT'], 'select', 'asyncpg', 'Error', 'Exception'):
        assert leak not in detail


@pytest.mark.usefixtures('loaded', 'reader')
def test_a_connection_lost_between_two_statements_of_a_read_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Given a read that has made one statement, when the server ends the read's session before the next one (the
    client then refuses it with an error of its own, not the server's), then 503 `store-unavailable` with
    `Retry-After`, logged, and the next request is answered."""
    dated = reads.release_date
    ended: list[int] = []

    async def cut_first(connection: PoolConnectionProxy, state: State) -> str | None:
        if not ended:
            gone = asyncio.Event()
            connection.add_termination_listener(lambda _: gone.set())
            ended.append(connection.get_server_pid())
            await asyncio.to_thread(administer, f'select pg_terminate_backend({ended[0]}, 5000)')
            _ = await asyncio.wait_for(gone.wait(), 5)
        return await dated(connection, state)

    monkeypatch.setattr(reads, 'release_date', cut_first)
    with TestClient(create_app(), raise_server_exceptions=False, follow_redirects=False) as running:
        with caplog.at_level(logging.WARNING, logger='oncospec.service'):
            response = running.get(VERSIONS)
        following = running.get(VERSIONS)

    body = assert_problem(response, '/problems/store-unavailable')
    assert body.get('detail') == 'the content store cannot be reached; try again later'
    assert response.headers['Retry-After'] == reads.RETRY_AFTER
    [line] = [record.getMessage() for record in caplog.records if record.name == 'oncospec.service']
    assert 'InterfaceError: ' in line
    assert following.status_code == 200


@pytest.mark.usefixtures('loaded', 'reader')
def test_a_client_error_on_an_open_connection_is_an_internal_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    """Given a read that asks the store wrongly (one argument too many, which the client refuses and the connection
    stays open), when it is read, then 500 `internal`, not 503 `store-unavailable`, with no detail."""

    async def misuse(connection: PoolConnectionProxy, _state: State) -> str | None:
        return cast('str | None', await connection.fetchval('select $1::text', 'a', 'b'))

    monkeypatch.setattr(reads, 'release_date', misuse)
    with TestClient(create_app(), raise_server_exceptions=False, follow_redirects=False) as running:
        body = assert_problem(running.get(VERSIONS), '/problems/internal')

    assert 'detail' not in body


def test_the_contract_lists_exactly_the_problem_types_the_service_answers_with() -> None:
    """Given the contract's `ProblemType` enum, then it is the closed list these tests exercise: a type added to one
    and not the other fails here."""
    assert sorted(contract()['components']['schemas']['ProblemType']['enum']) == sorted(PROBLEMS)


@pytest.mark.parametrize(('path', 'table'), [(C, 'concepts'), (VERSIONS, 'release')], ids=['A2', 'A1'])
def test_a_store_error_that_is_not_unavailability_is_an_internal_problem(
    database: Database, loaded: State, path: str, table: str
) -> None:
    """Given a loaded state with a table the read needs gone (the store answers, with an error that is not about
    reaching it), when it is read, then 500 `internal`, not 503 `store-unavailable`, with no detail."""
    sql(database, f'drop table "{loaded.schema}".{table}')
    with TestClient(create_app(), raise_server_exceptions=False, follow_redirects=False) as running:
        body = assert_problem(running.get(path), '/problems/internal')
    assert 'detail' not in body


@pytest.mark.parametrize(('path', 'parameter'), [(concept_path('X1'), 'code'), (C + '?view=brief', 'view')])
def test_an_invalid_request_names_the_parameter_it_breaks(client: TestClient, path: str, parameter: str) -> None:
    """Given a malformed code or a view the contract does not list, when it is requested, then the `invalid-request`
    problem's detail names that parameter."""
    body = assert_problem(client.get(path), '/problems/invalid-request')

    assert parameter in body['detail']


def test_an_invalid_request_that_breaks_two_parameters_names_each_in_turn(client: TestClient) -> None:
    """Given a malformed code and a view the contract does not list in one request, when it is requested, then the
    `invalid-request` detail has one part per broken parameter, separated by `; `, each starting with where the
    parameter is and its name (the validator's own wording follows and is not asserted)."""
    body = assert_problem(client.get(concept_path('X1') + '?view=brief'), '/problems/invalid-request')

    parts = body['detail'].split('; ')
    assert [part.split(': ', 1)[0] for part in parts] == ['path code', 'query view']


@pytest.mark.parametrize(
    ('path', 'takes'),
    [
        (C + '?color=blue', 'only view, each at most once'),
        (C + '?view=full&view=summary', 'only view, each at most once'),
        (LIMITS + '?color=blue', 'no parameters'),
        (C + '?&', 'only view, each at most once'),
        (C + '?view=full&', 'only view, each at most once'),
        (C + '?&view=full', 'only view, each at most once'),
        (C + '?view=full&&', 'only view, each at most once'),
        (LIMITS + '?&&', 'no parameters'),
        (KINDS + '?kind=A2', 'no parameters'),
    ],
    ids=[
        'unknown',
        'repeated',
        'a route that takes none',
        'an empty part alone',
        'an empty part after',
        'an empty part before',
        'two empty parts',
        'empty parts on a route that takes none',
        'relationship kinds take none',
    ],
)
def test_a_query_outside_the_contract_is_refused_naming_what_the_query_takes(
    client: TestClient, path: str, takes: str
) -> None:
    """Given a query parameter the contract does not have, `view` twice, an empty part of the query (one URL more for
    the same answer), or any parameter on a route that takes none, when it is requested, then the `invalid-request`
    problem's detail says what the query takes."""
    body = assert_problem(client.get(path), '/problems/invalid-request')

    assert body['detail'] == f'the query takes {takes}'


def test_a_store_out_of_connections_is_unavailable(
    database: Database, reader: Reader, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Given a running service that has answered, when its role may open no more connections and its sessions are
    ended (the pool must reconnect and is refused, SQLSTATE 53300), then 503 `store-unavailable`, and the service logs
    a warning naming the cause and the request's trace-id (the request carried a valid `traceparent`)."""
    assert client.get(C).status_code == 200
    administer(f'alter role "{reader.user}" connection limit 0')
    administer(
        f"select pg_terminate_backend(pid, 5000) from pg_stat_activity where datname = '{database.name}'"  # noqa: S608
        + f" and usename = '{reader.user}'"
    )

    trace_id = '4bf92f3577b34da6a3ce929d0e0e4736'

    with caplog.at_level(logging.WARNING, logger='oncospec.service'):
        response = client.get(C, headers={'traceparent': f'00-{trace_id}-00f067aa0ba902b7-01'})

    _ = assert_problem(response, '/problems/store-unavailable')
    [line] = [record.getMessage() for record in caplog.records if record.name == 'oncospec.service']
    assert 'TooManyConnectionsError: ' in line
    assert 'too many connections' in line
    assert trace_id in line


@pytest.mark.usefixtures('loaded', 'reader')
def test_a_server_that_goes_away_is_unavailable_for_the_open_connection_and_the_next(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Given a service that reaches PostgreSQL through a forwarder and has answered, when the forwarder cuts every
    connection and refuses new ones (the server is gone), then the next two requests, one on the cut connection and
    one that must connect anew, are each 503 `store-unavailable`, and each is logged as a warning."""
    proxy = Proxy(os.environ.get('PGHOST', 'localhost'), int(os.environ.get('PGPORT', '5432')))
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv('PGHOST', '127.0.0.1')
            patch.setenv('PGPORT', str(proxy.port))
            with TestClient(create_app(), follow_redirects=False) as running:
                assert running.get(C).status_code == 200
                proxy.close()
                with caplog.at_level(logging.WARNING, logger='oncospec.service'):
                    answers = [running.get(C), running.get(C)]
    finally:
        proxy.close()

    for response in answers:
        _ = assert_problem(response, '/problems/store-unavailable')
    assert caplog.text.count('the store cannot be reached') == 2


@pytest.mark.parametrize(
    'sqlstate', ['08006', '57P01'], ids=['class 08, connection failure', 'class 57, administrator shutdown']
)
def test_a_server_error_that_says_the_store_cannot_be_reached_is_unavailable(
    database: Database, loaded: State, reader: Reader, sqlstate: str
) -> None:
    """Given a server that answers the read of a concept with an error of SQLSTATE class 08 (the connection) or 57
    (shutting down), raised here by a view that stands in for the state's `concepts` table, when the concept is read,
    then 503 `store-unavailable`, not 500."""
    schema = f'"{loaded.schema}"'
    sql(database, f'alter table {schema}.concepts rename to concepts_kept')
    sql(
        database,
        f'create function {schema}.refuse() returns boolean language plpgsql'
        + f" as $$ begin raise exception using errcode = '{sqlstate}'; end $$",
    )
    sql(database, f'create view {schema}.concepts as select * from {schema}.concepts_kept where {schema}.refuse()')  # noqa: S608
    sql(database, f'grant select on {schema}.concepts to "{reader.user}"')

    with TestClient(create_app(), raise_server_exceptions=False, follow_redirects=False) as running:
        _ = assert_problem(running.get(C), '/problems/store-unavailable')


BACKSTOP: Final = 10.0
"""Seconds after which a held lock is let go whatever the test did: only so a broken time limit ends in a wrong
status and not in a hung run."""


def lock_waiters(database: Database, reader: Reader) -> int:
    """How many of the reader's sessions wait on a lock now."""
    statement = "select count(*) from pg_stat_activity where usename = $1 and wait_event_type = 'Lock'"
    return database.run(lambda connection: connection.fetchval(statement, reader.user))


def wait_for_lock_waiters(database: Database, reader: Reader, count: int) -> bool:
    """Whether `count` of the reader's sessions wait on a lock within 15 seconds."""
    deadline = time.monotonic() + 15
    while lock_waiters(database, reader) < count and time.monotonic() < deadline:
        time.sleep(0.02)
    return lock_waiters(database, reader) == count


@contextmanager
def locked_table(database: Database, table: str) -> Generator[Callable[[], None]]:
    """A second connection (admin) holds `access exclusive` on `table` (schema-qualified, quoted) in an open
    transaction. Yields the function that ends that transaction; it is also ended after `BACKSTOP` seconds and when
    the block leaves."""
    locked = threading.Event()
    released = threading.Event()

    async def hold() -> None:
        connection = await asyncpg.connect(database=database.name)
        try:
            transaction = connection.transaction()
            await transaction.start()
            _ = await connection.execute(f'lock table {table} in access exclusive mode')
            locked.set()
            _ = await asyncio.to_thread(released.wait, BACKSTOP)
            await transaction.rollback()
        finally:
            await connection.close()

    thread = threading.Thread(target=lambda: asyncio.run(hold()))
    thread.start()
    try:
        assert locked.wait(15), 'the lock was not taken'
        yield released.set
    finally:
        released.set()
        thread.join()


@contextmanager
def locked_concepts(database: Database, state: State) -> Generator[Callable[[], None]]:
    """`locked_table` on the state's `concepts` table."""
    with locked_table(database, f'"{state.schema}".concepts') as release:
        yield release


@pytest.mark.parametrize(
    ('operation', 'path'),
    [
        ('A2', C),
        ('A4', PARENTS),
        ('A4', CHILDREN),
        ('A4', ANCESTORS),
        ('A4', DESCENDANTS),
        ('A4', PATHS),
        ('A5', RELATIONSHIPS),
        ('A9', VALUE_SET),
        ('A9', MEMBERS),
        ('A6', KINDS),
        ('A7', HISTORY),
        ('A17', TOP_CONCEPTS),
        ('A18', NEARBY),
        ('A16', STATUSES),
        ('A16', TYPES),
    ],
    ids=[
        'A2',
        'parents',
        'children',
        'ancestors',
        'descendants',
        'paths',
        'relationships',
        'value set',
        'members',
        'relationship kinds',
        'history',
        'top concepts',
        'nearby concepts',
        'concept statuses',
        'semantic types',
    ],
)
def test_a_read_that_outlasts_the_time_limit_is_unavailable_with_its_state_and_the_next_is_answered(  # noqa: PLR0913, PLR0917 - fixtures and the case
    database: Database,
    loaded: State,
    reader: Reader,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    path: str,
) -> None:
    """Given a state whose `concepts` table (for A6 `kinds`, for A7 `history`, for A16 `release`, for A17 `parents`)
    another session holds locked, when it is read with the limit lowered to half a second, then 503
    `store-unavailable` naming the loaded state, and while the lock is still held no session of the reader waits on it
    (the query was cancelled on the server, not left behind); once the lock is let go, the next read on the same
    client, under the limit it had, is 200."""
    table = {'A6': 'kinds', 'A7': 'history', 'A16': 'release', 'A17': 'parents'}.get(operation, 'concepts')
    with locked_table(database, f'"{loaded.schema}".{table}') as release:
        with monkeypatch.context() as patch:
            patch.setitem(service.TIME_LIMITS, operation, 0.5)
            response = client.get(path)
        left_waiting = lock_waiters(database, reader)
        release()

        assert left_waiting == 0

        body = assert_problem(response, '/problems/store-unavailable')
        assert body['state']['version'] == loaded.version
    assert client.get(path).status_code == 200


def test_a_read_past_the_limit_is_logged_as_late_naming_the_limit(
    database: Database,
    loaded: State,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Given a locked `concepts` table and the limit lowered to half a second, when a concept is read with a
    `traceparent`, then the problem's detail says the store did not answer in time, and the service's one warning
    says it did not answer within the limit, names the limit and the trace, and not that it cannot be reached."""
    trace_id = '4bf92f3577b34da6a3ce929d0e0e4736'
    with locked_concepts(database, loaded), monkeypatch.context() as patch:
        patch.setitem(service.TIME_LIMITS, 'A2', 0.5)
        with caplog.at_level(logging.WARNING, logger='oncospec.service'):
            response = client.get(C, headers={'traceparent': f'00-{trace_id}-00f067aa0ba902b7-01'})

    body = assert_problem(response, '/problems/store-unavailable')
    assert body['detail'] == 'the content store did not answer in time; try again later'
    [line] = [record.getMessage() for record in caplog.records if record.name == 'oncospec.service']
    assert 'did not answer within 0.5 s' in line
    assert trace_id in line
    assert 'cannot be reached' not in line


@pytest.mark.usefixtures('loaded', 'reader')
def test_a_server_that_stops_answering_is_unavailable_within_the_limit_and_does_not_hang(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Given a service whose limit is half a second, reaching PostgreSQL through a forwarder, that has answered, when
    the forwarder stalls (connections stay open, new ones are accepted, nothing is forwarded: a server that stops
    answering), then the next read is answered 503 `store-unavailable` instead of waiting on the cancellation of its
    query; `BACKSTOP` seconds bound the wait for the answer."""
    monkeypatch.setitem(service.TIME_LIMITS, 'A2', 0.5)
    proxy = Proxy(os.environ.get('PGHOST', 'localhost'), int(os.environ.get('PGPORT', '5432')))
    answers: list[Response] = []
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv('PGHOST', '127.0.0.1')
            patch.setenv('PGPORT', str(proxy.port))
            with TestClient(create_app(), follow_redirects=False) as running:
                assert running.get(C).status_code == 200
                proxy.stall()
                reading = threading.Thread(target=lambda: answers.append(running.get(C)))
                reading.start()
                reading.join(BACKSTOP)
                answered = not reading.is_alive()
                proxy.close()  # ends a read that hung, so the test can finish either way
                reading.join()
    finally:
        proxy.close()

    assert answered, f'the read was not answered within {BACKSTOP} s'
    _ = assert_problem(answers[0], '/problems/store-unavailable')


def test_waiting_for_a_pooled_connection_counts_against_the_limit(
    database: Database, loaded: State, reader: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a locked `concepts` table and ten reads under a five-second limit that hold every connection of the pool
    (asyncpg's ten, counted as ten of the reader's sessions waiting on the lock), when an eleventh read is made under
    half a second, then it is 503 `store-unavailable` while the ten still wait: the one deadline covers waiting for a
    connection, not only the query. Once the lock is let go, the ten are 200."""
    monkeypatch.setitem(service.TIME_LIMITS, 'A2', 5.0)
    with (
        TestClient(create_app(), follow_redirects=False) as running,
        locked_concepts(database, loaded) as release,
        ThreadPoolExecutor(10) as pool,
    ):
        waiting = [pool.submit(running.get, C) for _ in range(10)]
        assert wait_for_lock_waiters(database, reader, 10)
        monkeypatch.setitem(service.TIME_LIMITS, 'A2', 0.5)
        eleventh = running.get(C)
        still_waiting = sum(not future.done() for future in waiting)
        release()
        statuses = [future.result().status_code for future in waiting]

    _ = assert_problem(eleventh, '/problems/store-unavailable')
    assert still_waiting == 10
    assert statuses == [200] * 10


READS: Final = {
    'A1 terminologies': ('A1', '/terminology'),
    'A1 versions': ('A1', '/terminology/ncit/versions'),
    'A2': ('A2', C),
    'P1': ('P1', STATES),
    'A4 parents': ('A4', PARENTS),
    'A4 children': ('A4', CHILDREN),
    'A4 ancestors': ('A4', ANCESTORS),
    'A4 descendants': ('A4', DESCENDANTS),
    'A4 paths': ('A4', PATHS),
    'A5': ('A5', RELATIONSHIPS),
    'A9 value set': ('A9', VALUE_SET),
    'A9 members': ('A9', MEMBERS),
    'A6': ('A6', KINDS),
    'A7': ('A7', HISTORY),
    'A17': ('A17', TOP_CONCEPTS),
    'A18': ('A18', NEARBY),
    'A16 statuses': ('A16', STATUSES),
    'A16 types': ('A16', TYPES),
    'S1': ('S1', SEMANTIC),
}
"""The reads that ask the store, each with its operation id."""


@pytest.mark.parametrize('read', READS.values(), ids=READS.keys())
def test_a_read_is_held_to_its_own_operations_limit(
    database: Database,
    loaded: State,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    read: tuple[str, str],
) -> None:
    """Given the catalogue's table (for A2, A4, A5, A9 and A18 the state's `concepts` table, for A6 its `kinds`, for A7
    its `history`, for A16 and S1 its `release`, for A17 its `parents`) held locked, every limit but this
    operation's set far past the lock's end and this operation's to half a second, when the operation is read, then 503
    `store-unavailable` and the warning names half a second: the read runs under its own limit, not another's (under
    another's it would wait for the lock to end and be 200)."""
    operation, path = read
    concepts = f'"{loaded.schema}".concepts'
    tables = {
        'A1': 'oncospec.states',
        'A2': concepts,
        'A4': concepts,
        'A5': concepts,
        'A9': concepts,
        'A6': f'"{loaded.schema}".kinds',
        'A7': f'"{loaded.schema}".history',
        'A16': f'"{loaded.schema}".release',
        'A17': f'"{loaded.schema}".parents',
        'A18': concepts,
        'P1': 'oncospec.states',
        'S1': f'"{loaded.schema}".release',
    }
    for other in service.TIME_LIMITS:
        monkeypatch.setitem(service.TIME_LIMITS, other, BACKSTOP * 6)
    monkeypatch.setitem(service.TIME_LIMITS, operation, 0.5)
    with (
        TestClient(create_app(), follow_redirects=False) as running,
        locked_table(database, tables[operation]),
        caplog.at_level(logging.WARNING, logger='oncospec.service'),
    ):
        response = running.get(path)

    _ = assert_problem(response, '/problems/store-unavailable')
    assert 'did not answer within 0.5 s' in caplog.text


@pytest.mark.usefixtures('loaded')
def test_the_limits_are_answered_while_the_catalogue_is_locked(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given every limit but P5's far past the lock's end, P5's half a second, and the catalogue held locked, when the
    limits are read, then 200 with the list: P5 asks nothing of the store, so its own limit is met by construction
    (a read of the catalogue would be past it)."""
    for operation in service.TIME_LIMITS:
        monkeypatch.setitem(service.TIME_LIMITS, operation, BACKSTOP * 6)
    monkeypatch.setitem(service.TIME_LIMITS, 'P5', 0.5)
    with TestClient(create_app(), follow_redirects=False) as running, locked_table(database, 'oncospec.states'):
        response = running.get(LIMITS)

    assert response.status_code == 200
    assert response.json()['limits']


# --- encoded slashes, long path parts, Retry-After (#85) ---


class RawPaths:
    """The app, keeping the raw path of every request that reaches it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: Final = app
        self.seen: Final[list[bytes]] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] == 'http':
            self.seen.append(cast('bytes', scope['raw_path']))
        await self.app(scope, receive, send)


ENCODED_SLASH: Final = {
    'between every part': '/terminology%2Fncit%40current%2Fconcepts%2FC12578',
    'before a list': f'{C}%2Fparents',
    'in lower case': f'{C}%2fparents',
    'before the concept': '/terminology/ncit@26.09d/concepts%2FC12578',
    'before the terminology': '/terminology%2Fncit/versions',
    'on a platform route': '/platform%2Fstates',
}


@pytest.mark.parametrize('path', ENCODED_SLASH.values(), ids=ENCODED_SLASH.keys())
def test_a_path_holding_an_encoded_slash_is_an_unknown_route(loaded: State, path: str) -> None:
    """Given a path that holds `%2F` or `%2f`, when it is requested, then 404 `unknown-route`: an encoded slash never
    stands for a separator of the path."""
    del loaded
    app = RawPaths(create_app())

    with TestClient(app, follow_redirects=False) as running:
        response = running.get(path)

    assert app.seen == [path.encode()]
    _ = assert_problem(response, '/problems/unknown-route')


def test_an_encoded_at_sign_is_read_as_the_at_sign(loaded: State) -> None:
    """Given a concept path whose `@` is written `%40`, when it is requested, then it is answered as the plain one."""
    del loaded
    path = '/terminology/ncit%4026.09d/concepts/C12578'
    app = RawPaths(create_app())

    with TestClient(app, follow_redirects=False) as running:
        response = running.get(path)
        plain = running.get(C)

    assert app.seen[0] == path.encode()
    assert (response.status_code, response.json()) == (200, plain.json())


TERMINOLOGY_PARTS: Final = {'{t}': 'ncit', '{v}': '26.09d', '{code}': 'C12578', '{id}': 'C12578'}
REGISTRY_PARTS: Final = {'{id}': '2178126', '{v}': '1'}
_MAPS: Final = '/terminology/maps/'
"""Where `{id}` is a map set's, not a value set's."""
PARTS: Final = {
    'terminology': ('/terminology', TERMINOLOGY_PARTS, '{t}', '', 'n'),
    'version': ('/terminology', TERMINOLOGY_PARTS, '{v}', '', '2'),
    'code': ('/terminology', TERMINOLOGY_PARTS, '{code}', 'C', '1'),
    'valueSet': ('/terminology', TERMINOLOGY_PARTS, '{id}', 'C', '1'),
    'mapSet': (_MAPS, TERMINOLOGY_PARTS, '{id}', '', 'n'),
    'itemId': ('/registry', REGISTRY_PARTS, '{id}', '', '1'),
    'itemVersion': ('/registry', REGISTRY_PARTS, '{v}', '1111.', '1'),
}
"""Each path parameter of the contract: the paths it stands in and short values of their parts, its place in them, and
the start and the repeated character of a value of its form."""


def _of_length(parameter: str, length: int) -> str:
    *_, start, character = PARTS[parameter]
    return start + character * (length - len(start))


def _bound(parameter: str) -> int:
    schema = contract()['components']['parameters'][parameter]['schema']
    assert 'maxLength' in schema, f'the contract states no maxLength for {parameter}'
    return schema['maxLength']


def _paths_with(parameter: str, value: str) -> list[str]:
    """Every path of the contract that has `parameter`, with `value` there and short values elsewhere."""
    root, short, place, *_ = PARTS[parameter]
    paths = [path for path in contract()['paths'] if path.startswith(root) and place in path]
    if parameter == 'valueSet':
        paths = [path for path in paths if not path.startswith(_MAPS)]
    assert paths
    filled: list[str] = []
    for path in paths:
        parts = short | ({'{id}': 'ncit-gdc'} if path.startswith(_MAPS) else {}) | {place: value}
        for name, text in parts.items():
            path = path.replace(name, text)  # noqa: PLW2901 - one part after the other
        filled.append(path)
    return filled


def _asked(client: TestClient, path: str) -> Response:
    """`path` asked by its operation: POST with one key on the routes that read by POST, GET with a text on the search,
    with a source on a set's mappings, GET on the others, A18 with one code."""
    if path.endswith((':batchGet', ':replacements')):
        return client.post(path, json={'codes': ['C12578']})
    if path.endswith(':nearby'):
        return client.get(path, params={'codes': 'C12578'})
    if path.endswith(':search'):
        return client.get(path, params={'q': 'neoplasm', 'match': 'any'})
    if path.startswith('/terminology/maps/') and path.endswith('/maps'):
        return client.get(path, params={'source': 'C12578'})
    return client.get(path)


@pytest.mark.parametrize('parameter', PARTS)
def test_a_path_part_past_the_contracts_length_is_refused_unread_and_unquoted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, parameter: str
) -> None:
    """Given a path part one character longer than the contract allows, on every contract path that
    holds it, then 400 `invalid-request` by its form: no query reaches the store and the problem does not quote it."""
    long = _of_length(parameter, _bound(parameter) + 1)
    handed = rows_read(monkeypatch)

    for path in _paths_with(parameter, long):
        body = assert_problem(_asked(client, path), '/problems/invalid-request')

        assert long not in body['detail'], path
    assert handed == []


@pytest.mark.parametrize('parameter', PARTS)
def test_a_path_part_of_exactly_the_contracts_length_is_looked_up(client: TestClient, parameter: str) -> None:
    """Given a path part as long as the contract allows, which names nothing loaded, then it is
    looked up and answered 404, not refused."""
    value = _of_length(parameter, _bound(parameter))

    for path in _paths_with(parameter, value):
        assert _asked(client, path).status_code == 404, path


def _assert_retry_after(response: Response) -> None:
    _ = assert_problem(response, '/problems/store-unavailable')
    value = response.headers.get('retry-after', '')
    assert value.isdigit(), f'Retry-After is {value!r}'
    assert int(value) > 0


@pytest.mark.parametrize(
    'path',
    [C, VERSIONS, PARENTS, PATHS, RELATIONSHIPS, KINDS, HISTORY, STATES, TOP_CONCEPTS, NEARBY, TYPES, SEMANTIC],
    ids=[
        'A2',
        'versions',
        'parents',
        'paths',
        'relationships',
        'relationship kinds',
        'history',
        'P1',
        'top concepts',
        'nearby concepts',
        'semantic types',
        'search by meaning',
    ],
)
def test_a_store_that_cannot_be_reached_is_answered_with_when_to_retry(
    database: Database, loaded: State, reader: Reader, path: str
) -> None:
    """Given a server that is gone, when a route reads the store, then the 503 carries `Retry-After`, a positive whole
    number of seconds."""
    del database, loaded, reader
    proxy = Proxy(os.environ.get('PGHOST', 'localhost'), int(os.environ.get('PGPORT', '5432')))
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv('PGHOST', '127.0.0.1')
            patch.setenv('PGPORT', str(proxy.port))
            with TestClient(create_app(), follow_redirects=False) as running:
                proxy.close()
                response = running.get(path)
    finally:
        proxy.close()

    _assert_retry_after(response)


def test_a_read_past_its_time_limit_is_answered_with_when_to_retry(
    database: Database, loaded: State, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a store that does not answer within the read's limit, then the 503 carries `Retry-After`."""
    monkeypatch.setitem(service.TIME_LIMITS, 'A2', 0.5)

    with locked_concepts(database, loaded):
        response = client.get(C)

    _assert_retry_after(response)


def test_a_problem_that_waiting_cannot_mend_names_no_time_to_retry(client: TestClient) -> None:
    """Given an unknown concept and an invalid request, then neither carries `Retry-After`."""
    for path in (concept_path('C99999'), concept_path('X1')):
        assert 'retry-after' not in client.get(path).headers


def test_the_contract_states_the_deepest_max_depth_the_service_reads() -> None:
    """Contract: `maxDepth`'s maximum is the largest value the service accepts (20 decimal digits), so a client reading
    the contract never sends a depth the service refuses by form."""
    schema = contract()['components']['parameters']['maxDepth']['schema']

    assert schema.get('maximum') == int('9' * 20)
    assert schema['minimum'] == 1


def test_a_request_without_its_raw_path_is_an_unknown_route() -> None:
    """Given an ASGI request whose server gives no `raw_path` (the field is optional in ASGI), then 404 `unknown-route`:
    an encoded slash cannot be ruled out, so the path is not read."""
    sent: list[Message] = []

    async def receive() -> Message:
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        'type': 'http',
        'asgi': {'version': '3.0'},
        'http_version': '1.1',
        'method': 'GET',
        'scheme': 'http',
        'path': '/terminology',
        'query_string': b'',
        'headers': [],
        'client': ('127.0.0.1', 1),
        'server': ('t', 80),
    }
    asyncio.run(create_app()(scope, receive, send))

    assert sent[0]['status'] == 404
    assert b'unknown-route' in cast('bytes', sent[1]['body'])
