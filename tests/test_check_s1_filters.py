# pyright: reportAny=false, reportExplicitAny=false
"""`python -m scripts.check_s1_filters <state-dir> <report.json> --base-url URL [--untimed]` (#203): whether a narrowed
search by words and by meaning offers just concepts that pass, and its speed.

The state is the one of `test_check_s1` with the value sets of `test_check_a8_filters`; the service is the fake of the
first, which narrows as that of the second. Faults are planted in what it lets pass and in what it repeats. Not seen:
the real service, index, model and release (that run is recorded by hand), and real durations.
"""

import json
import threading
from typing import TYPE_CHECKING
from typing import Any
from typing import override
from urllib.parse import parse_qs

import pytest

from scripts import check_a4
from scripts import check_a8
from scripts import check_s1_filters
from tests import test_check_a8 as a8
from tests import test_check_a8_filters as narrowing
from tests import test_check_s1 as s1
from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from tests.check_support import Front

type Body = dict[str, Any]

RARE = 'status=Provisional_Concept'
"""A filter that one concept passes."""


class Fake(s1.Fake):
    """S1, narrowed by `narrow`, whose `spoil` may change what passes."""

    def __init__(self) -> None:
        super().__init__()
        self.narrow: narrowing.Narrowing = narrowing.Narrowing()

    @override
    def page(self, text: str, codes: list[str], offset: int, path: str) -> Body:
        self.narrow.lines = self.lines
        ranked = sorted(self.held, key=lambda code: (-len(a8.split(text) & self.held[code]), int(code[1:])))
        passing, filters = self.narrow.filtered(ranked, parse_qs(path.partition('?')[2]))
        return {**super().page(text, passing[:100], offset, path), 'filters': filters}


class Run:
    def __init__(self, directory: Path, front: Front, fake: Fake, url: str) -> None:
        self.directory: Path = directory
        self.front: Front = front
        self.fake: Fake = fake
        self.url: str = url
        self.seconds: Callable[[str], float] = lambda _url: 0.002

    def __call__(self, *extra: str) -> tuple[int, Body]:
        report = self.directory / 'report.json'
        status = check_s1_filters.main([str(self.directory), str(report), '--base-url', self.url, *extra])
        return status, json.loads(report.read_text(encoding='utf-8'))


@pytest.fixture
def check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Run]:
    fake = Fake()
    fake.state(tmp_path, s1.state())
    rows = [
        {'code': code, 'association': 'A8', 'target': one} for one, held in narrowing.LISTED.items() for code in held
    ]
    _ = (tmp_path / 'associations.jsonl').write_text(''.join(f'{json.dumps(row)}\n' for row in rows), encoding='utf-8')
    front = s1.front_of(fake, monkeypatch)
    get = check_a4.Client.get

    def timed(client: check_a4.Client, path: str) -> tuple[int, Any, float]:
        status, body, _ = get(client, path)
        beside = threading.current_thread() is not threading.main_thread()
        return status, body, run.seconds(path) if beside else 0.002

    monkeypatch.setattr(check_a4.Client, 'get', timed)
    with serving(front) as port:
        run = Run(tmp_path, front, fake, f'http://127.0.0.1:{port}')
        yield run


def test_a_service_that_narrows_by_the_files_passes(check: Run) -> None:
    """Given a service that agrees with the files, when the check runs, then it walks three lists under every filter of
    A8's check, each as long as the concepts that pass or 100, and reports no failure."""
    status, report = check('--untimed')

    assert (status, report['failures'], report['speed']) == (0, [], {})
    assert list(report['filters']) == narrowing.EVERY
    for part in report['filters'].values():
        assert [walk['served'] for walk in part['walks']] == [min(100, part['concepts'])] * 3
    assert report['filters'][RARE]['concepts'] == 1
    asked = {url.split('&terminology=')[1].split('&cursor=')[0] for url in check.front.urls()}
    assert asked == {f'ncit@26.09d&{narrowed}' for narrowed in narrowing.EVERY}


def _one_too_many(codes: list[str], passing: list[str]) -> list[str]:
    return [*passing, codes[-1]]


def _one_lacks(_codes: list[str], passing: list[str]) -> list[str]:
    return passing[1:]


def _another(codes: list[str], passing: list[str]) -> list[str]:
    return [next(code for code in codes if code not in passing)]


@pytest.mark.parametrize(
    ('spoilt', 'failure'),
    [
        pytest.param(_one_too_many, 'does not pass', id='one too many'),
        pytest.param(_one_lacks, 'offered 0 on page 1, expected 1', id='one lacks'),
        pytest.param(_another, 'does not pass', id='another in its place'),
    ],
)
def test_a_list_that_does_not_hold_what_passes_fails(
    check: Run, spoilt: Callable[[list[str], list[str]], list[str]], failure: str
) -> None:
    """Given a service that offers under one filter a concept too many, one too few, or another, when the check runs,
    then it fails and names that filter alone."""
    check.fake.narrow.spoil = lambda filters, codes, passing: spoilt(codes, passing) if filters == RARE else passing

    status, report = check('--untimed')

    assert status == 1
    assert any(failure in one for one in report['failures'])
    assert all(one.startswith(f'{RARE}: ') for one in report['failures'])


def test_an_answer_that_does_not_repeat_its_filters_fails(check: Run) -> None:
    """Given answers whose `filters` is empty, when the check runs, then each walk fails once for it."""

    def without(_url: str, _times: int, body: Body) -> tuple[int, Body]:
        return 200, {**body, 'filters': {}}

    check.front.change = without

    status, report = check('--untimed')

    assert status == 1
    assert len([one for one in report['failures'] if 'its filters are {}' in one]) == 3 * len(narrowing.EVERY)


def test_a_filter_under_which_people_wait_too_long_fails(check: Run) -> None:
    """Given 1.2 s for every answer, when four people ask, then the questions of three words miss their limit of 1 s and
    the definitions of 8 to 19 and of 20 to 40 words keep theirs of 1.5 s, under each of the three filters timed."""
    check.seconds = lambda _url: 1.2

    status, report = check()

    assert (status, list(report['speed'])) == (1, sorted(narrowing.TIMED, key=narrowing.EVERY.index))
    assert [len(sorts) for sorts in report['speed'].values()] == [3, 3, 3]
    assert len(report['failures']) == 3
    assert all(f'{check_a8.THREE}, four people with pauses' in one for one in report['failures'])
