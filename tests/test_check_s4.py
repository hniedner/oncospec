# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_s4 <ncit-state-dir> <cadsr-state-dir> <report.json> --base-url URL` (#230): the use of a
concept and of those below it, through HTTP, against the states' files.

The service is the real one over the exports and the release of test_service_usage.py, served behind
`check_support.Front`, whose `change` plants each fault. What the script is to find is stated by hand.

Not seen: the full states (that run is recorded by hand), and real durations.
"""

import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NamedTuple

import pytest

from oncospec.service import create_app
from scripts import check_s4
from tests.check_support import Front
from tests.service_support import serving
from tests.store_support import FIXTURE_VERSION
from tests.store_support import load_current
from tests.test_service_registry import load_export
from tests.test_service_usage import ABOVE
from tests.test_service_usage import ASKED
from tests.test_service_usage import LEFT
from tests.test_service_usage import LONG_ROWS
from tests.test_service_usage import PAGED_ROWS
from tests.test_service_usage import PARENTS
from tests.test_service_usage import ROWS
from tests.test_service_usage import build_release

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

type Body = dict[str, Any]

USING: Final = 7 + 202 + 3
"""The data elements that use `ABOVE` or a concept below it: in `ROWS`, `PAGED_ROWS` and `LONG_ROWS`."""


class Run(NamedTuple):
    front: Front
    main: Callable[..., tuple[int, dict[str, Any]]]


@pytest.fixture
def checked(database: Database, reader: Reader, tmp_path: Path) -> Iterator[Run]:
    del reader
    release = build_release(tmp_path / 'deep', FIXTURE_VERSION, PARENTS)
    _ = load_current(database, release)
    load_export(database, tmp_path / 'export', *ROWS, *PAGED_ROWS, *LONG_ROWS)
    front = Front(create_app())
    with serving(front) as port:

        def main(*extra: str) -> tuple[int, dict[str, Any]]:
            report = tmp_path / 'report.json'
            places = [str(release), str(tmp_path / 'export' / 'state'), str(report)]
            status = check_s4.main([*places, '--base-url', f'http://127.0.0.1:{port}', '--passes', '1', *extra])
            return status, json.loads(report.read_text(encoding='utf-8'))

        yield Run(front, main)


def test_the_questions_fixed_by_rule_are_walked_whole_agree_and_are_timed_with_four_callers(checked: Run) -> None:
    status, report = checked.main('--untimed')

    assert (status, report['failures']) == (0, [])
    asked = {question['rule']: question for question in report['questions']}
    broadest = asked['the broadest root']
    assert (broadest['code'], broadest['total'], broadest['pages'], broadest['n']) == (ABOVE, USING, 3, 12)
    assert broadest['most_uses'] == 250
    assert asked['a quarter of it']['code'] != ABOVE
    longest = report['longest_uses']
    assert (longest['uses'], longest['pages'], longest['n']) == (250, 3, 12)
    assert asked['the broadest root, released']['query'] == '&includeDescendants=true&workflowStatus=RELEASED'
    assert asked['the broadest root, released']['total'] == 81
    assert {(question['code'], question['query']) for question in report['questions']} >= {
        (ASKED, ''),
        (ASKED, '&includeDescendants=true'),
        (LEFT, ''),
        (ABOVE, '&includeDescendants=true&roles=value%20meaning'),
        (ABOVE, '&includeDescendants=true&workflowStatus=none&workflowStatus=RELEASED'),
    }


def _in(part: str, change: Callable[[Body], object]) -> Callable[[str, int, Body], tuple[int, Body]]:
    def changed(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if part in url:
            _ = change(body)
        return 200, body

    return changed


def _first_use(body: Body) -> Body:
    return body['dataElements'][0]['uses'][0]


LIST: Final = f'/semantic/usage?concept={ABOVE}'
FAULTS: Final[dict[str, tuple[str, Callable[[Body], object], str]]] = {
    'a data element left out': (LIST, lambda body: body['dataElements'].pop(1), 'first difference at 1'),
    'another status': (LIST, lambda body: body['dataElements'][0].update(workflowStatus='x'), 'difference at 0'),
    'another count of uses': (LIST, lambda body: body['dataElements'][0].update(usesTotal=9), 'difference at 0'),
    'another concept': (LIST, lambda body: _first_use(body)['concept'].update(code='C1'), 'difference at 0'),
    'said to be exact': (LIST, lambda body: _first_use(body).update(match='exact'), 'difference at 0'),
    'a use left out of the whole list': (
        '/semantic/usage/7000@1',
        lambda body: body['uses'].pop(),
        'the whole list of the uses of one data element is not the files',
    ),
    'another total': (LIST, lambda body: body.update(total=6), 'page 1: says'),
    'another export': (LIST, lambda body: body['state'].update(version='2026-01-01'), "says ('2026-01-01'"),
    'another release': (LIST, lambda body: body['hierarchyOf'].update(version='1'), 'page 1: says'),
    'a cursor without a next page': (LIST, lambda body: body.update(nextCursor=None), 'nextCursor does not agree'),
    'another list of B6': (
        f'/registry/data-elements?concept={ASKED}',
        lambda body: body['dataElements'].pop(),
        'not the data elements that /registry/data-elements lists',
    ),
}


@pytest.mark.parametrize(('part', 'change', 'said'), FAULTS.values(), ids=FAULTS)
def test_an_answer_that_differs_from_the_files_is_a_failure(
    checked: Run, part: str, change: Callable[[Body], object], said: str
) -> None:
    checked.front.change = _in(part, change)

    status, report = checked.main('--untimed')

    assert status == 1
    assert any(said in failure for failure in report['failures']), report['failures']


def test_a_list_that_cannot_be_walked_to_its_end_is_a_failure(checked: Run) -> None:
    checked.front.change = lambda url, _times, body: (503 if 'cursor' in url else 200, body)

    status, report = checked.main('--untimed')

    assert status == 1
    assert any('HTTP 503' in failure for failure in report['failures'])


@pytest.mark.parametrize(('limit', 'extra', 'wanted'), [(0.0, [], 1), (0.0, ['--untimed'], 0), (1e9, [], 0)])
def test_a_page_over_the_time_limit_is_a_failure_unless_untimed(
    checked: Run, monkeypatch: pytest.MonkeyPatch, limit: float, extra: list[str], wanted: int
) -> None:
    monkeypatch.setattr(check_s4, 'LIMIT_MS', limit)

    status, report = checked.main(*extra)

    assert (status, any('over the limit' in failure for failure in report['failures'])) == (wanted, wanted == 1)


def test_of_a_long_list_the_first_the_last_and_pages_between_are_timed(
    checked: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a list of three pages and two to be timed, then each caller asks for the first and the last."""
    monkeypatch.setattr(check_s4, 'TIMED', 2)

    _, report = checked.main('--untimed')

    assert report['questions'][0]['n'] == 2 * check_s4.CALLERS
    urls = [url for url in checked.front.urls() if url.startswith(f'{LIST}&') and url.endswith('=true')]
    assert len(urls) == 1 + check_s4.CALLERS
