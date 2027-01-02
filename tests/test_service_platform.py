# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of P1, the catalogue of content states a service lists (issue #22, the design comment there):
`GET /platform/states`, and of P5's limits (issue #24): `GET /platform/limits`.

The checksums are worked out from the manifest files the tests build the states from (the independent source: the
loader records the digest of the same bytes); the rest from the committed fixture (NCIt 26.09d) and from the synthetic
second version the store tests build. The rules the route shares with the others (tag, 304, lifetime, HEAD, trace
context, no CORS, 405, 503) are in test_service_http.py and test_service_problems.py.
"""

import hashlib
from typing import TYPE_CHECKING
from typing import Final

from fastapi.testclient import TestClient
import pytest
import schemathesis

from oncospec import service
from oncospec import store
from oncospec.service import create_app
from tests.service_support import CONTRACT
from tests.service_support import REPLACEMENTS_ROUTE
from tests.service_support import assert_problem
from tests.service_support import batch_bounds
from tests.service_support import built_operations
from tests.service_support import load_fixture_state
from tests.service_support import load_registry_state
from tests.service_support import sql

if TYPE_CHECKING:
    from pathlib import Path

    from tests.store_support import Database

STATES: Final = '/platform/states'
LIMITS: Final = '/platform/limits'


def fixture_maps(version: str = '26.09d') -> dict[str, object]:
    """What the fixture's state, or its synthetic second version, says of its maps: it holds no `Maps_To`."""
    icdo = {'id': 'ncit-icdo3-3.2', 'version': version, 'target': 'ICDO3', 'targetVersion': '3.2', 'rows': 0}
    gdc = {'id': 'ncit-gdc', 'version': version, 'target': 'GDC', 'rows': 0}
    return {'maps': [gdc, icdo], 'mapsLeftOut': [], 'setsWithheld': False}


def digest(directory: Path) -> str:
    """The SHA-256 of the manifest file of the state built into `directory`."""
    return hashlib.sha256((directory / 'manifest.json').read_bytes()).hexdigest()


def test_the_states_list_the_loaded_state_with_its_layout_and_the_checksum_of_its_manifest_file(
    client: TestClient, tmp_path: Path
) -> None:
    """Given the fixture loaded and current, when the states are read, then 200 with the one state: `ncit` 26.09d,
    layout 6, `current`, and the SHA-256 of the manifest file it was built with."""
    response = client.get(STATES)

    assert response.status_code == 200
    assert response.headers['content-type'].split(';')[0] == 'application/json'
    assert response.json() == {
        'retention': 'not-stated',
        'states': [
            {
                'addressable': True,
                'kind': 'terminology',
                'source': 'ncit',
                'version': '26.09d',
                'layout': 6,
                'manifestSha256': digest(tmp_path / 'state'),
                'current': True,
                'searches': [],
                **fixture_maps(),
            }
        ],
    }


def test_the_states_say_that_only_a_terminology_release_can_be_asked_for_again_by_address(
    client: TestClient, database: Database, tmp_path: Path
) -> None:
    """Given the NCIt fixture loaded and current, then the caDSR fixture loaded and current, when the states are read,
    then both are listed, `cadsr` first (by source, not by load), each with its kind, source, version, layout,
    manifest checksum and `current` (the terminology with its `searches` too), `addressable` true for the release and
    false for the export, whose address reads whatever is current, in a form the contract allows."""
    registry = load_registry_state(database, tmp_path)

    response = client.get(STATES)

    assert response.status_code == 200
    assert response.json() == {
        'retention': 'not-stated',
        'states': [
            {
                'addressable': False,
                'kind': 'registry',
                'source': 'cadsr',
                'version': '2026-07-01',
                'layout': 7,
                'manifestSha256': digest(registry),
                'current': True,
            },
            {
                'addressable': True,
                'kind': 'terminology',
                'source': 'ncit',
                'version': '26.09d',
                'layout': 6,
                'manifestSha256': digest(tmp_path / 'state'),
                'current': True,
                'searches': [],
                **fixture_maps(),
            },
        ],
    }
    contract = schemathesis.openapi.from_path(CONTRACT)  # pyright: ignore[reportUnknownMemberType]
    _ = contract[STATES]['GET'].validate_response(response)  # pyright: ignore[reportUnknownMemberType]


def test_the_states_are_ordered_by_source_in_byte_order_then_by_load_and_mark_only_the_current_one(
    two_states: TestClient, database: Database, tmp_path: Path
) -> None:
    """Given `ncit` with the synthetic version loaded first and 26.09d loaded and current, and rows of three more
    terminologies, `zeta`, `abc` (version 1, then version 0) and `Zed`, none current, when the states are read, then
    they are ordered by source in byte order (`Zed` before `abc`; the store's C.UTF-8 locale sorts so too, and
    `collate "C"` keeps it so in any database) and each source in load order (`26.09d-synthetic` before
    `26.09d`, `abc` 1 before 0), `current` true only for 26.09d, and each ncit state carries the checksum of its own
    manifest. The extra rows have no tables: the route reads the catalogue only."""
    sql(
        database,
        'insert into oncospec.states (kind, source, version, layout, manifest, manifest_sha256) '
        + "select 'terminology', source, version, 5, '{}', 'x' "
        + "from (values ('zeta', '1'), ('abc', '1'), ('Zed', '1'), ('abc', '0')) as row (source, version)",
    )
    # Rewriting the earlier-loaded rows moves them behind the later ones in the table, so the order cannot come from
    # where the rows happen to lie.
    sql(database, "update oncospec.states set layout = layout where version in ('1', '26.09d-synthetic')")

    response = two_states.get(STATES)

    def state(source: str, version: str, sha: str = 'x', *, current: bool = False) -> dict[str, object]:
        return {
            'addressable': True,
            'kind': 'terminology',
            'source': source,
            'version': version,
            'layout': 6 if source == 'ncit' else 5,
            'manifestSha256': sha,
            'current': current,
            'searches': [],
            **(fixture_maps(version) if source == 'ncit' else {}),  # a state of another layout states no maps
        }

    assert response.status_code == 200
    assert response.json() == {
        'retention': 'not-stated',
        'states': [
            state('Zed', '1'),
            state('abc', '1'),
            state('abc', '0'),
            state('ncit', '26.09d-synthetic', digest(tmp_path / 'synthetic')),
            state('ncit', '26.09d', digest(tmp_path / 'state'), current=True),
            state('zeta', '1'),
        ],
    }
    assert digest(tmp_path / 'synthetic') != digest(tmp_path / 'state')


@pytest.mark.usefixtures('reader')
def test_a_state_loaded_and_never_made_current_is_listed_as_not_current(database: Database, tmp_path: Path) -> None:
    """Given a state loaded and never activated, when the states are read, then it is listed with `current: false`."""
    _ = load_fixture_state(database, tmp_path, activate=False)

    with TestClient(create_app(), follow_redirects=False) as running:
        states = running.get(STATES).json()['states']

    assert [(item['version'], item['current']) for item in states] == [('26.09d', False)]


def test_a_state_in_a_layout_the_service_cannot_read_is_listed_with_that_layout(
    two_states: TestClient, database: Database
) -> None:
    """Given the synthetic version's catalogue row in layout 1 (the service reads layout 6), when the states are read,
    then 200 and it is listed with `layout: 1` beside 26.09d with `layout: 6`: the layout is as stored, and the state
    that answers 501 elsewhere is not hidden or made a problem here."""
    sql(database, "update oncospec.states set layout = 1 where version = '26.09d-synthetic'")

    response = two_states.get(STATES)

    assert response.status_code == 200
    assert [(item['version'], item['layout']) for item in response.json()['states']] == [
        ('26.09d-synthetic', 1),
        ('26.09d', 6),
    ]


@pytest.mark.usefixtures('reader')
def test_a_database_where_nothing_was_ever_loaded_lists_no_state_and_still_states_no_retention() -> None:
    """Given a database with no catalogue at all, when the states are read, then 200 with an empty list, not an
    error."""
    with TestClient(create_app(), follow_redirects=False) as running:
        response = running.get(STATES)

    assert response.status_code == 200
    assert response.json() == {'retention': 'not-stated', 'states': []}


def test_a_catalogue_without_a_row_lists_no_state(client: TestClient, database: Database) -> None:
    """Given a catalogue whose rows were all removed, when the states are read, then 200 with an empty list."""
    sql(database, 'delete from oncospec.current')
    sql(database, 'delete from oncospec.states')

    response = client.get(STATES)

    assert response.status_code == 200
    assert response.json() == {'retention': 'not-stated', 'states': []}


def test_a_query_parameter_is_an_invalid_request(client: TestClient) -> None:
    """Given that the route takes no parameter, when any is sent, then 400 `invalid-request`."""
    _ = assert_problem(client.get(STATES + '?terminology=ncit'), '/problems/invalid-request')


def test_the_tag_is_the_sha_256_of_the_body_and_moves_when_a_state_is_made_current(
    two_states: TestClient, database: Database
) -> None:
    """Given the tag of the states with 26.09d current, when the synthetic version is made current, then the tag is the
    quoted hex SHA-256 of the body, and the new answer, asked with the old tag, is 200 with another tag and
    the synthetic state current."""
    before = two_states.get(STATES)
    assert before.headers['etag'] == f'"{hashlib.sha256(before.content).hexdigest()}"'
    database.run(lambda connection: store.activate(connection, 'ncit', '26.09d-synthetic'))

    after = two_states.get(STATES, headers={'If-None-Match': before.headers['etag']})

    assert after.status_code == 200
    assert after.headers['etag'] != before.headers['etag']
    assert [(item['version'], item['current']) for item in after.json()['states']] == [
        ('26.09d-synthetic', True),
        ('26.09d', False),
    ]


def test_the_limits_list_exactly_the_built_operations_in_order_each_with_a_time_limit(client: TestClient) -> None:
    """Given the catalogue and the contract (the built operations are worked out from `spec/operations.yaml` and the
    `x-operation` values of `spec/openapi.yaml`), when the limits are read, then 200 JSON with one entry per built
    operation, ordered by operation id, each exactly an `operation` and a positive `timeLimitSeconds`, and for A3,
    A7 and S5, which take a batch in a body, also `maxItems` and `maxBodyBytes`."""
    response = client.get(LIMITS)

    assert response.status_code == 200
    assert response.headers['content-type'].split(';')[0] == 'application/json'
    limits = response.json()['limits']
    assert [entry['operation'] for entry in limits] == built_operations()
    assert len(limits) > 1
    for entry in limits:
        bounds: set[str] = {'maxItems', 'maxBodyBytes'} if entry['operation'] in {'A3', 'A7', 'S5'} else set()
        assert set(entry) == {'operation', 'timeLimitSeconds'} | bounds
        assert isinstance(entry['timeLimitSeconds'], int | float)
        assert entry['timeLimitSeconds'] > 0


def test_a2_is_published_with_the_limit_d17_sets(client: TestClient) -> None:
    """Given D17's two seconds for A2, when the limits are read, then A2's `timeLimitSeconds` is 2.0."""
    published = {entry['operation']: entry['timeLimitSeconds'] for entry in client.get(LIMITS).json()['limits']}

    assert published['A2'] == 2.0


def test_a4s_parents_and_children_are_published_with_a_limit_of_two_seconds(client: TestClient) -> None:
    """Given the design's two seconds for A4's parents and children (#35), when the limits are read, then A4's
    `timeLimitSeconds` is 2.0."""
    published = {entry['operation']: entry['timeLimitSeconds'] for entry in client.get(LIMITS).json()['limits']}

    assert published.get('A4') == 2.0


def test_a3_is_published_with_two_seconds_and_the_contracts_bounds_on_keys_and_body(client: TestClient) -> None:
    """Given the design's two seconds for A3 and the contract's bounds (`maxItems` of `BatchRequest.codes`, the body
    limit of the operation's `x-maxBodyBytes`), when the limits are read, then A3's entry is exactly those."""
    published = {entry['operation']: entry for entry in client.get(LIMITS).json()['limits']}
    bounds = batch_bounds()

    assert published.get('A3') == {
        'operation': 'A3',
        'timeLimitSeconds': 2.0,
        'maxItems': bounds.items,
        'maxBodyBytes': bounds.body_bytes,
    }


def test_a5_is_published_with_a_limit_of_two_seconds(client: TestClient) -> None:
    """Given the design's two seconds for A5 (#38), when the limits are read, then A5's `timeLimitSeconds` is 2.0."""
    published = {entry['operation']: entry['timeLimitSeconds'] for entry in client.get(LIMITS).json()['limits']}

    assert published.get('A5') == 2.0


def test_a9_is_published_with_a_limit_of_two_seconds(client: TestClient) -> None:
    """Given the design's two seconds for A9 (#45), when the limits are read, then A9's `timeLimitSeconds` is 2.0."""
    published = {entry['operation']: entry['timeLimitSeconds'] for entry in client.get(LIMITS).json()['limits']}

    assert published.get('A9') == 2.0


def test_a6_is_published_with_a_limit_of_two_seconds(client: TestClient) -> None:
    """Given the design's two seconds for A6 (#40), when the limits are read, then A6's `timeLimitSeconds` is 2.0."""
    published = {entry['operation']: entry['timeLimitSeconds'] for entry in client.get(LIMITS).json()['limits']}

    assert published.get('A6') == 2.0


def test_a7_is_published_with_two_seconds_and_the_bounds_of_its_replacements_route(client: TestClient) -> None:
    """Given the design's two seconds for A7 (#48) and the contract's bounds on `concepts:replacements` (`maxItems` of
    `BatchRequest.codes`, its `x-maxBodyBytes`, which is that of the batch read: one published pair holds for both),
    when the limits are read, then A7's entry is exactly those."""
    published = {entry['operation']: entry for entry in client.get(LIMITS).json()['limits']}
    bounds = batch_bounds(REPLACEMENTS_ROUTE)

    assert bounds == batch_bounds()
    assert published.get('A7') == {
        'operation': 'A7',
        'timeLimitSeconds': 2.0,
        'maxItems': bounds.items,
        'maxBodyBytes': bounds.body_bytes,
    }


def test_a17_is_published_with_a_limit_of_two_seconds(client: TestClient) -> None:
    """Given two seconds for A17 (#113), as for every read, when the limits are read, then A17's `timeLimitSeconds`
    is 2.0."""
    published = {entry['operation']: entry['timeLimitSeconds'] for entry in client.get(LIMITS).json()['limits']}

    assert published.get('A17') == 2.0


def test_a18_is_published_with_a_limit_of_two_seconds(client: TestClient) -> None:
    """Given two seconds for A18 (D43), as for every read, when the limits are read, then A18's `timeLimitSeconds`
    is 2.0."""
    published = {entry['operation']: entry['timeLimitSeconds'] for entry in client.get(LIMITS).json()['limits']}

    assert published.get('A18') == 2.0


def test_a16_is_published_with_a_limit_of_two_seconds(client: TestClient) -> None:
    """Given two seconds for A16 (#49), as for every read, when the limits are read, then A16's `timeLimitSeconds`
    is 2.0."""
    published = {entry['operation']: entry['timeLimitSeconds'] for entry in client.get(LIMITS).json()['limits']}

    assert published.get('A16') == 2.0


def test_a8_is_published_with_a_limit_of_two_seconds(client: TestClient) -> None:
    """Given two seconds for A8 (#42), when the limits are read, then A8's `timeLimitSeconds` is 2.0."""
    published = {entry['operation']: entry['timeLimitSeconds'] for entry in client.get(LIMITS).json()['limits']}

    assert published.get('A8') == 2.0


@pytest.mark.usefixtures('loaded')
def test_the_limits_published_are_the_limits_the_service_holds_reads_to(monkeypatch: pytest.MonkeyPatch) -> None:
    """Given the service's one mapping of operation to seconds with A1 set to 1.5, when the limits are read, then A1
    is published as 1.5 and A2 as it was: what is published is what is enforced, not a second copy."""
    before = service.TIME_LIMITS['A2']
    monkeypatch.setitem(service.TIME_LIMITS, 'A1', 1.5)

    with TestClient(create_app(), follow_redirects=False) as running:
        published = {entry['operation']: entry['timeLimitSeconds'] for entry in running.get(LIMITS).json()['limits']}

    assert published['A1'] == 1.5
    assert published['A2'] == before


def test_a_query_parameter_on_the_limits_is_an_invalid_request(client: TestClient) -> None:
    """Given that the route takes no parameter, when any is sent, then 400 `invalid-request`."""
    _ = assert_problem(client.get(LIMITS + '?operation=A1'), '/problems/invalid-request')
