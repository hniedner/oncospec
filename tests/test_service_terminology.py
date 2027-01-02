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
from tests.service_support import load_registry_state
from tests.service_support import sql

if TYPE_CHECKING:
    from pathlib import Path

    from httpx2 import Response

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
        'insert into oncospec.states (kind, source, version, layout, manifest, manifest_sha256) '
        + "values ('terminology', 'zeta', '1', 2, '{}', 'x'), ('terminology', 'abc', '1', 2, '{}', 'x')",
    )

    assert client.get(TERMINOLOGIES).json() == {
        'terminologies': [{'terminology': 'abc'}, {'terminology': 'ncit', 'current': '26.09d'}, {'terminology': 'zeta'}]
    }


def test_a_loaded_registry_is_not_listed_as_a_terminology(
    client: TestClient, database: Database, tmp_path: Path
) -> None:
    """Given the NCIt fixture and the caDSR fixture both loaded and current, when `/terminology` is read, then only
    `ncit` is listed."""
    _ = load_registry_state(database, tmp_path)

    assert client.get(TERMINOLOGIES).json() == {'terminologies': [{'terminology': 'ncit', 'current': '26.09d'}]}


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


def test_the_versions_list_the_loaded_state_and_state_no_retention_period_or_planned_withdrawal(
    client: TestClient,
) -> None:
    """Given the fixture loaded and current, when its versions are read, then 200 with 26.09d, the release's own date
    and `current: true`, and `retention: not-stated`: no period a release is kept for and no withdrawal."""
    response = client.get(VERSIONS)

    assert response.status_code == 200
    assert response.json() == {
        'terminology': 'ncit',
        'retention': 'not-stated',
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
        'retention': 'not-stated',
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
            'retention': 'not-stated',
            'versions': [{'version': '26.09d', 'date': DATE, 'current': False}],
        }


def test_a_state_in_a_layout_the_service_cannot_read_is_listed_without_a_date(
    client: TestClient, database: Database
) -> None:
    """Given a catalogue row whose layout is 1 (the service reads layout 6), when the versions are read, then the state
    is still listed, current, with no `date`: what cannot be read is reported as absent, not defaulted and not a
    problem."""
    sql(database, 'update oncospec.states set layout = 1')

    response = client.get(VERSIONS)

    assert response.status_code == 200
    assert response.json() == {
        'terminology': 'ncit',
        'retention': 'not-stated',
        'versions': [{'version': '26.09d', 'current': True}],
    }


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


@pytest.mark.parametrize(
    'path',
    [
        '/terminology/cadsr/versions',
        '/terminology/cadsr/channels',
        '/terminology/cadsr@current/concepts/C12345',
        '/terminology/cadsr@2026-07-01/concepts/C12345',
    ],
    ids=['versions', 'channels', 'a concept of current', 'a concept of the version'],
)
def test_a_registry_read_as_a_terminology_is_an_unknown_state(
    client: TestClient, database: Database, tmp_path: Path, path: str
) -> None:
    """Given the caDSR fixture loaded and current, when it is read through a terminology route, then 404
    `unknown-state`, the detail names `cadsr` and the body names no state: it is never read as a terminology."""
    _ = load_registry_state(database, tmp_path)

    body = assert_problem(client.get(path), '/problems/unknown-state')

    assert 'cadsr' in body['detail']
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
@pytest.mark.parametrize(
    'query', ['color=blue', 'color=', '='], ids=['a parameter', 'an empty value', 'an empty name and value']
)
def test_a_query_parameter_is_an_invalid_request(client: TestClient, path: str, query: str) -> None:
    """Given that the three routes take no parameter, when any is sent, one with an empty value or name too, then 400
    `invalid-request`; without it the route is answered."""
    _ = assert_problem(client.get(f'{path}?{query}'), '/problems/invalid-request')
    assert client.get(path).status_code == 200


@pytest.mark.parametrize('suffix', ['versions', 'channels'])
def test_a_terminology_name_outside_the_contracts_pattern_is_an_invalid_request(
    client: TestClient, suffix: str
) -> None:
    """Given `ncit` loaded, when the versions or the channels are asked for `NCIT`, which the contract's pattern of
    `t` does not allow, then 400 `invalid-request`, not an unknown state."""
    _ = assert_problem(client.get(f'/terminology/NCIT/{suffix}'), '/problems/invalid-request')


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
def test_a_list_carries_the_strong_tag_of_its_body_and_varies_by_origin(client: TestClient, path: str) -> None:
    """Given a list, when it is read, then `ETag` is the quoted hex SHA-256 of the body and `Vary` names `Origin`."""
    response = read(client, path)

    assert response.headers['etag'] == f'"{hashlib.sha256(response.content).hexdigest()}"'
    assert 'origin' in words(response, 'vary')
    assert 'last-modified' not in response.headers


def test_the_tag_of_the_terminologies_changes_when_current_moves(two_states: TestClient, database: Database) -> None:
    """Given the tag of `/terminology` with 26.09d current, when the synthetic version is activated, then the answer
    names it and its tag is a new one, so a client holding the old tag is answered in full."""
    before = read(two_states, TERMINOLOGIES)
    database.run(lambda connection: store.activate(connection, 'ncit', '26.09d-synthetic'))

    after = two_states.get(TERMINOLOGIES, headers={'If-None-Match': before.headers['etag']})

    assert after.status_code == 200
    assert after.json() == {'terminologies': [{'terminology': 'ncit', 'current': '26.09d-synthetic'}]}
    assert after.headers['etag'] != before.headers['etag']
