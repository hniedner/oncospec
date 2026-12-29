"""Behaviour of the `oncospec` command: `oncospec build ...` and `oncospec index <state-dir> <directory>`."""

import hashlib
import json
from pathlib import Path
from typing import Final
from typing import cast
import zipfile

import pytest

from oncospec.cli import main
from tests.ncit_support import MEMBER
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import write_history
from tests.store_support import CADSR_FIXTURE
from tests.store_support import HISTORY
from tests.store_support import STATE_FILES
from tests.store_support import build_state

FIXTURE: Final = Path(__file__).parent / 'fixtures' / 'ncit' / 'ncit-26.09d-fixture.owl'
FIXTURE_CODES: Final = Path(__file__).parent / 'fixtures' / 'ncit' / 'fixture-codes.txt'


def _status(argv: list[str]) -> int | str | None:
    """The command's exit status, whether `main` returns it or the parser exits with it."""
    try:
        return main(argv)
    except SystemExit as exited:
        return exited.code


def _release(tmp_path: Path) -> Path:
    source = tmp_path / 'source.owl'
    _ = source.write_text(document(klass('C900001')), encoding='utf-8')
    return source


@pytest.mark.parametrize('choice', ['--history', '--without-history'])
def test_build_ncit_records_the_history_choice_it_was_given(tmp_path: Path, choice: str) -> None:
    """Given `--history <zip>` or `--without-history`, then the state is built and its manifest names the file read,
    or the file it lacks."""
    source, state = _release(tmp_path), tmp_path / 'state'
    history = write_history(tmp_path, 'C900001|create|12-Aug-03|null')
    given = [choice, str(history)] if choice == '--history' else [choice]

    assert _status(['build', 'ncit', str(source), str(state), *given]) == 0

    manifest = cast('dict[str, dict[str, object]]', json.loads((state / 'manifest.json').read_text(encoding='utf-8')))
    recorded = manifest.get('history', {})
    if choice == '--history':
        assert (recorded.get('name'), recorded.get('member')) == (history.name, MEMBER)
    else:
        assert recorded == {'absent': history.name}


@pytest.mark.parametrize('choices', [0, 2], ids=['neither', 'both'])
def test_build_ncit_requires_exactly_one_history_choice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], choices: int
) -> None:
    """Given neither `--history` nor `--without-history`, or both, then it exits non-zero with a message that names the
    two, and builds nothing: the choice is never guessed."""
    source, state = _release(tmp_path), tmp_path / 'state'
    history = write_history(tmp_path, 'C900001|create|12-Aug-03|null')
    given = ['--history', str(history), '--without-history'][: choices and 3]

    assert _status(['build', 'ncit', str(source), str(state), *given]) != 0

    message = capsys.readouterr().err.splitlines()[-1]
    assert 'unrecognized' not in message
    assert '--history' in message
    assert '--without-history' in message
    assert not state.exists()


def _cadsr_export(tmp_path: Path) -> Path:
    export = tmp_path / 'export.zip'
    with zipfile.ZipFile(export, 'w') as archive:
        for member in sorted(CADSR_FIXTURE.glob('*.xml'), key=lambda path: int(path.stem.rsplit('_', 1)[1])):
            archive.write(member, member.name)
    return export


def test_build_cadsr_builds_without_a_history_choice(tmp_path: Path) -> None:
    state = tmp_path / 'state'

    assert _status(['build', 'cadsr', str(_cadsr_export(tmp_path)), str(state)]) == 0

    assert (state / 'manifest.json').is_file()


@pytest.mark.parametrize('choice', ['--history', '--without-history'])
def test_build_cadsr_refuses_a_history_choice(tmp_path: Path, capsys: pytest.CaptureFixture[str], choice: str) -> None:
    """Given `build cadsr` with either flag, which only NCIt has, then it exits non-zero naming the flag and builds
    nothing."""
    state = tmp_path / 'state'
    given = [choice, str(write_history(tmp_path))] if choice == '--history' else [choice]

    assert _status(['build', 'cadsr', str(_cadsr_export(tmp_path)), str(state), *given]) != 0

    assert choice in capsys.readouterr().err
    assert not state.exists()


def test_build_ncit_builds_the_state_and_returns_zero(tmp_path: Path) -> None:
    state = tmp_path / 'state'
    assert _status(['build', 'ncit', str(FIXTURE), str(state), '--history', str(HISTORY)]) == 0
    assert sorted(p.name for p in state.iterdir()) == STATE_FILES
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

    assert _status(['build', 'ncit', str(source), str(state), '--without-history']) == 1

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


def test_index_writes_the_index_and_prints_its_path_as_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state, directory = build_state(tmp_path / 'state'), tmp_path / 'index'
    digest = hashlib.sha256((state / 'manifest.json').read_bytes()).hexdigest()
    written = directory / f'ncit@26.09d-{digest[:16]}.sqlite3'

    assert _status(['index', str(state), str(directory)]) == 0

    captured = capsys.readouterr()
    assert captured.out.splitlines() == [str(written)]
    assert captured.err == ''
    assert written.is_file()


def test_a_state_that_cannot_be_indexed_is_one_reason_line_on_stderr_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a state whose names.jsonl was changed after the build (tests/test_search_index.py covers each refusal),
    then exit status 1, a single line on stderr naming the directory, no traceback, and no file."""
    state, directory = build_state(tmp_path / 'spoiled-state'), tmp_path / 'index'
    with (state / 'names.jsonl').open('ab') as names:
        _ = names.write(b'\n')

    assert _status(['index', str(state), str(directory)]) == 1

    captured = capsys.readouterr()
    assert len(captured.err.strip().splitlines()) == 1
    assert state.name in captured.err
    assert 'Traceback' not in captured.err
    assert captured.out == ''
    assert list(directory.rglob('*')) == []
