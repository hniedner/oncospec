# pyright: reportAny=false, reportExplicitAny=false
"""`python -m scripts.check_a7 <Thesaurus.owl> <history.zip> <report.json> --base-url URL [--passes N] [--untimed]`
(#48): A7's two routes through HTTP, against an independent reading of the release's files, timed.

The service is the real one over a synthetic release, built and loaded from the same two files the check reads. In
front of it stands `check_support.Front`, which records every request and can change a 200, so each failure the script
must find is planted where the script reads it. Times come from a clock the test makes: no real time is asserted.

Not seen: the full release (that run is recorded by hand), and real durations.
"""

import json
import os
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest

from oncospec.service import create_app
from scripts import check_a7
from tests.check_support import Front
from tests.ncit_support import DEPRECATED
from tests.ncit_support import STATUS_LIST
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import write_history
from tests.service_support import serving
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from starlette.types import Message
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

    from tests.service_support import Reader
    from tests.store_support import Database

type Body = dict[str, Any]
type Check = Callable[..., tuple[int, Body]]

ROOT: Final = '/terminology/ncit@26.09d/concepts'
BATCH: Final = f'{ROOT}:replacements'
FILLED: Final = 98
"""Concepts without a row, so that the release's codes fill more than one batch."""
LINES: Final = [
    'C1|create|12-Aug-03|null',
    'C1|merge|30-Nov-20|C2',  # C1 is active all the same
    'C3|merge|30-Nov-20|C2',
    'C3|merge|30-Nov-20|C4',
    'C3|merge|30-Nov-20|C4',  # written again
    'C3|retire|01-Jan-21|K22',
    'C4|merge|30-Nov-20|C4',
    'C4|retire|01-Jan-21|C2',
    'C900|merge|01-Feb-15|C2',  # no concept
]
MOST: Final = {'C3': 3, 'C1': 2, 'C4': 2, 'C900': 1}


def _release() -> str:
    declarations = (
        declaration('owl:AnnotationProperty', 'P108', 'Preferred_Name')
        + declaration('owl:AnnotationProperty', 'P310', 'Concept_Status')
        + STATUS_LIST
    )
    retired = '<P310>Retired_Concept</P310>'
    named = ''.join(klass(f'C{number}', f'<P108>Name {number}</P108>') for number in (1, 2, *range(10, 10 + FILLED)))
    gone = ''.join(klass(f'C{number}', f'<P108>Name {number}</P108>', retired, DEPRECATED) for number in (3, 4))
    return document(declarations + named + gone)


@pytest.fixture
def front(monkeypatch: pytest.MonkeyPatch) -> Front:
    made = Front(create_app())
    monkeypatch.setattr(time, 'perf_counter', lambda: made.now)
    return made


@pytest.fixture
def check(database: Database, reader: Reader, tmp_path: Path, front: Front) -> Iterator[Check]:
    """The check on the synthetic release: its exit status and report."""
    del reader
    history = write_history(tmp_path, *LINES)
    _ = load_current(database, build_document(tmp_path, _release(), history=history))
    report = tmp_path / 'report.json'
    with serving(front) as port:

        def run(*extra: str) -> tuple[int, Body]:
            files = [str(tmp_path / 'source.owl'), str(history), str(report)]
            status = check_a7.main([*files, '--base-url', f'http://127.0.0.1:{port}', *extra])
            return status, json.loads(report.read_text(encoding='utf-8'))

        yield run


def named(report: Body, *words: str) -> None:
    """The check failed, and a failure holds each of `words`."""
    assert any(all(word in failure for word in words) for failure in report['failures']), report['failures']


def test_the_service_agrees_with_the_files_and_the_report_counts_what_they_hold(check: Check, front: Front) -> None:
    """Given the service over the release the files hold, when the check runs, then it exits 0 without a failure,
    having asked the history of every code of either file once and every code's replacements in batches of 100, and the
    report counts the rows, the codes with and without a row or a concept, and the merges, as the files have them."""
    status, report = check('--passes', '1', '--untimed')

    assert (status, report['failures']) == (0, [])
    urls = front.urls()
    codes = [f'C{number}' for number in (1, 2, 3, 4, *range(10, 10 + FILLED), 900)]
    assert urls[: len(codes)] == [f'{ROOT}/{code}/history' for code in codes]
    assert urls[len(codes) : len(codes) + 4] == [BATCH, BATCH, BATCH, f'{ROOT}/C901/history']
    counted = {'rows': 8, 'codes': 4, 'without_row': 99, 'without_concept': 1, 'most': MOST, 'replaced': 3}
    found = {'twice': ['C3'], 'active': ['C1'], 'retired_survivors': 1, 'compared': {'histories': 103, 'results': 103}}
    assert {name: report[name] for name in counted | found} == counted | found
    assert report['preceded'] == {'codes': 2, 'most': 3}  # C1, C3 and C900 into C2, C3 into C4
    assert list(report['most']) == list(MOST)  # the most rows first, then by number
    assert report['state'] == {'terminology': 'ncit', 'version': '26.09d'}


def test_the_timed_reads_are_the_rules_ones_as_often_as_asked(check: Check, front: Front) -> None:
    """Given `--passes 3`, when the check runs, then each history the rules name is asked once more to warm up and
    three times timed, and so is each batch; a history no rule names is asked in the comparison alone."""
    _, report = check('--passes', '3')

    urls = front.urls()
    assert [urls.count(f'{ROOT}/{code}/history') for code in (*MOST, 'C2')] == [5, 5, 5, 5, 1]
    assert (report['history']['n'], report['replacements']['n']) == (3 * len(MOST), 3 * 3)
    assert urls.count(BATCH) == 3 + 4 * 3


def test_the_timed_reads_are_those_with_the_most_to_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given batches of at most 8 keys and one code of the most rows, then timed are its history, that of the code with
    two replacements and of the active one with a replacement; and the batches of the codes with the most rows, of the
    concepts with the most annotations, of the merged codes, and of a quarter of a batch of those."""
    monkeypatch.setattr(check_a7, 'BOUND', 8)
    monkeypatch.setattr(check_a7, '_MOST', 1)
    source = tmp_path / 'source.owl'
    _ = source.write_text(_release(), encoding='utf-8')
    history = write_history(tmp_path, *LINES, *(f'C10|split|0{day}-Jan-21|C11' for day in range(1, 6)))

    reads = check_a7.Expected(source, history).timed()

    assert reads == [
        *(('history', (code,)) for code in ('C10', 'C3', 'C1')),
        ('replacements', ('C10', 'C3', 'C1', 'C4', 'C900')),
        ('replacements', ('C3', 'C4', 'C1', 'C2', 'C10', 'C11', 'C12', 'C13')),
        ('replacements', ('C1', 'C3', 'C900')),
        ('replacements', ('C1', 'C3')),
    ]


PLANTED: Final[dict[str, tuple[str, Callable[[Body], object], tuple[str, ...]]]] = {
    'an event dropped': (f'{ROOT}/C3/history', lambda body: body['events'].pop(), ('history of C3:', 'events')),
    'a member more': (
        f'{ROOT}/C2/history',
        lambda body: body.update(total=0),
        ("history of C2: total 0, the files give 'absent'",),
    ),
    'a member more, null': (f'{ROOT}/C2/history', lambda body: body.update(total=None), ('C2:', 'total None')),
    'a member of the other route': (f'{ROOT}/C2/history', lambda body: body.update(results=[]), ('C2:', 'results')),
    'a predecessor dropped': (
        f'{ROOT}/C2/history',
        lambda body: body['predecessors'].pop(),
        ('history of C2:', 'predecessors'),
    ),
    'the concept': (f'{ROOT}/C900/history', lambda body: body['concept'].update(stage='retired'), ('C900', 'concept')),
    'edits not named': (
        f'{ROOT}/C2/history',
        lambda body: body.pop('notIncluded'),
        ("notIncluded 'absent', the files give ['modify']",),
    ),
    'the licence': (f'{ROOT}/C2/history', lambda body: body['license'].pop('attribution'), ('C2', 'licence')),
    'no licence': (f'{ROOT}/C2/history', lambda body: body.pop('license'), ('C2', 'licence')),
    'a survivor': (BATCH, lambda body: body['results'][0]['replacements'][0].update(code='C4'), ('from C1', "'C4'")),
    'active': (BATCH, lambda body: body['results'][2].update(stage='active'), ('100 codes from C1', "'key': 'C3'")),
    'a result dropped': (BATCH, lambda body: body['results'].pop(), ('99 results for 100 keys',)),
    'the state': (BATCH, lambda body: body['state'].update(version='26.10d'), ('replacements of', 'state')),
}


@pytest.mark.parametrize(('url', 'edit', 'words'), PLANTED.values(), ids=PLANTED.keys())
def test_an_answer_that_differs_from_the_files_fails_naming_it(
    check: Check, front: Front, url: str, edit: Callable[[Body], object], words: tuple[str, ...]
) -> None:
    """Given one answer changed the first time it is asked, when the check runs, then it exits 1 with one failure,
    naming the code or the batch and what differs."""

    def change(asked: str, times: int, body: Body) -> tuple[int, Body]:
        if asked == url and not times:
            _ = edit(body)
        return 200, body

    front.change = change

    status, report = check('--passes', '1', '--untimed')

    assert (status, len(report['failures'])) == (1, 1), report['failures']
    named(report, *words)


@pytest.mark.parametrize(
    ('url', 'time', 'words'),
    [
        (f'{ROOT}/C2/history', 0, ('history of C2: HTTP 503',)),
        (f'{ROOT}/C3/history', 2, ('history of C3, timed: HTTP 503',)),
    ],
    ids=['compared', 'timed'],
)
def test_an_answer_that_is_not_200_fails(
    check: Check, front: Front, url: str, time: int, words: tuple[str, ...]
) -> None:
    """Given one request answered 503, in the comparison or in a timed pass, then a failure names the code and the
    status."""
    front.change = lambda asked, times, body: (503, {}) if (asked, times) == (url, time) else (200, body)

    status, report = check('--passes', '1', '--untimed')

    assert (status, len(report['failures'])) == (1, 1), report['failures']
    named(report, *words)


def test_a_code_the_files_do_not_hold_answered_otherwise_fails(check: Check, front: Front) -> None:
    """Given the code past the highest number answered by a gateway, not `unknown-concept`, then a failure names it."""
    front.gateway = lambda url: url == f'{ROOT}/C901/history'

    status, report = check('--passes', '1', '--untimed')

    assert (status, len(report['failures'])) == (1, 1), report['failures']
    named(report, 'C901', 'HTTP 502')


def test_a_batch_a_cache_may_keep_fails(check: Check, front: Front) -> None:
    """Given batches answered with an `ETag`, then each fails for it."""
    app = front.app

    async def tagged(scope: Scope, receive: Receive, send: Send) -> None:
        async def tagging(message: Message) -> None:
            if message['type'] == 'http.response.start' and scope['path'] == BATCH:
                message['headers'] = [*message['headers'], (b'etag', b'"x"')]
            await send(message)

        await app(scope, receive, tagging)

    front.app = tagged

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    assert len(report['failures']) == 3 + 3
    assert all('replacements of' in failure and 'etag' in failure for failure in report['failures'])


@pytest.mark.parametrize(('route', 'url'), [('history', f'{ROOT}/C3/history'), ('replacements', BATCH)])
def test_a_route_slower_than_the_limit_fails_unless_untimed(check: Check, front: Front, route: str, url: str) -> None:
    """Given one route's requests answered in 301 ms, when the check runs, then that route's p95 is a failure and the
    other's is not; with `--untimed` neither is. At 300 ms, the limit, nothing fails."""
    front.seconds = lambda asked, _times: 0.301 if asked == url else 0.001
    status, report = check('--passes', '1')
    assert (status, len(report['failures'])) == (1, 1), report['failures']
    named(report, f'{route}: p95 301.0 ms')

    assert check('--passes', '1', '--untimed')[0] == 0

    front.seconds = lambda _asked, _times: 0.3
    front.now = 0.0
    status, report = check('--passes', '1')
    assert (status, report[route]['p95'], report['limit_ms']) == (0, pytest.approx(300.0, abs=0.005), 300.0)


def test_the_report_holds_the_load_before_the_work_and_around_the_passes(
    check: Check, front: Front, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a load average that reads as the number of requests so far, then the report has none at the start, the
    comparison and the warm-up before the passes, and all after them."""
    monkeypatch.setattr(os, 'getloadavg', lambda: (float(len(front.seen)),) * 3)

    _, report = check('--passes', '1', '--untimed')

    total = len(front.seen)
    load = report['machine']['load']
    assert (load['start'][0], load['before'][0], load['after'][0]) == (0.0, total - len(MOST) - 3, total)
