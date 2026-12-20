"""Behaviour of the `oncospec` command: `oncospec build ncit <source.owl> <state-dir>`."""

from pathlib import Path
from typing import Final

import pytest

from oncospec.cli import main

FIXTURE: Final = Path(__file__).parent / 'fixtures' / 'ncit' / 'ncit-26.09d-fixture.owl'
FIXTURE_CODES: Final = Path(__file__).parent / 'fixtures' / 'ncit' / 'fixture-codes.txt'


def test_build_ncit_builds_the_state_and_returns_zero(tmp_path: Path) -> None:
    state = tmp_path / 'state'
    assert main(['build', 'ncit', str(FIXTURE), str(state)]) == 0
    assert sorted(p.name for p in state.iterdir()) == [
        'associations.jsonl',
        'closure.jsonl',
        'concepts.jsonl',
        'manifest.json',
        'names.jsonl',
        'parents.jsonl',
        'release.json',
        'roles.jsonl',
    ]
    lines = (state / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(lines) == len(FIXTURE_CODES.read_text(encoding='utf-8').split())


def test_a_source_that_cannot_be_built_is_one_reason_line_on_stderr_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given the fixture cut short (the builder's tests cover each reason), then exit status 1 and a single line on
    stderr naming the file, not a traceback, and no state left."""
    source, state = tmp_path / 'source.owl', tmp_path / 'state'
    data = FIXTURE.read_bytes()
    _ = source.write_bytes(data[: len(data) // 2])

    assert main(['build', 'ncit', str(source), str(state)]) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert source.name in err
    assert not state.exists()


def test_a_terminology_other_than_ncit_is_refused_as_a_usage_error(tmp_path: Path) -> None:
    """Given `oncospec build snomed ...`, then argparse refuses it with exit status 2 and builds nothing."""
    state = tmp_path / 'state'
    with pytest.raises(SystemExit) as refused:
        _ = main(['build', 'snomed', str(FIXTURE), str(state)])
    assert refused.value.code == 2
    assert not state.exists()


def test_no_command_is_a_usage_error() -> None:
    """Given `oncospec` with no command, then argparse refuses it with exit status 2."""
    with pytest.raises(SystemExit) as refused:
        _ = main([])
    assert refused.value.code == 2
