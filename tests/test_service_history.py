# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `GET /terminology/{t}@{v}/concepts/{code}/history` (A7, #48), through the service: the rows of the
release's history file for a code, the concepts they refer to, the two 404s and what a read costs. Every release and
history file is synthetic, and the expected answers are written here by hand from them.

The rules this route shares with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, 501, 503) are in
test_service_http.py and test_service_problems.py; two loaded states are in test_service_two_states.py.
"""

from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from fastapi.testclient import TestClient
import pytest

from oncospec.service import create_app
from tests.ncit_support import DEPRECATED
from tests.ncit_support import STATUS_LIST
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import write_history
from tests.service_support import answered
from tests.service_support import assert_conforms
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import rows_read
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

SUBJECT: Final = 'C900001'
SURVIVOR: Final = 'C900002'
OLD_PARENT: Final = 'C900003'
QUIET: Final = 'C900004'
"""A concept without a row."""
ABSENT: Final = 'C900009'
"""A code the release holds no concept of and no row of: only a reference names it."""
GONE_WITH_ROWS: Final = 'C900010'
CREATED_ONLY: Final = 'C900011'
FULL: Final = 'C900013'
"""A code with exactly 100 rows, the contract's `maxItems` of `events`."""
FILE_NAME: Final = 'subset_cumulative_history_26.09d.zip'
STATE: Final = {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}

SUBJECT_ITEM: Final = {'code': SUBJECT, 'name': 'Subject', 'stage': 'active'}
SURVIVOR_ITEM: Final = {'code': SURVIVOR, 'name': 'Survivor', 'stage': 'active'}
OLD_PARENT_ITEM: Final = {
    'code': OLD_PARENT,
    'name': 'Old Parent',
    'status': ['Retired_Concept'],
    'deprecated': True,
    'stage': 'retired',
}
QUIET_ITEM: Final = {'code': QUIET, 'name': 'Quiet', 'stage': 'active'}

LINES: Final = [
    f'{SUBJECT}|create|12-Aug-03|null',
    f'{GONE_WITH_ROWS}|create|12-Aug-03|null',
    f'{SUBJECT}|split|13-Aug-10|{SUBJECT}',
    f'{SUBJECT}|merge|30-Nov-20|{SURVIVOR}',
    f'{SUBJECT}|retire|01-Jan-10|{OLD_PARENT}',
    f'{SUBJECT}|merge|30-Nov-20|{SURVIVOR}',  # written again
    f'{SUBJECT}|split|31-Dec-20|{ABSENT}',
    f'{GONE_WITH_ROWS}|merge|01-Feb-15|{SURVIVOR}',
    f'{CREATED_ONLY}|create|05-Mar-26|null',
    f'{OLD_PARENT}|retire|01-Jan-10|K22',
    f'{OLD_PARENT}|retire|02-Jan-10|ROOT',
    *(f'{FULL}|split|05-May-12|C{number}' for number in range(2000000, 2000100)),
]


def _release(version: str = FIXTURE_VERSION) -> str:
    """The synthetic release: four concepts, the properties their entries need declared, and its list of statuses."""
    declarations = (
        declaration('owl:AnnotationProperty', 'P108', 'Preferred_Name')
        + declaration('owl:AnnotationProperty', 'P310', 'Concept_Status')
        + STATUS_LIST
    )
    concepts = (
        klass(SUBJECT, '<P108>Subject</P108>')
        + klass(SURVIVOR, '<P108>Survivor</P108>')
        + klass(OLD_PARENT, '<P108>Old Parent</P108><P310>Retired_Concept</P310>', DEPRECATED)
        + klass(QUIET, '<P108>Quiet</P108>')
    )
    return document(declarations + concepts, version=version)


def history_path(code: str, version: str = FIXTURE_VERSION) -> str:
    return f'{concept_path(code, version)}/history'


def _event(action: str, date: str, reference: dict[str, Any] | None = None) -> dict[str, Any]:
    return {'action': action, 'date': date} | ({} if reference is None else {'reference': reference})


@pytest.fixture
def released(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the synthetic 26.09d and its history file of `LINES`."""
    del reader
    state = build_document(tmp_path, _release(), history=write_history(tmp_path, *LINES))
    _ = load_current(database, state)
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def test_a_codes_rows_are_served_once_each_in_the_files_order_with_their_references_as_the_release_holds_them(
    released: TestClient,
) -> None:
    """Given a code with rows of all four actions, among other codes' rows, one row written twice and one dated before
    the row above it, when its history is read, then 200 as the contract states, exactly the state, licence, concept,
    events, `predecessors` and `notIncluded`; no predecessor, as no other code was
    merged into it; the events in the file's order, the repeated one once, a `null` reference as neither `reference`
    nor `referenceText`, and each other reference (the code itself included) as the concept with `stage`, or as its
    code alone where the release holds no concept of it."""
    response = released.get(history_path(SUBJECT))

    assert response.status_code == 200, response.text
    assert_conforms(response, 'history')
    body = response.json()
    assert set(body) == {'state', 'license', 'concept', 'events', 'predecessors', 'notIncluded'}
    assert body['predecessors'] == []
    assert body['state'] == STATE
    assert body['concept'] == SUBJECT_ITEM
    assert body['notIncluded'] == ['modify']
    assert body['events'] == [
        _event('create', '2003-08-12'),
        _event('split', '2010-08-13', SUBJECT_ITEM),
        _event('merge', '2020-11-30', SURVIVOR_ITEM),
        _event('retire', '2010-01-01', OLD_PARENT_ITEM),
        _event('split', '2020-12-31', {'code': ABSENT}),
    ]


def _merged(item: dict[str, Any], date: str) -> dict[str, Any]:
    return item | {'action': 'merge', 'date': date}


def test_a_code_names_the_codes_merged_into_it_by_date_then_number_as_the_release_holds_them(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given merge rows of other codes that name a code, one written again, among the code's own merge row and a split
    and a retire that name it, when its history is read, then 200 as the contract states and `predecessors` holds each
    merge into it once and nothing else, ordered by date and then by the code's number, each code as a list names its
    concept, or alone where the release holds none."""
    del reader
    history = write_history(
        tmp_path,
        f'C1000000|merge|30-Nov-20|{SURVIVOR}',
        f'{OLD_PARENT}|merge|30-Nov-20|{SURVIVOR}',
        f'{OLD_PARENT}|merge|30-Nov-20|{SURVIVOR}',
        f'{SURVIVOR}|merge|30-Nov-20|{SURVIVOR}',
        f'{SUBJECT}|split|30-Nov-20|{SURVIVOR}',
        f'{QUIET}|retire|30-Nov-20|{SURVIVOR}',
        f'{GONE_WITH_ROWS}|merge|01-Feb-15|{SURVIVOR}',
    )
    _ = load_current(database, build_document(tmp_path, _release(), history=history))

    with TestClient(create_app(), follow_redirects=False) as running:
        response = running.get(history_path(SURVIVOR))

    assert response.status_code == 200, response.text
    assert_conforms(response, 'history')
    assert response.json()['predecessors'] == [
        _merged({'code': GONE_WITH_ROWS}, '2015-02-01'),
        _merged(OLD_PARENT_ITEM, '2020-11-30'),
        _merged({'code': 'C1000000'}, '2020-11-30'),
    ]


def test_a_code_the_release_holds_no_concept_of_names_its_predecessors_too(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a code with rows and no concept that another code was merged into, when its history is read, then that code
    is its predecessor."""
    del reader
    history = write_history(
        tmp_path, f'{GONE_WITH_ROWS}|create|12-Aug-03|null', f'{SUBJECT}|merge|30-Nov-20|{GONE_WITH_ROWS}'
    )
    _ = load_current(database, build_document(tmp_path, _release(), history=history))

    with TestClient(create_app(), follow_redirects=False) as running:
        body = answered(running, history_path(GONE_WITH_ROWS))

    assert body['predecessors'] == [_merged(SUBJECT_ITEM, '2020-11-30')]


def test_a_retire_reference_that_is_no_concept_code_is_reference_text_as_written(released: TestClient) -> None:
    """Given retire rows whose reference is K22 and ROOT, when the history is read, then each has `referenceText` as
    written and no `reference`."""
    response = released.get(history_path(OLD_PARENT))

    assert response.status_code == 200, response.text
    assert_conforms(response, 'history')
    assert response.json()['events'] == [
        {'action': 'retire', 'date': '2010-01-01', 'referenceText': 'K22'},
        {'action': 'retire', 'date': '2010-01-02', 'referenceText': 'ROOT'},
    ]


@pytest.mark.parametrize(
    ('code', 'events'),
    [
        (GONE_WITH_ROWS, [_event('create', '2003-08-12'), _event('merge', '2015-02-01', SURVIVOR_ITEM)]),
        (CREATED_ONLY, [_event('create', '2026-03-05')]),
    ],
    ids=['merged away', 'a create row alone'],
)
def test_a_code_with_rows_and_no_concept_is_answered_with_its_code_alone_and_its_rows(
    released: TestClient, code: str, events: list[dict[str, Any]]
) -> None:
    """Given a code the file has rows of and the release no concept of, when its history is read, then 200, `concept`
    the code and nothing else, and its rows."""
    response = released.get(history_path(code))

    assert response.status_code == 200, response.text
    assert_conforms(response, 'history')
    body = response.json()
    assert body['concept'] == {'code': code}
    assert body['events'] == events


def test_a_concept_without_a_row_has_no_events(released: TestClient) -> None:
    """Given a concept the file has no row of, when its history is read, then 200 with `events` empty."""
    body = answered(released, history_path(QUIET))

    assert body['concept'] == QUIET_ITEM
    assert body['events'] == []


@pytest.mark.parametrize('code', ['C900999', ABSENT], ids=['nothing names it', 'only a reference names it'])
def test_a_code_with_neither_a_concept_nor_a_row_is_an_unknown_concept(released: TestClient, code: str) -> None:
    """Given a code the release holds no concept of and no row of, when its history is read, then 404
    `unknown-concept` naming the state, the code in its detail."""
    body = assert_problem(released.get(history_path(code)), '/problems/unknown-concept')

    assert body['state'] == STATE
    assert code in body['detail']


def test_a_release_built_without_history_says_so_for_every_code_where_one_with_it_says_unknown_concept(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given the release with its history file and a second version built without one, when the history of a concept
    and of a code neither holds is read on the second, then 404 `history-not-published` naming that state and the file
    it lacks; on the first, the code it does not hold is `unknown-concept`."""
    del reader
    with_file, without = tmp_path / 'with', tmp_path / 'without'
    with_file.mkdir()
    without.mkdir()
    first = build_document(with_file, _release(), history=write_history(with_file, *LINES))
    second = build_document(without, _release(SYNTHETIC_VERSION), history=None)
    _ = load_current(database, first, second)
    missing = f'subset_cumulative_history_{SYNTHETIC_VERSION}.zip'

    with TestClient(create_app(), follow_redirects=False) as running:
        for code in (SUBJECT, 'C900999'):
            response = running.get(history_path(code, SYNTHETIC_VERSION))
            body = assert_problem(response, '/problems/history-not-published')
            assert body['state'] == STATE | {'version': SYNTHETIC_VERSION}, code
            assert missing in body['detail'], code
        _ = assert_problem(running.get(history_path('C900999')), '/problems/unknown-concept')


def test_the_licence_is_the_concepts_with_the_history_file_named_in_its_attribution(released: TestClient) -> None:
    """Given a release, when a concept and its history are read, then the history's licence has A2's `spdx`, `url` and
    `statedBy`, and its attribution holds A2's and the history file's name."""
    concept = answered(released, concept_path(SUBJECT))['license']

    licence = answered(released, history_path(SUBJECT))['license']

    assert {key: licence[key] for key in ('spdx', 'url', 'statedBy')} == {
        key: concept[key] for key in ('spdx', 'url', 'statedBy')
    }
    assert concept['attribution'] in licence['attribution']
    assert FILE_NAME in licence['attribution']


def test_the_attribution_names_the_file_as_evs_does_whatever_the_operator_called_it(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release built from its history file under another name, when a history is read, then the attribution
    names the file as EVS publishes it, and not the name on the operator's disk."""
    del reader
    renamed = write_history(tmp_path, *LINES).rename(tmp_path / 'history (1).zip')
    _ = load_current(database, build_document(tmp_path, _release(), history=renamed))

    with TestClient(create_app(), follow_redirects=False) as running:
        attribution = answered(running, history_path(SUBJECT))['license']['attribution']

    assert FILE_NAME in attribution
    assert 'history (1)' not in attribution


def test_exactly_a_hundred_rows_of_one_code_are_all_served(released: TestClient) -> None:
    """Given a code with 100 rows, the most a release is built with, when its history is read, then all of them in the
    file's order."""
    response = released.get(history_path(FULL))

    assert response.status_code == 200, response.text
    assert_conforms(response, 'history')
    assert response.json()['events'] == [
        _event('split', '2012-05-05', {'code': f'C{number}'}) for number in range(2000000, 2000100)
    ]


def test_current_answers_what_the_pinned_version_answers(released: TestClient) -> None:
    """Given the release current, when a code's history is read as `current` and pinned, then the same body."""
    pinned = released.get(history_path(SUBJECT))
    current = released.get(history_path(SUBJECT, 'current'))

    assert (pinned.status_code, current.status_code) == (200, 200), current.text
    assert current.content == pinned.content


@pytest.mark.parametrize('query', ['view=full', 'limit=10', 'cursor=W10', 'color=blue'])
def test_the_history_takes_no_query_parameter(released: TestClient, query: str) -> None:
    """Given any query parameter on a history, then 400 `invalid-request`; without it the history is answered."""
    _ = assert_problem(released.get(f'{history_path(SUBJECT)}?{query}'), '/problems/invalid-request')

    assert released.get(history_path(SUBJECT)).status_code == 200


def test_a_read_of_a_codes_history_is_handed_no_more_rows_however_many_other_codes_have(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given two releases whose histories hold the same three rows of a code, and N and 4N rows of other codes that
    all refer to it, when the code's history is read on each, then no query hands the service more rows than the code
    has, and both reads are handed the same (D26). It counts rows that reach the service, not PostgreSQL's work."""
    del reader
    own = [
        f'{SUBJECT}|create|12-Aug-03|null',
        f'{SUBJECT}|merge|30-Nov-20|{SURVIVOR}',
        f'{SUBJECT}|split|31-Dec-20|{ABSENT}',
    ]
    states: list[Path] = []
    for version, others in ((FIXTURE_VERSION, 25), (SYNTHETIC_VERSION, 100)):
        directory = tmp_path / version
        directory.mkdir()
        lines = own + [f'C{number}|merge|12-Aug-03|{SUBJECT}' for number in range(3000000, 3000000 + others)]
        history = write_history(directory, *lines, version=version)
        states.append(build_document(directory, _release(version), history=history))
    _ = load_current(database, *states)

    with TestClient(create_app(), follow_redirects=False) as running:
        urls = [history_path(SUBJECT, version) for version in (FIXTURE_VERSION, SYNTHETIC_VERSION)]
        for url in urls:  # once uncounted, so what a connection asks only the first time is not counted
            assert len(answered(running, url)['events']) == len(own)
        counted = rows_read(monkeypatch)
        handed: list[list[int]] = []
        for url in urls:
            start = len(counted)
            assert len(answered(running, url)['events']) == len(own)
            handed.append(counted[start:])

    small, large = handed
    assert small == large
    assert max(large) <= len(own), large
