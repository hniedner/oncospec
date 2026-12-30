# pyright: reportAny=false, reportExplicitAny=false
"""`python -m scripts.check_a16 <Thesaurus.owl> <report.json> --base-url URL [--passes N] [--untimed]` (#49): the two
routes of a release's closed lists through HTTP, against the release file's own lists, timed.

The release is the OWL text below; the service is a fake of the two routes whose answers are stated by hand beside it,
served on a port behind `check_support.Front`, in which each fault is planted. Times come from a clock that moves only
when `Front` answers. What the check shares with A6's (the state, the licence, `current`, HEAD, the refusal of a
parameter) is held in test_check_a6.py; one fault of each is planted here, on one route, to show it is asked at all.

Not seen: the full release (that run is recorded by hand), and real durations. The last test runs the check against
the real service over the committed fixture.
"""

import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest

from oncospec.service import create_app
from scripts import check_a16
from tests.check_support import ReleaseRun
from tests.check_support import release_run
from tests.check_support import send_json
from tests.ncit_support import closed_list
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.service_support import serving
from tests.store_support import FIXTURE

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

type Body = dict[str, Any]
type Edit = Callable[[Body], object]

ROOT: Final = '/terminology/ncit@26.09d'
STATUSES: Final = 'concept-statuses'
TYPES: Final = 'semantic-types'
CONCEPTS: Final = (
    klass('C1', '<P106>Steroid</P106>', '<P106>Virus</P106>')
    + klass('C2', '<P106>Lipid</P106>')
    + klass('C3', '<P106>Steroid</P106>')
)
RELEASE: Final = document(
    closed_list('Neoplastic_Status-enum', 'Benign')
    + closed_list('Concept_Status-enum', 'Retired_Concept', 'Header_Concept')
    + CONCEPTS
    + closed_list('Semantic_Type-enum', 'Virus', 'Gene &amp; Genome', 'Activity')
)
"""Its lists are out of alphabetical order, one stands after the concepts, and one is of another property."""


def answers() -> dict[str, Body]:
    """The two routes' answers for `RELEASE`, by hand."""
    shared = {'state': {'terminology': 'ncit', 'version': '26.09d'}, 'license': {'spdx': 'CC-BY-4.0'}}
    return {
        STATUSES: {**shared, 'conceptStatuses': ['Retired_Concept', 'Header_Concept']},
        TYPES: {
            **shared,
            'semanticTypes': ['Virus', 'Gene & Genome', 'Activity'],
            'unlisted': ['Lipid', 'Steroid'],
        },
    }


class Fake:
    """The two routes as an ASGI app, pinned and `current`. `plant` may replace any answer's status and body."""

    def __init__(self) -> None:
        self.answers: dict[str, Body] = answers()
        self.plant: Callable[[str, str, int, Body], tuple[int, Body]] = lambda _method, _url, status, body: (
            status,
            body,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        del receive
        if scope['type'] != 'http':
            return
        query = scope['query_string'].decode()
        url = scope['path'] + (f'?{query}' if query else '')
        answer: tuple[int, Body] = (200, self.answers[scope['path'].rpartition('/')[2]])
        if query:
            answer = (400, {'type': '/problems/invalid-request'})
        status, body = self.plant(scope['method'], url, *answer)
        await send_json(send, status, body, '"e"')


type Run = ReleaseRun[Fake]


@pytest.fixture
def check(tmp_path: Path) -> Iterator[Run]:
    with release_run(check_a16.main, RELEASE, Fake(), tmp_path) as run:
        yield run


def failed(run: Run, *failures: str) -> None:
    """The check fails with exactly `failures`."""
    status, report = run('--passes', '1', '--untimed')
    assert (status, report['failures']) == (1, list(failures))


def test_a_service_that_agrees_passes_and_the_report_holds_the_figures(check: Run) -> None:
    """Given a service that answers what the file holds, when the check runs, then it exits 0 and reports, for each
    route, the values of each list, the answer's size and the timed requests, and each type outside the list with the
    number of its entries."""
    status, report = check('--passes', '2')

    assert (status, report['failures']) == (0, [])
    assert report[STATUSES]['values'] == {'conceptStatuses': 2}
    assert report[TYPES]['values'] == {'semanticTypes': 3, 'unlisted': 2}
    assert report['unlisted'] == {'Lipid': 1, 'Steroid': 2}
    assert [report[route]['bytes'] for route in (STATUSES, TYPES)] == [len(json.dumps(b)) for b in answers().values()]
    assert [report[route]['read']['n'] for route in (STATUSES, TYPES)] == [2, 2]
    assert report['state'] == {'terminology': 'ncit', 'version': '26.09d'}
    assert (report['limit_ms'], report['timed'], report['reading_seconds'] >= 0) == (300, True, True)


def test_a_file_without_the_lists_expects_answers_without_them(check: Run) -> None:
    """Given a file that declares neither list, though its concepts hold types, when the service serves lists all the
    same, then the check fails naming the members of each route; when it serves none, the check passes."""
    without = document(CONCEPTS)
    status, report = check('--passes', '1', '--untimed', release=without)
    assert status == 1
    assert [line.split(' [')[0] for line in report['failures']] == [
        f'{route}: pinned: members' for route in (STATUSES, TYPES)
    ]

    for body in check.fake.answers.values():
        for member in ('conceptStatuses', 'semanticTypes', 'unlisted'):
            _ = body.pop(member, None)
    status, report = check('--passes', '1', '--untimed', release=without)

    assert (status, report['failures'], report['unlisted']) == (0, [], {})
    assert [report[route]['values'] for route in (STATUSES, TYPES)] == [{}, {}]


FAULTS: Final[dict[str, tuple[str, Edit, list[str]]]] = {
    'a status missing': (
        STATUSES,
        lambda body: body['conceptStatuses'].remove('Header_Concept'),
        ["conceptStatuses 'Header_Concept': missing"],
    ),
    'a type extra': (
        TYPES,
        lambda body: body['semanticTypes'].append('Steroid'),
        ["semanticTypes 'Steroid': not expected from the file"],
    ),
    'a type twice': (
        TYPES,
        lambda body: body['semanticTypes'].append('Virus'),
        ["semanticTypes 'Virus': served twice"],
    ),
    'types in another order': (
        TYPES,
        lambda body: body['semanticTypes'].sort(),
        ['semanticTypes: not in the expected order'],
    ),
    'a type outside the list not named': (
        TYPES,
        lambda body: body['unlisted'].remove('Steroid'),
        ["unlisted 'Steroid': missing"],
    ),
    'the list null': (TYPES, lambda body: body.update(semanticTypes=None), ['semanticTypes: not a list']),
}


@pytest.mark.parametrize(('route', 'edit', 'failures'), list(FAULTS.values()), ids=list(FAULTS))
def test_a_fault_in_a_list_fails_naming_the_route_and_the_value(
    check: Run, route: str, edit: Edit, failures: list[str]
) -> None:
    """Given one route's answer, pinned and current, with one fault, when the check runs, then it exits 1 and names
    the route and the fault and nothing else."""
    _ = edit(check.fake.answers[route])

    failed(check, *(f'{route}: {failure}' for failure in failures))


@pytest.mark.parametrize(
    ('method', 'target', 'failure'),
    [
        ('GET', f'/terminology/ncit@current/{TYPES}', 'current: HTTP 503'),
        ('HEAD', f'{ROOT}/{TYPES}', 'HEAD: HTTP 503 with ETag "e", GET has ETag "e"'),
        (
            'GET',
            f'{ROOT}/{TYPES}?cursor=x',
            f"HTTP 503 None 'None', not 400 /problems/invalid-request naming [], for {ROOT}/{TYPES}?cursor=x",
        ),
    ],
    ids=['current', 'HEAD', 'a query parameter'],
)
def test_the_rules_every_route_shares_are_asked_of_these_too(
    check: Run, method: str, target: str, failure: str
) -> None:
    """Given one request of the types' route answered with 503, when the check runs, then it names that request."""
    check.fake.plant = lambda how, url, status, body: (503, {}) if (how, url) == (method, target) else (status, body)

    failed(check, f'{TYPES}: {failure}')


@pytest.mark.parametrize(('options', 'status'), [((), 1), (('--untimed',), 0)], ids=['timed', 'untimed'])
def test_each_routes_p95_is_held_to_the_limit(check: Run, options: tuple[str, ...], status: int) -> None:
    """Given the types' timed reads over 300 ms and the statuses' fast, when the check runs, then only a timed run
    fails, naming the types' route and its p95."""
    check.front.seconds = lambda url, times: 0.301 if url == f'{ROOT}/{TYPES}' and times >= 2 else 0.001

    got, report = check('--passes', '3', *options)

    assert got == status
    late = f'{TYPES}: the pinned read: p95 301.0 ms, over the limit of 300.0 ms'
    assert report['failures'] == ([late] if status else [])


@pytest.mark.usefixtures('loaded', 'reader')
def test_the_service_over_the_committed_fixture_passes(tmp_path: Path) -> None:
    """Given the real service over the fixture, whose file lists six statuses and declares no list of semantic types,
    when the check runs, then it passes: six statuses, and no list of types."""
    report = tmp_path / 'report.json'

    with serving(create_app()) as port:
        url = f'http://127.0.0.1:{port}'
        status = check_a16.main([str(FIXTURE), str(report), '--base-url', url, '--passes', '1', '--untimed'])

    found = json.loads(report.read_text(encoding='utf-8'))
    assert (status, found['failures']) == (0, [])
    assert (found[STATUSES]['values'], found[TYPES]['values']) == ({'conceptStatuses': 6}, {})


@pytest.mark.parametrize(
    'ending', ['<rdf:rest rdf:resource="http://example.org/more"/>', ''], ids=['goes on at another place', 'just stops']
)
def test_a_list_the_check_cannot_read_to_its_end_stops_it(tmp_path: Path, ending: str) -> None:
    """Given a file whose lists do not say that they end, then the check has nothing to compare a whole answer with."""
    source = tmp_path / 'source.owl'
    end = '<rdf:rest rdf:resource="http://www.w3.org/1999/02/22-rdf-syntax-ns#nil"/>'
    assert end in RELEASE
    _ = source.write_text(RELEASE.replace(end, ending), encoding='utf-8')

    with pytest.raises(ValueError, match='Status-enum: its list is not read to an end'):
        _ = check_a16.read_release(source)
