# pyright: reportAny=false, reportExplicitAny=false
"""`python -m scripts.check_a8_filters <state-dir> <report.json> --base-url URL [--passes N] [--untimed]` (#203):
whether a narrowed search by words serves just the concepts that pass, in the order of the whole search, and its speed.

The state is the one of `test_check_a8`, with two obsolete concepts and two value sets besides;
the service is that module's fake, which here narrows too. Faults are planted in what it lets pass, in its order and in
what it repeats. Not seen: the real service, index and release (that run is recorded by hand), and real durations.
"""

import json
import threading
from typing import TYPE_CHECKING
from typing import Any
from typing import override
from urllib.parse import parse_qs
from urllib.parse import unquote
from urllib.parse import urlsplit

import pytest

from scripts import check_a4
from scripts import check_a8
from scripts import check_a8_filters
from tests.check_support import Front
from tests.service_support import serving
from tests.test_check_a8 import DECOYS
from tests.test_check_a8 import FEW
from tests.test_check_a8 import Fake
from tests.test_check_a8 import concept
from tests.test_check_a8 import state
from tests.test_check_a8 import text_of

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

type Body = dict[str, Any]

LARGE = 'C900'
SMALL = 'C901'
LISTED = {LARGE: ['C5', 'C6', 'C7', 'C30001'], SMALL: ['C7', 'C8']}
"""The value sets' members, one of them retired."""
TIMED = ('property=P310%3AProvisional_Concept', 'property=P108', f'valueSet={LARGE}')
EVERY = [
    'stage=active',
    'stage=deprecated',
    'stage=obsolete',
    'stage=retired',
    'stage=deprecated&stage=obsolete&stage=retired',
    'status=Provisional_Concept',
    *TIMED,
    'valueSet=*',
    f'stage=active&valueSet={LARGE}',
]


class Narrowing(Fake):
    """The fake, which narrows by the files written; `spoil` may change what passes a query's filters."""

    def __init__(self) -> None:
        super().__init__()
        self.spoil: Callable[[str, list[str], list[str]], list[str]] = lambda _filters, _all, passing: passing

    @override
    def filtered(self, codes: list[str], _query: dict[str, list[str]]) -> tuple[list[str], Body]:
        asked = {name: some for name, some in _query.items() if name in {'stage', 'status', 'property', 'valueSet'}}
        passing = [code for code in codes if all(self.passes(code, name, some) for name, some in asked.items())]
        text = '&'.join(f'{name}={one}' for name, some in asked.items() for one in some)
        return self.spoil(text, codes, passing), {n: some if n == 'stage' else some[0] for n, some in asked.items()}

    def passes(self, code: str, name: str, asked: list[str]) -> bool:
        held = [(entry['code'], entry['value']) for entry in self.lines[code]['annotations']]
        sets = [one for one, members in LISTED.items() if code in members]
        return {
            'stage': self.stage(code) in asked,
            'status': ('P310', asked[0]) in held,
            'property': any(asked[0] in {kind, f'{kind}:{value}'} for kind, value in held),
            'valueSet': bool(sets) if asked == ['*'] else asked[0] in sets,
        }[name]


class Run:
    def __init__(self, directory: Path, front: Front, fake: Narrowing) -> None:
        self.directory: Path = directory
        self.front: Front = front
        self.fake: Narrowing = fake
        self.url: str = ''
        self.seconds: Callable[[str, bool], float] = lambda _url, _beside: 0.002

    def __call__(self, *extra: str) -> tuple[int, Body]:
        report = self.directory / 'report.json'
        status = check_a8_filters.main([str(self.directory), str(report), '--base-url', self.url, *extra])
        return status, json.loads(report.read_text(encoding='utf-8'))


@pytest.fixture
def check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Run]:
    fake = Narrowing()
    obsolete = [concept(f'C{n}', [('P108', f'thing of old {n}')], ('P310', 'Obsolete_Concept')) for n in (800, 801)]
    fake.state(tmp_path, [*state(), *obsolete])
    rows = [{'code': code, 'association': 'A8', 'target': one} for one, members in LISTED.items() for code in members]
    rows += [{'code': f'C{n}', 'association': 'A32', 'target': SMALL} for n in range(10, 20)]
    text = ''.join(f'{json.dumps(row)}\n' for row in rows)
    _ = (tmp_path / 'associations.jsonl').write_text(text, encoding='utf-8')
    front = Front(fake)
    front.MOST = 10_000  # pyright: ignore[reportAttributeAccessIssue]
    monkeypatch.setattr(check_a8, 'SAMPLE', FEW)
    monkeypatch.setattr(check_a8, 'PLURALS', FEW)
    get = check_a4.Client.get
    run = Run(tmp_path, front, fake)

    def timed(client: check_a4.Client, path: str) -> tuple[int, Any, float]:
        status, body, _ = get(client, path)
        return status, body, run.seconds(path, threading.current_thread() is not threading.main_thread())

    monkeypatch.setattr(check_a4.Client, 'get', timed)
    with serving(front) as port:
        run.url = f'http://127.0.0.1:{port}'
        yield run


def filters_in(url: str) -> str:
    return (
        url.split('&match=', maxsplit=1)[1]
        .removeprefix('any')
        .removeprefix('all')
        .removeprefix('&')
        .split('&cursor=', maxsplit=1)[0]
    )


def test_a_service_that_narrows_by_the_files_passes(check: Run) -> None:
    """Given a service that agrees with the files, when the check runs, then it asks every filter of the rule, walks
    three long lists under each and one list of a concept that passes, and reports them without a failure."""
    status, report = check('--untimed')

    assert (status, report['failures']) == (0, [])
    assert {name: part['concepts'] for name, part in report['filters'].items()} == dict(
        zip(EVERY, (62, 0, 2, 9, 11, 1, 1, 73, 4, 5, 3), strict=True)
    )
    assert {name: len(part['walks']) for name, part in report['filters'].items()} == {
        name: 3 if name == 'stage=deprecated' else 4 for name in EVERY
    }
    for name, part in report['filters'].items():
        assert (part['walks'][-1]['total'] > 0) == (name != 'stage=deprecated')
    assert (report['speed'], report['timed']) == ({}, False)


def outsider(_filters: str, whole: list[str], passing: list[str]) -> list[str]:
    return [*passing, *[code for code in whole if code not in passing][:1]]


SPOILT: dict[str, tuple[Callable[[str, list[str], list[str]], list[str]], str]] = {
    'the filter is ignored': (lambda _filters, whole, _passing: whole, 'served that the files do not give'),
    'one that passes is lost': (lambda _filters, _whole, passing: passing[:-1], 'not served that the files give'),
    'one that does not pass is served': (outsider, 'served that the files do not give'),
    'another order': (lambda _filters, _whole, passing: passing[::-1], 'not in the order of the whole search'),
}


ALL_OR_NONE = {'property=P108', 'stage=deprecated'}
"""The filters that every concept passes, or none."""
ONE = {'status=Provisional_Concept', TIMED[0]}
"""The filters that one concept passes, whose list has one order."""


@pytest.mark.parametrize(
    ('name', 'fault'),
    [
        (name, fault)
        for name in EVERY
        for fault in SPOILT
        if name not in ALL_OR_NONE and not (name in ONE and fault == 'another order')
    ],
)
def test_a_fault_under_one_filter_fails_naming_it(check: Run, name: str, fault: str) -> None:
    """Given a service at fault under one filter alone, when the check runs, then it names that filter and the fault."""
    spoil, words = SPOILT[fault]
    check.fake.spoil = lambda asked, whole, passing: spoil(asked, whole, passing) if asked == unquote(name) else passing

    status, report = check('--untimed')

    assert status == 1
    assert any(words in failure for failure in report['failures']), report['failures']
    assert all(failure.startswith(f'{name}: ') for failure in report['failures']), report['failures']


def test_a_stage_no_concept_has_is_held_to_an_empty_list(check: Run) -> None:
    check.fake.spoil = lambda asked, whole, passing: whole[:1] if asked == 'stage=deprecated' else passing

    status, report = check('--untimed')

    assert status == 1
    assert all(failure.startswith('stage=deprecated: ') for failure in report['failures'])


def test_an_answer_that_does_not_repeat_its_filters_fails(check: Run) -> None:
    """Given one page that repeats other filters than asked, when the check runs, then it names the filter."""

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if filters_in(url) == 'stage=retired':
            body['filters'] = {'stage': ['active']}
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert {failure.split(': ')[0] for failure in report['failures']} == {'stage=retired'}
    assert any("filters are {'stage': ['active']}" in failure for failure in report['failures'])


def test_an_item_at_fault_under_a_filter_fails_naming_the_filter(check: Run) -> None:
    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if filters_in(url) == 'stage=retired' and body['hits']:
            body['hits'][0]['stage'] = 'active'
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert all(failure.startswith('stage=retired: ') for failure in report['failures'])
    assert any('the item of' in failure for failure in report['failures'])


def test_a_refused_filter_fails_naming_it(check: Run) -> None:
    check.front.change = lambda url, _times, body: (400 if filters_in(url) == 'valueSet=*' else 200, body)

    status, report = check('--untimed')

    assert status == 1
    assert all(failure.startswith('valueSet=*: ') and 'HTTP 400' in failure for failure in report['failures'])


def test_a_whole_search_that_breaks_off_fails(check: Run) -> None:
    """Given the search without a filter refused, which the order is held to, when the check runs, then it fails."""
    check.front.change = lambda url, _times, body: (200 if filters_in(url) else 503, body)

    status, report = check('--untimed')

    assert status == 1
    assert len([failure for failure in report['failures'] if failure.startswith('no filter: ')]) == 3


def test_three_filters_are_timed_with_four_at_once(check: Run) -> None:
    """Given a quick service, when the check runs, then it times the longer questions and the very common words under
    the property with the rarest status, the widest property and the largest value set, four at once."""
    status, report = check('--passes', '2')

    assert (status, report['failures']) == (0, [])
    assert {name: (part['n'], part['within']) for name, part in report['speed'].items()} == {
        f'{name}, {texts}, four at once': (40, 40)
        for name in TIMED
        for texts in ('longer questions', 'very common words')
    }


@pytest.mark.parametrize('name', TIMED)
def test_a_filter_answered_too_slowly_fails_naming_it(check: Run, name: str) -> None:
    """Given the very common words under one filter answered in 1.1 s beside others, when the check runs, then the part
    of that filter fails alone."""
    check.seconds = lambda url, beside: 1.1 if beside and filters_in(url) == name else 0.01

    status, report = check('--passes', '1')

    assert status == 1
    assert report['failures'] == [
        f'{name}, {texts}, four at once: 0 of 20 answered within 1 s, under 95 of 100'
        for texts in ('longer questions', 'very common words')
    ]


def test_the_own_question_of_a_filter_is_a_name_of_a_concept_that_passes(check: Run) -> None:
    _, report = check('--untimed')

    assert report['filters']['stage=obsolete']['walks'][-1]['q'] in {'thing of old 800', 'thing of old 801'}
    assert report['filters']['stage=retired']['walks'][-1]['q'] in {f'Old {code}' for code in DECOYS[1:]}
    assert {text_of(url) for url in check.front.urls() if parse_qs(urlsplit(url).query).get('stage') == ['obsolete']}


def _every_concept(code: str, text: str) -> bool:
    """A fake that keeps, where all words are asked, what any of them found."""
    return bool(code and text)


def test_under_each_filter_the_total_with_all_words_is_that_of_the_files(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a service that finds by any word where all are asked, when the check runs, then it fails under the
    filters."""
    monkeypatch.setattr(check.fake, 'holding', _every_concept)

    status, report = check('--untimed')

    assert status == 1
    assert report['failures']
    assert all('all words: ' in failure for failure in report['failures'])
    assert any(failure.startswith('stage=active: all words: ') for failure in report['failures'])
