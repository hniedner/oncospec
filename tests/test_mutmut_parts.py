# pyright: reportAny=false
# (the meta files are JSON)
"""Behaviour of scripts/mutmut_parts.py: select mutants by name, deal them out to parts, and merge the parts' results
with the check that every selected mutant has one.

The tests write meta files in the layout mutmut 3.10 leaves under `mutants/` (`<source>.meta`, JSON with
`exit_code_by_key`; null for a mutant not tested) and call the script as the workflow does, through `main`.
"""

import json
import re
from typing import TYPE_CHECKING
from typing import Final

import pytest

from scripts.mutmut_parts import main

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

STORE: Final = [f'oncospec.store.x_load__mutmut_{n}' for n in range(1, 6)]
CUT: Final = [f'scripts.cut_fixture.xǁCutǁrun__mutmut_{n}' for n in range(1, 4)]


def write_meta(directory: Path, source: str, codes: dict[str, int | None]) -> None:
    """A meta file of `source` under `directory`, as mutmut writes it."""
    meta = directory / f'{source}.meta'
    meta.parent.mkdir(parents=True, exist_ok=True)
    body = {'exit_code_by_key': codes, 'hash_by_function_name': {}, 'durations_by_key': {}}
    _ = meta.write_text(json.dumps(body), encoding='utf-8')


def generated(tmp_path: Path) -> Path:
    """A fresh mutants directory: every mutant of two files, none tested yet."""
    mutants = tmp_path / 'mutants'
    write_meta(mutants, 'src/oncospec/store.py', dict.fromkeys(STORE))
    write_meta(mutants, 'scripts/cut_fixture.py', dict.fromkeys(CUT))
    return mutants


def run(capsys: pytest.CaptureFixture[str], *argv: str | int | Path) -> tuple[int, str, str]:
    """`main` on `argv`: its exit status, standard output and standard error."""
    status = main([str(each) for each in argv])
    out, err = capsys.readouterr()
    return status, out, err


def selected(tmp_path: Path, names: list[str]) -> Path:
    """The selection file `select` writes."""
    path = tmp_path / 'selected.txt'
    _ = path.write_text(''.join(f'{name}\n' for name in names), encoding='utf-8')
    return path


def every(tmp_path: Path) -> Path:
    """The list of every generated mutant that `select` writes beside the selection."""
    path = tmp_path / 'generated.txt'
    _ = path.write_text(''.join(f'{name}\n' for name in sorted(STORE + CUT)), encoding='utf-8')
    return path


def shares(capsys: pytest.CaptureFixture[str], path: Path, parts: int) -> list[list[str]]:
    """Each part's share, as `share` prints it."""
    printed = [run(capsys, 'share', path, parts, part) for part in range(parts)]
    assert [status for status, _, _ in printed] == [0] * parts
    return [out.split() for _, out, _ in printed]


def test_select_without_a_pattern_writes_every_mutant_sorted_and_prints_the_parts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, out, _ = run(
        capsys, 'select', generated(tmp_path), 16, tmp_path / 'selected.txt', tmp_path / 'generated.txt'
    )

    assert status == 0
    assert (tmp_path / 'selected.txt').read_text(encoding='utf-8').splitlines() == sorted(STORE + CUT)
    assert out == 'count=8\nparts=8\nlist=[0, 1, 2, 3, 4, 5, 6, 7]\n'


def test_select_takes_names_and_fnmatch_patterns_as_mutmut_run_does(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    patterns = ['scripts.cut_fixture.*', STORE[3], 'oncospec.store.x_load__mutmut_[12]']

    status, out, _ = run(
        capsys, 'select', generated(tmp_path), 2, tmp_path / 'selected.txt', tmp_path / 'generated.txt', '--', *patterns
    )

    assert status == 0
    assert (tmp_path / 'selected.txt').read_text(encoding='utf-8').splitlines() == sorted([*CUT, *STORE[:2], STORE[3]])
    assert out == 'count=6\nparts=2\nlist=[0, 1]\n'


def test_select_fails_when_no_mutant_matches(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, out, err = run(
        capsys,
        'select',
        generated(tmp_path),
        16,
        tmp_path / 'selected.txt',
        tmp_path / 'generated.txt',
        'oncospec.cli.*',
    )

    assert (status, out) == (1, '')
    assert 'no mutant' in err
    assert not (tmp_path / 'selected.txt').exists()


@pytest.mark.parametrize(('parts', 'used'), [(1, 1), (256, 8)])
def test_select_accepts_the_fewest_and_the_most_parts(
    parts: int, used: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, out, _ = run(
        capsys, 'select', generated(tmp_path), parts, tmp_path / 'selected.txt', tmp_path / 'generated.txt'
    )

    assert status == 0
    assert f'parts={used}\n' in out


def test_a_call_without_a_command_is_refused_with_the_usage(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as refused:
        _ = run(capsys)

    assert refused.value.code == 2
    assert 'usage:' in capsys.readouterr().err


@pytest.mark.parametrize('parts', [0, 257])
def test_the_number_of_parts_is_from_1_to_256(parts: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as refused:
        _ = run(capsys, 'select', generated(tmp_path), parts, tmp_path / 'selected.txt', tmp_path / 'generated.txt')

    assert refused.value.code == 2
    assert 'from 1 to 256' in capsys.readouterr().err


@pytest.mark.parametrize('parts', [1, 3, 8])
def test_each_mutant_lands_in_exactly_one_part_and_the_parts_make_the_selection(
    parts: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    names = sorted(STORE + CUT)

    dealt = shares(capsys, selected(tmp_path, names), parts)

    assert sorted(name for share in dealt for name in share) == names
    assert all(dealt)
    assert max(map(len, dealt)) - min(map(len, dealt)) <= 1


def test_the_split_does_not_depend_on_the_order_of_the_selection(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    names = sorted(STORE + CUT)

    dealt = shares(capsys, selected(tmp_path, names), 3)
    again = shares(capsys, selected(tmp_path, names[::-1]), 3)

    assert again == dealt
    assert dealt[0] == names[0::3]


def test_a_part_without_a_mutant_fails_rather_than_print_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, out, err = run(capsys, 'share', selected(tmp_path, STORE[:2]), 3, 2)

    assert (status, out) == (1, '')
    assert 'part 2 of 3 has no mutant' in err


@pytest.mark.parametrize('part', [-1, 3])
def test_a_part_is_from_0_to_one_less_than_the_parts(
    part: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as refused:
        _ = run(capsys, 'share', selected(tmp_path, STORE), 3, part)

    assert refused.value.code == 2
    assert 'part must be from 0 to 2' in capsys.readouterr().err


def finished(tmp_path: Path, names: list[str], parts: int, codes: Mapping[str, int | None]) -> Path:
    """The results directory as the merge job downloads it: each part's meta files under `part-<part>/`, where the
    part has run its share (`codes`) and left every other mutant untested."""
    results = tmp_path / 'results'
    for part in range(parts):
        mine = names[part::parts]
        write_meta(
            results / f'part-{part}', 'src/oncospec/store.py', {n: codes[n] if n in mine else None for n in STORE}
        )
        write_meta(
            results / f'part-{part}', 'scripts/cut_fixture.py', {n: codes[n] if n in mine else None for n in CUT}
        )
    return results


def tables(markdown: str) -> list[list[list[str]]]:
    """The body rows, as cells, of each table that Markdown renders from `markdown`: a header row, a delimiter row
    with as many cells, then every line up to a blank line or a heading. It knows only what the summary uses (no
    escaped pipes, no lists or code blocks around a table)."""
    lines = [*markdown.splitlines(), '']
    cells = [line.strip().removeprefix('|').removesuffix('|').split('|') for line in lines]
    found: list[list[list[str]]] = []
    for at in range(1, len(lines)):
        if len(cells[at - 1]) != len(cells[at]) or not all(re.fullmatch(r' *:?-+:? *', each) for each in cells[at]):
            continue
        end = next(n for n in range(at + 1, len(lines)) if not lines[n] or lines[n].startswith('#'))
        found.append([[cell.strip() for cell in row] for row in cells[at + 1 : end]])
    return found


def test_merge_counts_each_status_and_lists_the_mutants_to_classify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    names = sorted(STORE + CUT)
    codes = dict.fromkeys(names, 1) | {STORE[0]: 0, STORE[1]: 36, CUT[0]: 35, CUT[1]: 33}
    summary = tmp_path / 'summary.md'

    status, out, err = run(
        capsys, 'merge', selected(tmp_path, names), every(tmp_path), 3, finished(tmp_path, names, 3, codes), summary
    )

    assert (status, err) == (0, '')
    assert out == summary.read_text(encoding='utf-8')
    assert 'Selected: 8. With a result: 8.' in out
    parts, statuses = tables(out)  # GitHub renders the summary: both tables, and no stray row in either
    assert parts == [['0', '3', '3'], ['1', '3', '3'], ['2', '2', '2']]
    counted = {status: int(count) for status, count in statuses}
    assert {status: count for status, count in counted.items() if count} == {
        'killed': 4,
        'survived': 1,
        'no tests': 1,
        'timeout': 1,
        'suspicious': 1,
    }
    assert (counted['skipped'], counted['not checked']) == (0, 0)
    assert f'## Survived (1)\n\n- `{STORE[0]}`\n' in out
    assert f'## Timeout (1)\n\n- `{STORE[1]}`\n' in out
    assert f'## Suspicious (1)\n\n- `{CUT[0]}`\n' in out


def test_merge_fails_when_a_part_reports_fewer_mutants_than_it_was_given(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    names = sorted(STORE + CUT)
    codes = dict.fromkeys(names, 1) | {names[1]: None}

    status, out, err = run(
        capsys,
        'merge',
        selected(tmp_path, names),
        every(tmp_path),
        3,
        finished(tmp_path, names, 3, codes),
        tmp_path / 'summary.md',
    )

    assert status == 1
    assert err == '7 of 8 selected mutants have a result\n'
    assert 'Selected: 8. With a result: 7.' in out
    assert '| 1 | 3 | 2 |' in out
    assert '| not checked | 1 |' in out


def test_merge_fails_when_a_part_tried_none_of_its_mutants(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    names = sorted(STORE + CUT)
    results = finished(tmp_path, names, 3, dict.fromkeys(names, 1))
    for meta in (results / 'part-2').rglob('*.meta'):
        meta.unlink()  # the part left nothing, as when it failed before mutmut wrote a result

    status, _, err = run(
        capsys, 'merge', selected(tmp_path, names), every(tmp_path), 3, results, tmp_path / 'summary.md'
    )

    assert status == 1
    assert err == '6 of 8 selected mutants have a result\npart 2 has no result for any of its 2 mutants\n'


def test_merge_counts_a_result_only_from_the_part_the_mutant_was_dealt_to(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    names = sorted(STORE + CUT)
    results = finished(tmp_path, names, 2, dict.fromkeys(names, 1) | {names[0]: None})
    meta = results / 'part-1' / 'src/oncospec/store.py.meta'
    body = json.loads(meta.read_text(encoding='utf-8'))
    body['exit_code_by_key'][names[0]] = 1  # part 1 has a result for a mutant of part 0
    _ = meta.write_text(json.dumps(body), encoding='utf-8')

    status, _, err = run(
        capsys, 'merge', selected(tmp_path, names), every(tmp_path), 2, results, tmp_path / 'summary.md'
    )

    assert status == 1
    assert err == '7 of 8 selected mutants have a result\n'


def test_select_also_writes_every_generated_mutant_whatever_the_patterns_select(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, _, _ = run(
        capsys, 'select', generated(tmp_path), 2, tmp_path / 'selected.txt', tmp_path / 'generated.txt', 'oncospec.*'
    )

    assert status == 0
    assert (tmp_path / 'selected.txt').read_text(encoding='utf-8').splitlines() == STORE
    assert (tmp_path / 'generated.txt').read_text(encoding='utf-8').splitlines() == sorted(STORE + CUT)


EXTRA: Final = 'oncospec.store.x_load__mutmut_6'


@pytest.mark.parametrize(
    ('change', 'reason'),
    [
        ('more', f'part 1 generated 1 mutant that select did not: {EXTRA}'),
        ('fewer', f'part 1 did not generate 1 mutant that select did: {CUT[2]}'),
    ],
    ids=['a part generates a mutant select did not', 'a part lacks a mutant select generated'],
)
def test_merge_fails_when_a_part_generated_other_mutants_than_select(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], change: str, reason: str
) -> None:
    """Given a selection of only the store's mutants, so that every selected one has a result, when a part's meta
    files hold a mutant that `select` never generated, or lack one it did, then merge fails naming the part and the
    mutant: a mutant outside the generated list would never be selected, and the run would pass without it."""
    names = sorted(STORE)
    results = finished(tmp_path, names, 2, dict.fromkeys(names, 1))
    meta = results / 'part-1' / ('src/oncospec/store.py.meta' if change == 'more' else 'scripts/cut_fixture.py.meta')
    body = json.loads(meta.read_text(encoding='utf-8'))
    if change == 'more':
        body['exit_code_by_key'][EXTRA] = None
    else:
        del body['exit_code_by_key'][CUT[2]]
    _ = meta.write_text(json.dumps(body), encoding='utf-8')

    status, out, err = run(
        capsys, 'merge', selected(tmp_path, names), every(tmp_path), 2, results, tmp_path / 'summary.md'
    )

    assert status == 1
    assert err == f'{reason}\n'
    assert f'- Failed: {reason}' in out
