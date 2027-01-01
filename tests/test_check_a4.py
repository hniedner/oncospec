# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_a4 <state-dir> <cut.json> <report.json> --base-url URL [--passes N] [--untimed]` (#35):
A4's parents and children (#35), and ancestors and descendants (#36), through HTTP on a loaded state, against the
reference reading and recordings, timed.

The state is the synthetic hierarchy with C3262 and C4817 declared, and C700000 at depth 3 below C4817
(`tests/hierarchy_support.py`), served by the
real service on a port; in front of it stands `Front`, which records every request and can change an answer, so each
failure the script must find is planted where the script reads it. The cut of recordings is the test's own. Times come
from a clock the test makes, which moves only when `Front` answers: no real time is asserted.

Contract with the script: `main(argv) -> int`; it times a page with `time.perf_counter`, reads the load with
`os.getloadavg`, warms every list up before the first timed pass, and calls `Reference.parents`, `.children`,
`.ancestors` and `.descendants` through the class. The report (`reports.finish`) holds `failures`; `machine.load` with
`start`, `before` and `after`; `lists.parents` and `lists.children`, each with `n`, `p50`, `p95`, `p99`, `max`
(milliseconds) and `recorded` (recorded concepts compared); and `most_children` and `most_parents`, ten entries each of
`code`, `total` and `pages`. What ancestors and descendants add is stated in the script's docstring.

A4's paths (#37), the contract of this part, written before its code. The same run also walks these lists, each walk a
concept and `paths`, against `Reference.paths(code, offset=, limit=100)`: the concepts of the state with the most paths
to a root (the first whole, and the ten with the most; counted as paths over the distinct parent pairs of
`parents.jsonl`, a tie to the lower code number), the concept with the longest path (tied alike), and the codes of
`<cut.json>` that the state has. A page agrees when `paths` (each `{"codes": [...]}`), `concepts` (every code on the
page once, by number, A4's item), `total` and `next`/`nextCursor` are the reference's; a path is served once and the
walk holds `total`. Unless `--untimed`, the p95 of all paths pages and, on a line of its own, of the pages of the
concept with the most paths are each held to `LIMIT_MS`. The report adds `lists.paths`; `most_paths`, ten entries of
`code`, `total`, `pages`; `longest_path`, its `code`, `length` (concepts on the longest path), `total`, `pages`; and
`worst_paths`, the most-paths concept's `code`, `total`, `pages` and timed summary (`n`, `p50`, `p95`, `p99`, `max`).

Not seen: the full release and the committed recordings (that run is recorded by hand), and real durations.
"""

import base64
import dataclasses
import http.client
import json
import math
import os
import platform
import socket
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qsl
from urllib.parse import urlsplit

import pytest

from oncospec import hierarchy as stored_hierarchy
from oncospec.hierarchy import PathPage
from oncospec.hierarchy import ReachedPage
from oncospec.hierarchy import Related
from oncospec.hierarchy import RelatedPage
from oncospec.queries import QueryError
from oncospec.service import batch
from oncospec.service import create_app
from oncospec.service import hierarchy
from oncospec.service import terminology
from scripts import check_a4
from scripts.reference_queries import Reference
from tests.check_support import WRONG_TYPES
from tests.check_support import Front
from tests.check_support import Run
from tests.check_support import with_wrong_types
from tests.hierarchy_support import BOTH
from tests.hierarchy_support import BOUNDED
from tests.hierarchy_support import BROAD
from tests.hierarchy_support import CHILDREN
from tests.hierarchy_support import DEEP
from tests.hierarchy_support import STEP
from tests.hierarchy_support import load_hierarchy
from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from asyncpg.pool import PoolConnectionProxy

    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

ROUTES: Final = ('parents', 'children')
PREFIX: Final = '/terminology/ncit@26.09d/concepts/'
PAGE: Final = 100

# Worked out from the synthetic state's description and the fixture's OWL: (total, pages) by code.
MOST_CHILDREN: Final = {
    'C7': (205, 3),
    'C9': (100, 1),
    'C3': (2, 1),
    'C100': (2, 1),
    'C4835': (2, 1),
    **dict.fromkeys(('C20', 'C30', 'C101', 'C102', 'C103'), (1, 1)),
}
"""C7135, a parent of four fixture concepts, is no concept; of the many with one child the lowest numbers are in."""
MOST_PARENTS: Final = {
    'C6': (101, 2),
    'C8': (4, 1),
    **dict.fromkeys(('C4835', 'C6621', 'C6622', 'C8801'), (3, 1)),
    **dict.fromkeys(('C100', 'C101', 'C102', 'C103'), (2, 1)),
}
"""C188 has three parent rows but two parents, so it is not among them."""
CUT_ONLY: Final = ('C2991', 'C3810', BOTH)
"""The cut's concepts that neither ten holds."""
CHOSEN: Final = set(MOST_CHILDREN) | set(MOST_PARENTS) | set(CUT_ONLY)

type Walk = tuple[str, str, int | None]
"""A list walked: its concept, its name and its `maxDepth`."""

MOST_ANCESTORS: Final = {
    'C6': (103, 2),
    DEEP: (7, 1),
    **dict.fromkeys(('C8', 'C6621', 'C6622'), (6, 1)),
    'C2001': (4, 1),
    **dict.fromkeys(('C2000', 'C3810', 'C4835', 'C8801'), (3, 1)),
}
RECORDED_CONCEPTS: Final = (BOTH, 'C3810', 'C7', 'C2991', 'C4835')
"""The codes of `recorded()` the state has a concept for."""
ANCESTOR_WALKS: Final[set[Walk]] = {(code, 'ancestors', None) for code in (*MOST_ANCESTORS, *RECORDED_CONCEPTS)}
TOP_WHOLE: Final[Walk] = ('C7', 'descendants', None)
TOP_BOUNDED: Final[Walk] = ('C7', 'descendants', 2)
"""C7 has the most descendants, 207, the deepest at depth 2."""
DESCENDANT_WALKS: Final[set[Walk]] = {(BROAD, 'descendants', None), (BOUNDED, 'descendants', 2), TOP_WHOLE, TOP_BOUNDED}
MOST_PATHS: Final = {
    'C6': (201, 3),
    **dict.fromkeys(('C8', 'C6621', 'C6622', DEEP), (5, 1)),
    **dict.fromkeys(('C4835', 'C8801'), (3, 1)),
    **dict.fromkeys(('C100', 'C101', 'C102'), (2, 1)),
}
"""Paths to a root, not parents: C6621 has three parents and five paths. Of the many with two, the lowest numbers."""
LONGEST: Final = 'C2001'
"""Its longer path holds five concepts, more than any other concept's; it is not among the ten."""
PATH_WALKS: Final[set[Walk]] = {(code, 'paths', None) for code in (*MOST_PATHS, LONGEST, *RECORDED_CONCEPTS)}
WALKS: Final = (
    {(code, route, None) for code in CHOSEN for route in ROUTES} | ANCESTOR_WALKS | DESCENDANT_WALKS | PATH_WALKS
)
REACHED_PAGES: Final = {'ancestors': 14, 'descendants': 8, 'paths': 17}
"""The pages of one pass: 13 ancestors walks, C6's of two pages; C3262 1, C4817 1, C7 3 and 3 within depth 2; 15
paths walks, C6's of three pages."""


def _pairs(*pairs: tuple[str, bool]) -> list[dict[str, object]]:
    """Recorded parents as EVS writes them: `defining` only where it is true."""
    return [{'code': code, **({'defining': True} if defining else {})} for code, defining in pairs]


def recorded() -> dict[str, dict[str, Any]]:
    """The bodies of the test's cut, agreeing with the state, in an order that is not the answer's. C4835 records
    neither list; C12508 (a parent only) and C999999999 are no concepts of the state."""
    return {
        BOTH: {'parents': _pairs(('C9', False), ('C7', True), ('C7', False))},
        'C3810': {'parents': _pairs(('C27574', True), ('C3263', True))},
        'C7': {'children': [{'code': code} for code in reversed(CHILDREN)]},
        'C2991': {'parents': _pairs(('C7057', False)), 'children': []},
        'C4835': {},
        'C12508': {'parents': _pairs(('C1', False))},
        'C999999999': {'children': [{'code': 'C1'}]},
    }


UNRECORDED: Final[dict[str, dict[str, Any]]] = {code: {} for code in CUT_ONLY}
"""A cut that chooses the same concepts and records no list, so only the reference can fail a page."""


RECORDED_COMPARED: Final = {'parents': 3, 'children': 2}


@pytest.fixture
def check(
    database: Database,
    reader: Reader,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> Iterator[Run]:
    """The check against the served synthetic state; parametrized indirectly, with that many grandchildren of C7
    under C20 (`hierarchy_support`), which decides the widest depth."""
    del reader
    _ = load_hierarchy(database, tmp_path, declared=True, grandchildren=getattr(request, 'param', 0))
    front = Front(create_app())
    monkeypatch.setattr(time, 'perf_counter', lambda: front.now)
    with serving(front) as port:
        yield Run(check_a4.main, tmp_path / 'hierarchy', front, port, recorded)


def path_of(url: str) -> str:
    return url.split('?', maxsplit=1)[0]


def walk_of(url: str) -> Walk:
    """The walk a requested URL is a page of."""
    split = urlsplit(url)
    code, route = split.path.removeprefix(PREFIX).split('/')
    depth = dict(parse_qsl(split.query)).get('maxDepth')
    return code, route, None if depth is None else int(depth)


def pages(directory: Path, route: str) -> int:
    """The pages of the chosen concepts' `route` lists, an empty list being one."""
    reference = Reference(directory / 'hierarchy')
    query = reference.parents if route == 'parents' else reference.children
    return sum(max(1, math.ceil(query(code, limit=1).total / PAGE)) for code in CHOSEN)


def named(failures: list[str], code: str, route: str) -> None:
    """There is a failure, and each one names the concept and the list."""
    assert failures
    for failure in failures:
        assert code in failure.replace('/', ' ').replace(':', ' ').replace(',', ' ').split(), failure
        assert route in failure, failure


# --- a clean run: the set, the walks, the report ---


def test_a_run_on_a_state_that_agrees_passes_and_reports_the_twenty_and_the_recorded_concepts(check: Run) -> None:
    """Given a service, reference and recordings that agree, when the check runs, then it exits 0 with no failure and
    the report names the ten concepts with the most children and the ten with the most parents, each with its total
    and pages (ties by the lower number, related codes counted once, concepts only), and counts the recorded concepts
    compared per list (none for a recording without that list, or a code the state has no concept for). C24, a child of
    C7 with an annotation valued `true` that is not `owl:deprecated`, has the stage `active` to both (D45)."""
    lines = (check.directory / 'hierarchy' / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()
    [annotated] = [concept for concept in map(json.loads, lines) if concept['code'] == 'C24']
    flags = [(a['code'], a['value']) for a in annotated['annotations'] if a['value'] == 'true']
    assert flags == [('P363', 'true')]

    status, report = check('--passes', '1')

    assert report['failures'] == []
    assert status == 0
    for key, expected in (('most_children', MOST_CHILDREN), ('most_parents', MOST_PARENTS)):
        assert len(report[key]) == 10
        assert {entry['code']: (entry['total'], entry['pages']) for entry in report[key]} == expected, key
    assert {route: report['lists'][route]['recorded'] for route in ROUTES} == RECORDED_COMPARED


def test_the_report_of_a_clean_run_states_the_ancestors_and_descendants_it_walked(check: Run) -> None:
    """Given the same, when the check runs, then the report holds the two fixed walks, the concept with the most
    descendants (its whole walk, its pages that hold the widest depth apart from the rest, and its walk within the
    deepest depth),
    the ten with the most ancestors, and, by code number, the concepts deprecated without the status
    `Retired_Concept` (not C20, which has it, nor C22, which has it and is not deprecated)."""
    status, report = check('--passes', '1')

    assert (status, report['failures']) == (0, [])
    assert [(e['code'], e['max_depth'], e['total'], e['pages']) for e in report['fixed']] == [
        (BROAD, None, 2, 1),
        (BOUNDED, 2, 3, 1),
    ]
    most = report['most_descendants']
    assert (most['code'], most['total'], most['pages'], most['depth']) == ('C7', 207, 3, 2)
    assert (most['widest_depth'], most['widest_rows']) == (1, 205)
    assert (most['widest']['n'], most['rest']) == (3, {'n': 0})
    bounded = most['bounded']
    assert set(bounded) == {'max_depth', 'total', 'pages', 'n', 'p50', 'p95', 'p99', 'max'}
    assert (bounded['max_depth'], bounded['total'], bounded['pages'], bounded['n']) == (2, 207, 3, 3)
    assert len(report['most_ancestors']) == 10
    assert {e['code']: (e['total'], e['pages']) for e in report['most_ancestors']} == MOST_ANCESTORS
    assert report['deprecated_without_retired'] == [BOUNDED, STEP]


ALL_CONCEPTS: Final = Reference.concepts.fget
assert ALL_CONCEPTS is not None


@pytest.mark.parametrize('missing', [BROAD, BOUNDED])
def test_a_state_without_a_concept_the_rules_name_fails_naming_it(
    check: Run, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    """Given a state and a reference that lack C3262 or C4817 alike, when the check runs, then it ends, exits 1 and a
    failure names the code."""
    original = Reference.descendants

    def lacking(
        self: Reference, code: str, *, max_depth: int | None = None, after: tuple[int, str] | None = None, limit: int
    ) -> ReachedPage:
        if code == missing:
            raise QueryError(f'code {code!r} is not a concept of the state')
        return original(self, code, max_depth=max_depth, after=after, limit=limit)

    def refused(url: str, _times: int, body: Body) -> tuple[int, Body]:
        return (404, {}) if walk_of(url)[:2] == (missing, 'descendants') else (200, body)

    monkeypatch.setattr(Reference, 'descendants', lacking)
    monkeypatch.setattr(Reference, 'concepts', property(lambda self: ALL_CONCEPTS(self) - {missing}))
    check.front.change = refused

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert any(missing in failure for failure in report['failures']), report['failures']
    assert status == 1


@pytest.mark.parametrize(('options', 'passes'), [((), 5), (('--passes', '2'), 2)], ids=['default', 'two'])
def test_every_list_the_rules_give_is_walked_pinned_once_to_warm_up_and_once_a_pass(
    check: Run, options: tuple[str, ...], passes: int
) -> None:
    """Given the sets the rules give (parents and children of the cut's concepts and the twenty; descendants of C3262,
    of C4817 within depth 2 and of the concept with the most, whole and within its deepest depth; ancestors of the ten
    with the most and of the recorded concepts; paths of the ten with the most, of the one with the longest and of the
    recorded concepts), when the check runs, then every page of exactly those walks is asked
    of the pinned release once to warm up and once a pass, also where two rules give the walk, the timed ones on one
    connection, and the report counts the timed pages per list."""
    _, report = check(*options)

    urls = check.front.urls()
    assert all(url.startswith(PREFIX) for url in urls)
    assert {walk_of(url) for url in urls} == WALKS
    assert {urls.count(url) for url in urls} == {passes + 1}
    for route in ROUTES:
        expected = pages(check.directory, route)
        assert len({url for url in urls if path_of(url).endswith(f'/{route}')}) == expected
        assert report['lists'][route]['n'] == passes * expected
    for route, one_pass in REACHED_PAGES.items():
        assert len({url for url in urls if walk_of(url)[1] == route}) == one_pass
        assert report['lists'][route]['n'] == passes * one_pass
    warm = len(set(urls))
    assert len({port for _url, port in check.front.seen[warm:]}) == 1


def test_a_kept_alive_connection_the_server_closed_while_the_check_compared_is_opened_again(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a server that closes the kept-alive connection while the check compares a list with the reference (as
    uvicorn does after five idle seconds, and reading the full release's documents takes longer), when the next list
    is asked for, then the check connects again and asks once more: the run is clean, as if nothing had closed."""
    original = http.client.HTTPConnection.getresponse
    calls: list[int] = []

    def closed_once(self: http.client.HTTPConnection) -> http.client.HTTPResponse:
        calls.append(1)
        if len(calls) == 3:  # the warm-up of the second list, after the first one was compared
            self.close()
            raise http.client.RemoteDisconnected('Remote end closed connection without response')
        return original(self)

    monkeypatch.setattr(http.client.HTTPConnection, 'getresponse', closed_once)

    status, report = check('--passes', '1')

    assert report['failures'] == []
    assert status == 0


def test_the_report_holds_the_load_at_the_start_before_the_passes_and_after_them(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a load average that reads as the number of requests the service has had, when the check runs, then
    `machine.load` holds it at the start (none), before the passes (every page once) and after them (all)."""
    monkeypatch.setattr(os, 'getloadavg', lambda: (float(len(check.front.seen)),) * 3)

    _, report = check('--passes', '2')

    total = len(check.front.seen)
    load = report['machine']['load']
    assert {point: load[point] for point in ('start', 'before', 'after')} == {
        'start': [0.0] * 3,
        'before': [total / 3] * 3,
        'after': [float(total)] * 3,
    }


@pytest.mark.parametrize(
    ('options', 'passes', 'timed'),
    [(('--passes', '2'), 2, True), (('--passes', '1', '--untimed'), 1, False)],
    ids=['timed', 'untimed'],
)
def test_the_report_says_what_was_run_and_on_which_machine(
    check: Run, monkeypatch: pytest.MonkeyPatch, options: tuple[str, ...], passes: int, timed: bool
) -> None:
    """Given a run, then the report names the state read, the passes, whether they were held to the limit, the limit,
    the number of concepts walked, and the machine's platform and processors."""
    monkeypatch.setattr(platform, 'platform', lambda: 'a test platform')
    monkeypatch.setattr(os, 'cpu_count', lambda: 3)

    _, report = check(*options)

    assert {key: report[key] for key in ('state', 'passes', 'timed', 'limit_ms', 'concepts')} == {
        'state': {'terminology': 'ncit', 'version': '26.09d'},
        'passes': passes,
        'timed': timed,
        'limit_ms': 300.0,
        'concepts': len({code for code, _, _ in WALKS}),
    }
    assert (report['machine']['platform'], report['machine']['cpus']) == ('a test platform', 3)


@pytest.mark.parametrize('suffix', ['/', '/APEX', '/APEX/'], ids=['a slash', 'a prefix', 'a prefix and a slash'])
def test_a_base_url_with_a_path_is_asked_below_that_path(check: Run, suffix: str) -> None:
    """Given a service served below a path (or at the root), when `--base-url` names it, with or without a trailing
    slash, then every page is asked for below that path and the run is clean."""
    check.front.mount = suffix.rstrip('/')
    check.url += suffix

    status, report = check('--passes', '1', '--untimed')

    assert report['failures'] == []
    assert status == 0


@pytest.mark.parametrize(
    ('base_url', 'host', 'port'),
    [
        ('http://127.0.0.1', '127.0.0.1', 80),
        ('http://:{port}', '127.0.0.1', None),
        ('http://localhost:{port}', 'localhost', None),
    ],
    ids=['no port: 80', 'no host: this machine', 'the host named'],
)
def test_the_pages_are_asked_of_the_host_and_port_the_base_url_names(
    check: Run, monkeypatch: pytest.MonkeyPatch, base_url: str, host: str, port: int | None
) -> None:
    """Given a `--base-url` that leaves out its port or its host, or names a host, when the check runs, then it
    connects to that host and port, to port 80 or to 127.0.0.1 where they are left out. A connection to port 80 is led
    to the test's service, so nothing has to listen there."""
    served = int(check.url.rsplit(':', 1)[1])
    original = socket.create_connection
    asked: set[tuple[str, int]] = set()

    def connect(
        address: tuple[str, int], timeout: float | None, source: tuple[str, int] | None = None
    ) -> socket.socket:
        asked.add(address)
        return original((address[0], served if address[1] == 80 else address[1]), timeout, source)

    monkeypatch.setattr(socket, 'create_connection', connect)
    check.url = base_url.format(port=served)

    status, _ = check('--passes', '1', '--untimed')

    assert status == 0
    assert asked == {(host, served if port is None else port)}


def test_every_page_is_waited_for_only_so_long(check: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given the check's requests, when each answer is awaited, then the socket has a time limit, so a server that
    stops answering ends the run instead of holding it for ever. The bound itself is not asserted."""
    original = http.client.HTTPConnection.getresponse
    limits: list[float | None] = []

    def limited(self: http.client.HTTPConnection) -> http.client.HTTPResponse:
        limits.append(self.sock.gettimeout())
        return original(self)

    monkeypatch.setattr(http.client.HTTPConnection, 'getresponse', limited)

    status, _ = check('--passes', '1', '--untimed')

    assert status == 0
    assert limits
    assert None not in limits


def test_a_gateways_error_page_on_every_request_of_a_list_is_a_failure_and_the_report_is_written(check: Run) -> None:
    """Given every request for parents answered 502 with an HTML page, when the check runs timed, then it exits 1 with
    failures naming that list, and the report says that no page of it was timed or compared."""
    check.front.gateway = lambda url: path_of(url).endswith('/parents')

    status, report = check('--passes', '1', bodies=UNRECORDED)

    assert status == 1
    assert report['lists']['parents'] == {'n': 0, 'recorded': 0}
    assert report['failures']
    assert all('parents' in failure and '502' in failure for failure in report['failures'])


@pytest.mark.parametrize(
    ('arguments', 'code', 'said'),
    [
        (('state', 'cut', 'report', '--base-url', 'http://127.0.0.1', '--passes', '0'), 2, '0: at least 1'),
        (('state', 'cut', 'report'), 2, '--base-url'),
        (('--help',), 0, 'lists through HTTP'),
    ],
    ids=['no pass at all', 'no base URL', 'help'],
)
def test_the_command_line_refuses_what_it_cannot_run_and_says_what_it_does(
    capsys: pytest.CaptureFixture[str], arguments: tuple[str, ...], code: int, said: str
) -> None:
    """Given `--passes 0` or no `--base-url`, then a usage error that says why, before any file is read; given
    `--help`, then what the script checks."""
    with pytest.raises(SystemExit) as stopped:
        _ = check_a4.main(list(arguments))

    assert stopped.value.code == code
    output = capsys.readouterr()
    assert said in ' '.join((output.out + output.err).split())


# --- a planted difference ---

type Body = dict[str, Any]


def _drop(body: Body) -> None:
    del body['children'][1]


def _edges(body: Body) -> None:
    body['parents'][0]['edges'] = ['stated']


def _count(body: Body) -> None:
    body['children'][1]['childCount'] += 1


def _name(body: Body) -> None:
    body['children'][1]['name'] = 'Something else'


def _not_deprecated(body: Body) -> None:
    del body['children'][0]['deprecated']


def _invented_name(body: Body) -> None:
    body['parents'][1]['name'] = 'Invented'


def _total(body: Body) -> None:
    body['total'] += 1


def _cursor(body: Body) -> None:
    body['nextCursor'] = 'AAAA'


def _cut_short(body: Body) -> None:
    body['next'] = body['nextCursor'] = None


DIFFERENCES: Final[dict[str, tuple[str, str, str, Callable[[Body], None]]]] = {
    'an item of the second page dropped': ('C7', 'children', CHILDREN[100], _drop),
    'edges changed': (BOTH, 'parents', 'C7', _edges),
    'a number of children off by one': ('C7', 'children', 'C20', _count),
    'a name changed on the second page': ('C7', 'children', CHILDREN[100], _name),
    'deprecation left out': ('C7', 'children', 'C20', _not_deprecated),
    'a name for a code without a concept': ('C3810', 'parents', 'C3263', _invented_name),
    'the total off by one on the third page': ('C7', 'children', CHILDREN[200], _total),
    'nextCursor not the cursor of next': ('C7', 'children', 'C20', _cursor),
    'a nextCursor on the last page': ('C7', 'children', CHILDREN[200], _cursor),
    'the list ends silently after a page': ('C7', 'children', 'C20', _cut_short),
}
"""The concept, the list, the first code of the page changed, and the change."""


@pytest.mark.parametrize(('code', 'route', 'first', 'change'), DIFFERENCES.values(), ids=DIFFERENCES.keys())
def test_a_page_that_differs_from_the_reference_fails_naming_the_concept_and_the_list(
    check: Run, code: str, route: str, first: str, change: Callable[[Body], None]
) -> None:
    """Given one page of one list answered otherwise than the reference reads it, when the check runs, then it exits 1
    and its failures name that concept and list, and nothing else."""
    planted: list[str] = []

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if path_of(url) == f'{PREFIX}{code}/{route}' and body[route][0]['code'] == first:
            change(body)
            planted.append(url)
        return 200, body

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert planted, 'the page this test changes was never asked for'
    named(report['failures'], code, route)
    assert status == 1


def test_a_next_on_an_exactly_full_last_page_fails_though_the_page_it_names_is_empty(check: Run) -> None:
    """Given C9's children, exactly one full page of 100, answered with a `next` and its cursor after the last item, so
    that the page it names is empty and ends the list, when the check runs, then it exits 1 naming C9's children."""

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if url == f'{PREFIX}C9/children':
            parts = ['children', 'ncit', '26.09d', 'C9', None, body['children'][-1]['code']]
            cursor = base64.urlsafe_b64encode(json.dumps(parts, separators=(',', ':')).encode()).rstrip(b'=').decode()
            body['nextCursor'] = cursor
            body['next'] = f'{PREFIX}C9/children?cursor={cursor}'
        return 200, body

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert any(path_of(url) == f'{PREFIX}C9/children' and 'cursor=' in url for url in check.front.urls())
    named(report['failures'], 'C9', 'children')
    assert status == 1


def test_a_failure_of_one_page_names_that_page_by_its_number(check: Run) -> None:
    """Given the third page of C7's children answered with another total, when the check runs, then every failure names
    page 3."""

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if path_of(url) == f'{PREFIX}C7/children' and body['children'][0]['code'] == CHILDREN[200]:
            _total(body)
        return 200, body

    check.front.change = plant

    _, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert report['failures']
    assert all('page 3:' in failure for failure in report['failures']), report['failures']


def test_a_total_that_the_walk_does_not_hold_fails_though_every_page_agrees(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given service and reference alike saying C7 has 206 children while the pages hold 205, when the check runs,
    then it exits 1 naming C7's children."""
    original = Reference.children

    def one_more(self: Reference, code: str, *, after: str | None = None, limit: int) -> RelatedPage:
        page = original(self, code, after=after, limit=limit)
        return RelatedPage(page.total + 1, page.related, page.after) if code == 'C7' else page

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if path_of(url) == f'{PREFIX}C7/children':
            _total(body)
        return 200, body

    monkeypatch.setattr(Reference, 'children', one_more)
    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], 'C7', 'children')
    assert status == 1


def repeat_in_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reference's second page of C7's children begins with its first child again."""
    original = Reference.children

    def again(self: Reference, code: str, *, after: str | None = None, limit: int) -> RelatedPage:
        page = original(self, code, after=after, limit=limit)
        if code != 'C7' or after != CHILDREN[PAGE - 1]:
            return page
        first: Related = original(self, code, limit=1).related[0]
        return RelatedPage(page.total, [first, *page.related[1:]], page.after)

    monkeypatch.setattr(Reference, 'children', again)


def repeat_in_service(front: Front) -> None:
    """The service's second page of C7's children begins with the first page's first item again."""
    items: list[Body] = []

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if path_of(url) != f'{PREFIX}C7/children':
            return 200, body
        if body['children'][0]['code'] == CHILDREN[0]:
            items[:] = body['children'][:1]
        elif body['children'][0]['code'] == CHILDREN[PAGE]:
            body['children'][0] = items[0]
        return 200, body

    front.change = plant


def test_a_code_repeated_across_pages_fails_though_every_page_agrees(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given service and reference alike putting C7's first child again at the head of the second page, when the check
    runs, then it exits 1 naming C7's children."""
    repeat_in_reference(monkeypatch)
    repeat_in_service(check.front)

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], 'C7', 'children')
    assert status == 1


@pytest.mark.parametrize(
    ('code', 'route', 'from_time'),
    [('C7', 'children', 0), (BOTH, 'parents', 1)],
    ids=['the warm-up walk', 'a timed pass only'],
)
def test_an_answer_that_is_not_200_fails_whichever_walk_it_is_in(
    check: Run, code: str, route: str, from_time: int
) -> None:
    """Given a list answered 503, from the first request or only after its warm-up, when the check runs, then it
    ends, exits 1 and its failures name that concept and list."""

    def plant(url: str, times: int, body: Body) -> tuple[int, Body]:
        refused = url == f'{PREFIX}{code}/{route}' and times >= from_time
        return (503, {'type': '/problems/store-unavailable'}) if refused else (200, body)

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], code, route)
    assert status == 1


def _depth(body: Body) -> None:
    body['descendants'][-1]['depth'] = 1


def _now_active(body: Body) -> None:
    body['ancestors'][0]['stage'] = 'active'


def _no_active(body: Body) -> None:
    del body['descendants'][0]['stage']


def _renamed_ancestor(body: Body) -> None:
    body['ancestors'][0]['name'] = 'Something else'


def _swapped(body: Body) -> None:
    items = body['ancestors']
    items[1], items[2] = items[2], items[1]


def _item_lost(body: Body) -> None:
    del body['descendants'][1]


def _depth_left_out_of_next(body: Body) -> None:
    body['next'] = body['next'].replace('maxDepth=2&', '')


REACHED_DIFFERENCES: Final[dict[str, tuple[Walk, str, Callable[[Body], None]]]] = {
    'a descendant of the second page dropped': (TOP_WHOLE, CHILDREN[100], _item_lost),
    'a depth changed on the last page': (TOP_WHOLE, CHILDREN[200], _depth),
    'a deprecated ancestor shown as active': (('C6', 'ancestors', None), 'C20', _now_active),
    'stage left out': ((BROAD, 'descendants', None), 'C3263', _no_active),
    'a name changed': (('C3810', 'ancestors', None), 'C3263', _renamed_ancestor),
    'two ancestors of one depth swapped': (('C2001', 'ancestors', None), 'C2000', _swapped),
    "C4817's bounded list short of an item": ((BOUNDED, 'descendants', 2), 'C4835', _item_lost),
    'the total off by one within a depth': (TOP_BOUNDED, CHILDREN[100], _total),
    'nextCursor not the cursor of next': (TOP_WHOLE, 'C20', _cursor),
    'next without the maxDepth of the walk': (TOP_BOUNDED, 'C20', _depth_left_out_of_next),
    'ancestors ending silently after a page': (('C6', 'ancestors', None), 'C20', _cut_short),
}
"""The walk, the first code of the page changed, and the change."""


@pytest.mark.parametrize(('walk', 'first', 'change'), REACHED_DIFFERENCES.values(), ids=REACHED_DIFFERENCES.keys())
def test_a_page_of_ancestors_or_descendants_that_differs_from_the_reference_fails_naming_the_walk(
    check: Run, walk: Walk, first: str, change: Callable[[Body], None]
) -> None:
    """Given one page of one walk answered otherwise than the reference reads it, when the check runs, then it exits 1
    and its failures name that concept and list, and nothing else."""
    planted: list[str] = []

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if walk_of(url) == walk and body[walk[1]][0]['code'] == first:
            change(body)
            planted.append(url)
        return 200, body

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert planted, 'the page this test changes was never asked for'
    named(report['failures'], walk[0], walk[1])
    assert status == 1


def test_a_total_of_descendants_that_the_walk_does_not_hold_fails_though_every_page_agrees(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given service and reference alike saying C3262 has 3 descendants while the page holds 2, when the check runs,
    then it exits 1 naming C3262's descendants."""
    original = Reference.descendants

    def one_more(
        self: Reference, code: str, *, max_depth: int | None = None, after: tuple[int, str] | None = None, limit: int
    ) -> ReachedPage:
        page = original(self, code, max_depth=max_depth, after=after, limit=limit)
        return ReachedPage(page.total + 1, page.reached, page.after) if code == BROAD else page

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if walk_of(url) == (BROAD, 'descendants', None):
            _total(body)
        return 200, body

    monkeypatch.setattr(Reference, 'descendants', one_more)
    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], BROAD, 'descendants')
    assert status == 1


@pytest.mark.parametrize(
    ('walk', 'from_time'),
    [((BROAD, 'descendants', None), 0), (('C6', 'ancestors', None), 1), (TOP_BOUNDED, 1)],
    ids=['a warm-up walk', 'a timed pass of ancestors', 'a timed pass within a depth'],
)
def test_an_ancestors_or_descendants_answer_that_is_not_200_fails_the_check(
    check: Run, walk: Walk, from_time: int
) -> None:
    """Given one walk answered 503, from the first request or only after its warm-up, when the check runs, then it
    ends, exits 1 and its failures name that concept and list."""

    def plant(url: str, times: int, body: Body) -> tuple[int, Body]:
        refused = walk_of(url) == walk and times >= from_time
        return (503, {'type': '/problems/store-unavailable'}) if refused else (200, body)

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], walk[0], walk[1])
    assert status == 1


@pytest.mark.parametrize('from_time', [0, 1], ids=['from the warm-up', 'only after the warm-up'])
def test_a_next_of_ancestors_that_never_ends_fails_the_check_after_about_the_lists_pages(
    check: Run, from_time: int
) -> None:
    """Given a service whose `next` for C6's ancestors (two pages) is a new address every time, when the check runs,
    then it asks for that list no more than twice its pages in each walk, exits 1 and names the concept and list."""
    first = f'{PREFIX}C6/ancestors'

    def plant(url: str, times: int, body: Body) -> tuple[int, Body]:
        if path_of(url) == first and times >= from_time:
            body['next'] = f'{first}?again={len(check.front.seen)}'
        return 200, body

    check.front.change = plant
    check.front.forward = lambda query: '' if query.startswith('again=') else query

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    walks, listed = 2, 2
    assert sum(path_of(url) == first for url in check.front.urls()) <= walks * 2 * listed
    named(report['failures'], 'C6', 'ancestors')
    assert status == 1


type NextOf = Callable[[int, Body], str | None]
"""The `next` an endless service answers for a page of C7's children, given the requests of that list so far and the
body."""

FIRST_PAGE: Final = f'{PREFIX}C7/children'


def _back_from_the_second(_asked: int, body: Body) -> str | None:
    return FIRST_PAGE if body['children'][0]['code'] == CHILDREN[PAGE] else body['next']


def _new_each_time(asked: int, _body: Body) -> str:
    return f'{FIRST_PAGE}?again={asked}'


@pytest.mark.parametrize(
    ('next_of', 'from_time'),
    [(_back_from_the_second, 0), (_new_each_time, 0), (_back_from_the_second, 1)],
    ids=['back to the first page', 'a new address every time', 'only after the warm-up'],
)
def test_a_next_that_never_ends_fails_the_check_after_about_the_lists_pages(
    check: Run, next_of: NextOf, from_time: int
) -> None:
    """Given a service whose `next` for C7's children (three pages) never ends, from the warm-up or only after it,
    when the check runs, then it asks for that list no more than twice its pages in each walk, exits 1 and its failures
    name that concept and list."""

    def plant(url: str, times: int, body: Body) -> tuple[int, Body]:
        if path_of(url) == FIRST_PAGE and times >= from_time:
            body['next'] = next_of(sum(path_of(seen) == FIRST_PAGE for seen in check.front.urls()), body)
        return 200, body

    check.front.change = plant
    check.front.forward = lambda query: '' if query.startswith('again=') else query

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    walks, listed = 2, 3
    assert sum(path_of(url) == FIRST_PAGE for url in check.front.urls()) <= walks * 2 * listed
    named(report['failures'], 'C7', 'children')
    assert status == 1


def test_a_next_of_a_one_page_list_that_goes_on_twice_fails_though_it_ends_in_a_timed_pass(check: Run) -> None:
    """Given C188's parents, one page, answered after the warm-up with a `next` to a further page, that one with a
    `next` to a third, which ends, when the check runs, then it exits 1 naming C188's parents: a `next` that goes on
    past the pages the total needs is a failure also where it ends by itself and no page is compared."""
    first = f'{PREFIX}{BOTH}/parents'

    def plant(url: str, times: int, body: Body) -> tuple[int, Body]:
        if url == first and times:
            body['next'] = f'{first}?again=1'
        elif url == f'{first}?again=1':
            body['next'] = f'{first}?again=2'
        return 200, body

    check.front.change = plant
    check.front.forward = lambda query: '' if query.startswith('again=') else query

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert f'{first}?again=1' in check.front.urls()
    named(report['failures'], BOTH, 'parents')
    assert status == 1


# --- the recordings ---

DISAGREEMENTS: Final[dict[str, tuple[str, str, list[dict[str, object]]]]] = {
    'a parent recorded as not defining': ('C3810', 'parents', _pairs(('C3263', False), ('C27574', True))),
    'one of two edges to a parent not recorded': (BOTH, 'parents', _pairs(('C7', True), ('C9', False))),
    'a parent not recorded': ('C3810', 'parents', _pairs(('C3263', True))),
    'a parent only the recording has': (
        'C3810',
        'parents',
        _pairs(('C3263', True), ('C27574', True), ('C1', False)),
    ),
    'a child of the last page not recorded': ('C7', 'children', [{'code': code} for code in CHILDREN[:-1]]),
    'a child only the recording has': ('C7', 'children', [{'code': code} for code in (*CHILDREN, 'C1')]),
    'recorded as a leaf': ('C7', 'children', []),
}


@pytest.mark.parametrize(('code', 'route', 'entries'), DISAGREEMENTS.values(), ids=DISAGREEMENTS.keys())
def test_a_list_that_differs_from_the_recording_fails_naming_the_concept_and_the_list(
    check: Run, code: str, route: str, entries: list[dict[str, object]]
) -> None:
    """Given a recording whose parents (as (code, defining) pairs, one per edge) or children differ from ours, when
    the check runs, then it exits 1 and its failures name that concept and list."""
    bodies = recorded()
    bodies[code] = {**bodies[code], route: entries}

    status, report = check('--passes', '1', '--untimed', bodies=bodies)

    named(report['failures'], code, route)
    assert status == 1


# --- timing ---

SLOW: Final = 0.301
FAST: Final = 0.299


def test_a_page_time_at_the_limit_passes_and_the_report_gives_it_in_milliseconds(check: Run) -> None:
    """Given every page answered in 300 ms, D5's limit, when the check runs, then no failure, and each list's p50,
    p95, p99 and max are 300 ms."""
    check.front.seconds = lambda _url, _times: 0.3

    status, report = check('--passes', '1')

    assert report['failures'] == []
    assert status == 0
    for route in (*ROUTES, *REACHED_PAGES):
        times = report['lists'][route]
        assert [times[key] for key in ('p50', 'p95', 'p99', 'max')] == [pytest.approx(300.0, abs=0.005)] * 4


def slow_samples(front: Front, route: str, count: int) -> list[str]:
    """Make the first `count` timed requests of the route's lists slow; the URLs that were."""
    slowed: list[str] = []

    def seconds(url: str, times: int) -> float:
        if times and path_of(url).endswith(f'/{route}') and len(slowed) < count:
            slowed.append(url)
            return SLOW
        return FAST

    front.seconds = seconds
    return slowed


@pytest.mark.parametrize('over', [False, True], ids=['five per cent slow', 'one sample more'])
@pytest.mark.parametrize('route', ROUTES)
def test_a_list_fails_when_the_p95_of_its_timed_pages_is_over_the_limit(check: Run, route: str, over: bool) -> None:
    """Given as many slow timed pages of one list as leave its nearest-rank p95 (`reports.percentile`) at a fast one,
    then no failure; given one more, then the check exits 1 with a failure naming that list and not the other."""
    samples = 3 * pages(check.directory, route)
    slow = samples - math.ceil(0.95 * samples) + (1 if over else 0)
    assert slow > 0
    slowed = slow_samples(check.front, route, slow)

    status, report = check('--passes', '3')

    assert len(slowed) == slow
    if not over:
        assert (status, report['failures']) == (0, [])
        return
    assert status == 1
    assert report['failures']
    other = next(name for name in ROUTES if name != route)
    assert all(route in failure and other not in failure for failure in report['failures']), report['failures']


@pytest.mark.parametrize(
    ('options', 'warm_only'), [((), True), (('--untimed',), False)], ids=['a slow warm-up', 'untimed']
)
def test_slow_pages_do_not_fail_in_the_warm_up_or_with_untimed(
    check: Run, options: tuple[str, ...], warm_only: bool
) -> None:
    """Given ten-second pages, in the warm-up walk alone or, with `--untimed`, in every walk, when the check runs,
    then no failure and exit 0."""
    check.front.seconds = lambda _url, times: 10.0 if not (warm_only and times) else 0.001

    status, report = check('--passes', '1', *options)

    assert report['failures'] == []
    assert status == 0


def first_of(item: Body) -> str:
    """What names a page's first item: its code, or a path's codes."""
    return '/'.join(item['codes']) if 'codes' in item else item['code']


def slow_requests(front: Front, walk: Walk, first: str, count: int) -> list[str]:
    """Make `count` timed requests of the walk's page that begins with `first` slow; the URLs that were."""
    firsts: dict[str, str] = {}
    slowed: list[str] = []

    def note(url: str, _times: int, body: Body) -> tuple[int, Body]:
        items = body[walk_of(url)[1]]
        firsts[url] = first_of(items[0]) if items else ''
        return 200, body

    def seconds(url: str, times: int) -> float:
        if times and walk_of(url) == walk and firsts[url] == first and len(slowed) < count:
            slowed.append(url)
            return SLOW
        return FAST

    front.change = note
    front.seconds = seconds
    return slowed


@pytest.mark.parametrize(
    ('route', 'walk', 'first', 'allowed'),
    [
        ('ancestors', ('C6', 'ancestors', None), 'C20', 2),
        ('descendants', (BROAD, 'descendants', None), 'C3263', 1),
    ],
    ids=['ancestors', 'descendants'],
)
@pytest.mark.parametrize('over', [False, True], ids=['at the p95', 'one sample more'])
def test_ancestors_and_descendants_each_fail_when_the_p95_of_their_timed_pages_is_over_the_limit(  # noqa: PLR0913, PLR0917 - the case
    check: Run, route: str, walk: Walk, first: str, allowed: int, over: bool
) -> None:
    """Given as many slow timed pages of one list as leave its nearest-rank p95 at a fast one (2 of 42 ancestors
    pages, 1 of 24 descendants pages), then no failure; given one more, then the check exits 1 with failures naming
    that list and not the other."""
    slowed = slow_requests(check.front, walk, first, allowed + over)

    status, report = check('--passes', '3')

    assert len(slowed) == allowed + over
    if not over:
        assert (status, report['failures']) == (0, [])
        return
    assert status == 1
    assert report['failures']
    other = 'descendants' if route == 'ancestors' else 'ancestors'
    assert all(route in failure and other not in failure for failure in report['failures']), report['failures']


WIDE: Final = 210
"""Grandchildren that make depth 2 C7's widest (212 rows: MANY, FEW and these) between depth 1 (205) and depth 3 (1):
418 descendants on five pages, the first two of depth 1 alone, the third of both, the fourth of depth 2 alone."""
TIED: Final = 203
"""Grandchildren that leave depths 1 and 2 with 205 rows each."""
FOURTH_PAGE: Final = 'C500093'
"""The first code of the fourth page under `WIDE`: the 96th of depth 2, C6 and C8 being the first two."""


@pytest.mark.parametrize(
    ('check', 'depth', 'rows', 'total'),
    [(WIDE, 2, 212, 418), (TIED, 1, 205, 411)],
    ids=['the second depth is widest', 'a tie goes to the lower depth'],
    indirect=['check'],
)
def test_the_widest_depth_is_the_one_with_the_most_rows_and_its_pages_are_reported_apart(
    check: Run, depth: int, rows: int, total: int
) -> None:
    """Given C7's descendants of three depths, when the check runs, then `widest_depth` is the depth with the most rows
    (the lower of two alike), `widest_rows` its rows and `depth` still the deepest; three of the five pages hold the
    widest depth and two do not."""
    status, report = check('--passes', '1')

    assert (status, report['failures']) == (0, [])
    most = report['most_descendants']
    assert (most['code'], most['total'], most['pages'], most['depth']) == ('C7', total, 5, 3)
    assert (most['widest_depth'], most['widest_rows']) == (depth, rows)
    assert (most['widest']['n'], most['rest']['n']) == (3, 2)
    assert (most['bounded']['max_depth'], most['bounded']['total']) == (3, total)


@pytest.mark.parametrize(
    ('check', 'walk', 'first', 'part'),
    [
        (WIDE, TOP_WHOLE, CHILDREN[200], 'widest'),
        (WIDE, TOP_WHOLE, FOURTH_PAGE, 'widest'),
        (0, TOP_BOUNDED, CHILDREN[100], 'bounded'),
    ],
    ids=[
        'a page where the widest depth begins',
        'a widest page that holds nothing of the deepest depth',
        'a page within the deepest depth',
    ],
    indirect=['check'],
)
def test_the_worst_pages_are_judged_apart_so_a_miss_there_is_a_miss_though_the_list_passes(
    check: Run, walk: Walk, first: str, part: str
) -> None:
    """Given one slow timed request of a page of C7's descendants that holds the widest depth, or of a page of its walk
    within the deepest depth: one page among at least 40, which leaves the list's p95 fast. When the check runs, then
    that part's p95 is over the limit, the other pages' is not, and it exits 1 naming C7's descendants."""
    slowed = slow_requests(check.front, walk, first, 1)

    status, report = check('--passes', '5')

    assert len(slowed) == 1
    named(report['failures'], 'C7', 'descendants')
    assert status == 1
    assert report['lists']['descendants']['p95'] == pytest.approx(299.0, abs=0.05)
    most = report['most_descendants']
    times = {name: most[name]['p95'] for name in ('widest', 'rest', 'bounded') if most[name]['n']}
    assert times == pytest.approx({name: 301.0 if name == part else 299.0 for name in times}, abs=0.05)
    assert part in times


@pytest.mark.parametrize('check', [WIDE], indirect=True)
def test_a_slow_page_that_holds_nothing_of_the_widest_depth_is_judged_with_the_list_alone(check: Run) -> None:
    """Given one slow timed request of the first page of C7's descendants, all of depth 1 where depth 2 is widest, when
    the check runs, then no failure: it is in `rest`, not in `widest`."""
    slowed = slow_requests(check.front, TOP_WHOLE, 'C20', 1)

    status, report = check('--passes', '5')

    assert len(slowed) == 1
    assert (status, report['failures']) == (0, [])
    most = report['most_descendants']
    assert (most['widest']['n'], most['rest']['n']) == (15, 10)
    assert most['widest']['max'] == pytest.approx(299.0, abs=0.05)
    assert most['rest']['max'] == pytest.approx(301.0, abs=0.05)


def test_a_service_that_ignores_max_depth_fails_naming_the_walk_it_left_unbounded(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given C4817 with a descendant at depth 3 and a service whose descendants read drops `maxDepth`, when the check
    runs, then it exits 1 and its failures name C4817's descendants: the walk within depth 2 is held to the reference
    read within depth 2. (C7's walk within its deepest depth leaves nothing out, so it cannot show this.)"""
    reference = Reference(check.directory / 'hierarchy')
    assert [code for depth, code in reference.below(BOUNDED) if depth > 2] == [DEEP]
    original = stored_hierarchy.descendants

    async def unbounded(  # noqa: PLR0913 - the signature of `stored_hierarchy.descendants`
        connection: PoolConnectionProxy,
        state: State,
        code: str,
        *,
        max_depth: int | None = None,
        after: tuple[int, str] | None = None,
        limit: int,
    ) -> ReachedPage:
        del max_depth
        return await original(connection, state, code, after=after, limit=limit)

    monkeypatch.setattr(stored_hierarchy, 'descendants', unbounded)

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], BOUNDED, 'descendants')
    assert status == 1


type Summary = Callable[[str, dict[str, object] | None], dict[str, object]]


def _all_active(summary: Summary) -> Summary:
    return lambda code, document: {**summary(code, document), **({} if document is None else {'stage': 'active'})}


def _none_active(summary: Summary) -> Summary:
    return lambda code, document: {**summary(code, document), **({} if document is None else {'stage': 'retired'})}


def _active_without_a_concept(summary: Summary) -> Summary:
    return lambda code, document: {**summary(code, document), **({'stage': 'active'} if document is None else {})}


EVERY_LIST: Final = ('parents of C6', 'children of C7', 'ancestors of C6', 'descendants of C7', 'paths of C6')
"""A walk of each list whose first page holds both a deprecated concept and one that is not."""
WRONG_FLAGS: Final[dict[str, tuple[Callable[[Summary], Summary], tuple[str, ...]]]] = {
    'a deprecated concept shown active': (_all_active, EVERY_LIST),
    'a concept not deprecated shown inactive': (_none_active, EVERY_LIST),
    # C8's parent C500 is no concept; a child or descendant always is one.
    'a flag on a code without a concept': (
        _active_without_a_concept,
        ('parents of C8', 'ancestors of C8', 'paths of C8'),
    ),
}


@pytest.mark.parametrize(('wrong', 'walks'), WRONG_FLAGS.values(), ids=WRONG_FLAGS.keys())
def test_a_stage_that_disagrees_with_the_release_fails_though_the_services_own_summary_says_so(
    check: Run, monkeypatch: pytest.MonkeyPatch, wrong: Callable[[Summary], Summary], walks: tuple[str, ...]
) -> None:
    """Given the service's item summary giving `stage` otherwise than D45 reads it from the release (`retired` for
    `owl:deprecated`, `active` without it, and none where the state holds no concept), for every code that imports it,
    when the check runs, then it exits 1 with failures naming the lists and pages that hold such an item: the check's
    expected flag is its own reading, not the service's."""
    broken = wrong(hierarchy.item_summary)
    for module in (hierarchy, check_a4):
        monkeypatch.setattr(module, 'item_summary', broken, raising=False)

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named_pages = {failure.split(':', maxsplit=1)[0] for failure in report['failures']}
    assert {f'{walk}, page 1' for walk in walks} <= named_pages, report['failures']
    assert status == 1


# --- paths (#37) ---

PAGE_1: Final = 'C6/C20/C7'
PAGE_2: Final = 'C6/C149/C9'
PAGE_3: Final = 'C6/C199/C9'
"""The first path of each of C6's three pages."""


def test_rule_6_breaks_a_tie_of_the_longest_path_to_the_lower_code_number(tmp_path: Path) -> None:
    """Given two chains of three concepts to the root C7, C9 -> C30 -> C7 and C100 -> C20 -> C7, when rule 6 picks
    the concept with the longest path, then C9 (the lower number; by text C100 would come first), of length 3, and the
    ten with the most paths, one each, by number."""
    rows = [('C9', 'C30'), ('C30', 'C7'), ('C100', 'C20'), ('C20', 'C7')]
    lines = (json.dumps({'code': code, 'parent': parent, 'defining': False}) for code, parent in rows)
    _ = (tmp_path / 'parents.jsonl').write_text('\n'.join(lines) + '\n', encoding='utf-8')

    most, longest, length = check_a4.path_counts(tmp_path, frozenset({'C7', 'C9', 'C20', 'C30', 'C100'}))

    assert (longest, length) == ('C9', 3)
    assert most == ['C7', 'C9', 'C20', 'C30', 'C100']


def test_the_report_of_a_clean_run_states_the_paths_it_walked(check: Run) -> None:
    """Given a service and reference that agree, when the check runs, then it exits 0 and the report holds the ten
    concepts with the most paths, each with its total and pages, the concept with the longest path with its length,
    the worst concept's pages on a line of their own, and the timed pages of all paths walks."""
    status, report = check('--passes', '2')

    assert (status, report['failures']) == (0, [])
    assert len(report['most_paths']) == 10
    assert report['most_paths'][0]['code'] == 'C6'
    assert {e['code']: (e['total'], e['pages']) for e in report['most_paths']} == MOST_PATHS
    longest = report['longest_path']
    assert (longest['code'], longest['length'], longest['total'], longest['pages']) == (LONGEST, 5, 2, 1)
    worst = report['worst_paths']
    assert (worst['code'], worst['total'], worst['pages'], worst['n']) == ('C6', 201, 3, 6)
    assert report['lists']['paths']['n'] == 2 * REACHED_PAGES['paths']


def _path_lost(body: Body) -> None:
    del body['paths'][1]


def _paths_swapped(body: Body) -> None:
    body['paths'][1], body['paths'][2] = body['paths'][2], body['paths'][1]


def _step_changed(body: Body) -> None:
    body['paths'][0]['codes'][-1] = 'C9'


def _concept_lost(body: Body) -> None:
    del body['concepts'][1]


def _concept_twice(body: Body) -> None:
    body['concepts'].append(body['concepts'][-1])


def _concepts_swapped(body: Body) -> None:
    items = body['concepts']
    items[0], items[1] = items[1], items[0]


def _concept_renamed(body: Body) -> None:
    body['concepts'][0]['name'] = 'Something else'


def _concept_miscounted(body: Body) -> None:
    body['concepts'][0]['childCount'] += 1


def _concept_invented(body: Body) -> None:
    [found] = [item for item in body['concepts'] if item['code'] == 'C27574']
    found['name'] = 'Invented'


PATH_DIFFERENCES: Final[dict[str, tuple[str, str, Callable[[Body], None]]]] = {
    'a path of the second page dropped': ('C6', PAGE_2, _path_lost),
    'two paths swapped': ('C6', PAGE_1, _paths_swapped),
    'a step changed': ('C8', 'C8/C30/C7', _step_changed),
    'a concept left out of concepts': ('C6', PAGE_2, _concept_lost),
    'a concept twice in concepts': ('C6', PAGE_3, _concept_twice),
    'concepts out of order': ('C6', PAGE_1, _concepts_swapped),
    'a name changed on the longest path': (LONGEST, 'C2001/C2000/C3', _concept_renamed),
    "a concept's children counted wrong": ('C8', 'C8/C30/C7', _concept_miscounted),
    'a name for a code without a concept, on a recorded concept': ('C3810', 'C3810/C3263/C3262', _concept_invented),
    'the total off by one on the third page': ('C6', PAGE_3, _total),
    'nextCursor not the cursor of next': ('C6', PAGE_1, _cursor),
    'a nextCursor on the last page': ('C6', PAGE_3, _cursor),
    'the list ends silently after a page': ('C6', PAGE_1, _cut_short),
}
"""The concept, the first path of the page changed, and the change."""


@pytest.mark.parametrize(('code', 'first', 'change'), PATH_DIFFERENCES.values(), ids=PATH_DIFFERENCES.keys())
def test_a_page_of_paths_that_differs_from_the_reference_fails_naming_the_concept_and_paths(
    check: Run, code: str, first: str, change: Callable[[Body], None]
) -> None:
    """Given one page of one concept's paths answered otherwise than the reference reads it, when the check runs, then
    it exits 1 and its failures name that concept and `paths`, and nothing else."""
    planted: list[str] = []

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if walk_of(url) == (code, 'paths', None) and first_of(body['paths'][0]) == first:
            change(body)
            planted.append(url)
        return 200, body

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert planted, 'the page this test changes was never asked for'
    named(report['failures'], code, 'paths')
    assert status == 1


def repeat_path_in_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reference's second page of C6's paths begins with its first path again."""
    original = Reference.paths

    def again(self: Reference, code: str, *, offset: int = 0, limit: int) -> PathPage:
        page = original(self, code, offset=offset, limit=limit)
        if code != 'C6' or offset != PAGE:
            return page
        repeated = original(self, code, limit=1)
        paths = [*repeated.paths, *page.paths[1:]]
        documents = {**page.documents, **repeated.documents}
        on = {step for path in paths for step in path}
        below = {step: count for step, count in {**page.below, **repeated.below}.items() if step in on}
        return PathPage(
            page.total, paths, {step: documents[step] for path in paths for step in path}, page.after, below
        )

    monkeypatch.setattr(Reference, 'paths', again)


def repeat_path_in_service(front: Front) -> None:
    """The service's second page of C6's paths begins with the first page's first path again, its concepts those of
    the paths it then holds."""
    first: Body = {}

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if walk_of(url) != ('C6', 'paths', None):
            return 200, body
        if first_of(body['paths'][0]) == PAGE_1:
            first.update(body)
        elif first_of(body['paths'][0]) == PAGE_2:
            body['paths'][0] = first['paths'][0]
            held = {item['code']: item for item in (*first['concepts'], *body['concepts'])}
            on = {step for entry in body['paths'] for step in entry['codes']}
            body['concepts'] = [held[step] for step in sorted(on, key=lambda step: int(step[1:]))]
        return 200, body

    front.change = plant


def test_a_path_repeated_across_pages_fails_though_every_page_agrees(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given service and reference alike putting C6's first path again at the head of the second page, when the check
    runs, then it exits 1 naming C6's paths, and no page is said to differ."""
    repeat_path_in_reference(monkeypatch)
    repeat_path_in_service(check.front)

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], 'C6', 'paths')
    assert not any('differ' in failure for failure in report['failures']), report['failures']
    assert status == 1


def test_a_total_of_paths_that_the_walk_does_not_hold_fails_though_every_page_agrees(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given service and reference alike saying C8 has 6 paths while the page holds 5, when the check runs, then it
    exits 1 naming C8's paths."""
    original = Reference.paths

    def one_more(self: Reference, code: str, *, offset: int = 0, limit: int) -> PathPage:
        page = original(self, code, offset=offset, limit=limit)
        return dataclasses.replace(page, total=page.total + 1) if code == 'C8' else page

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if walk_of(url) == ('C8', 'paths', None):
            _total(body)
        return 200, body

    monkeypatch.setattr(Reference, 'paths', one_more)
    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], 'C8', 'paths')
    assert status == 1


@pytest.mark.parametrize(
    ('code', 'from_time'), [('C6', 0), (LONGEST, 1)], ids=['a warm-up walk', 'a timed pass of the longest path']
)
def test_a_paths_answer_that_is_not_200_fails_the_check(check: Run, code: str, from_time: int) -> None:
    """Given one concept's paths answered 503, from the first request or only after its warm-up, when the check runs,
    then it ends, exits 1 and its failures name that concept and `paths`."""

    def plant(url: str, times: int, body: Body) -> tuple[int, Body]:
        refused = walk_of(url) == (code, 'paths', None) and times >= from_time
        return (503, {'type': '/problems/store-unavailable'}) if refused else (200, body)

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], code, 'paths')
    assert status == 1


@pytest.mark.parametrize('over', [False, True], ids=['at the p95', 'one sample more'])
def test_paths_fail_when_the_p95_of_their_timed_pages_is_over_the_limit(check: Run, over: bool) -> None:
    """Given as many slow timed paths pages as leave the nearest-rank p95 of all of them at a fast one (2 of 51), then
    no failure; given one more, then the check exits 1 with failures naming `paths`."""
    slowed = slow_requests(check.front, ('C8', 'paths', None), 'C8/C30/C7', 2 + over)

    status, report = check('--passes', '3')

    assert len(slowed) == 2 + over
    if not over:
        assert (status, report['failures']) == (0, [])
        return
    assert status == 1
    assert report['failures']
    assert all('paths' in failure for failure in report['failures']), report['failures']


def test_the_most_paths_concepts_pages_are_judged_on_their_own_line_too(check: Run) -> None:
    """Given one slow timed request of the third page of C6's paths, which leaves the p95 of all paths pages fast, when
    the check runs, then the worst concept's line is over the limit and it exits 1 naming C6's paths."""
    slowed = slow_requests(check.front, ('C6', 'paths', None), PAGE_3, 1)

    status, report = check('--passes', '5')

    assert len(slowed) == 1
    named(report['failures'], 'C6', 'paths')
    assert status == 1
    assert report['lists']['paths']['p95'] == pytest.approx(299.0, abs=0.05)
    assert report['worst_paths']['p95'] == pytest.approx(301.0, abs=0.05)


@pytest.mark.parametrize('wrong', WRONG_TYPES.values(), ids=WRONG_TYPES.keys())
def test_semantic_types_that_disagree_with_the_release_fail_though_the_services_own_summary_says_so(
    check: Run, monkeypatch: pytest.MonkeyPatch, wrong: Callable[[list[str]], list[str]]
) -> None:
    """Given the service's concept view leaving `semanticTypes` out, giving another value or another order than the
    state's files hold, or one where they hold none, for every code that imports it, when the check runs, then it
    exits 1 with failures: the check's expected types are its own reading of the files, not the service's (#159).
    C20, a child of C7, states two types, one of them twice."""
    seen: list[list[str]] = []
    broken = with_wrong_types(terminology.concept_view, wrong, seen)
    for module in (terminology, hierarchy, batch, check_a4):
        monkeypatch.setattr(module, 'concept_view', broken, raising=False)

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert ['Zeta Type', 'Alpha Type', 'Zeta Type'] in seen or [] in seen
    assert report['failures']
    assert status == 1
