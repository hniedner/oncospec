# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_a10 <ncit-state-dir> <report.json> --base-url URL` (#205): both map sets, through HTTP,
against the built state's files.

The service is the real one over a synthetic release of invented codes, served behind `check_support.Front`, whose
`change` plants each fault. What the script is to find is stated by hand.

Not seen: the full state (that run is recorded by hand), and real durations.
"""

import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NamedTuple

import pytest

from oncospec.service import create_app
from scripts import check_a10
from tests.check_support import Front
from tests.maps_support import built_release
from tests.maps_support import concept
from tests.maps_support import icdo
from tests.maps_support import load_maps
from tests.maps_support import mapping
from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

type Body = dict[str, Any]

CONCEPTS: Final = (
    concept(
        'C900',
        'Ninth',
        mapping('Invented gland', code='invented_site'),
        mapping('Invented organ', code='invented_site', relation=None),
        mapping('Invented gland', code=None),
        icdo('Invented growth', '0000/0'),
        icdo('Older growth', '0000/0', version='3.1'),
    ),
    concept('C1000', 'Thousandth', mapping('invented  GLAND', code='invented_site'), icdo('Invented growth', '0000/0')),
)


class Run(NamedTuple):
    front: Front
    main: Callable[..., tuple[int, str]]


@pytest.fixture
def checked(database: Database, reader: Reader, tmp_path: Path) -> Iterator[Run]:
    del reader
    state = built_release(tmp_path / 'maps', *CONCEPTS)
    _ = load_maps(database, state)
    front = Front(create_app())
    with serving(front) as port:

        def main(*extra: str) -> tuple[int, str]:
            report = tmp_path / 'report.json'
            base = f'http://127.0.0.1:{port}'
            status = check_a10.main([str(state), str(report), '--base-url', base, '--passes', '1', *extra])
            return status, report.read_text(encoding='utf-8')

        yield Run(front, main)


def test_both_sets_and_the_widest_reads_agree_and_the_report_holds_counts_only(checked: Run) -> None:
    status, text = checked.main('--untimed')
    report = json.loads(text)

    assert (status, report['failures']) == (0, [])
    assert report['sets'] == {
        'ncit-gdc': {'rows': 4, 'targets': 1, 'concepts_without_target_code': 1},
        'ncit-icdo3-3.2': {'rows': 2, 'targets': 1, 'concepts_without_target_code': 0},
    }
    assert report['leftOut'] == [{'target': 'ICDO3', 'targetVersion': '3.1', 'rows': 1}]
    assert [(read['read'], read['rows'], read['n']) for read in report['widest']] == [
        ('the concept with the most rows', 4, 4),
        ('ncit-gdc: the widest target', 3, 4),
        ('ncit-gdc: the widest term', 3, 4),
        ('ncit-icdo3-3.2: the widest target', 2, 4),
        ('ncit-icdo3-3.2: the widest term', 2, 4),
    ]
    for unsaid in ('invented', 'Invented', '0000'):
        assert unsaid not in text


def _changing(part: str, change: Callable[[Body], object]) -> Callable[[str, int, Body], tuple[int, Body]]:
    def changed(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if part in url:
            _ = change(body)
        return 200, body

    return changed


FAULTS: Final[dict[str, tuple[str, Callable[[Body], object], str]]] = {
    'a row left out': ('maps?target=invented_site', lambda body: body['maps'].pop(), 'or others'),
    'another term': ('maps?target=0000', lambda body: body['maps'][0].update(targetName='x'), 'or others'),
    'a row of another set': ('maps?target=0000', lambda body: body['maps'][0].update(setVersion='x'), 'or others'),
    'a row without a code lost': ('maps?source=C900', lambda body: body['maps'].clear(), 'ncit-gdc, source C900'),
    'another total': ('maps?target=0000', lambda body: body.update(total=3), 'a total that is not the files'),
    'another count of the set': (
        'ncit-gdc@26.09d',
        lambda body: body.get('set', {}).update(rows=5),
        'ncit-gdc: the set says 5 rows',
    ),
    'a left out count lost': (
        'ncit-icdo3-3.2@26.09d',
        lambda body: body.get('leftOut', []).clear(),
        'what is left out is not the files',
    ),
    'a set not in the states': (
        '/platform/states',
        lambda body: body['states'][0]['maps'].pop(),
        'does not name the two sets',
    ),
}


@pytest.mark.parametrize(('part', 'change', 'said'), FAULTS.values(), ids=FAULTS.keys())
def test_a_fault_in_an_answer_fails_the_check(
    checked: Run, part: str, change: Callable[[Body], object], said: str
) -> None:
    checked.front.change = _changing(part, change)

    status, text = checked.main('--untimed')

    assert status == 1
    assert any(said in failure for failure in json.loads(text)['failures']), text


@pytest.mark.parametrize(('limit', 'extra', 'status_wanted'), [(0.0, [], 1), (0.0, ['--untimed'], 0), (1e9, [], 0)])
def test_a_widest_read_over_the_limit_fails_unless_untimed(
    checked: Run, monkeypatch: pytest.MonkeyPatch, limit: float, extra: list[str], status_wanted: int
) -> None:
    monkeypatch.setattr(check_a10, 'LIMIT_MS', limit)

    status, text = checked.main(*extra)

    report = json.loads(text)
    over = [failure for failure in report['failures'] if f'over the limit of {limit} ms' in failure]
    assert (status, len(over)) == (status_wanted, 5 if status_wanted else 0), report['failures']
    assert report['failures'] == over
    assert report['limit_ms'] == limit
