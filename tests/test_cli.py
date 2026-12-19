"""Behaviour of the `oncospec` command: `oncospec build ncit <source.owl> <state-dir>`."""

from pathlib import Path
from typing import Final

import pytest

from oncospec.cli import main

FIXTURE: Final = Path(__file__).parent / 'fixtures' / 'ncit' / 'ncit-26.09d-fixture.owl'
FIXTURE_CODES: Final = Path(__file__).parent / 'fixtures' / 'ncit' / 'fixture-codes.txt'


def fixture_without_version(tmp_path: Path) -> Path:
    source = tmp_path / 'source.owl'
    text = FIXTURE.read_text(encoding='utf-8').replace('<owl:versionInfo>26.09d</owl:versionInfo>', '')
    _ = source.write_text(text, encoding='utf-8')
    return source


def unusable(tmp_path: Path, kind: str) -> tuple[Path, Path]:
    """A (source, state) the build cannot use: a source cut short, one that declares an entity, one that is not
    there, or a state path that is a file."""
    source, state = tmp_path / 'source.owl', tmp_path / 'state'
    data = FIXTURE.read_bytes()
    if kind == 'truncated':
        _ = source.write_bytes(data[: len(data) // 2])
    elif kind == 'entity declaration':
        _ = source.write_bytes(data.replace(b'\n', b'\n<!DOCTYPE x [<!ENTITY e "x">]>\n', 1))
    elif kind == 'state is a file':
        _ = source.write_bytes(data)
        _ = state.write_text('mine', encoding='utf-8')
    return source, state


def test_build_ncit_builds_the_state_and_returns_zero(tmp_path: Path) -> None:
    state = tmp_path / 'state'
    assert main(['build', 'ncit', str(FIXTURE), str(state)]) == 0
    assert sorted(p.name for p in state.iterdir()) == ['concepts.jsonl', 'manifest.json', 'release.json']
    lines = (state / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(lines) == len(FIXTURE_CODES.read_text(encoding='utf-8').split())


def test_a_source_that_cannot_be_built_prints_the_reason_to_stderr_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a release without `owl:versionInfo`, then exit status 1, the reason on stderr, no state left."""
    source = fixture_without_version(tmp_path)
    state = tmp_path / 'state'

    assert main(['build', 'ncit', str(source), str(state)]) == 1

    assert 'versionInfo' in capsys.readouterr().err
    assert not state.exists() or not any(state.iterdir())


@pytest.mark.parametrize('kind', ['truncated', 'entity declaration', 'missing source', 'state is a file'])
def test_an_unusable_source_or_state_path_is_one_reason_line_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    """Given a source cut short, one that declares an entity, a source that is not there, or a state path that is a
    file, then exit status 1 and a single line on stderr naming the file, not a traceback."""
    source, state = unusable(tmp_path, kind)

    assert main(['build', 'ncit', str(source), str(state)]) == 1

    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert (state.name if kind == 'state is a file' else source.name) in err
    assert state.is_file() == (kind == 'state is a file')
    assert not state.is_dir() or not any(state.iterdir())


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
