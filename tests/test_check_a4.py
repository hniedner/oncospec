# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_a4 <state-dir> <cut.json> <report.json> --base-url URL [--passes N] [--untimed]` (#35):
A4's parents and children through HTTP on a loaded state, against the reference reading and recordings, timed.

The state is the synthetic hierarchy (`tests/hierarchy_support.py`), served by the real service on a port; in front of
it stands `Front`, which records every request and can change an answer, so each failure the script must find is
planted where the script reads it. The cut of recordings is the test's own. Times come from a clock the test makes,
which moves only when `Front` answers: no real time is asserted.

Contract with the script: `main(argv) -> int`; it times a page with `time.perf_counter`, reads the load with
`os.getloadavg`, warms every list up before the first timed pass, and calls `Reference.parents` and `.children`
through the class. The report (`reports.finish`) holds `failures`; `machine.load` with `start`, `before` and
`after`; `lists.parents` and `lists.children`, each with `n`, `p50`, `p95`, `p99`, `max` (milliseconds) and
`recorded` (recorded concepts compared); and `most_children` and `most_parents`, ten entries each of `code`, `total`
and `pages`.

Not seen: the full release and the committed recordings (that run is recorded by hand), and real durations.
"""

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
from typing import final

import pytest

from oncospec.queries import Related
from oncospec.queries import RelatedPage
from oncospec.service import create_app
from scripts import check_a4
from scripts.reference_queries import Reference
from tests.hierarchy_support import BOTH
from tests.hierarchy_support import CHILDREN
from tests.hierarchy_support import load_hierarchy
from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from starlette.types import ASGIApp
    from starlette.types import Message
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

    from tests.service_support import Reader
    from tests.store_support import Database

ROUTES: Final = ('parents', 'children')
PREFIX: Final = '/terminology/ncit@26.09d/concepts/'
PAGE: Final = 100

# Worked out from the synthetic state's description and the fixture's OWL: (total, pages) by code.
MOST_CHILDREN: Final = {
    'C7': (205, 3),
    'C9': (100, 1),
    'C100': (2, 1),
    'C4835': (2, 1),
    **dict.fromkeys(('C20', 'C30', 'C101', 'C102', 'C103', 'C104'), (1, 1)),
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


@final
class Front:
    """The service with every request recorded: `seen` the URL and the client's port of each. `change` may replace
    the status and body of an answer (`times` the number of times the same URL was asked before); `seconds` moves the
    clock `now` by each answer's duration; `forward` rewrites the query the service gets. The service is served below
    the path `mount` (a request outside it is a 404), and a URL `gateway` picks is answered 502 with an HTML page."""

    MOST: Final = 1000
    """More requests than any run here needs: a walk that does not end is refused from then on."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: ASGIApp = app
        self.seen: list[tuple[str, int]] = []
        self.now: float = 0.0
        self.change: Callable[[str, int, dict[str, Any]], tuple[int, dict[str, Any]]] = lambda _url, _times, body: (
            200,
            body,
        )
        self.seconds: Callable[[str, int], float] = lambda _url, _times: 0.001
        self.forward: Callable[[str], str] = lambda query: query
        self.mount: str = ''
        self.gateway: Callable[[str], bool] = lambda _url: False

    def urls(self) -> list[str]:
        return [url for url, _port in self.seen]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        query = scope['query_string'].decode()
        path = scope['path'].removeprefix(self.mount) if scope['path'].startswith(f'{self.mount}/') else '/outside'
        url = path + (f'?{query}' if query else '')
        times = self.urls().count(url)
        self.seen.append((url, scope['client'][1]))
        messages: list[Message] = []

        async def keep(message: Message) -> None:
            messages.append(message)

        await self.app({**scope, 'path': path, 'query_string': self.forward(query).encode()}, receive, keep)
        content = b''.join(message.get('body', b'') for message in messages[1:])
        status, content = self._answer(url, times, messages[0]['status'], content)
        self.now += self.seconds(url, times)
        headers = [(name, value) for name, value in messages[0]['headers'] if name.lower() != b'content-length']
        headers.append((b'content-length', str(len(content)).encode()))
        await send({'type': 'http.response.start', 'status': status, 'headers': headers})
        await send({'type': 'http.response.body', 'body': content})

    def _answer(self, url: str, times: int, status: int, content: bytes) -> tuple[int, bytes]:
        """The status and body sent for the service's."""
        if len(self.seen) > self.MOST:
            return 500, b'{}'
        if self.gateway(url):
            return 502, b'<html>Bad gateway</html>'
        if status == 200:
            status, body = self.change(url, times, json.loads(content))
            content = json.dumps(body).encode()
        return status, content


@final
class Run:
    """The loaded state's directory, the service in front of it, and the script run against them."""

    def __init__(self, directory: Path, front: Front, port: int) -> None:
        self.directory: Path = directory
        self.front: Front = front
        self.url: str = f'http://127.0.0.1:{port}'

    def __call__(self, *extra: str, bodies: dict[str, dict[str, Any]] | None = None) -> tuple[int, dict[str, Any]]:
        """The script's exit status and its report."""
        cut = self.directory / 'cut.json'
        concepts = {
            code: {'recorded_on': '2026-10-02', 'path': f'/c/{code}', 'body': {'code': code, **body}}
            for code, body in (recorded() if bodies is None else bodies).items()
        }
        _ = cut.write_text(json.dumps({'source': {}, 'conceptStatuses': [], 'concepts': concepts}), encoding='utf-8')
        report = self.directory / 'report.json'
        state = str(self.directory / 'hierarchy')
        status = check_a4.main([state, str(cut), str(report), '--base-url', self.url, *extra])
        return status, json.loads(report.read_text(encoding='utf-8'))


@pytest.fixture
def check(database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Run]:
    del reader
    _ = load_hierarchy(database, tmp_path)
    front = Front(create_app())
    monkeypatch.setattr(time, 'perf_counter', lambda: front.now)
    with serving(front) as port:
        yield Run(tmp_path, front, port)


def path_of(url: str) -> str:
    return url.split('?', maxsplit=1)[0]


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
    compared per list (none for a recording without that list, or a code the state has no concept for)."""
    status, report = check('--passes', '1')

    assert report['failures'] == []
    assert status == 0
    for key, expected in (('most_children', MOST_CHILDREN), ('most_parents', MOST_PARENTS)):
        assert len(report[key]) == 10
        assert {entry['code']: (entry['total'], entry['pages']) for entry in report[key]} == expected, key
    assert {route: report['lists'][route]['recorded'] for route in ROUTES} == RECORDED_COMPARED


@pytest.mark.parametrize(('options', 'passes'), [((), 5), (('--passes', '2'), 2)], ids=['default', 'two'])
def test_both_lists_of_every_chosen_concept_are_walked_pinned_once_to_warm_up_and_once_a_pass(
    check: Run, options: tuple[str, ...], passes: int
) -> None:
    """Given the chosen set (the cut's concepts and the twenty), when the check runs, then every page of both lists of
    exactly those concepts is asked of the pinned release once to warm up and once a pass, the timed ones on one
    connection, and the report counts the timed pages per list."""
    _, report = check(*options)

    urls = check.front.urls()
    assert all(url.startswith(PREFIX) for url in urls)
    asked = {tuple(url.removeprefix(PREFIX).split('?')[0].split('/')) for url in urls}
    assert asked == {(code, route) for code in CHOSEN for route in ROUTES}
    assert {urls.count(url) for url in urls} == {passes + 1}
    for route in ROUTES:
        expected = pages(check.directory, route)
        assert len({url for url in urls if path_of(url).endswith(f'/{route}')}) == expected
        assert report['lists'][route]['n'] == passes * expected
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
        'concepts': len(CHOSEN),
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
        (('--help',), 0, 'parents and children'),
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
    for route in ROUTES:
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
