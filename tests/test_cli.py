"""Behaviour of the `oncospec` command: `oncospec build ncit <source.owl> <state-dir>`."""

from pathlib import Path
from typing import TYPE_CHECKING
from typing import Final

from oncospec.cli import main

if TYPE_CHECKING:
    import pytest

FIXTURE: Final = Path(__file__).parent / 'fixtures' / 'ncit' / 'ncit-26.09d-fixture.owl'


def test_build_ncit_builds_the_state_and_returns_zero(tmp_path: Path) -> None:
    state = tmp_path / 'state'
    assert main(['build', 'ncit', str(FIXTURE), str(state)]) == 0
    assert sorted(p.name for p in state.iterdir()) == ['concepts.jsonl', 'manifest.json', 'release.json']
    assert len((state / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()) == 30


def test_a_source_that_cannot_be_built_prints_the_reason_to_stderr_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a release without `owl:versionInfo`, then exit status 1, the message on stderr, no manifest."""
    source = tmp_path / 'source.owl'
    _ = source.write_text(
        FIXTURE.read_text(encoding='utf-8').replace('<owl:versionInfo>26.09d</owl:versionInfo>', ''), encoding='utf-8'
    )
    state = tmp_path / 'state'
    assert main(['build', 'ncit', str(source), str(state)]) == 1
    assert 'versionInfo' in capsys.readouterr().err
    assert not (state / 'manifest.json').exists()
