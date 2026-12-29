"""Behaviour of scripts/cut_history_fixture.py: cut the history rows of a small fixture, verbatim, from a release's
`subset_cumulative_history_<v>.zip`. The source files here are synthetic."""

import importlib
import importlib.util
from pathlib import Path
import time
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
import zipfile

from tests.ncit_support import MEMBER
from tests.ncit_support import history_bytes
from tests.ncit_support import write_history

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Sequence

    import pytest

NCIT: Final = Path(__file__).parent / 'fixtures' / 'ncit'
COMMITTED: Final = NCIT / 'subset_cumulative_history_26.09d-fixture.zip'
CODES: Final = NCIT / 'fixture-codes.txt'
LINES: Final = (
    'C10|create|12-Aug-03|null',
    'C99|create|12-Aug-03|null',
    'C20|create|12-Aug-03|null',
    'C10|merge|30-Nov-20|C20',
    'C20|merge|30-Nov-20|C20',
    'C10|merge|30-Nov-20|C20',
    'C98|merge|30-Nov-20|C10',
    'C30|retire|30-Nov-20|C40',
)


def _main(argv: Sequence[str]) -> int:
    assert importlib.util.find_spec('scripts.cut_history_fixture'), 'scripts/cut_history_fixture.py does not exist'
    main = cast('Callable[[Sequence[str]], int]', importlib.import_module('scripts.cut_history_fixture').main)
    return main(argv)


def _cut(directory: Path, source: Path, codes: Path, name: str = 'out.zip') -> Path:
    out = directory / name
    assert _main([str(source), str(codes), str(out)]) == 0
    return out


def _codes(directory: Path, *codes: str) -> Path:
    path = directory / 'codes.txt'
    _ = path.write_text(''.join(f'{code}\n' for code in codes), encoding='utf-8')
    return path


def _content(path: Path) -> tuple[list[str], bytes]:
    with zipfile.ZipFile(path) as archive:
        return archive.namelist(), archive.read(archive.namelist()[0])


def test_the_cut_keeps_the_rows_of_the_listed_codes_and_of_the_codes_they_reference_verbatim(tmp_path: Path) -> None:
    """Given C10 and C30 listed, whose rows reference C20 and C40, then the cut's one member, named as the source's,
    holds the rows of C10, C20 and C30 byte for byte in the file's order, a repeated line repeated; not C99's, nor
    those of C98, which only references a listed code."""
    out = _cut(tmp_path, write_history(tmp_path, *LINES), _codes(tmp_path, 'C10', 'C30'))

    kept = [line for line in LINES if line.split('|')[0] in {'C10', 'C20', 'C30'}]
    assert _content(out) == ([MEMBER], history_bytes(*kept))


def test_the_same_cut_at_another_time_is_byte_identical(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given the same source and codes, cut at two different clock times, then the two files are the same bytes."""
    source, codes = write_history(tmp_path, *LINES), _codes(tmp_path, 'C10')
    monkeypatch.setattr(time, 'time', lambda: 1_000_000_000.0)
    first = _cut(tmp_path, source, codes, 'first.zip')
    monkeypatch.setattr(time, 'time', lambda: 1_700_000_000.0)

    assert _cut(tmp_path, source, codes, 'second.zip').read_bytes() == first.read_bytes()


def test_the_committed_history_fixture_is_the_cut_of_itself(tmp_path: Path) -> None:
    """Contract: cutting the committed history fixture with the fixture's codes gives the same bytes, so it holds no
    row the cut would leave out and was written by the cut."""
    assert COMMITTED.is_file(), f'{COMMITTED.name} is not committed'

    assert _cut(tmp_path, COMMITTED, CODES).read_bytes() == COMMITTED.read_bytes()


def test_the_committed_history_fixture_reaches_the_codes_the_fixtures_rows_reference() -> None:
    """Contract: the committed rows are those of the fixture's codes and of the codes their rows reference, both
    present."""
    assert COMMITTED.is_file(), f'{COMMITTED.name} is not committed'
    listed = set(CODES.read_text(encoding='utf-8').split())

    rows = [line.split('|') for line in _content(COMMITTED)[1].decode().splitlines()]

    referenced = {row[4] for row in rows if row[0] in listed and row[4] != 'null'}
    assert referenced - listed, 'the fixture rows reference no code outside the list'
    assert {row[0] for row in rows} - listed == referenced - listed


def test_a_reference_written_with_spaces_reaches_its_codes_rows(tmp_path: Path) -> None:
    """Given C10 listed, whose split names C20 with spaces around it (as 26.09d writes 344 splits), then the cut keeps
    C20's own rows too, and every kept line as written."""
    data = b'C10||split|01-Jan-20| C20 |\nC20||create|01-Jan-20|null|\nC99||create|01-Jan-20|null|\n'
    source = write_history(tmp_path, data=data)

    out = _cut(tmp_path, source, _codes(tmp_path, 'C10'))

    assert _content(out) == ([MEMBER], b'C10||split|01-Jan-20| C20 |\nC20||create|01-Jan-20|null|\n')


def test_only_a_listed_codes_references_are_followed(tmp_path: Path) -> None:
    """Given C10 listed, which splits into C50, and C97, not listed, merged into C96, then the cut keeps the rows of
    C10 and C50, not those of C97 or C96: one step from a listed code, never from another."""
    lines = (
        'C10|split|01-Jan-20|C50',
        'C50|create|01-Jan-20|null',
        'C97|merge|01-Jan-20|C96',
        'C96|create|01-Jan-20|null',
    )

    out = _cut(tmp_path, write_history(tmp_path, *lines), _codes(tmp_path, 'C10'))

    assert _content(out) == ([MEMBER], history_bytes(*lines[:2]))
