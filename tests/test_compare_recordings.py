# pyright: reportAny=false, reportExplicitAny=false
"""`scripts/compare_recordings.py <state-dir> <cut.json> <report.json>`: the hierarchy, roles and associations of a
built state against what EVS recorded for the same concepts (M0.3 PR F; files only, no database).

On the committed fixture with its committed cut, what the fixture can show agrees. Synthetic cuts in `tmp_path` start
from a cut that agrees with the fixture's state in every field and break one field each, which must give exit 1 with
that one difference reported. The synthetic cut is written by hand from `parents.jsonl`, `roles.jsonl` and
`associations.jsonl` of the built fixture (the codes below), so it does not depend on the script's own reading.

What these tests cannot see: the full release (165 concepts, 84 with roles); the run on it is recorded by hand.
"""

import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest

from scripts import compare_recordings
from tests.service_support import ROOT
from tests.store_support import build_state

if TYPE_CHECKING:
    from pathlib import Path

COMMITTED_CUT: Final = ROOT / 'tests' / 'fixtures' / 'recorded' / 'evs-26.09d-concepts.json'
COUNTED: Final = ('parents', 'children', 'leaf', 'roles', 'associations', 'inverseAssociations', 'inverseRoles')
FIELDS: Final = (*COUNTED, 'parentsStated')

# C27291's own roles (R- code, target) and those of its parent C3264, as `roles.jsonl` of the built fixture holds them.
OWN_ROLES: Final = (
    'R103 C34222, R105 C53980, R107 C165667, R113 C53487, R114 C27214, R114 C36367, R114 C36368, R114 C36369, '
    'R114 C36616, R114 C37249, R114 C37251, R115 C3038, R115 C35380, R115 C35942, R115 C36184, R116 C2869, '
    'R140 C178457, R140 C178458, R140 C37252, R141 C165668, R176 C18322, R176 C99202, R176 C99211, R176 C99226, '
    'R176 C99259, R176 C99262, R176 C99281, R89 C37224, R89 C37229, R89 C37230, R89 C37231, R89 C37250, R89 C45455'
)
INHERITED_ROLES: Final = 'R103 C12950, R104 C13054, R137 C54105'


def _roles(pairs: str) -> list[dict[str, str]]:
    return [{'code': role, 'relatedCode': target} for role, target in (pair.split() for pair in pairs.split(','))]


def agreeing_bodies() -> dict[str, dict[str, Any]]:
    """What EVS would have recorded for seven fixture concepts if it agreed with the state in every field."""
    return {
        'C4835': {
            'parents': [
                {'code': 'C9312', 'defining': True},
                {'code': 'C35871', 'defining': True},
                {'code': 'C4817', 'defining': True},
            ],
            'children': [{'code': 'C6621', 'leaf': True}, {'code': 'C6622', 'leaf': True}],
            'leaf': False,
        },
        'C3810': {
            'parents': [{'code': 'C27574', 'defining': True}, {'code': 'C3263', 'defining': True}],
            'leaf': True,
        },
        'C3263': {'parents': [{'code': 'C3262'}], 'children': [{'code': 'C3810', 'leaf': True}], 'leaf': False},
        'C27291': {
            'parents': [{'code': 'C3264', 'defining': True}],
            'leaf': True,
            'roles': _roles(f'{OWN_ROLES}, {INHERITED_ROLES}'),
        },
        'C9292': {'inverseAssociations': [{'code': 'A14', 'relatedCode': 'C3264'}]},
        'C12578': {'inverseRoles': [{'code': 'R112', 'relatedCode': 'C9292'}]},
        'C3264': {
            'associations': [
                {'code': 'A14', 'relatedCode': 'C9292'},
                *(
                    {'code': 'A8', 'relatedCode': target}
                    for target in ('C138188', 'C138190', 'C156952', 'C156966', 'C158520')
                ),
            ]
        },
    }


def written_cut(directory: Path, bodies: dict[str, dict[str, Any]]) -> Path:
    cut: dict[str, Any] = {
        'source': {'note': 'synthetic'},
        'conceptStatuses': [],
        'concepts': {
            code: {'recorded_on': '2026-10-02', 'path': f'/c/{code}', 'body': body} for code, body in bodies.items()
        },
    }
    path = directory / 'cut.json'
    _ = path.write_text(json.dumps(cut), encoding='utf-8')
    return path


def compared(state_dir: Path, cut: Path, directory: Path) -> tuple[int, dict[str, Any]]:
    """The script's exit status and its report."""
    report = directory / 'report.json'
    status = compare_recordings.main([str(state_dir), str(cut), str(report)])
    written = json.loads(report.read_text(encoding='utf-8'))
    assert set(FIELDS) <= set(written), f'the report holds {sorted(written)}, not every field'
    return status, written


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    return build_state(tmp_path / 'state')


def test_the_fixtures_own_cut_agrees_in_every_field_it_can_show(state_dir: Path, tmp_path: Path) -> None:
    """Given the fixture state and the committed cut of 31 recordings, when compared, then the exit status is 0 and no
    field has a difference: the parents of 21 concepts and the associations of 14 agree; the other fields are
    compared too (the fixture holds the concepts, not all their neighbours, so what it cannot show is left out by the
    script's own rule for a cut state, not counted as a difference)."""
    status, report = compared(state_dir, COMMITTED_CUT, tmp_path)
    assert {field: (report[field]['compared'], report[field]['agreed']) for field in ('parents', 'associations')} == {
        'parents': (21, 21),
        'associations': (14, 14),
    }
    assert [report[field]['differences'] for field in COUNTED] == [[]] * len(COUNTED)
    assert all(report[field]['compared'] > 0 for field in ('children', 'leaf', 'roles', 'inverseAssociations'))
    assert status == 0


def test_the_stated_only_parents_are_reported_beside_the_parents_and_do_not_decide_the_exit_status(
    state_dir: Path, tmp_path: Path
) -> None:
    """Given a cut that agrees with the state, whose concepts have defining parents, when compared, then
    `parentsStated` is reported with its own counts (it counts the same concepts), and exit 0 stands: only `parents`
    counts for the exit status."""
    status, report = compared(state_dir, written_cut(tmp_path, agreeing_bodies()), tmp_path)
    assert report['parentsStated']['compared'] == report['parents']['compared'] == 4
    assert status == 0


def test_a_cut_that_agrees_in_every_field_gives_exit_zero(state_dir: Path, tmp_path: Path) -> None:
    """The control of the tests below: each starts from this cut and breaks one field."""
    status, report = compared(state_dir, written_cut(tmp_path, agreeing_bodies()), tmp_path)
    assert {field: report[field]['agreed'] == report[field]['compared'] > 0 for field in COUNTED} == dict.fromkeys(
        COUNTED, True
    )
    assert [report[field]['differences'] for field in COUNTED] == [[]] * len(COUNTED)
    assert status == 0


def _without(bodies: dict[str, dict[str, Any]], code: str, field: str, drop: str) -> None:
    bodies[code][field] = [item for item in bodies[code][field] if drop not in item.values()]


def _children_missing(bodies: dict[str, dict[str, Any]]) -> None:
    _without(bodies, 'C4835', 'children', 'C6622')


def _leaf_wrong(bodies: dict[str, dict[str, Any]]) -> None:
    bodies['C4835']['leaf'] = True  # the state has C6621 and C6622 under it


def _inherited_role_left_out(bodies: dict[str, dict[str, Any]]) -> None:
    _without(bodies, 'C27291', 'roles', 'C12950')  # the role of the parent C3264, which C27291 has by inheritance


def _inverse_association_added(bodies: dict[str, dict[str, Any]]) -> None:
    bodies['C9292']['inverseAssociations'].append({'code': 'A8', 'relatedCode': 'C3810'})


def _defining_marked_stated(bodies: dict[str, dict[str, Any]]) -> None:
    bodies['C3810']['parents'][1] = {'code': 'C3263'}


BREAKS: Final = {
    'a child missing': (_children_missing, 'children', 'C4835'),
    'a wrong leaf': (_leaf_wrong, 'leaf', 'C4835'),
    'an inherited role left out': (_inherited_role_left_out, 'roles', 'C27291'),
    'an inverse association added': (_inverse_association_added, 'inverseAssociations', 'C9292'),
    'a defining parent marked stated': (_defining_marked_stated, 'parents', 'C3810'),
}


@pytest.mark.parametrize('broken', list(BREAKS))
def test_one_broken_field_gives_exit_one_with_that_one_difference(state_dir: Path, tmp_path: Path, broken: str) -> None:
    """Given a cut that agrees except for one field of one concept, when compared, then the exit status is 1 and the
    one field has one difference, of that concept; every other field has none. (`parentsStated` is left out of "every
    other": it is a second reading of the parents, and its differences do not decide.)"""
    change, field, code = BREAKS[broken]
    bodies = agreeing_bodies()
    change(bodies)
    status, report = compared(state_dir, written_cut(tmp_path, bodies), tmp_path)
    assert [entry['code'] for entry in report[field]['differences']] == [code], broken
    assert report[field]['agreed'] == report[field]['compared'] - 1
    assert {f: report[f]['differences'] for f in COUNTED if f != field} == {f: [] for f in COUNTED if f != field}
    assert status == 1


def test_a_missing_child_is_ours_only_and_a_wrong_leaf_is_ours_against_theirs(state_dir: Path, tmp_path: Path) -> None:
    """The entry says what each side holds: the state has the child the recording lacks, and the state's leaf is false
    where the recording says true."""
    missing = agreeing_bodies()
    _children_missing(missing)
    _, report = compared(state_dir, written_cut(tmp_path, missing), tmp_path)
    (child,) = report['children']['differences']
    assert 'C6622' in json.dumps(child['ours'])
    assert 'C6622' not in json.dumps(child['theirs'])

    wrong = agreeing_bodies()
    _leaf_wrong(wrong)
    _, report = compared(state_dir, written_cut(tmp_path, wrong), tmp_path)
    (leaf,) = report['leaf']['differences']
    assert (leaf['ours'], leaf['theirs']) == (False, True)


def _whole_state(directory: Path) -> Path:
    """A state of two concepts, C1 and its child C2, whose parents are all its own: not a cut of a release."""
    directory.mkdir()
    files = {
        'concepts.jsonl': '{"code":"C1","annotations":[]}\n{"code":"C2","annotations":[]}\n',
        'parents.jsonl': '{"code":"C2","parent":"C1","defining":false}\n',
        'roles.jsonl': '',
        'associations.jsonl': '',
        'closure.jsonl': '{"ancestor":"C1","descendant":"C2","depth":1}\n',
    }
    for name, text in files.items():
        _ = (directory / name).write_text(text, encoding='utf-8')
    return directory


def test_on_a_state_that_is_not_a_cut_a_recorded_child_it_lacks_is_a_difference(tmp_path: Path) -> None:
    """Reading EVS only as far as the state reaches is for a cut; on a whole release a recorded child the state lacks
    (C3) is a difference, so the run exits 1."""
    state = _whole_state(tmp_path / 'state')
    cut = {'concepts': {'C1': {'body': {'children': [{'code': 'C2'}, {'code': 'C3'}], 'leaf': False}}}}
    path = tmp_path / 'cut.json'
    _ = path.write_text(json.dumps(cut), encoding='utf-8')
    status = compare_recordings.main([str(state), str(path), str(tmp_path / 'report.json')])
    assert status == 1
