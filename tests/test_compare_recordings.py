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
    # The stated-only edges are not what EVS recorded as parents, except for C3263, whose one parent is stated.
    assert [entry['code'] for entry in report['parentsStated']['differences']] == ['C3810', 'C4835', 'C27291']
    assert report['parentsStated']['agreed'] == 1
    assert status == 0


def test_a_cut_that_agrees_in_every_field_gives_exit_zero(state_dir: Path, tmp_path: Path) -> None:
    """The control of the tests below: each starts from this cut and breaks one field."""
    status, report = compared(state_dir, written_cut(tmp_path, agreeing_bodies()), tmp_path)
    assert {field: report[field]['agreed'] == report[field]['compared'] > 0 for field in COUNTED} == dict.fromkeys(
        COUNTED, True
    )
    assert [report[field]['differences'] for field in COUNTED] == [[]] * len(COUNTED)
    # Nothing was left out of what EVS recorded, so no field counts a concept as read only so far (roles do: the
    # fixture lacks C27291's ancestor C3262).
    unrestricted = (
        'parents',
        'parentsStated',
        'children',
        'leaf',
        'associations',
        'inverseAssociations',
        'inverseRoles',
    )
    assert {field: report[field]['restricted'] for field in unrestricted} == dict.fromkeys(unrestricted, 0)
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


def _state(
    directory: Path,
    *,
    parents: list[tuple[str, str]],
    closure: list[tuple[str, str]],
    roles: list[tuple[str, str, str]],
    concepts: tuple[str, ...] = ('C1', 'C2', 'C4'),
) -> Path:
    """A state written by hand, as compact as the build writes it (the script finds a concept by its line's start): its
    `concepts` are C1, C2 and C4 unless given; `parents` are (child, parent), `closure` (ancestor, descendant) at
    depth 1, `roles` (code, role, target). A parent that is not a concept makes it a cut."""
    directory.mkdir()
    rows: dict[str, list[dict[str, Any]]] = {
        'concepts.jsonl': [{'code': code, 'annotations': []} for code in concepts],
        'parents.jsonl': [{'code': code, 'parent': parent, 'defining': False} for code, parent in parents],
        'roles.jsonl': [{'code': code, 'role': role, 'target': target} for code, role, target in roles],
        'associations.jsonl': [],
        'closure.jsonl': [{'ancestor': a, 'descendant': d, 'depth': 1} for a, d in closure],
    }
    for name, lines in rows.items():
        _ = (directory / name).write_text(
            ''.join(json.dumps(line, separators=(',', ':')) + '\n' for line in lines), encoding='utf-8'
        )
    return directory


def _whole_state(directory: Path) -> Path:
    """C1 and its child C2, whose parents are all its own: not a cut of a release."""
    return _state(directory, parents=[('C2', 'C1')], closure=[('C1', 'C2')], roles=[])


def _compared_cut(tmp_path: Path, state: Path, concepts: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    path = tmp_path / 'cut.json'
    _ = path.write_text(json.dumps({'concepts': {code: {'body': body} for code, body in concepts.items()}}), 'utf-8')
    report = tmp_path / 'report.json'
    status = compare_recordings.main([str(state), str(path), str(report)])
    return status, json.loads(report.read_text(encoding='utf-8'))


def test_on_a_state_that_is_not_a_cut_a_recorded_child_it_lacks_is_a_difference(tmp_path: Path) -> None:
    """Reading EVS only as far as the state reaches is for a cut; on a whole release a recorded child the state lacks
    (C3) is a difference, so the run exits 1."""
    state = _whole_state(tmp_path / 'state')
    status, _ = _compared_cut(tmp_path, state, {'C1': {'children': [{'code': 'C2'}, {'code': 'C3'}], 'leaf': False}})
    assert status == 1


def _exactly_compared_states(tmp_path: Path) -> dict[str, Path]:
    """Two states where C2's ancestors, C1 alone, are all concepts: one whole, one a cut (C4's parent C0 is no concept).
    In both C1 has the role R1 to C2, which C2 holds by inheritance."""
    roles = [('C1', 'R1', 'C2')]
    return {
        'a state that is no cut': _state(
            tmp_path / 'whole', parents=[('C2', 'C1')], closure=[('C1', 'C2')], roles=roles
        ),
        'a cut whose ancestors of the concept are all concepts': _state(
            tmp_path / 'cut', parents=[('C2', 'C1'), ('C4', 'C0')], closure=[('C1', 'C2'), ('C0', 'C4')], roles=roles
        ),
    }


@pytest.mark.parametrize('kind', ['a state that is no cut', 'a cut whose ancestors of the concept are all concepts'])
def test_a_recorded_role_the_state_lacks_is_a_difference_where_the_ancestors_are_all_concepts(
    tmp_path: Path, kind: str
) -> None:
    """Given C2's inherited role R1 and one recorded role more (R9 to C1), when every ancestor of C2 is a concept of
    the state, then the roles are compared exactly: the extra recorded role is a difference and the run exits 1. The
    same recording without the extra role agrees."""
    state = _exactly_compared_states(tmp_path)[kind]
    agreeing = [{'code': 'R1', 'relatedCode': 'C2'}]
    status, report = _compared_cut(tmp_path, state, {'C2': {'roles': agreeing}})
    assert (status, report['roles']['differences'], report['roles']['restricted']) == (0, [], 0)

    extra = [*agreeing, {'code': 'R9', 'relatedCode': 'C1'}]
    status, report = _compared_cut(tmp_path, state, {'C2': {'roles': extra}})
    (difference,) = report['roles']['differences']
    assert difference['code'] == 'C2'
    assert ['R9', 'C1'] in difference['theirs']
    assert status == 1


def test_a_recorded_role_the_state_lacks_is_not_a_difference_where_an_ancestor_is_no_concept(tmp_path: Path) -> None:
    """The control: C4's ancestor C0 is no concept of the cut state, so EVS's roles are read only as far as the state
    reaches (ours must be among them): the extra recorded role is left out, counted as restricted, and the run
    exits 0."""
    state = _exactly_compared_states(tmp_path)['a cut whose ancestors of the concept are all concepts']
    recorded = [{'code': 'R9', 'relatedCode': 'C1'}]
    status, report = _compared_cut(tmp_path, state, {'C4': {'roles': recorded}})
    assert (status, report['roles']['differences'], report['roles']['restricted']) == (0, [], 1)


def test_a_recorded_association_evs_computed_is_left_out_and_counted(state_dir: Path, tmp_path: Path) -> None:
    """Given the agreeing cut and one recorded association of C3264 that carries a `computed` qualifier (EVS's own
    membership, in no source file), when compared, then it is no difference and `computed` counts it; the same
    association without the qualifier is a difference."""
    bodies = agreeing_bodies()
    computed = {'code': 'A8', 'relatedCode': 'C3810', 'qualifiers': [{'type': 'computed'}]}
    bodies['C3264']['associations'].append(computed)
    status, report = compared(state_dir, written_cut(tmp_path, bodies), tmp_path)
    assert (report['associations']['computed'], report['associations']['differences'], status) == (1, [], 0)

    del computed['qualifiers']
    status, report = compared(state_dir, written_cut(tmp_path, bodies), tmp_path)
    assert (report['associations']['computed'], status) == (0, 1)
    assert [entry['code'] for entry in report['associations']['differences']] == ['C3264']


@pytest.mark.parametrize('arguments', [[], ['state', 'cut.json'], ['state', 'cut.json', 'report.json', 'more']])
def test_a_wrong_number_of_arguments_exits_two_with_the_usage_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], arguments: list[str]
) -> None:
    """The usage is the three paths of the docstring; nothing is read or written."""
    status = compare_recordings.main([str(tmp_path / argument) for argument in arguments])
    assert status == 2
    assert 'usage: compare_recordings.py <state-dir> <cut.json> <report.json>' in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def _cut_state(directory: Path, roles: list[tuple[str, str, str]] | None = None) -> Path:
    """C1 with its child C2, and C4 whose parent C0 is no concept of the state: a cut, where C1 and C2 have all their
    ancestors and C4 lacks one."""
    parents, closure = [('C2', 'C1'), ('C4', 'C0')], [('C1', 'C2'), ('C0', 'C4')]
    return _state(directory, parents=parents, closure=closure, roles=roles or [])


def test_a_non_leaf_whose_recorded_children_are_all_outside_the_state_but_has_one_in_it_is_a_difference(
    tmp_path: Path,
) -> None:
    """In a cut, a non-leaf whose recorded children are all outside the state is read as a leaf; C1 has C2 under it,
    so its leaf is false where the recording's is true: a difference."""
    state = _cut_state(tmp_path / 'state')
    status, report = _compared_cut(tmp_path, state, {'C1': {'leaf': False, 'children': [{'code': 'C9'}]}})
    assert [(entry['code'], entry['ours'], entry['theirs']) for entry in report['leaf']['differences']] == [
        ('C1', False, True)
    ]
    assert status == 1


def test_a_non_leaf_recorded_without_children_agrees_with_a_concept_that_has_some_and_is_not_restricted(
    tmp_path: Path,
) -> None:
    state = _cut_state(tmp_path / 'state')
    status, report = _compared_cut(tmp_path, state, {'C1': {'leaf': False}})
    assert (report['leaf']['agreed'], report['leaf']['restricted'], status) == (1, 0, 0)


def test_the_concepts_read_only_so_far_and_the_computed_entries_are_counted_over_all_of_them(tmp_path: Path) -> None:
    """Two concepts whose recorded inverse source is outside the state, and two whose recorded association EVS
    computed: the report counts both of each."""
    state = _cut_state(tmp_path / 'state')
    outside = {'code': 'A8', 'relatedCode': 'C0'}
    computed = {'code': 'A8', 'relatedCode': 'C9', 'qualifiers': [{'type': 'computed'}]}
    bodies = {code: {'inverseAssociations': [outside], 'associations': [computed]} for code in ('C1', 'C2')}
    status, report = _compared_cut(tmp_path, state, bodies)
    assert (report['inverseAssociations']['agreed'], report['inverseAssociations']['restricted']) == (2, 2)
    assert (report['associations']['agreed'], report['associations']['computed']) == (2, 2)
    assert status == 0


def test_a_role_the_state_has_and_a_cut_concept_lacks_is_a_difference_that_lists_what_was_recorded_whole(
    tmp_path: Path,
) -> None:
    """C4's ancestor C0 is no concept, so EVS's roles are read only as far as the state reaches: ours (R5 to C1) must
    be among them. It is not, so the difference lists the roles as recorded, the one that was not ours included."""
    state = _cut_state(tmp_path / 'state', roles=[('C4', 'R5', 'C1')])
    recorded = [{'code': 'R9', 'relatedCode': 'C1'}]
    status, report = _compared_cut(tmp_path, state, {'C4': {'roles': recorded}})
    assert [(entry['ours'], entry['theirs']) for entry in report['roles']['differences']] == [
        ([['R5', 'C1']], [['R9', 'C1']])
    ]
    assert status == 1


def test_differences_are_listed_in_the_order_of_the_concepts_numbers_not_of_their_texts(tmp_path: Path) -> None:
    """C2 comes before C10 although the text 'C10' sorts first."""
    state = _state(tmp_path / 'state', parents=[], closure=[], roles=[], concepts=('C1', 'C2', 'C10'))
    wrong = {'leaf': False, 'children': [{'code': 'C1'}]}  # the state has them as leaves
    _, report = _compared_cut(tmp_path, state, {'C10': wrong, 'C2': wrong})
    assert [entry['code'] for entry in report['leaf']['differences']] == ['C2', 'C10']


def test_each_judged_field_with_differences_is_named_on_stderr_with_its_count(
    state_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bodies = agreeing_bodies()
    _children_missing(bodies)
    _leaf_wrong(bodies)
    status, _ = compared(state_dir, written_cut(tmp_path, bodies), tmp_path)
    assert sorted(capsys.readouterr().err.splitlines()) == ['children: 1 differences', 'leaf: 1 differences']
    assert status == 1
