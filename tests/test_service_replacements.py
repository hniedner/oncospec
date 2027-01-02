# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `POST /terminology/{t}@{v}/concepts:replacements` (A7, #48), through the service: what the release's
history file says each code was merged into, one result per key. Every release and history file is synthetic, and the
expected answers are written here by hand from them.

The body's rules, their order, the route's method, layout and time limit are in test_service_batch.py; cross-origin
access in test_service_http.py, the published limits in test_service_platform.py.
"""

from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from fastapi.testclient import TestClient
import pytest
import schemathesis

from oncospec.service import create_app
from tests.ncit_support import DEPRECATED
from tests.ncit_support import STATUS_LIST
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import write_history
from tests.service_support import CONTRACT
from tests.service_support import REPLACEMENTS_ROUTE
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import batch_path
from tests.service_support import concept_path
from tests.service_support import rows_read
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    import httpx2

    from tests.service_support import Reader
    from tests.store_support import Database

ALPHA: Final = 'C900001'
BETA: Final = 'C900002'
GONE: Final = 'C900003'
"""Retired, and merged into two codes."""
CHAINED: Final = 'C900004'
"""Retired, and merged into `GONE`, which was itself merged."""
LIVE_MERGED: Final = 'C900005'
"""Active, and yet merged by the file."""
QUIET: Final = 'C900006'
"""A concept without a row."""
UNMERGED: Final = 'C900007'
"""A concept with rows, none of them a merge into another code."""
RETIRED_UNMERGED: Final = 'C900008'
ABSENT: Final = 'C900009'
"""A code the release holds no concept of and no row of: only a reference names it."""
MERGED_AWAY: Final = 'C900010'
"""Rows, no concept, merged."""
CREATED_ONLY: Final = 'C900011'
"""One create row, no concept."""
INTO_ABSENT: Final = 'C900012'
"""Merged into a code the release holds no concept of."""
STATE: Final = {'terminology': 'ncit', 'version': FIXTURE_VERSION, 'date': 'September 28, 2026'}

LINES: Final = [
    f'{GONE}|create|12-Aug-03|null',
    f'{GONE}|split|13-Aug-10|{UNMERGED}',
    f'{GONE}|merge|30-Nov-20|{BETA}',
    f'{GONE}|merge|01-Jan-15|{ALPHA}',  # dated before the row above it
    f'{GONE}|merge|30-Nov-20|{ALPHA}',  # a second survivor on one date, and ALPHA on a second date
    f'{GONE}|merge|30-Nov-20|{BETA}',  # written again
    f'{GONE}|merge|30-Nov-20|{GONE}',  # into itself
    f'{GONE}|retire|30-Nov-20|{RETIRED_UNMERGED}',
    f'{CHAINED}|merge|01-Feb-12|{GONE}',
    f'{LIVE_MERGED}|merge|02-Mar-18|{ALPHA}',
    f'{ALPHA}|merge|02-Mar-18|{ALPHA}',
    f'{UNMERGED}|create|12-Aug-03|null',
    f'{UNMERGED}|split|13-Aug-10|{ALPHA}',
    f'{UNMERGED}|merge|14-Aug-10|{UNMERGED}',
    f'{RETIRED_UNMERGED}|retire|01-Jan-10|{ALPHA}',
    f'{MERGED_AWAY}|merge|01-Feb-15|{BETA}',
    f'{CREATED_ONLY}|create|05-Mar-26|null',
    f'{INTO_ABSENT}|merge|06-Apr-19|{ABSENT}',
]


TYPED: Final = {'semanticTypes': ['Neoplastic Process']}


def _replacement(code: str, name: str, date: str) -> dict[str, Any]:
    return {'code': code, 'name': name, **TYPED, 'stage': 'active', 'action': 'merge', 'date': date}


GONE_REPLACEMENTS: Final = [
    _replacement(BETA, 'Beta', '2020-11-30'),
    _replacement(ALPHA, 'Alpha', '2015-01-01'),
    _replacement(ALPHA, 'Alpha', '2020-11-30'),
]
RETIRED_GONE: Final = {
    'code': GONE,
    'name': 'Gone',
    'status': ['Retired_Concept'],
    **TYPED,
    'deprecated': True,
    'stage': 'retired',
}


def _release(version: str = FIXTURE_VERSION) -> str:
    """The synthetic release: its active and retired concepts, the properties their entries need declared, and its
    list of statuses."""
    declarations = (
        declaration('owl:AnnotationProperty', 'P108', 'Preferred_Name')
        + declaration('owl:AnnotationProperty', 'P106', 'Semantic_Type')
        + declaration('owl:AnnotationProperty', 'P310', 'Concept_Status')
        + STATUS_LIST
    )
    active = {ALPHA: 'Alpha', BETA: 'Beta', LIVE_MERGED: 'Live', QUIET: 'Quiet', UNMERGED: 'Unmerged'}
    active[INTO_ABSENT] = 'Into Absent'
    retired = {GONE: 'Gone', CHAINED: 'Chained', RETIRED_UNMERGED: 'Retired Unmerged'}
    concepts = ''.join(
        klass(code, f'<P108>{name}</P108><P106>Neoplastic Process</P106>') for code, name in active.items()
    )
    concepts += ''.join(
        klass(code, f'<P108>{name}</P108><P106>Neoplastic Process</P106><P310>Retired_Concept</P310>', DEPRECATED)
        for code, name in retired.items()
    )
    return document(declarations + concepts, version=version)


def _built(directory: Path, version: str, lines: list[str] | None) -> Path:
    """The state of `_release(version)` with a history file of `lines`, or without one."""
    directory.mkdir()
    history = None if lines is None else write_history(directory, *lines, version=version)
    return build_document(directory, _release(version), history=history)


def replacements_path(version: str = FIXTURE_VERSION) -> str:
    return batch_path(version, route=REPLACEMENTS_ROUTE)


def asked(client: TestClient, codes: list[str], version: str = FIXTURE_VERSION) -> httpx2.Response:
    return client.post(replacements_path(version), json={'codes': codes})


def results(response: httpx2.Response) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    return response.json()['results']


def assert_allowed_by_contract(response: httpx2.Response) -> None:
    contract = schemathesis.openapi.from_path(CONTRACT)  # pyright: ignore[reportUnknownMemberType]
    _ = contract[REPLACEMENTS_ROUTE]['POST'].validate_response(response)  # pyright: ignore[reportUnknownMemberType]


@pytest.fixture
def released(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the synthetic 26.09d and its history file of `LINES`."""
    del reader
    _ = load_current(database, _built(tmp_path / 'release', FIXTURE_VERSION, LINES))
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def test_every_key_has_one_result_at_its_position_with_the_members_of_its_outcome(released: TestClient) -> None:
    """Given keys in no sorted order, held, only referred to, unheld and not of code form, when they are asked at once,
    then 200 as the contract states, exactly `state`, `license` and `results`, one result per key at its position, a
    `found` one exactly `key`, `outcome`, `stage` (but for a code without a concept) and `replacements`, the others
    exactly `key` and `outcome`; a survivor the release holds no concept of is its code alone."""
    keys = [QUIET, ABSENT, 'not a code', MERGED_AWAY, 'C900999', 'c900001', INTO_ABSENT, GONE]
    members = {
        'found': {'key', 'outcome', 'stage', 'replacements'},
        'not-found': {'key', 'outcome'},
        'malformed': {'key', 'outcome'},
    }

    response = asked(released, keys)

    found = results(response)
    assert_allowed_by_contract(response)
    body = response.json()
    assert set(body) == {'state', 'license', 'results'}
    assert body['state'] == STATE
    outcomes = ['found', 'not-found', 'malformed', 'found', 'not-found', 'malformed', 'found', 'found']
    assert [(result['key'], result['outcome']) for result in found] == list(zip(keys, outcomes, strict=True))
    assert [result['key'] for result in found if set(result) != members[result['outcome']]] == [MERGED_AWAY]
    assert found[6]['replacements'] == [{'code': ABSENT, 'action': 'merge', 'date': '2019-04-06'}]


def test_the_last_of_as_many_keys_as_a_request_may_hold_has_its_replacements(released: TestClient) -> None:
    keys = [*(f'C91{number:04}' for number in range(99)), INTO_ABSENT]

    found = results(asked(released, keys))

    assert [result['outcome'] for result in found] == ['not-found'] * 99 + ['found']
    assert [each['code'] for each in found[-1]['replacements']] == [ABSENT]


def test_the_replacements_are_the_merges_into_another_code_one_per_survivor_and_date_in_the_files_order(
    released: TestClient,
) -> None:
    """Given a code with a split, two survivors on one date, one of them again on an earlier date and dated before the
    row above it, a row written twice, a merge into itself and a retire with a reference, when its replacements are
    asked, then only the merges into another code, each survivor and date once, in the file's order."""
    [result] = results(asked(released, [GONE]))

    assert result['replacements'] == GONE_REPLACEMENTS


def test_a_survivor_that_was_itself_merged_is_served_retired_and_the_chain_is_not_followed(
    released: TestClient,
) -> None:
    """Given a code merged into one that was retired and merged further, when its replacements are asked, then that
    direct survivor alone, its stage `retired`, and none of the codes it was merged into."""
    [result] = results(asked(released, [CHAINED]))

    assert result['replacements'] == [RETIRED_GONE | {'action': 'merge', 'date': '2012-02-01'}]


def test_an_active_code_the_file_merged_is_active_and_has_its_replacements(released: TestClient) -> None:
    """Given an active concept the file records a merge of, when it is asked, then the stage `active` with the
    replacement: neither the file nor the release is corrected."""
    assert results(asked(released, [LIVE_MERGED])) == [
        {
            'key': LIVE_MERGED,
            'outcome': 'found',
            'stage': 'active',
            'replacements': [_replacement(ALPHA, 'Alpha', '2018-03-02')],
        }
    ]


@pytest.mark.parametrize(
    ('code', 'replacements'),
    [(MERGED_AWAY, [_replacement(BETA, 'Beta', '2015-02-01')]), (CREATED_ONLY, [])],
    ids=['merged away', 'a create row alone'],
)
def test_a_code_with_rows_and_no_concept_is_found_without_a_stage(
    released: TestClient, code: str, replacements: list[dict[str, Any]]
) -> None:
    """Given a code the file has rows of and the release no concept of, when it is asked, then `found` with no
    `stage` member at all, and its replacements, which may be none."""
    assert results(asked(released, [code])) == [{'key': code, 'outcome': 'found', 'replacements': replacements}]


@pytest.mark.parametrize(
    ('code', 'stage'),
    [(QUIET, 'active'), (UNMERGED, 'active'), (RETIRED_UNMERGED, 'retired')],
    ids=['no row', 'rows, no merge into another code', 'retired with a reference'],
)
def test_a_concept_the_file_merges_into_nothing_is_found_with_an_empty_list(
    released: TestClient, code: str, stage: str
) -> None:
    """Given a concept without a row, or with rows none of which is a merge into another code, when it is asked, then
    `found` with its `stage` and `replacements` empty."""
    assert results(asked(released, [code])) == [{'key': code, 'outcome': 'found', 'stage': stage, 'replacements': []}]


def test_a_release_built_without_history_refuses_the_whole_request_where_one_with_it_says_not_found(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given the release with its history file and a second version built without one, when replacements are asked of
    the second for a held code, an unheld one, no code at all or all three, then 404 `history-not-published` naming that
    state and the file it lacks; the first answers the unheld code `not-found` with 200."""
    del reader
    first = _built(tmp_path / 'with', FIXTURE_VERSION, LINES)
    second = _built(tmp_path / 'without', SYNTHETIC_VERSION, None)
    _ = load_current(database, first, second)
    missing = f'subset_cumulative_history_{SYNTHETIC_VERSION}.zip'

    with TestClient(create_app(), follow_redirects=False) as running:
        for keys in ([ALPHA], ['C900999'], ['not a code'], [ALPHA, 'C900999', 'not a code']):
            response = asked(running, keys, SYNTHETIC_VERSION)
            body = assert_problem(response, '/problems/history-not-published')
            assert body['state'] == STATE | {'version': SYNTHETIC_VERSION}, keys
            assert missing in body['detail'], keys
            assert_allowed_by_contract(response)
        assert results(asked(running, ['C900999'])) == [{'key': 'C900999', 'outcome': 'not-found'}]


def test_the_licence_is_the_historys_naming_the_history_file(released: TestClient) -> None:
    """Given a release, when a code's history and replacements are read, then both carry the same licence, whose
    attribution names the history file."""
    history = answered(released, f'{concept_path(ALPHA)}/history')['license']

    licence = asked(released, [ALPHA]).json().get('license')

    assert licence == history
    assert f'subset_cumulative_history_{FIXTURE_VERSION}.zip' in history['attribution']


def test_the_answer_is_never_stored_tagged_or_located(released: TestClient) -> None:
    """Given a request with an `If-None-Match` that would match anything, when it is answered, then 200
    `application/json` with `Cache-Control: no-store`, no `ETag` and no `Content-Location`."""
    response = released.post(replacements_path(), json={'codes': [ALPHA]}, headers={'If-None-Match': '*'})

    assert response.status_code == 200, response.text
    assert response.headers['content-type'].split(';')[0] == 'application/json'
    assert response.headers['cache-control'] == 'no-store'
    assert 'etag' not in response.headers
    assert 'content-location' not in response.headers


def test_current_reads_the_current_releases_rows_and_names_it(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given two loaded releases whose histories merge a code into different survivors, the first current, when it is
    asked from `current` and from the other by name, then each answer has that release's survivor and names its
    version, never `current`."""
    del reader
    first = _built(tmp_path / 'first', FIXTURE_VERSION, [f'{GONE}|merge|30-Nov-20|{ALPHA}'])
    second = _built(tmp_path / 'second', SYNTHETIC_VERSION, [f'{GONE}|merge|30-Nov-20|{BETA}'])
    _ = load_current(database, first, second)

    with TestClient(create_app(), follow_redirects=False) as running:
        for version, named, survivor in (
            ('current', FIXTURE_VERSION, ALPHA),
            (SYNTHETIC_VERSION, SYNTHETIC_VERSION, BETA),
        ):
            response = asked(running, [GONE], version)
            [result] = results(response)
            assert [item['code'] for item in result['replacements']] == [survivor], version
            assert response.json()['state']['version'] == named, version
            assert 'content-location' not in response.headers, version


@pytest.mark.parametrize('query', ['view=summary', 'view=full', 'limit=10', 'color=blue'])
def test_the_route_takes_no_query_parameter(released: TestClient, query: str) -> None:
    """Given any query parameter, the batch read's `view` included, then 400 `invalid-request`; without it the request
    is answered."""
    response = released.post(f'{replacements_path()}?{query}', json={'codes': [ALPHA]})

    _ = assert_problem(response, '/problems/invalid-request')
    assert asked(released, [ALPHA]).status_code == 200


def _keys_lines(number: int) -> list[str]:
    """The rows of the `number`th key of the cost test, by turns: two merges among splits; one merge and one into
    itself; splits alone; none."""
    code = f'C{3_000_000 + number}'
    splits = [f'{code}|split|13-Aug-10|C{4_000_000 + split}' for split in range(6)]
    merges = [f'{code}|merge|30-Nov-20|{ALPHA}', f'{code}|merge|30-Nov-20|{BETA}']
    itself = [merges[0], f'{code}|merge|30-Nov-20|{code}']
    return [[*splits, *merges], itself, splits, []][number % 4]


def test_the_rows_handed_to_the_service_are_those_of_the_keys_sent_however_many_other_codes_have(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given two releases whose histories hold the same rows of 100 keys, and N and 4N merges of other codes into the
    same survivors, when 25 and 100 keys are asked of each, then no query hands the service more rows than the merge
    rows of the keys sent, one for a key without any, and both releases hand the same (D26). It counts rows that reach
    the service, not PostgreSQL's work."""
    del reader
    own = [line for number in range(100) for line in _keys_lines(number)]
    states = [
        _built(
            tmp_path / version,
            version,
            own + [f'C{number}|merge|12-Aug-03|{ALPHA}' for number in range(5_000_000, 5_000_000 + others)],
        )
        for version, others in ((FIXTURE_VERSION, 10), (SYNTHETIC_VERSION, 40))  # within a release's bound
    ]
    _ = load_current(database, *states)
    versions = (FIXTURE_VERSION, SYNTHETIC_VERSION)

    with TestClient(create_app(), follow_redirects=False) as running:
        for version in versions:  # once uncounted, so what a connection asks only the first time is not counted
            _ = results(asked(running, [ALPHA], version))
        counted = rows_read(monkeypatch)
        for sent in (25, 100):
            keys = [f'C{3_000_000 + number}' for number in range(sent)]
            merges = [sum('|merge|' in line for line in _keys_lines(number)) for number in range(sent)]
            most = sum(max(rows, 1) for rows in merges)
            handed: list[list[int]] = []
            for version in versions:
                start = len(counted)
                found = results(asked(running, keys, version))
                handed.append(counted[start:])
                # a key's merge into itself is no replacement
                assert [len(result.get('replacements', [])) for result in found] == [
                    (2, 1, 0, 0)[number % 4] for number in range(sent)
                ]
            small, large = handed
            assert small == large, sent
            assert max(large) <= most, (sent, large)
