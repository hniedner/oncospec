# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_s5 <ncit-state-dir> <cadsr-state-dir> <report.json> --base-url URL` (#231): what stored
values mean, through HTTP, against the states' files.

The service is the real one over the export and the releases of test_service_stored_values.py, served behind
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
from scripts import check_s5
from tests.check_support import Front
from tests.service_support import serving
from tests.test_service_permissible_values import load_releases
from tests.test_service_registry import load_export
from tests.test_service_stored_values import ROWS

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

type Body = dict[str, Any]


class Run(NamedTuple):
    front: Front
    main: Callable[..., tuple[int, Body]]


@pytest.fixture
def checked(database: Database, reader: Reader, tmp_path: Path) -> Iterator[Run]:
    del reader
    load_releases(database, tmp_path)
    load_export(database, tmp_path / 'export', *ROWS)
    [release] = [path.parent for path in (tmp_path / 'release').rglob('manifest.json')]
    front = Front(create_app())
    with serving(front) as port:

        def main(*options: str) -> tuple[int, Body]:
            report = tmp_path / 'report.json'
            states = [str(release), str(tmp_path / 'export' / 'state')]
            address = ['--base-url', f'http://127.0.0.1:{port}', '--passes', '1']
            status = check_s5.main([*states, str(report), *address, *options])
            return status, json.loads(report.read_text(encoding='utf-8'))

        yield Run(front, main)


def test_every_value_and_what_is_not_there_is_asked_for_and_agrees_with_the_files(checked: Run) -> None:
    """Given 9 data elements of 7 ids, 8 of whose domains list 21 different values, one of them three times and one
    twice, then every kind of question is counted by the outcome that the files expect, and no fault is found."""
    status, report = checked.main('--untimed')

    assert (status, report['failures']) == (0, [])
    assert report['compared'] == {
        'every value': {'questions': 21, 'found': 19, 'ambiguous': 2},
        'written otherwise': {'questions': 8, 'no-such-value': 8},
        'no listed value': {'questions': 1, 'no-such-value': 1},
        'unknown': {'questions': 8, 'unknown-data-element': 8},
    }
    assert [(each['questions'], each['n']) for each in report['widest']] == [(8, 4), (9, 4), (21, 4), (21, 4)]


def _first(change: Callable[[Body], object], outcome: str) -> Callable[[str, int, Body], tuple[int, Body]]:
    """`change` made to the first result of `outcome` in every answer that has one."""

    def changed(_url: str, _times: int, body: Body) -> tuple[int, Body]:
        for result in [each for each in body['results'] if each['outcome'] == outcome][:1]:
            _ = change(result)
        return 200, body

    return changed


def _check(result: Body) -> Body:
    return result['permissibleValues'][0]['meaning']['concepts'][0]['check']


FAULTS: Final[dict[str, tuple[Callable[[Body], object], str]]] = {
    'another outcome': (lambda result: result.update(outcome='ambiguous'), 'found'),
    'another meaning': (lambda result: result['permissibleValues'][0]['meaning'].update(id='9'), 'found'),
    'another stage': (lambda result: _check(result).update(stage='retired'), 'found'),
    'a value of several left out': (lambda result: result['permissibleValues'].pop(), 'ambiguous'),
    'a value alike not named': (lambda result: result.pop('alike', None), 'no-such-value'),
    'another number of values': (lambda result: result['valueDomain'].update(valueCount=99), 'no-such-value'),
    'other versions': (lambda result: result.update(versions=['7']), 'unknown-data-element'),
}


@pytest.mark.parametrize(('change', 'outcome'), FAULTS.values(), ids=FAULTS)
def test_a_result_that_differs_from_the_files_is_a_failure(
    checked: Run, change: Callable[[Body], object], outcome: str
) -> None:
    checked.front.change = _first(change, outcome)

    status, report = checked.main('--untimed')

    assert status == 1
    assert any('results are not the files' in failure for failure in report['failures']), report['failures']


ANSWERS: Final[dict[str, tuple[Callable[[Body], object], int, str]]] = {
    'a result too few': (lambda body: body['results'].pop(), 200, 'results for'),
    'another export': (lambda body: body['state'].update(version='2026-01-01'), 200, 'another export'),
    'another release': (lambda body: body['checkedAgainst'].update(version='1'), 200, 'another release'),
    'a store away': (lambda _body: None, 503, 'HTTP 503'),
}


@pytest.mark.parametrize(('change', 'status', 'said'), ANSWERS.values(), ids=ANSWERS)
def test_an_answer_that_is_not_the_one_asked_for_is_a_failure(
    checked: Run, change: Callable[[Body], object], status: int, said: str
) -> None:
    def changed(_url: str, _times: int, body: Body) -> tuple[int, Body]:
        _ = change(body)
        return status, body

    checked.front.change = changed

    code, report = checked.main('--untimed')

    assert code == 1
    assert any(said in failure for failure in report['failures']), report['failures']


@pytest.mark.parametrize('options', [(), ('--untimed',)], ids=['timed', 'untimed'])
def test_a_read_over_the_limit_is_a_failure_unless_untimed(
    checked: Run, monkeypatch: pytest.MonkeyPatch, options: tuple[str, ...]
) -> None:
    """Given a limit that no call can keep, then each of the four reads is a failure, and none with `--untimed`."""
    monkeypatch.setattr(check_s5, 'LIMIT_MS', 0.0)

    _, report = checked.main(*options)

    assert len([failure for failure in report['failures'] if 'over the limit' in failure]) == (0 if options else 4)
