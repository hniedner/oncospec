# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_a5 <state-dir> <cut.json> <report.json> --base-url URL [--passes N] [--untimed]` (#38):
A5's relationships through HTTP on a loaded state, against the reference reading and recordings, timed.

The state is the synthetic relationships with the classes of the worst cases (`tests/relationships_support.py`),
served by the real service on a port; in front of it stands `check_support.Front`, which records every request and can
change an answer, so each failure the script must find is planted where the script reads it. The cut of recordings is
the test's own. Times come from a clock the test makes, which moves only when `Front` answers: no real time is
asserted.

Contract with the script, beside its docstring: `main(argv) -> int`; it times a page with `time.perf_counter`, reads
the load with `os.getloadavg`, warms every walk up before the first timed pass, and calls `Reference.relationships`
through the class. The report holds `failures`; `machine.load` with `start`, `before` and `after`; `all`; `worst`,
by the case's name, each with `code`, `kind`, `direction`, `total`, `pages` and, beside them, `n`, `p50`, `p95`,
`p99`, `max`; `recorded`, by the recorded field; and `roles_exact` with `equal` and `differences`, each difference
`code`, `evs_only` and `ours_only`, the two as [kind, other] pairs.

Not seen: the full release and the committed recordings (that run is recorded by hand), and real durations.
"""

import json
import math
import os
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qsl
from urllib.parse import urlsplit

import pytest

from oncospec.queries import RelationshipPage
from oncospec.service import batch
from oncospec.service import create_app
from oncospec.service import hierarchy
from oncospec.service import relationships
from oncospec.service import terminology
from scripts import check_a4
from scripts import check_a5
from scripts.reference_queries import Reference
from tests.check_support import WRONG_TYPES
from tests.check_support import Front
from tests.check_support import Run
from tests.check_support import with_wrong_types
from tests.relationships_support import ABSENT
from tests.relationships_support import BOTHWAYS
from tests.relationships_support import CROWD
from tests.relationships_support import HUB
from tests.relationships_support import MEMBERS
from tests.relationships_support import NEAR_TYPES
from tests.relationships_support import OUTY
from tests.relationships_support import ROLEY
from tests.relationships_support import TWICE
from tests.relationships_support import load_relationships
from tests.service_support import cursor_holding
from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

PREFIX: Final = '/terminology/ncit@26.09d/concepts/'
PAGE: Final = 100
FIXTURE_BUSIEST: Final = 'C176985'
"""The fixture's concept with 1324 outgoing associations and nothing else."""

type Walk = tuple[str, str | None, str | None]
"""A walk: the concept, its `kind` and its `direction`."""
type Body = dict[str, Any]

WORST: Final[dict[str, tuple[Walk, int, int]]] = {
    'incoming': ((CROWD, None, 'incoming'), 220, 3),
    'incoming roles': ((ROLEY, 'R3', 'incoming'), 101, 2),
    'outgoing': ((FIXTURE_BUSIEST, None, 'outgoing'), 1324, 14),
    'outgoing roles': ((OUTY, 'R4', 'outgoing'), 101, 2),
    'all': ((BOTHWAYS, None, None), 1400, 14),
}
"""Each worst case's walk, total and pages, worked out from the state's description."""

MEMBER: Final = MEMBERS[0]
"""Holds R10 to `CROWD`, its parent, whose 60 R2 it inherits."""
LATE_MEMBER: Final = MEMBERS[105]
"""Holds no role of its own; inherits `CROWD`'s 60."""
RECORDED_CONCEPTS: Final = (HUB, MEMBER, LATE_MEMBER, CROWD, 'C12578')
"""The codes of `recorded()` the state has a concept for."""
CUT_WALKS: Final[set[Walk]] = {
    (code, None, direction) for code in RECORDED_CONCEPTS for direction in (None, 'outgoing', 'incoming')
}
WALKS: Final = CUT_WALKS | {walk for walk, _, _ in WORST.values()}
"""`CROWD`'s incoming walk is the cut's and a worst case's: once."""

INHERITED: Final = [('R2', code) for code in MEMBERS[:60]]
HUB_ROLES: Final = [('R2', 'C41'), ('R2', 'C200'), ('R2', ABSENT), ('R2', 'C1000'), ('R10', 'C41')]
HUB_LINKS: Final = [
    *(('A2', code) for code in ('C41', 'C42', 'C200', ABSENT, 'C1000')),
    ('A10', HUB),
    ('A10', 'C41'),
]
HUB_INVERSE_LINKS: Final = [('A2', 'C200'), ('A2', 'C1000'), ('A10', HUB), ('A10', 'C41')]
HUB_INVERSE_ROLES: Final = [('R2', 'C41'), ('R2', 'C200'), ('R2', 'C1000'), ('R10', 'C200')]
"""`HUB`'s pairs, each once, from the state's description."""
EVS_ONLY: Final = ('R99', 'C41')


def entries(pairs: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """Pairs as EVS records them, in an order that is not the answer's."""
    return [{'code': kind, 'relatedCode': other, 'relatedName': other} for kind, other in reversed(pairs)]


def computed(kind: str, other: str) -> dict[str, Any]:
    """An entry EVS computes itself, which no source file states."""
    return {'code': kind, 'relatedCode': other, 'qualifiers': [{'type': 'computed', 'value': 'true'}]}


def recorded() -> dict[str, Body]:
    """The bodies of the test's cut. Ours agree with them, the roles as a subset; `HUB`'s roles hold one more and
    `LATE_MEMBER`'s differ from the inherited ones by one each way. C12578 records none of the four fields; C500 (a
    target only) and C999999999 are no concepts of the state."""
    late = [*INHERITED[1:], ('R99', 'C1')]
    return {
        HUB: {
            'associations': [*entries(HUB_LINKS), computed('A8', 'C1')],
            'inverseAssociations': [*entries(HUB_INVERSE_LINKS), computed('A8', 'C2')],
            'inverseRoles': [*entries(HUB_INVERSE_ROLES), computed('R9', 'C3')],
            'roles': entries([*HUB_ROLES, EVS_ONLY]),
        },
        MEMBER: {'roles': entries([('R10', CROWD), *INHERITED])},
        LATE_MEMBER: {'roles': entries(late)},
        CROWD: {'roles': entries(INHERITED), 'associations': entries([('A2', code) for code in MEMBERS[:60]])},
        'C12578': {},
        ABSENT: {'associations': entries([('A2', 'C1')])},
        'C999999999': {'roles': entries([('R2', 'C1')])},
    }


UNRECORDED: Final[dict[str, Body]] = {code: {} for code in recorded()}
"""A cut that chooses the same concepts and records nothing, so only the reference can fail a page."""


@pytest.fixture
def check(database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Run]:
    """The check against the served synthetic state."""
    del reader
    _ = load_relationships(database, tmp_path, worst=True)
    front = Front(create_app())
    monkeypatch.setattr(time, 'perf_counter', lambda: front.now)
    with serving(front) as port:
        yield Run(check_a5.main, tmp_path / 'relationships', front, port, recorded)


def walk_of(url: str) -> Walk:
    """The walk a requested URL is a page of."""
    split = urlsplit(url)
    query = dict(parse_qsl(split.query))
    return split.path.removeprefix(PREFIX).split('/')[0], query.get('kind'), query.get('direction')


def pages(directory: Path, walk: Walk) -> int:
    """The walk's pages, an empty list being one."""
    code, kind, direction = walk
    total = (
        Reference(directory / 'relationships')
        .relationships(
            code,
            kind=kind,
            direction=direction,  # pyright: ignore[reportArgumentType]
            limit=1,
        )
        .total
    )
    return max(1, math.ceil(total / PAGE))


def named(failures: list[str], code: str) -> None:
    """There is a failure, and each one names the concept."""
    assert failures
    for failure in failures:
        assert code in failure.replace('/', ' ').replace(':', ' ').replace(',', ' ').split(), failure


# --- a clean run: the set, the walks, the report ---


def test_a_run_on_a_state_that_agrees_passes_and_reports_the_worst_cases_and_the_recorded_concepts(
    check: Run,
) -> None:
    """Given a service, reference and recordings that agree (computed entries aside, our roles a subset of EVS's), when
    the check runs, then it exits 0 with no failure, names each worst case's concept, `kind`, `direction`, total and
    pages (rows counted, not targets; concepts only; a tie to the lower number, of concept and of role), and counts
    the recorded concepts compared per field."""
    status, report = check('--passes', '1')

    assert report['failures'] == []
    assert status == 0
    found = {
        case: ((entry['code'], entry['kind'], entry['direction']), entry['total'], entry['pages'])
        for case, entry in report['worst'].items()
    }
    assert found == WORST
    assert report['recorded'] == {'associations': 2, 'inverseAssociations': 1, 'inverseRoles': 1, 'roles': 4}


def test_the_report_compares_evs_roles_with_the_own_and_inherited_ones_without_failing(check: Run) -> None:
    """Given recordings whose roles are, for two concepts, the own and inherited roles of the state, and for two others
    not, when the check runs, then `roles_exact` counts the two equal and gives, per differing concept, the pairs only
    EVS holds and only ours holds; none of it is a failure."""
    status, report = check('--passes', '1', '--untimed')

    assert (status, report['failures']) == (0, [])
    exact = report['roles_exact']
    assert exact['equal'] == 2
    differences = {
        entry['code']: ({tuple(pair) for pair in entry['evs_only']}, {tuple(pair) for pair in entry['ours_only']})
        for entry in exact['differences']
    }
    assert differences == {HUB: ({EVS_ONLY}, set()), LATE_MEMBER: ({('R99', 'C1')}, {INHERITED[0]})}
    assert len(exact['differences']) == 2


@pytest.mark.parametrize(('options', 'passes'), [((), 5), (('--passes', '2'), 2)], ids=['default', 'two'])
def test_every_walk_the_rules_give_is_walked_pinned_once_to_warm_up_and_once_a_pass(
    check: Run, options: tuple[str, ...], passes: int
) -> None:
    """Given the walks the rules give (each recorded concept with a concept in the state, whole and in each direction;
    the five worst cases), when the check runs, then every page of exactly those walks is asked of the pinned release
    once to warm up and once a pass, a walk two rules give included, the timed ones on one connection, and the report
    counts every timed page and the walks, and states D5's limit."""
    _, report = check(*options)

    urls = check.front.urls()
    assert [url for url in urls if not url.startswith(PREFIX) or '/relationships' not in url] == []
    assert {walk_of(url) for url in urls} == WALKS
    assert {urls.count(url) for url in urls} == {passes + 1}
    one_pass = sum(pages(check.directory, walk) for walk in WALKS)
    assert len(set(urls)) == one_pass
    assert report['all']['n'] == passes * one_pass
    assert (report['walks'], report['limit_ms']) == (len(WALKS), 300)
    for case, (walk, _, count) in WORST.items():
        assert report['worst'][case]['n'] == passes * count, walk
    assert len({port for _url, port in check.front.seen[one_pass:]}) == 1


def test_the_report_holds_the_load_at_the_start_before_the_passes_and_after_them(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a load average that reads as the number of requests the service has had, when the check runs, then
    `machine.load` holds it at the start (none), before the passes (every page once) and after them (all)."""
    monkeypatch.setattr(os, 'getloadavg', lambda: (float(len(check.front.seen)),) * 3)

    _, report = check('--passes', '2')

    total = len(check.front.seen)
    load = report['machine']['load']
    assert [load[point] for point in ('start', 'before', 'after')] == [[0.0] * 3, [total / 3] * 3, [float(total)] * 3]


def state_rows(directory: Path, roles: list[tuple[str, str, str]], links: list[tuple[str, str, str]]) -> Path:
    """A state directory of only the two files `worst_walks` reads, of (code, kind, target) rows."""
    for name, field, held in (('roles', 'role', roles), ('associations', 'association', links)):
        lines = ''.join(json.dumps({'code': code, field: kind, 'target': target}) + '\n' for code, kind, target in held)
        _ = (directory / f'{name}.jsonl').write_text(lines, encoding='utf-8')
    return directory


def test_a_roles_worst_case_walks_the_concepts_most_frequent_role_not_its_lowest(tmp_path: Path) -> None:
    """Given a concept holding R2 once and R9 twice, and another the target of R2 once and R9 twice, when the worst
    walks are chosen, then the two roles cases walk R9."""
    outgoing = [('C1', 'R2', 'C2'), ('C1', 'R9', 'C3'), ('C1', 'R9', 'C4')]
    incoming = [('C6', 'R2', 'C5'), ('C7', 'R9', 'C5'), ('C8', 'R9', 'C5')]

    walks = check_a5.worst_walks(state_rows(tmp_path, outgoing + incoming, []), frozenset({'C1', 'C5'}))

    assert walks['outgoing roles'] == ('C1', 'R9', 'outgoing')
    assert walks['incoming roles'] == ('C5', 'R9', 'incoming')


def test_a_state_without_roles_has_the_three_other_worst_cases(tmp_path: Path) -> None:
    """Given a state with associations and no role, when the worst walks are chosen, then there is none for the two
    roles cases and each other case still has one."""
    walks = check_a5.worst_walks(state_rows(tmp_path, [], [('C1', 'A2', 'C2')]), frozenset({'C1', 'C2'}))

    assert walks == {
        'incoming': ('C2', None, 'incoming'),
        'outgoing': ('C1', None, 'outgoing'),
        'all': ('C1', None, None),
    }


# --- a planted difference ---


def _first(body: Body) -> Body:
    return body['relationships'][0]


def _role(body: Body) -> Body:
    return next(item for item in body['relationships'] if item['kind']['type'] == 'role')


def _drop(body: Body) -> None:
    del body['relationships'][1]


def _direction(body: Body) -> None:
    _first(body)['direction'] = 'incoming'


def _kind_code(body: Body) -> None:
    _first(body)['kind']['code'] = 'R11'


def _kind_type(body: Body) -> None:
    _first(body)['kind']['type'] = 'association'


def _renamed(body: Body) -> None:
    _first(body)['concept']['name'] = 'Something else'


def _not_active(body: Body) -> None:
    _first(body)['concept']['stage'] = 'retired'


def _invented_name(body: Body) -> None:
    _first(body)['concept']['name'] = 'Invented'


def _in(body: Body) -> None:
    _role(body)['in'] = 'subClassOf'


def _expression(body: Body) -> None:
    _role(body)['expression'] += 1


def _nesting(body: Body) -> None:
    _role(body)['nesting'] = []


def _no_nesting(body: Body) -> None:
    del _role(body)['nesting']


def _placed_association(body: Body) -> None:
    _first(body).update({'in': 'subClassOf', 'expression': 0, 'nesting': []})


def _swapped(body: Body) -> None:
    items = body['relationships']
    items[1], items[2] = items[2], items[1]


def _total(body: Body) -> None:
    body['total'] += 1


def _cursor(body: Body) -> None:
    body['nextCursor'] = 'AAAA'


def _cut_short(body: Body) -> None:
    body['next'] = body['nextCursor'] = None


def _next_without_kind(body: Body) -> None:
    body['next'] = body['next'].replace('kind=R3&', '')


def _next_without_direction(body: Body) -> None:
    body['next'] = body['next'].replace('direction=incoming&', '')


HUB_WHOLE: Final[Walk] = (HUB, None, None)
CROWD_WHOLE: Final[Walk] = (CROWD, None, None)
ROLEY_R3: Final[Walk] = WORST['incoming roles'][0]

DIFFERENCES: Final[dict[str, tuple[Walk, int, Callable[[Body], None]]]] = {
    'a row of the second page dropped': (CROWD_WHOLE, 2, _drop),
    'a direction changed': (HUB_WHOLE, 1, _direction),
    "a kind's code changed": (HUB_WHOLE, 1, _kind_code),
    "a kind's type changed": (HUB_WHOLE, 1, _kind_type),
    "the other concept's name changed": (CROWD_WHOLE, 3, _renamed),
    'the other concept said not active': (HUB_WHOLE, 1, _not_active),
    'a name for a code without a concept': (WORST['all'][0], 2, _invented_name),
    "a role's `in` changed": (HUB_WHOLE, 1, _in),
    "a role's `expression` changed": (HUB_WHOLE, 1, _expression),
    "a role's `nesting` changed": (HUB_WHOLE, 1, _nesting),
    "a role's `nesting` left out": (HUB_WHOLE, 1, _no_nesting),
    'a place on an association': (WORST['outgoing'][0], 14, _placed_association),
    'two rows swapped': (ROLEY_R3, 1, _swapped),
    'the total off by one on the last page': (WORST['all'][0], 14, _total),
    'nextCursor not the cursor of next': (CROWD_WHOLE, 1, _cursor),
    'a nextCursor on the last page': (CROWD_WHOLE, 4, _cursor),
    'the list ends silently after a page': (CROWD_WHOLE, 1, _cut_short),
    'next without the kind of the walk': (ROLEY_R3, 1, _next_without_kind),
    'next without the direction of the walk': (ROLEY_R3, 1, _next_without_direction),
}
"""The walk, the number of the page changed, and the change."""


def page_numbers(front: Front, walk: Walk) -> dict[str, int]:
    """The walk's URLs, each with the number of its page: the order in which they were first asked."""
    urls = dict.fromkeys(url for url in front.urls() if walk_of(url) == walk)
    return {url: number for number, url in enumerate(urls, start=1)}


@pytest.mark.parametrize(('walk', 'number', 'change'), DIFFERENCES.values(), ids=DIFFERENCES.keys())
def test_a_page_that_differs_from_the_reference_fails_naming_the_concept(
    check: Run, walk: Walk, number: int, change: Callable[[Body], None]
) -> None:
    """Given one page of one walk answered otherwise than the reference reads it, when the check runs, then it exits 1
    and its failures name that concept, and no other."""
    planted: list[str] = []

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if walk_of(url) == walk and page_numbers(check.front, walk)[url] == number:
            change(body)
            planted.append(url)
        return 200, body

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert planted, 'the page this test changes was never asked for'
    named(report['failures'], walk[0])
    assert status == 1


def test_a_next_on_an_exactly_full_last_page_fails_though_the_page_it_names_is_empty(check: Run) -> None:
    """Given `BOTHWAYS`'s incoming rows, exactly one full page of 100, answered with a `next` and its cursor after the
    last item, so that the page it names is empty and ends the list, when the check runs, then it exits 1 naming
    `BOTHWAYS`."""
    listed = f'{PREFIX}{BOTHWAYS}/relationships?direction=incoming'

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if url == listed:
            assert (len(body['relationships']), body['next']) == (PAGE, None)
            last = body['relationships'][-1]
            key = ['incoming', 'association', last['kind']['code'], last['concept']['code'], '']
            parts: list[object] = ['relationships', 'ncit', '26.09d', BOTHWAYS, [None, 'incoming'], key]
            cursor = cursor_holding(parts)
            body['nextCursor'] = cursor
            body['next'] = f'{listed}&cursor={cursor}'
        return 200, body

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies={**UNRECORDED, BOTHWAYS: {}})

    assert any(url.startswith(f'{listed}&cursor=') for url in check.front.urls())
    named(report['failures'], BOTHWAYS)
    assert status == 1


def test_a_restriction_stated_twice_is_two_rows_not_one_served_twice(check: Run) -> None:
    """Given C95, which states the same restriction in two `subClassOf` elements, so that its two rows differ only in
    `expression`, when the check walks it, then no failure."""
    status, report = check('--passes', '1', '--untimed', bodies={TWICE: {}})

    assert f'{PREFIX}{TWICE}/relationships' in check.front.urls()
    assert (status, report['failures']) == (0, [])


def test_a_difference_is_reported_with_the_walks_filters_and_the_pages_number(check: Run) -> None:
    """Given the second page of `ROLEY`'s incoming R3 walk answered with another total, when the check runs, then a
    failure names the concept, the walk's `kind` and `direction`, and page 2."""

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if walk_of(url) == ROLEY_R3 and page_numbers(check.front, ROLEY_R3)[url] == 2:
            _total(body)
        return 200, body

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], ROLEY)
    assert status == 1
    assert any(
        all(part in failure for part in ('kind=R3', 'direction=incoming', 'page 2')) for failure in report['failures']
    ), report['failures']


def plant_in_reference(
    monkeypatch: pytest.MonkeyPatch, change: Callable[[Reference, RelationshipPage, str], RelationshipPage]
) -> None:
    """Every page the reference reads goes through `change`, with the code asked about."""
    original = Reference.relationships

    def changed(self: Reference, code: str, **asked: Any) -> RelationshipPage:  # noqa: ANN401 - passed through
        return change(self, original(self, code, **asked), code)

    monkeypatch.setattr(Reference, 'relationships', changed)


def test_a_total_that_the_walk_does_not_hold_fails_though_every_page_agrees(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given service and reference alike saying `HUB`'s whole list has one row more than its pages hold, when the check
    runs, then it exits 1 naming `HUB`."""

    def one_more(_self: Reference, page: RelationshipPage, code: str) -> RelationshipPage:
        return RelationshipPage(page.total + 1, page.relationships, page.after) if code == HUB else page

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if walk_of(url)[0] == HUB:
            _total(body)
        return 200, body

    plant_in_reference(monkeypatch, one_more)
    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], HUB)
    assert status == 1


def repeat_in_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reference's second page of `ROLEY`'s R3 walk holds the first page's first row again."""
    first_rows: list[Any] = []

    def again(_self: Reference, page: RelationshipPage, code: str) -> RelationshipPage:
        if code != ROLEY:
            return page
        if len(page.relationships) == PAGE:
            first_rows[:] = page.relationships[:1]
            return page
        return RelationshipPage(page.total, list(first_rows), page.after) if first_rows else page

    plant_in_reference(monkeypatch, again)


def repeat_in_service(front: Front) -> None:
    """The service's second page of `ROLEY`'s R3 walk holds the first page's first item again."""
    first_items: list[Body] = []

    def plant(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if walk_of(url) != ROLEY_R3:
            return 200, body
        if len(body['relationships']) == PAGE:
            first_items[:] = body['relationships'][:1]
        else:
            body['relationships'] = list(first_items)
        return 200, body

    front.change = plant


def test_a_row_repeated_across_pages_fails_though_every_page_agrees(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given service and reference alike putting the first row of `ROLEY`'s R3 walk again in the place of the second
    page's only row, when the check runs, then it exits 1 naming `ROLEY`."""
    repeat_in_reference(monkeypatch)
    repeat_in_service(check.front)

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], ROLEY)
    assert status == 1


@pytest.mark.parametrize(
    ('walk', 'from_time'),
    [(HUB_WHOLE, 0), ((MEMBER, None, 'incoming'), 1), (WORST['outgoing roles'][0], 1)],
    ids=['a warm-up walk', 'a timed pass', 'a timed pass of a worst case'],
)
def test_an_answer_that_is_not_200_fails_whichever_walk_it_is_in(check: Run, walk: Walk, from_time: int) -> None:
    """Given one walk answered 503, from the first request or only after its warm-up, when the check runs, then it
    ends, exits 1 and its failures name that concept."""

    def plant(url: str, times: int, body: Body) -> tuple[int, Body]:
        refused = walk_of(url) == walk and times >= from_time
        return (503, {'type': '/problems/store-unavailable'}) if refused else (200, body)

    check.front.change = plant

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    named(report['failures'], walk[0])
    assert status == 1


@pytest.mark.parametrize('from_time', [0, 1], ids=['from the warm-up', 'only after the warm-up'])
def test_a_next_that_never_ends_fails_the_check_after_about_the_lists_pages(check: Run, from_time: int) -> None:
    """Given a service whose `next` for `CROWD`'s whole list (four pages) is a new address every time, when the check
    runs, then it asks for that list no more than twice its pages in each walk, exits 1 and names the concept."""
    first = f'{PREFIX}{CROWD}/relationships'

    def asked() -> int:
        return sum(walk_of(url) == CROWD_WHOLE for url in check.front.urls())

    def plant(url: str, times: int, body: Body) -> tuple[int, Body]:
        if walk_of(url) == CROWD_WHOLE and times >= from_time:
            body['next'] = f'{first}?again={len(check.front.seen)}'
        return 200, body

    check.front.change = plant
    check.front.forward = lambda query: '' if query.startswith('again=') else query

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    walks, listed = 2, 4
    assert asked() <= walks * 2 * listed
    named(report['failures'], CROWD)
    assert all('relationships' in failure for failure in report['failures']), report['failures']
    assert status == 1


# --- the recordings ---


def _without(field: str, pair: tuple[str, str], pairs: list[tuple[str, str]]) -> tuple[str, list[dict[str, Any]]]:
    return field, entries([held for held in pairs if held != pair])


def _with(field: str, pairs: list[tuple[str, str]]) -> tuple[str, list[dict[str, Any]]]:
    return field, entries([*pairs, ('A8', 'C9') if 'ssoc' in field else ('R9', 'C9')])


DISAGREEMENTS: Final[dict[str, tuple[str, list[dict[str, Any]]]]] = {
    'an association not recorded': _without('associations', ('A2', 'C42'), HUB_LINKS),
    'an association only recorded': _with('associations', HUB_LINKS),
    'an association recorded under another kind': (
        'associations',
        entries([('A3' if other == 'C42' else kind, other) for kind, other in HUB_LINKS]),
    ),
    'no association recorded': ('associations', []),
    'an inverse association not recorded': _without('inverseAssociations', ('A10', 'C41'), HUB_INVERSE_LINKS),
    'an inverse association only recorded': _with('inverseAssociations', HUB_INVERSE_LINKS),
    'an inverse role not recorded': _without('inverseRoles', ('R10', 'C200'), HUB_INVERSE_ROLES),
    'an inverse role only recorded': _with('inverseRoles', HUB_INVERSE_ROLES),
    'an own role not recorded': _without('roles', ('R2', ABSENT), [*HUB_ROLES, EVS_ONLY]),
}
"""A field of `HUB`'s recording, and what it records instead."""


@pytest.mark.parametrize(('field', 'held'), DISAGREEMENTS.values(), ids=DISAGREEMENTS.keys())
def test_a_field_that_differs_from_the_recording_fails_naming_the_concept(
    check: Run, field: str, held: list[dict[str, Any]]
) -> None:
    """Given a recording whose associations, inverse associations or inverse roles are not ours, or whose roles lack
    one of ours, when the check runs, then it exits 1 and its failures name that concept."""
    bodies = recorded()
    bodies[HUB] = {**bodies[HUB], field: held}

    status, report = check('--passes', '1', '--untimed', bodies=bodies)

    named(report['failures'], HUB)
    assert status == 1


# --- timing ---

SLOW: Final = 0.301
FAST: Final = 0.299
AT_LIMIT: Final = 0.3


@pytest.mark.parametrize('seconds', [FAST, AT_LIMIT], ids=['under the limit', 'at the limit'])
def test_a_page_time_up_to_the_limit_passes_and_the_report_gives_it_in_milliseconds(check: Run, seconds: float) -> None:
    """Given every page answered in 299 ms, or in the limit's 300 ms, when the check runs, then no failure, and the p50,
    p95, p99 and max of all pages and of each worst case are that time."""
    check.front.seconds = lambda _url, _times: seconds

    status, report = check('--passes', '1')

    assert (status, report['failures']) == (0, [])
    for part in (report['all'], *(report['worst'][case] for case in WORST)):
        assert [part[key] for key in ('p50', 'p95', 'p99', 'max')] == [pytest.approx(seconds * 1000, abs=0.05)] * 4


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

    assert (status, report['failures']) == (0, [])


def over_p95(samples: int) -> int:
    """The fewest slow samples of `samples` that make the nearest-rank p95 (`reports.percentile`) a slow one."""
    return samples - math.ceil(0.95 * samples) + 1


def slow_samples(front: Front, chosen: Callable[[Walk], bool], count: int) -> list[str]:
    """Make the first `count` timed requests of the chosen walks slow; the URLs that were."""
    slowed: list[str] = []

    def seconds(url: str, times: int) -> float:
        if times and chosen(walk_of(url)) and len(slowed) < count:
            slowed.append(url)
            return SLOW
        return FAST

    front.seconds = seconds
    return slowed


@pytest.mark.parametrize('over', [False, True], ids=['at the p95', 'one sample more'])
def test_the_check_fails_when_the_p95_of_all_timed_pages_is_over_the_limit(check: Run, over: bool) -> None:
    """Given as many slow timed pages, none of a worst case, as leave the p95 of all pages at a fast one, then no
    failure; given one more, then the check exits 1, though every worst case's p95 is fast."""
    passes = 3
    slow = over_p95(passes * sum(pages(check.directory, walk) for walk in WALKS)) - (0 if over else 1)
    worst = {walk for walk, _, _ in WORST.values()}
    slowed = slow_samples(check.front, lambda walk: walk not in worst, slow)

    status, report = check('--passes', str(passes))

    assert len(slowed) == slow > 0
    assert [report['worst'][case]['p95'] for case in WORST] == pytest.approx([299.0] * len(WORST), abs=0.05)
    assert report['all']['p95'] == pytest.approx(301.0 if over else 299.0, abs=0.05)
    assert (status, bool(report['failures'])) == ((1, True) if over else (0, False)), report['failures']
    assert all('relationships' in failure for failure in report['failures']), report['failures']


@pytest.mark.parametrize('over', [False, True], ids=['at the p95', 'one sample more'])
@pytest.mark.parametrize('case', WORST)
def test_a_worst_case_is_judged_apart_so_a_miss_there_is_a_miss_though_all_pages_pass(
    check: Run, case: str, over: bool
) -> None:
    """Given as many slow timed pages of one worst case's walk as leave that walk's p95 fast, then no failure; given
    one more, the p95 of all pages still fast, then the check exits 1 with failures naming that concept."""
    walk, _, count = WORST[case]
    passes = 5
    slow = over_p95(passes * count) - (0 if over else 1)
    slowed = slow_samples(check.front, lambda asked: asked == walk, slow)

    status, report = check('--passes', str(passes))

    assert len(slowed) == slow
    assert report['all']['p95'] == pytest.approx(299.0, abs=0.05)
    assert report['worst'][case]['p95'] == pytest.approx(301.0 if over else 299.0, abs=0.05)
    others = [report['worst'][other]['p95'] for other in WORST if other != case]
    assert others == pytest.approx([299.0] * len(others), abs=0.05)
    if over:
        named(report['failures'], walk[0])
        assert any(f'{case} case' in failure for failure in report['failures']), report['failures']
        assert status == 1
    else:
        assert (status, report['failures']) == (0, [])


type Summary = Callable[[str, dict[str, object] | None], dict[str, object]]


def _all_active(summary: Summary) -> Summary:
    return lambda code, document: {**summary(code, document), **({} if document is None else {'stage': 'active'})}


def _none_active(summary: Summary) -> Summary:
    return lambda code, document: {**summary(code, document), **({} if document is None else {'stage': 'retired'})}


def _active_without_a_concept(summary: Summary) -> Summary:
    return lambda code, document: {**summary(code, document), **({'stage': 'active'} if document is None else {})}


WRONG_FLAGS: Final[dict[str, Callable[[Summary], Summary]]] = {
    'a deprecated concept shown active': _all_active,
    'a concept not deprecated shown inactive': _none_active,
    'a flag on a code without a concept': _active_without_a_concept,
}


@pytest.mark.parametrize('wrong', WRONG_FLAGS.values(), ids=WRONG_FLAGS.keys())
def test_a_stage_that_disagrees_with_the_release_fails_though_the_services_own_summary_says_so(
    check: Run, monkeypatch: pytest.MonkeyPatch, wrong: Callable[[Summary], Summary]
) -> None:
    """Given the service's item summary giving `stage` otherwise than D45 reads it from the release (`retired` for
    `owl:deprecated`, `active` without it, and none where the state holds no concept), for every code that imports it,
    when the check runs, then it exits 1 with failures: the check's expected flag is its own reading, not the
    service's. The state's other ends include the deprecated GONE and the code ABSENT without a concept."""
    broken = wrong(hierarchy.item_summary)
    for module in (hierarchy, relationships, check_a5):
        monkeypatch.setattr(module, 'item_summary', broken, raising=False)

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert report['failures']
    assert status == 1


@pytest.mark.parametrize('wrong', WRONG_TYPES.values(), ids=WRONG_TYPES.keys())
def test_semantic_types_that_disagree_with_the_release_fail_though_the_services_own_summary_says_so(
    check: Run, monkeypatch: pytest.MonkeyPatch, wrong: Callable[[list[str]], list[str]]
) -> None:
    """Given the service's concept view leaving `semanticTypes` out, giving another value or another order than the
    state's files hold, or one where they hold none, for every code that imports it, when the check runs, then it
    exits 1 with failures: the check's expected types are its own reading of the files (#159). `NEAR`, the other
    end of `HUB`'s rows, states two types, one of them twice."""
    seen: list[list[str]] = []
    broken = with_wrong_types(terminology.concept_view, wrong, seen)
    for module in (terminology, hierarchy, batch, check_a4):
        monkeypatch.setattr(module, 'concept_view', broken, raising=False)

    status, report = check('--passes', '1', '--untimed', bodies=UNRECORDED)

    assert list(NEAR_TYPES) in seen or [] in seen
    assert report['failures']
    assert status == 1
