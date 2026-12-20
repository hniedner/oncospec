# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of A1, the terminologies, versions and channels a service lists (issue #21, the design comment there):
`GET /terminology`, `GET /terminology/{t}/versions` and `GET /terminology/{t}/channels`.

The expected values are worked out from the committed fixture (NCIt 26.09d, dated September 28, 2026) and from the
synthetic second version the store tests build (`SYNTHETIC_VERSION`, same date, as only its `owl:versionInfo`
differs); none is computed by the code under test.
"""

import hashlib
import re
from typing import TYPE_CHECKING
from typing import Final

from fastapi.testclient import TestClient
import pytest

from oncospec import store
from oncospec.service import create_app
from tests.service_support import assert_problem
from tests.service_support import load_fixture_state
from tests.service_support import sql
from tests.service_support import trace_of
from tests.store_support import build_synthetic_second_version

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from httpx2 import Response

    from tests.service_support import Reader
    from tests.store_support import Database

TERMINOLOGIES: Final = '/terminology'
VERSIONS: Final = '/terminology/ncit/versions'
CHANNELS: Final = '/terminology/ncit/channels'
ROUTES: Final = {'terminologies': TERMINOLOGIES, 'versions': VERSIONS, 'channels': CHANNELS}
DATE: Final = 'September 28, 2026'
ORIGIN: Final = 'https://example.org'
TRACE_ID: Final = '4bf92f3577b34da6a3ce929d0e0e4736'
PARENT_ID: Final = '00f067aa0ba902b7'


def words(response: Response, name: str) -> set[str]:
    return {token.strip().lower() for token in response.headers.get(name, '').split(',') if token.strip()}


@pytest.fixture
def two_states(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The synthetic version loaded first, then the fixture's 26.09d, loaded and made current: two states of `ncit`,
    one current."""
    del reader
    synthetic = build_synthetic_second_version(tmp_path / 'synthetic')
    database.run(lambda connection: store.load(connection, synthetic))
    _ = load_fixture_state(database, tmp_path)
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


# The answers


def test_the_terminologies_name_each_with_the_version_current_names(client: TestClient) -> None:
    """Given the fixture loaded and current, when `/terminology` is read, then 200 with `ncit` and its current version
    26.09d."""
    response = client.get(TERMINOLOGIES)

    assert response.status_code == 200
    assert response.headers['content-type'].split(';')[0] == 'application/json'
    assert response.json() == {'terminologies': [{'terminology': 'ncit', 'current': '26.09d'}]}


def test_the_terminologies_are_ordered_by_name_and_one_with_no_current_state_has_no_current(
    client: TestClient, database: Database
) -> None:
    """Given `ncit` current and two more terminologies loaded, `zeta` before `abc`, neither current, when
    `/terminology` is read, then they are ordered by name (not by load) and only `ncit` has `current`."""
    sql(
        database,
        'insert into oncospec.states (terminology, version, layout, manifest, manifest_sha256) '
        + "values ('zeta', '1', 2, '{}', 'x'), ('abc', '1', 2, '{}', 'x')",
    )

    assert client.get(TERMINOLOGIES).json() == {
        'terminologies': [{'terminology': 'abc'}, {'terminology': 'ncit', 'current': '26.09d'}, {'terminology': 'zeta'}]
    }


@pytest.mark.usefixtures('reader')
def test_a_terminology_loaded_and_never_made_current_is_listed_without_current(
    database: Database, tmp_path: Path
) -> None:
    """Given a state loaded and never activated, when `/terminology` is read, then `ncit` is listed with no
    `current`, not a null and not the loaded version."""
    _ = load_fixture_state(database, tmp_path, activate=False)

    with TestClient(create_app(), follow_redirects=False) as running:
        assert running.get(TERMINOLOGIES).json() == {'terminologies': [{'terminology': 'ncit'}]}


@pytest.mark.usefixtures('reader')
def test_a_database_where_nothing_was_ever_loaded_lists_no_terminology() -> None:
    """Given a database with no catalogue at all, when `/terminology` is read, then 200 with an empty list, not an
    error."""
    with TestClient(create_app(), follow_redirects=False) as running:
        response = running.get(TERMINOLOGIES)

    assert response.status_code == 200
    assert response.json() == {'terminologies': []}


def test_the_versions_list_the_loaded_state_with_its_release_date_and_that_it_is_current(client: TestClient) -> None:
    """Given the fixture loaded and current, when its versions are read, then 200 with 26.09d, the release's own date
    and `current: true`."""
    response = client.get(VERSIONS)

    assert response.status_code == 200
    assert response.json() == {
        'terminology': 'ncit',
        'versions': [{'version': '26.09d', 'date': DATE, 'current': True}],
    }


def test_the_versions_list_every_loaded_state_in_load_order_and_mark_only_the_current_one(
    two_states: TestClient,
) -> None:
    """Given the synthetic version loaded first and 26.09d loaded and made current, when the versions are read, then
    both are listed in load order (the synthetic one first, though 26.09d sorts first), the loaded one that is not
    current with `current: false`."""
    assert two_states.get(VERSIONS).json() == {
        'terminology': 'ncit',
        'versions': [
            {'version': '26.09d-synthetic', 'date': DATE, 'current': False},
            {'version': '26.09d', 'date': DATE, 'current': True},
        ],
    }


@pytest.mark.usefixtures('reader')
def test_when_no_state_is_current_every_version_is_listed_as_not_current(database: Database, tmp_path: Path) -> None:
    """Given a state loaded and never activated, when its versions are read, then it is listed with `current: false`
    (the pinned read of a loaded state is answered, so it is not hidden)."""
    _ = load_fixture_state(database, tmp_path, activate=False)

    with TestClient(create_app(), follow_redirects=False) as running:
        assert running.get(VERSIONS).json() == {
            'terminology': 'ncit',
            'versions': [{'version': '26.09d', 'date': DATE, 'current': False}],
        }


def test_a_state_in_a_layout_the_service_cannot_read_is_listed_without_a_date(
    client: TestClient, database: Database
) -> None:
    """Given a catalogue row whose layout is 1 (the service reads layout 2), when the versions are read, then the state
    is still listed, current, with no `date`: what cannot be read is reported as absent, not defaulted and not a
    problem."""
    sql(database, 'update oncospec.states set layout = 1')

    response = client.get(VERSIONS)

    assert response.status_code == 200
    assert response.json() == {'terminology': 'ncit', 'versions': [{'version': '26.09d', 'current': True}]}


def test_the_channels_list_current_with_the_version_it_names(client: TestClient) -> None:
    """Given the fixture loaded and current, when the channels are read, then 200 with the one channel `current`
    naming 26.09d."""
    response = client.get(CHANNELS)

    assert response.status_code == 200
    assert response.json() == {'terminology': 'ncit', 'channels': [{'channel': 'current', 'version': '26.09d'}]}


@pytest.mark.usefixtures('reader')
def test_the_current_channel_is_listed_only_when_it_names_a_state(database: Database, tmp_path: Path) -> None:
    """Given a state loaded and never activated, when the channels are read, then 200 with no channel: the terminology
    is known, `current` names nothing."""
    _ = load_fixture_state(database, tmp_path, activate=False)

    with TestClient(create_app(), follow_redirects=False) as running:
        response = running.get(CHANNELS)

    assert response.status_code == 200
    assert response.json() == {'terminology': 'ncit', 'channels': []}


# Problems


@pytest.mark.parametrize('suffix', ['versions', 'channels'])
def test_a_terminology_with_no_loaded_state_is_an_unknown_state_naming_it(client: TestClient, suffix: str) -> None:
    """Given `ncit` loaded, when the versions or the channels of `nope` are read, then 404 `unknown-state`, the detail
    names `nope`, and the body names no state (none was resolved)."""
    body = assert_problem(client.get(f'/terminology/nope/{suffix}'), '/problems/unknown-state')

    assert 'nope' in body['detail']
    assert 'state' not in body


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize('suffix', ['versions', 'channels'])
def test_in_a_database_where_nothing_was_ever_loaded_a_terminology_is_an_unknown_state(suffix: str) -> None:
    """Given a database with no catalogue at all, when the versions or the channels of `ncit` are read, then 404
    `unknown-state`, not an error."""
    with TestClient(create_app(), follow_redirects=False) as running:
        body = assert_problem(running.get(f'/terminology/ncit/{suffix}'), '/problems/unknown-state')

    assert 'ncit' in body['detail']


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_query_parameter_is_an_invalid_request(client: TestClient, path: str) -> None:
    """Given that the three routes take no parameter, when any is sent, then 400 `invalid-request`."""
    _ = assert_problem(client.get(path + '?color=blue'), '/problems/invalid-request')


def test_a_trailing_slash_on_the_terminologies_is_no_route_and_is_not_redirected(client: TestClient) -> None:
    """Given the route `/terminology`, when `/terminology/` is requested, then 404 `unknown-route`, not a redirect, as
    for a concept path."""
    _ = assert_problem(client.get('/terminology/'), '/problems/unknown-route')


# Validators and cache lifetime (X11)


def read(client: TestClient, path: str) -> Response:
    """A GET that must be answered 200 with a strong `ETag`; the answer."""
    response = client.get(path)
    assert response.status_code == 200
    assert re.fullmatch(r'"[0-9a-f]{64}"', response.headers.get('etag', ''))
    return response


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_list_is_cached_a_minute_with_the_strong_tag_of_its_body(client: TestClient, path: str) -> None:
    """Given a list, when it is read, then `ETag` is the quoted hex SHA-256 of the body, `Cache-Control` is
    `public, max-age=60` as for a `current` read (a load or an activation changes it), and `Vary` names `Origin`."""
    response = read(client, path)

    assert response.headers['etag'] == f'"{hashlib.sha256(response.content).hexdigest()}"'
    assert response.headers['cache-control'] == 'public, max-age=60'
    assert 'origin' in words(response, 'vary')
    assert 'last-modified' not in response.headers


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_read_with_the_lists_tag_is_not_modified_and_a_read_with_another_is_answered(
    client: TestClient, path: str
) -> None:
    """Given a list and its tag, when it is read with the tag in `If-None-Match`, then 304 with an empty body and the
    answer's `ETag`, `Cache-Control` and `traceparent`; with another tag, 200 with the same body."""
    answer = read(client, path)

    not_modified = client.get(path, headers={'If-None-Match': answer.headers['etag']})
    other = client.get(path, headers={'If-None-Match': f'"{"0" * 64}"'})

    assert not_modified.status_code == 304
    assert not_modified.content == b''
    assert not_modified.headers['etag'] == answer.headers['etag']
    assert not_modified.headers['cache-control'] == 'public, max-age=60'
    assert 'origin' in words(not_modified, 'vary')
    _ = trace_of(not_modified)
    assert other.status_code == 200
    assert other.content == answer.content


def test_the_tag_of_the_terminologies_changes_when_current_moves(two_states: TestClient, database: Database) -> None:
    """Given the tag of `/terminology` with 26.09d current, when the synthetic version is activated, then the answer
    names it and its tag is a new one, so a client holding the old tag is answered in full."""
    before = read(two_states, TERMINOLOGIES)
    database.run(lambda connection: store.activate(connection, 'ncit', '26.09d-synthetic'))

    after = two_states.get(TERMINOLOGIES, headers={'If-None-Match': before.headers['etag']})

    assert after.status_code == 200
    assert after.json() == {'terminologies': [{'terminology': 'ncit', 'current': '26.09d-synthetic'}]}
    assert after.headers['etag'] != before.headers['etag']


# Trace context (X13)


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_list_keeps_the_callers_trace_and_starts_one_without(client: TestClient, path: str) -> None:
    """Given a valid `traceparent` with the sampled flag, when a list is read, then the response keeps its trace-id and
    flag with a span-id of its own; without one, a new trace of flags `00`."""
    kept = trace_of(client.get(path, headers={'traceparent': f'00-{TRACE_ID}-{PARENT_ID}-01'}))
    started = trace_of(client.get(path))

    assert (kept['trace'], kept['flags']) == (TRACE_ID, '01')
    assert kept['span'] != PARENT_ID
    assert started['trace'] != TRACE_ID
    assert started['flags'] == '00'


# Cross-origin access (X14)


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_cross_origin_read_of_a_list_is_open_to_any_origin(client: TestClient, path: str) -> None:
    """Given a read with an `Origin`, when a list is answered 200, then `Access-Control-Allow-Origin: *`, the exposed
    headers are exactly `ETag`, `Content-Location` and `traceparent`, `Vary` names `Origin`, and credentials are not
    allowed; `/terminology` has no trailing slash and is covered as well."""
    response = client.get(path, headers={'Origin': ORIGIN})

    assert response.status_code == 200
    assert response.headers.get('access-control-allow-origin') == '*'
    assert words(response, 'access-control-expose-headers') == {'etag', 'content-location', 'traceparent'}
    assert 'origin' in words(response, 'vary')
    assert 'access-control-allow-credentials' not in response.headers


@pytest.mark.parametrize('suffix', ['versions', 'channels'])
def test_an_unknown_state_problem_of_a_list_is_open_to_any_origin(client: TestClient, suffix: str) -> None:
    """Given a read with an `Origin` of a terminology that is not loaded, when it is answered 404, then it carries
    `Access-Control-Allow-Origin: *`."""
    response = client.get(f'/terminology/nope/{suffix}', headers={'Origin': ORIGIN})

    assert response.status_code == 404
    assert response.headers.get('access-control-allow-origin') == '*'


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_preflight_of_a_list_publishes_the_methods_headers_and_lifetime(client: TestClient, path: str) -> None:
    """Given a preflight for GET asking for `If-None-Match`, `traceparent` and `tracestate`, when it is answered, then
    200, any origin, methods GET and HEAD only, those headers allowed, `Access-Control-Max-Age: 600`, and a
    `traceparent`."""
    response = client.options(
        path,
        headers={
            'Origin': ORIGIN,
            'Access-Control-Request-Method': 'GET',
            'Access-Control-Request-Headers': 'if-none-match, traceparent, tracestate',
        },
    )

    assert response.status_code == 200
    assert response.headers.get('access-control-allow-origin') == '*'
    assert words(response, 'access-control-allow-methods') == {'get', 'head'}
    assert {'if-none-match', 'traceparent', 'tracestate'} <= words(response, 'access-control-allow-headers')
    assert response.headers.get('access-control-max-age') == '600'
    _ = trace_of(response)


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_refused_preflight_of_a_list_is_an_invalid_request(client: TestClient, path: str) -> None:
    """Given a preflight for a method the service does not allow, when it is answered, then it is the
    `invalid-request` problem, and it varies on `Origin`."""
    response = client.options(path, headers={'Origin': ORIGIN, 'Access-Control-Request-Method': 'POST'})

    _ = assert_problem(response, '/problems/invalid-request')
    assert 'origin' in words(response, 'vary')


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_head_of_a_list_answers_the_gets_status_and_headers_without_a_body(client: TestClient, path: str) -> None:
    got, head = client.get(path), client.head(path)
    assert (head.status_code, head.content) == (200, b'')
    assert head.headers['etag'] == got.headers['etag']
    assert head.headers['cache-control'] == got.headers['cache-control']
