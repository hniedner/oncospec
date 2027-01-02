# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_a9 <state-dir> <cut.json> <report.json> --base-url URL [--passes N] [--untimed]` (#45):
A9's value set routes through HTTP, against the reference reading, timed.

The state and the service are `tests/check_a9_support.py`'s: the synthetic state's files and a fake of the two
routes over the same hand-stated constants, served on a port. In front of it stands `check_support.Front`, which
records every request and can change a 200; the fake's `plant` changes any answer. So each failure the script must
find is planted where the script reads it. Times come from a clock the test makes, which moves only when `Front`
answers: no real time is asserted.

Contract with the script, beside its docstring: `main(argv) -> int`; it times a request with `time.perf_counter`,
reads the load with `os.getloadavg`, and asks every refusal and warms every walk up before the first timed pass.

Not seen: the real service and the full release (that run is recorded by hand), and real durations.
"""

import base64
import json
import os
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest

from oncospec.service.hierarchy import cursor_text
from scripts import check_a9
from scripts.reference_value_sets import ValueSets
from tests.check_a9_support import EMPTY
from tests.check_a9_support import FIXED
from tests.check_a9_support import LARGEST
from tests.check_a9_support import NO_WITH
from tests.check_a9_support import PLAIN
from tests.check_a9_support import ROOT
from tests.check_a9_support import SETS
from tests.check_a9_support import TEN
from tests.check_a9_support import TWICE
from tests.check_a9_support import Fake
from tests.check_a9_support import cursor
from tests.check_a9_support import write_sets
from tests.check_a9_support import write_state
from tests.check_support import Front
from tests.check_support import Run
from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

type Body = dict[str, Any]
type Edit = Callable[[Body], object]

RECORDED: Final = [NO_WITH, EMPTY]
"""The cut's value sets, by number; the cut also holds `PLAIN`, a concept that is none, and a code of no concept."""
WALKS: Final = [LARGEST, FIXED, *RECORDED, *TEN[2:]]
"""Rules 1 to 5 in order, each once: `EMPTY`, the one without members, is also recorded."""
PAGES: Final = {LARGEST: 3, FIXED: 3}
"""Pages of the walks of more than one; every other walk has one, `EMPTY`'s empty."""
REFUSALS: Final = 4 + len(check_a9.FORGED) + 3
"""C7 and C126660 on both routes; the forged cursors; the two made from `LARGEST`'s cursor and its replay on `FIXED`."""
SLOW: Final = 0.301
FAST: Final = 0.001


@pytest.fixture
def check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[Run]:
    """The check against the fake over the synthetic state (without `FIXED` if parametrized indirectly with False)."""
    state = write_state(tmp_path, fixed=getattr(request, 'param', True))
    front = Front(Fake())
    monkeypatch.setattr(time, 'perf_counter', lambda: front.now)
    with serving(front) as port:
        yield Run(check_a9.main, state, front, port, lambda: {code: {} for code in (*RECORDED, PLAIN, 'C999999')})


def fake(run: Run) -> Fake:
    app = run.front.app
    assert isinstance(app, Fake)
    return app


def named(report: Body, *words: str) -> None:
    """The check failed, and a failure holds each of `words`."""
    assert any(all(word in failure for word in words) for failure in report['failures']), report['failures']


# --- a clean run: the walks, the report ---


def test_a_run_on_a_service_that_agrees_passes_and_reports_the_walks_by_rule(check: Run) -> None:
    """Given a service that agrees with the reference, when the check runs, then it exits 0 with no failure, and the
    report names the state's 16 value sets, the ten with the most members, the recorded ones, the one without members,
    and each walk in the rules' order with its members and pages, every refusal asked."""
    status, report = check('--passes', '1')

    assert (status, report['failures']) == (0, [])
    assert report['value_sets'] == len(SETS) == 16
    assert (report['most'], report['recorded'], report['without_members']) == (TEN, RECORDED, [EMPTY])
    assert [(walk['code'], walk['members'], walk['pages']) for walk in report['walks']] == [
        (code, len(SETS[code]), PAGES.get(code, 1)) for code in WALKS
    ]
    assert len(report['refusals']) == REFUSALS


def test_the_walks_are_the_largest_then_c126659_before_the_other_most(tmp_path: Path) -> None:
    """Given a state whose second largest value set is not C126659, when the walks are fixed, then rule 2's C126659
    comes second, before the rest of rule 4's, each once, and rule 5's last."""
    sets = ValueSets(
        write_sets(tmp_path, {'C1': ['C11', 'C12', 'C13'], 'C2': ['C21', 'C22'], FIXED: ['C31'], 'C3': []})
    )

    assert check_a9.walks_of(sets, []) == ['C1', FIXED, 'C2', 'C3']


@pytest.mark.parametrize('passes', [1, 3])
def test_every_walk_is_asked_once_to_warm_up_and_once_a_pass_pinned(check: Run, passes: int) -> None:
    """Given the walks the rules give, when the check runs `--passes N`, then each value set's answer and each page of
    its members is asked N + 1 times, under the state's pinned version, and no other value set is walked."""
    _ = check('--passes', str(passes))

    urls = check.front.urls()
    for code in WALKS:
        assert urls.count(f'{ROOT}/{code}') == passes + 1, code
        firsts = urls.count(f'{ROOT}/{code}/members')
        assert firsts == passes + 1 + (1 if code == LARGEST else 0), code  # the refusals ask its first page once more
    asked = {url.removeprefix(f'{ROOT}/').split('/')[0].split('?')[0] for url in urls}
    assert asked == {*WALKS, PLAIN, 'C126660'}


def test_the_report_holds_the_load_at_the_start_before_the_passes_and_after_them(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a load average that reads as the number of requests the service has had, when the check runs, then
    `machine.load` holds none at the start, the refusals and one walk each before the passes, and all after them."""
    monkeypatch.setattr(os, 'getloadavg', lambda: (float(len(check.front.seen)),) * 3)

    _, report = check('--passes', '2')

    total = len(check.front.seen)
    one = (total - REFUSALS - 1) // 3
    load = report['machine']['load']
    assert (load['start'], load['before'], load['after']) == ([0.0] * 3, [REFUSALS + 1.0 + one] * 3, [total * 1.0] * 3)


# --- the value set answer and its members against the reference ---


def changed(target: str, edit: Edit) -> Callable[[str, int, Body], tuple[int, Body]]:
    """A `Front.change` that edits the 200 answers whose URL is `target`'s, with any query."""

    def change(asked: str, _times: int, body: Body) -> tuple[int, Body]:
        if asked == target or asked.startswith(f'{target}?'):
            _ = edit(body)
        return 200, body

    return change


def key_of(url: str, code: str) -> object:
    """The last part of the cursor of a request of `code`'s members, if it has one that is a JSON list; else None."""
    prefix = f'{ROOT}/{code}/members?cursor='
    if not url.startswith(prefix):
        return None
    text = url.removeprefix(prefix)
    try:
        parts = json.loads(base64.urlsafe_b64decode(text + '=' * (-len(text) % 4)))
    except ValueError:
        return None
    return parts[-1] if isinstance(parts, list) and parts else None


ANSWER_EDITS: Final[dict[str, tuple[str, str, Edit]]] = {
    'a count': (FIXED, 'members', lambda body: body.update(members=204)),
    'publish dropped': (FIXED, 'publish', lambda body: body.pop('publish')),
    'publish invented': (LARGEST, 'publish', lambda body: body.update(publish='Yes')),
    'a name': (NO_WITH, 'concept', lambda body: body['concept'].update(name='Another')),
    'the date': (EMPTY, 'state', lambda body: body['state'].pop('date')),
}


@pytest.mark.parametrize(('code', 'key', 'edit'), list(ANSWER_EDITS.values()), ids=list(ANSWER_EDITS))
def test_a_value_set_answer_that_differs_from_the_reference_fails_naming_it_and_the_field(
    check: Run, code: str, key: str, edit: Edit
) -> None:
    """Given one value set's answer with one field changed, when the check runs, then it exits 1 with a failure naming
    the value set and the field."""
    check.front.change = changed(f'{ROOT}/{code}', edit)

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report, f'value set {code}', key)


def second_page(url: str) -> bool:
    """A request of `FIXED`'s second page."""
    return key_of(url, FIXED) == 'C149'


def flip(body: Body) -> None:
    member = body['members'][10]
    member['stage'] = 'retired' if member.get('stage') == 'active' else 'active'


PAGE_EDITS: Final[dict[str, tuple[Edit, str]]] = {
    'stage': (flip, 'members differs'),
    'an item dropped': (lambda body: body['members'].pop(), 'members differs'),
    'the total': (lambda body: body.update(total=206), 'total 206'),
    'the id': (lambda body: body.update(id=LARGEST), 'id differs'),
    'the state': (lambda body: body['state'].update(version='26.09e'), 'state differs'),
    'next not pinned': (lambda body: body.update(next=body['next'].replace('26.09d', 'current')), 'next'),
}


@pytest.mark.parametrize(('edit', 'words'), list(PAGE_EDITS.values()), ids=list(PAGE_EDITS))
def test_a_members_page_that_differs_from_the_reference_fails_naming_the_value_set_and_the_page(
    check: Run, edit: Edit, words: str
) -> None:
    """Given `FIXED`'s second page changed, when the check runs, then it exits 1 with a failure naming the value set's
    members and the page."""

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if second_page(url):
            _ = edit(body)
        return 200, body

    check.front.change = change

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report, f'members of {FIXED}, page 2', words)


def test_a_cursor_on_the_last_page_fails_though_next_agrees_with_it(check: Run) -> None:
    """Given C20's only page, of three members, with a `nextCursor` and a `next` that agree, naming a page after its
    second member, when the check runs, then a failure says the reference has no more on page 1."""

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if url == f'{ROOT}/C20/members':
            body['nextCursor'] = token = cursor(['members', 'ncit', '26.09d', 'C20', 'C1001'])
            body['next'] = f'{ROOT}/C20/members?cursor={token}'
        return 200, body

    check.front.change = change

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report, 'members of C20, page 1', 'no more')


def test_a_member_served_on_two_pages_fails_though_the_total_holds(check: Run) -> None:
    """Given `FIXED`'s second page holding the first page's first member in place of its own last, when the check
    runs, then a failure says a member of `FIXED` is served twice."""

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if second_page(url):
            body['members'][-1] = {'code': 'C50', 'name': 'Name of C50', 'stage': 'active'}
        return 200, body

    check.front.change = change

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report, f'members of {FIXED}', 'served twice')


@pytest.mark.parametrize(('code', 'served'), [(LARGEST, 230), (NO_WITH, 1)], ids=['three pages', 'one page'])
def test_a_total_the_walk_does_not_hold_fails(check: Run, code: str, served: int) -> None:
    """Given every page of `LARGEST`, or `NO_WITH`'s one, saying a total one more than it has, when the check runs, then
    a failure says how many were served and the total the first page gives."""
    check.front.change = changed(f'{ROOT}/{code}/members', lambda body: body.update(total=served + 1))

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report, f'members of {code}', f'{served} served, total {served + 1}')


@pytest.mark.parametrize('from_time', [0, 1], ids=['warm-up', 'timed pass'])
@pytest.mark.parametrize('route', ['', '/members'], ids=['value set', 'members'])
def test_an_answer_of_a_walk_that_is_not_200_fails_naming_the_value_set(check: Run, route: str, from_time: int) -> None:
    """Given `NO_WITH`'s answer or first page answered 503 from the warm-up or from the timed pass on, when the check
    runs, then it exits 1 with a failure naming the value set and the status."""
    target = f'{ROOT}/{NO_WITH}{route}'

    def change(url: str, times: int, body: Body) -> tuple[int, Body]:
        return (503, {}) if url == target and times >= from_time else (200, body)

    check.front.change = change

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report, NO_WITH, 'HTTP 503')


# --- the refusals ---


REFUSED: Final[dict[str, tuple[Callable[[str], bool], str]]] = {
    'C7 on the value set route': (lambda url: url == f'{ROOT}/C7', 'C7, no value set'),
    'C126660 on members': (lambda url: url == f'{ROOT}/C126660/members', 'C126660, no value set'),
    'a forged cursor': (lambda url: url.endswith('?cursor=aGVsbG8'), 'a cursor of a JSON text'),
    'a key of no code form': (lambda url: key_of(url, LARGEST) == 'x', 'no code form'),
    'the empty page': (lambda url: key_of(url, LARGEST) == 'C529', 'past the last member'),
    'the cursor of another value set': (
        lambda url: key_of(url, FIXED) == 'C399',
        f'the cursor of {LARGEST} on {FIXED}',
    ),
}


@pytest.mark.parametrize('case', REFUSED)
@pytest.mark.parametrize('answer', [(200, {'members': []}), (404, {'type': '/problems/unknown-concept'})])
def test_a_refusal_answered_otherwise_fails_naming_it(check: Run, case: str, answer: tuple[int, Body]) -> None:
    """Given one request the contract refuses answered 200, or with another problem type, when the check runs, then it
    exits 1 with a failure naming that refusal, and only that one."""
    picks, words = REFUSED[case]
    fake(check).plant = lambda url, status, body: answer if picks(url) else (status, body)

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    assert len(report['failures']) == 1, report['failures']
    named(report, words)


@pytest.mark.parametrize('text', ['aGVsbG8', 'W10', 'NQ'], ids=['no JSON', 'an empty list', 'a number'])
def test_a_next_cursor_that_is_no_json_list_fails_since_the_cursors_cannot_be_made(check: Run, text: str) -> None:
    """Given `LARGEST`'s first page with a `nextCursor` that decodes to no JSON, to a JSON list without a part or to
    another JSON value, when the check runs, then a failure says so (the walk on it fails as well)."""

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if url == f'{ROOT}/{LARGEST}/members':
            body['nextCursor'] = text
            body['next'] = f'{ROOT}/{LARGEST}/members?cursor={text}'
        return 200, body

    check.front.change = change

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report, f'members of {LARGEST}', 'no base64url JSON list')


READ: Final[list[object]] = ['members', 'ncit', '26.09d', LARGEST, 'C1', 'C399xxxxxxxx']
"""A `nextCursor` of another length than the fake's: one part more, its key longer. Each cursor below is a length
whose base64 needs padding (stripped), and this one's decodes wrong padded to a multiple of five."""


def test_the_cursors_made_from_a_next_cursor_are_spelt_as_the_service_spells_its_own(check: Run) -> None:
    """Given `LARGEST`'s first page giving `READ` as its `nextCursor` when the refusals ask it, when the check runs,
    then it asks `READ` with its last part replaced by a text of no code's form and by the last member's code, each
    written as the service writes a cursor (`hierarchy.cursor_text`: compact JSON, base64url without padding), which
    it reads in no other spelling, so that each is refused for its key alone; and the run is clean."""
    text = cursor_text(READ)

    def change(url: str, times: int, body: Body) -> tuple[int, Body]:
        if url == f'{ROOT}/{LARGEST}/members' and not times:
            body['nextCursor'] = text
        return 200, body

    check.front.change = change

    status, report = check('--passes', '1', '--untimed')

    assert (status, report['failures']) == (0, [])
    urls = check.front.urls()
    for key in ('x', SETS[LARGEST][-1]):
        assert f'{ROOT}/{LARGEST}/members?cursor={cursor_text([*READ[:-1], key])}' in urls, key
    assert f'{ROOT}/{FIXED}/members?cursor={text}' in urls


def test_a_first_page_that_is_not_json_when_the_refusals_ask_it_leaves_its_cursors_unmade(check: Run) -> None:
    """Given `LARGEST`'s first page answered 502 with an HTML page, when the check runs, then the refusals that need
    no cursor of it are asked, the others are not, and its walk fails naming it."""
    check.front.gateway = lambda url: url == f'{ROOT}/{LARGEST}/members'

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    assert len(report['refusals']) == REFUSALS - 3
    named(report, f'{LARGEST} members', 'HTTP 502')


def test_a_refusal_answered_without_json_fails_naming_it(check: Run) -> None:
    """Given C7's value set answered 502 with an HTML page, when the check runs, then it exits 1 with a failure
    naming that refusal and the status, and only that one."""
    # answered 200 by the fake, so the page goes out as `application/json`, not as a problem
    fake(check).plant = lambda url, status, body: (200, {}) if url == f'{ROOT}/C7' else (status, body)
    check.front.gateway = lambda url: url == f'{ROOT}/C7'

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    assert len(report['failures']) == 1, report['failures']
    named(report, 'C7, no value set', 'HTTP 502')


@pytest.mark.parametrize('check', [False], indirect=True)
def test_a_state_without_c126659_fails_naming_it(check: Run) -> None:
    """Given a state without `FIXED`, when the check runs, then it exits 1 with a failure naming C126659, and the other
    walks are still walked."""
    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    assert report['failures'] == [f'{FIXED}: no value set of the state']
    assert FIXED not in [walk['code'] for walk in report['walks']]


# --- the times ---


def test_a_request_time_at_the_limit_passes_and_the_report_gives_it_in_milliseconds(check: Run) -> None:
    """Given every request answered in 300 ms, D5's limit, when the check runs, then no failure, the report gives the
    limit, and each walk's and the whole's p50, p95, p99 and max are 300 ms, over N times its pages and answer."""
    check.front.seconds = lambda _url, _times: 0.3

    status, report = check('--passes', '2')

    assert (status, report['failures'], report['limit_ms']) == (0, [], 300.0)
    for part in (*report['walks'], report['all']):
        assert [part[key] for key in ('p50', 'p95', 'p99', 'max')] == [pytest.approx(300.0, abs=0.005)] * 4
    assert [walk['n'] for walk in report['walks']] == [2 * (1 + PAGES.get(code, 1)) for code in WALKS]


@pytest.mark.parametrize('over', [False, True], ids=['five per cent slow', 'one sample more'])
def test_a_walk_fails_when_the_p95_of_its_timed_requests_is_over_the_limit(check: Run, over: bool) -> None:
    """Given `FIXED`'s 20 timed requests over five passes with one slow, which leaves the nearest-rank p95 fast, then no
    failure; given two, then a failure names `FIXED` and no other walk."""
    slowed: list[str] = []

    def seconds(url: str, times: int) -> float:
        if times and url.startswith(f'{ROOT}/{FIXED}') and len(slowed) < 1 + over:
            slowed.append(url)
            return SLOW
        return FAST

    check.front.seconds = seconds

    status, report = check('--passes', '5')

    assert len(slowed) == 1 + over
    if not over:
        assert (status, report['failures']) == (0, [])
        return
    assert status == 1
    assert report['failures'] == [f'value set {FIXED}: p95 301.0 ms a request, over the limit of 300.0 ms']


@pytest.mark.parametrize(('options', 'failures'), [((), 1 + len(WALKS)), (('--untimed',), 0)], ids=['timed', 'untimed'])
def test_slow_timed_requests_fail_every_walk_and_the_whole_unless_untimed(
    check: Run, options: tuple[str, ...], failures: int
) -> None:
    """Given every timed request slow and the warm-up fast, when the check runs, then each walk and the whole fail,
    and with `--untimed` nothing does."""
    check.front.seconds = lambda _url, times: SLOW if times else FAST

    status, report = check('--passes', '1', *options)

    assert len(report['failures']) == failures, report['failures']
    assert status == (1 if failures else 0)
    assert report['timed'] == (not options)


def _member(body: Body, code: str) -> Body:
    """The item of `code` in a page of members."""
    [item] = [item for item in body['members'] if item['code'] == code]
    return item


TYPE_FAULTS: Final[dict[str, Edit]] = {
    'left out': lambda item: item.pop('semanticTypes', None),
    'another value': lambda item: item.update(semanticTypes=['Another Type']),
    'another order': lambda item: item.update(semanticTypes=['Alpha Type', 'Zeta Type', 'Zeta Type']),
    'a repeat dropped': lambda item: item.update(semanticTypes=['Zeta Type', 'Alpha Type']),
}


@pytest.mark.parametrize('fault', TYPE_FAULTS.values(), ids=TYPE_FAULTS.keys())
def test_a_value_set_whose_semantic_types_differ_from_the_release_fails_naming_it(check: Run, fault: Edit) -> None:
    """Given the answer of the value set `FIXED` with its concept's `semanticTypes` left out, another, in another order
    or without the repeat, when the check runs, then it exits 1 with a failure naming the value set and `concept`
    (#159)."""
    check.front.change = changed(f'{ROOT}/{FIXED}', lambda body: fault(body['concept']))

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report, f'value set {FIXED}', 'concept')


@pytest.mark.parametrize('fault', ['left out', 'another value'])
def test_a_member_whose_semantic_types_differ_from_the_release_fails_naming_the_page(check: Run, fault: str) -> None:
    """Given `FIXED`'s first page with the `semanticTypes` of one member left out or another, when the check runs, then
    it exits 1 with a failure naming the value set's members and the page (#159)."""

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if url == f'{ROOT}/{FIXED}/members':
            _ = TYPE_FAULTS[fault](_member(body, TWICE))
        return 200, body

    check.front.change = change

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report, f'members of {FIXED}, page 1', 'members differs')
