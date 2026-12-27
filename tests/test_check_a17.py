# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_a17 <state-dir> <report.json> --base-url URL [--passes N] [--untimed]` (#113): the top
concepts and the worst `childCount` page of each direction through HTTP, against the state's files, timed.

The state is a few edges written by hand. The service is a fake that pages the lists those edges give by 100, served on
a port behind `check_support.Front`, whose `change` plants each fault. The figures expected of the script are stated by
hand. Times come from a clock that moves only when `Front` answers.

Not seen: the real service and the full release (that run is recorded by hand), and real durations.
"""

from dataclasses import dataclass
import json
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest
from starlette.responses import JSONResponse

from scripts import check_a17
from tests.check_support import Front
from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

type Body = dict[str, Any]
type Edges = dict[int, list[int]]
"""The parents of each code that has any, by number."""

ROOT: Final = '/terminology/ncit@26.09d'
TOPS: Final = f'{ROOT}/top-concepts'
TOPS_2: Final = f'{TOPS}?cursor=1'
CHILDREN_2: Final = f'{ROOT}/concepts/C2/children'
WORST_CHILDREN: Final = f'{CHILDREN_2}?cursor=1'
WORST_PARENTS: Final = f'{ROOT}/concepts/C50/parents'

TREE: Final[Edges] = {
    **{child: [1] for child in range(900, 1050)},
    **{child: [2] for child in (*range(100, 200), 300)},
    **{child: [300] for child in range(301, 306)},
    310: [3],
    **{child: [310] for child in range(311, 315)},
    50: [1, 2, 77],
    60: [77],
}
"""C1 has the most children (151), all leaves. C2's second page of children (C199, C300) has 5 together, C3's only page
4. C50's parents have 151 + 102 + 2 together; C77 is a code without a concept, so C60 is not at the top."""
ISOLATED: Final = range(500, 598)
"""With C1, C2 and C3, the 101 concepts without a parent."""


def number(code: str) -> int:
    return int(code[1:])


class Fake:
    """The top concepts, children and parents of `edges` as an ASGI app, 100 a page, `cursor` the page's number."""

    def __init__(self) -> None:
        self.concepts: set[str] = set()
        self.above: dict[str, set[str]] = {}
        self.below: dict[str, set[str]] = {}

    def state(self, directory: Path, edges: Edges, isolated: tuple[int, ...] = ()) -> None:
        """Write the state's files and serve them. Each edge of C301's kind is written twice, stated and defining."""
        coded = {f'C{child}': [f'C{parent}' for parent in parents] for child, parents in edges.items()}
        named = {f'C{n}' for n in (*edges, *(p for parents in edges.values() for p in parents), *isolated)}
        self.concepts = named - {'C77'}
        self.above = {child: set(parents) for child, parents in coded.items()}
        self.below = {}
        for child, parents in coded.items():
            for parent in parents:
                self.below.setdefault(parent, set()).add(child)
        rows = [
            {'code': child, 'parent': parent, 'defining': defining}
            for child, parents in coded.items()
            for parent in parents
            for defining in ([False, True] if child == 'C301' else [False])
        ]
        manifest = {'terminology': 'ncit', 'version': '26.09d'}
        _ = (directory / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        concepts = [{'code': code, 'annotations': []} for code in sorted(self.concepts)]
        for name, lines in (('concepts', concepts), ('parents', rows)):
            _ = (directory / f'{name}.jsonl').write_text(
                ''.join(f'{json.dumps(line)}\n' for line in lines), encoding='utf-8'
            )

    def item(self, code: str) -> Body:
        counted = {'childCount': len(self.below.get(code, ()))} if code in self.concepts else {}
        return {'code': code, 'name': 'n', **counted}

    def answered(self, path: str, page: int) -> tuple[int, Body]:
        if path == TOPS:
            member, codes = 'topConcepts', self.concepts - set(self.above)
        else:
            code, member = path.removeprefix(f'{ROOT}/concepts/').split('/')
            codes = (self.below if member == 'children' else self.above).get(code, set())
        ordered = sorted(codes, key=number)
        more = (page + 1) * 100 < len(ordered)
        return 200, {
            member: [self.item(code) for code in ordered[page * 100 : (page + 1) * 100]],
            'total': len(ordered),
            'next': f'{path}?cursor={page + 1}' if more else None,
            'nextCursor': str(page + 1) if more else None,
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            return
        page = int(scope['query_string'].decode().removeprefix('cursor=') or 0)
        status, body = self.answered(scope['path'], page)
        await JSONResponse(body, status)(scope, receive, send)


@dataclass
class Run:
    directory: Path
    front: Front
    fake: Fake
    url: str

    def __call__(self, *extra: str) -> tuple[int, Body]:
        """The script's exit status and its report."""
        report = self.directory / 'report.json'
        status = check_a17.main([str(self.directory), str(report), '--base-url', self.url, *extra])
        return status, json.loads(report.read_text(encoding='utf-8'))


@pytest.fixture
def check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Run]:
    fake = Fake()
    fake.state(tmp_path, TREE, tuple(ISOLATED))
    front = Front(fake)
    monkeypatch.setattr(time, 'perf_counter', lambda: front.now)
    with serving(front) as port:
        yield Run(tmp_path, front, fake, f'http://127.0.0.1:{port}')


def worst(report: Body, direction: str) -> tuple[str, int, int]:
    part = report[f'most_{direction}_together']
    return part['code'], part['page'], part['children']


def test_a_service_that_agrees_passes_and_the_report_holds_the_figures(check: Run) -> None:
    """Given a service that agrees with the files and a slow first answer of the list, when the check runs, then it
    exits 0 and reports the list, its first request apart, and the worst page of each direction; the timed passes ask
    for the list's pages and the two worst pages alone."""
    check.front.seconds = lambda url, times: 5.0 if (url, times) == (TOPS, 0) else 0.002

    status, report = check('--passes', '2')

    assert (status, report['failures']) == (0, [])
    tops = report['top_concepts']
    assert [tops[key] for key in ('total', 'pages', 'first_ms', 'n', 'max')] == [101, 2, 5000, 4, 2]
    assert worst(report, 'children') == ('C2', 1, 5)
    assert worst(report, 'parents') == ('C50', 0, 255)
    assert report['most_children_together']['n'] == report['most_parents_together']['n'] == 2
    assert report['state'] == {'terminology': 'ncit', 'version': '26.09d'}
    assert report['limit_ms'] == 300
    asked = check.front.urls()
    assert {url: asked.count(url) for url in asked} == {
        TOPS: 3,
        TOPS_2: 3,
        CHILDREN_2: 1,
        WORST_CHILDREN: 3,
        WORST_PARENTS: 3,
    }


@pytest.mark.parametrize(
    ('edges', 'children', 'parents'),
    [
        ({20: [9], 21: [10], 30: [20], 31: [21]}, ('C9', 0, 1), ('C20', 0, 1)),
        (
            {**{child: [5] for child in range(100, 201)}, 300: [100], 301: [200]},
            ('C5', 0, 1),
            ('C100', 0, 101),
        ),
        (
            {5: list(range(100, 201)), **{child: [200] for child in range(1000, 1101)}},
            ('C100', 0, 0),
            ('C5', 1, 102),
        ),
        (
            {**{child: [5] for child in (*range(100, 200), 1000)}, 2000: [1000], 2001: [1000]},
            ('C5', 1, 2),
            ('C100', 0, 101),
        ),
    ],
    ids=['the lower code number', 'the earlier page', 'a later page of parents', 'pages by code number, not by text'],
)
def test_the_worst_page_of_each_direction_is_chosen_by_the_rule(
    check: Run, edges: Edges, children: tuple[str, int, int], parents: tuple[str, int, int]
) -> None:
    """Given pages with as many children together, a heavier page after the first, or codes of different lengths, when
    the check runs, then it cuts the pages by code number, takes the lower code number, then the earlier page, and walks
    to the page it takes."""
    check.fake.state(check.directory, edges)

    status, report = check('--passes', '1', '--untimed')

    assert (status, report['failures']) == (0, [])
    assert worst(report, 'children') == children
    assert worst(report, 'parents') == parents


def items(body: Body) -> list[Body]:
    return next(body[member] for member in ('topConcepts', 'children', 'parents') if member in body)


def item(body: Body, code: str) -> Body:
    return next(entry for entry in items(body) if entry['code'] == code)


def swapped(body: Body) -> None:
    items(body).insert(0, items(body).pop(1))


def ended(body: Body) -> None:
    body.update(next=None, nextCursor=None)


FAULTS: Final[dict[str, tuple[str, Callable[[Body], object], list[str]]]] = {
    'a top concept missing': (
        TOPS,
        lambda body: items(body).remove(item(body, 'C501')),
        ['top concepts C501: missing'],
    ),
    'in the wrong place': (TOPS, swapped, ['in the wrong place']),
    'one too many': (
        TOPS_2,
        lambda body: items(body).append({'code': 'C60', 'childCount': 0}),
        ['top concepts C60: not expected'],
    ),
    'a count off by one': (
        TOPS,
        lambda body: item(body, 'C1').update(childCount=152),
        ['top concepts C1: childCount 152, expected 151'],
    ),
    'a count absent': (TOPS_2, lambda body: items(body)[0].pop('childCount'), ["childCount '(absent)', expected 0"]),
    'the total': (TOPS_2, lambda body: body.update(total=100), ['top concepts: total 100, expected 101']),
    'the list ends early': (TOPS, ended, ['top concepts C597: missing', '1 pages, expected 2']),
    'the list goes on': (
        TOPS_2,
        lambda body: body.update(next=TOPS_2, nextCursor='1'),
        ['next goes on past', 'next goes on past'],
    ),
    'a cursor without next': (TOPS_2, lambda body: body.update(nextCursor='2'), ['nextCursor does not agree']),
    'a child on the page before the worst': (
        CHILDREN_2,
        lambda body: item(body, 'C100').update(childCount=1),
        ['children of C2 C100: childCount 1, expected 0'],
    ),
    'a child on the worst page': (
        WORST_CHILDREN,
        lambda body: item(body, 'C300').update(childCount=4),
        ['children of C2 C300: childCount 4, expected 5'],
    ),
    'children end before the worst page': (
        CHILDREN_2,
        ended,
        ['children of C2: ends before page 1', 'children of C2 C199: missing', 'children of C2 C300: missing'],
    ),
    'a parent': (
        WORST_PARENTS,
        lambda body: item(body, 'C2').pop('childCount'),
        ["parents of C50 C2: childCount '(absent)', expected 102"],
    ),
    'a count for a code without a concept': (
        WORST_PARENTS,
        lambda body: item(body, 'C77').update(childCount=2),
        ["parents of C50 C77: childCount 2, expected '(absent)'"],
    ),
}


def failed(run: Run, *failures: str) -> Body:
    """The check fails with exactly `failures`, each given by a part of its text; its report."""
    status, report = run('--passes', '1', '--untimed')
    assert status == 1
    assert len(report['failures']) == len(failures), report['failures']
    for failure, part in zip(report['failures'], failures, strict=True):
        assert part in failure, report['failures']
    return report


@pytest.mark.parametrize(('target', 'edit', 'words'), list(FAULTS.values()), ids=list(FAULTS))
def test_a_fault_in_a_page_fails_naming_it(
    check: Run, target: str, edit: Callable[[Body], object], words: list[str]
) -> None:
    """Given one page answered with one fault, when the check runs, then it exits 1 and names the fault."""

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if url == target:
            _ = edit(body)
        return 200, body

    check.front.change = change

    _ = failed(check, *words)


@pytest.mark.parametrize(
    ('target', 'first', 'words'),
    [
        (TOPS, 0, ['top concepts: HTTP 503', 'top concepts: HTTP 503']),
        (CHILDREN_2, 0, ['children of C2: HTTP 503']),
        (WORST_PARENTS, 0, ['parents of C50: HTTP 503']),
        (TOPS_2, 1, ['top concepts: HTTP 503']),
        (WORST_CHILDREN, 1, ['children of C2: HTTP 503']),
    ],
    ids=['the list', 'on the way to a worst page', 'a worst page', 'the list, timed', 'a worst page, timed'],
)
def test_an_unavailable_answer_fails_naming_the_list(check: Run, target: str, first: int, words: list[str]) -> None:
    """Given a request answered 503, in the comparison or in the timed pass, when the check runs, then it says which
    list it was."""
    check.front.change = lambda url, times, body: (503 if url == target and times >= first else 200, body)

    _ = failed(check, *words)


@pytest.mark.parametrize(
    ('target', 'label'),
    [(TOPS_2, 'top concepts'), (WORST_CHILDREN, 'children of C2, page 1'), (WORST_PARENTS, 'parents of C50, page 0')],
    ids=['the list', 'the worst page of children', 'the worst page of parents'],
)
@pytest.mark.parametrize(
    ('seconds', 'options'),
    [(0.3, ()), (0.301, ()), (0.301, ('--untimed',))],
    ids=['at the limit', 'over', 'over but untimed'],
)
def test_the_p95_of_each_of_the_three_is_held_to_the_limit(
    check: Run, target: str, label: str, seconds: float, options: tuple[str, ...]
) -> None:
    """Given timed requests of one of the three at or over 300 ms, when the check runs, then only an over-limit timed
    run fails, naming it."""
    check.front.seconds = lambda url, times: seconds if url == target and times >= 1 else 0.001
    over = seconds > 0.3 and not options

    status, report = check('--passes', '1', *options)

    assert status == int(over)
    assert report['failures'] == ([f'{label}: p95 301.0 ms, over the limit of 300.0 ms'] if over else [])
