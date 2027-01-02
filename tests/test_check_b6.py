# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_b6 <ncit-state-dir> <cadsr-state-dir> <report.json> --base-url URL` (#205): the data
elements that use a concept, through HTTP, against the states' files.

The service is the real one over the export and the releases of test_service_concept_uses.py, served behind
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
from scripts import check_b6
from tests.check_support import Front
from tests.service_support import serving
from tests.test_service_concept_uses import PAGED
from tests.test_service_concept_uses import ROWS
from tests.test_service_concept_uses import USED
from tests.test_service_permissible_values import load_releases
from tests.test_service_registry import load_export

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

type Body = dict[str, Any]


class Run(NamedTuple):
    front: Front
    main: Callable[[], tuple[int, dict[str, Any]]]


@pytest.fixture
def checked(database: Database, reader: Reader, tmp_path: Path) -> Iterator[Run]:
    del reader
    load_releases(database, tmp_path)
    load_export(database, tmp_path / 'export', *ROWS)
    [release] = [path.parent for path in (tmp_path / 'release').rglob('manifest.json')]
    front = Front(create_app())
    with serving(front) as port:

        def main() -> tuple[int, dict[str, Any]]:
            report = tmp_path / 'report.json'
            states = [str(release), str(tmp_path / 'export' / 'state')]
            status = check_b6.main([*states, str(report), '--base-url', f'http://127.0.0.1:{port}', '--passes', '1'])
            return status, json.loads(report.read_text(encoding='utf-8'))

        yield Run(front, main)


def test_the_widest_code_of_each_role_the_median_and_the_drawn_are_walked_and_agree(checked: Run) -> None:
    status, report = checked.main()

    assert (status, report['failures']) == (0, [])
    chosen = {query['code']: query for query in report['queries']}
    rules = [rule for query in report['queries'] for rule in query['chosen']]
    assert {'widest object class', 'widest property', 'widest representation', 'widest value meaning'} <= set(rules)
    assert 'median' in chosen[USED]['chosen']  # two codes have fewer data elements, one has more
    assert rules.count('drawn') == report['used_codes'] == 4
    assert 'widest property' in chosen[PAGED]['chosen']
    assert (chosen[PAGED]['total'], chosen[PAGED]['pages'], chosen[PAGED]['n']) == (252, 3, 3)
    assert chosen[USED]['total'] == 5
    [most] = [code for code, query in chosen.items() if 'widest otherwise labelled' in query['chosen']]
    assert most == USED


def _of(code: str, change: Callable[[Body], object]) -> Callable[[str, int, Body], tuple[int, Body]]:
    def changed(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if f'concept={code}&' in url and 'cursor' not in url:
            _ = change(body)
        return 200, body

    return changed


FAULTS: Final[dict[str, tuple[Callable[[Body], object], str]]] = {
    'a data element left out': (lambda body: body['dataElements'].pop(1), 'first difference at 1'),
    'another status': (lambda body: body['dataElements'][0].update(workflowStatus='x'), 'first difference at 0'),
    'another total': (lambda body: body.update(total=6), 'total 6, the files 5'),
    'another count by workflow status': (lambda body: body['byWorkflowStatus'][0].update(count=9), 'byWorkflowStatus'),
    'other primary roles': (lambda body: body['dataElements'][0].update(primaryRoles=[]), 'first difference at 0'),
    'another count by role': (lambda body: body['byRole'].update(property=3), 'byRole'),
    'a cursor without a next page': (lambda body: body.update(nextCursor='x'), 'nextCursor does not agree'),
    'another export': (lambda body: body['state'].update(version='2026-01-01'), 'another export'),
    'another release': (lambda body: body['checkedAgainst'].update(version='1'), 'another release'),
    'another number otherwise labelled': (
        lambda body: body.update(otherwiseLabelled=0),
        'otherwiseLabelled 0, the files 3',
    ),
    'said to be absent': (lambda body: body['concept'].update(check={'stage': 'absent'}), 'says wrongly'),
}


@pytest.mark.parametrize(('change', 'said'), FAULTS.values(), ids=FAULTS)
def test_an_answer_that_differs_from_the_files_is_a_failure(
    checked: Run, change: Callable[[Body], object], said: str
) -> None:
    checked.front.change = _of(USED, change)

    status, report = checked.main()

    assert status == 1
    assert any(failure.startswith(USED) and said in failure for failure in report['failures']), report['failures']


def test_a_list_that_cannot_be_walked_to_its_end_is_a_failure(checked: Run) -> None:
    checked.front.change = lambda url, _times, body: (503 if 'cursor' in url else 200, body)

    status, report = checked.main()

    assert status == 1
    assert any(failure.startswith(PAGED) and 'HTTP 503' in failure for failure in report['failures'])
