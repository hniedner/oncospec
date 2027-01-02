# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `oncospec.ncit.build` with a release's history file (#40, #48): `history.jsonl`, the record of it in
`manifest.json` and `release.json`, and what is refused. Every release and history file is synthetic."""

import hashlib
import json
import locale
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
import zipfile

import pytest

from oncospec import ncit_history
from oncospec.states import BuildError
from tests.ncit_support import DEPRECATED
from tests.ncit_support import MEMBER
from tests.ncit_support import build_document
from tests.ncit_support import document
from tests.ncit_support import history_bytes
from tests.ncit_support import klass
from tests.ncit_support import write_history
from tests.ncit_support import write_zip
from tests.service_support import contract

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

RELEASE: Final = document(klass('C900001'))
GOOD: Final = 'C900001|create|12-Aug-03|null'


def _rows(state: Path) -> list[dict[str, Any]]:
    assert (state / 'history.jsonl').is_file(), 'the state has no history.jsonl'
    return [json.loads(line) for line in (state / 'history.jsonl').read_text(encoding='utf-8').splitlines()]


def _json(state: Path, name: str) -> dict[str, Any]:
    return json.loads((state / name).read_text(encoding='utf-8'))


def _built(tmp_path: Path, *lines: str, text: str = RELEASE, data: bytes | None = None) -> Path:
    return build_document(tmp_path, text, history=write_history(tmp_path, *lines, data=data))


def _refused(tmp_path: Path, history: Path, *fragments: str, text: str = RELEASE) -> None:
    with pytest.raises(BuildError) as refusal:
        _ = build_document(tmp_path, text, history=history)
    for fragment in fragments:
        assert fragment in str(refusal.value)
    assert not (tmp_path / 'state').exists()
    assert not [path for path in tmp_path.iterdir() if path.is_dir()], 'something was left or extracted'


def _row(code: str, action: str, date: str, position: int, reference: str | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {'code': code, 'action': action, 'date': date, 'position': position}
    return row if reference is None else {**row, 'reference': reference}


def test_each_line_is_a_row_in_the_files_order_with_its_position_among_the_codes_rows(tmp_path: Path) -> None:
    """Given every action, interleaved between two codes, with a `null` and a code as reference and a date on the
    release's own day, then history.jsonl holds one row each in the file's order: the date ISO, `yy` read as 20yy,
    `reference` only where the file writes a code, and `position` counting the code's own rows from 0."""
    state = _built(
        tmp_path,
        'C900001|create|12-Aug-03|null',
        'C900002|create|29-Feb-04|null',
        'C900001|split|01-Jan-10|C900003',
        'C900002|merge|30-Nov-20|C900001',
        'C900001|merge|30-Nov-20|C900001',
        f'C900002|retire|28-Sep-26|C{"9" * 9}',
    )

    assert _rows(state) == [
        _row('C900001', 'create', '2003-08-12', 0),
        _row('C900002', 'create', '2004-02-29', 0),
        _row('C900001', 'split', '2010-01-01', 1, 'C900003'),
        _row('C900002', 'merge', '2020-11-30', 1, 'C900001'),
        _row('C900001', 'merge', '2020-11-30', 2, 'C900001'),
        _row('C900002', 'retire', '2026-09-28', 2, f'C{"9" * 9}'),
    ]


def test_a_line_written_again_is_one_row_where_it_first_stood(tmp_path: Path) -> None:
    """Given a line written three times, around another, and two lines that differ only in the reference, then each
    distinct line is one row, in the order of its first occurrence, positions without gaps, and release.json counts
    the rows and the two duplicates."""
    state = _built(
        tmp_path,
        'C900001|merge|30-Nov-20|C900002',
        'C900001|merge|30-Nov-20|C900003',
        'C900001|merge|30-Nov-20|C900002',
        'C900001|retire|30-Nov-20|null',
        'C900001|merge|30-Nov-20|C900002',
    )

    assert _rows(state) == [
        _row('C900001', 'merge', '2020-11-30', 0, 'C900002'),
        _row('C900001', 'merge', '2020-11-30', 1, 'C900003'),
        _row('C900001', 'retire', '2020-11-30', 2),
    ]
    history = _json(state, 'release.json').get('history', {})
    assert (history.get('rows'), history.get('duplicates')) == (3, 2)


def test_the_release_record_names_the_codes_without_a_concept_and_the_active_ones_merged_away(tmp_path: Path) -> None:
    """Given history for a code with no concept (one merged, one only created), an active code merged into another, a
    deprecated code merged into another, an active survivor's own row, and an active code with a split and a retire,
    then release.json lists exactly the codes with rows and no concept, and exactly the active codes with a merge row
    whose reference is another code; a referenced code without rows of its own is in neither list."""
    release = document(
        klass('C900001') + klass('C900002') + klass('C900003', DEPRECATED) + klass('C900004') + klass('C900005')
    )
    state = _built(
        tmp_path,
        'C900002|merge|30-Nov-20|C900001',
        'C900001|merge|30-Nov-20|C900001',
        'C900003|merge|30-Nov-20|C900001',
        'C900004|split|30-Nov-20|C900008',
        'C900005|retire|30-Nov-20|C900009',
        'C1000000|merge|30-Nov-20|C900001',
        'C900|create|30-Nov-20|null',
        'C900|create|01-Dec-20|null',
        text=release,
    )

    assert _json(state, 'release.json').get('history') == {
        'rows': 8,
        'duplicates': 0,
        'referencesWithSpace': 0,
        'referencesNotCodes': [],
        'unreadLines': [],
        'codesWithoutConcept': ['C900', 'C1000000'],
        'activeWithMerge': ['C900002'],
    }


def test_the_manifest_records_the_history_file_and_checksums_the_rows(tmp_path: Path) -> None:
    """Given a release with its history file, then the manifest is format 4, holds the file's name, size, SHA-256 and
    member, and the SHA-256 of history.jsonl."""
    history = write_history(tmp_path, GOOD)

    state = build_document(tmp_path, RELEASE, history=history)

    manifest = _json(state, 'manifest.json')
    assert manifest['format'] == 4
    assert manifest['history'] == {
        'name': history.name,
        'bytes': history.stat().st_size,
        'sha256': hashlib.sha256(history.read_bytes()).hexdigest(),
        'member': MEMBER,
    }
    assert manifest['files']['history.jsonl'] == hashlib.sha256((state / 'history.jsonl').read_bytes()).hexdigest()


def test_a_release_built_without_history_names_the_file_it_lacks(tmp_path: Path) -> None:
    """Given no history file, then the manifest's `history` is `absent` with the name the release's file would have,
    and history.jsonl is there, listed and empty."""
    state = build_document(tmp_path, document(klass('C900001'), version='25.12e'), history=None)

    manifest = _json(state, 'manifest.json')
    assert manifest.get('history') == {'absent': 'subset_cumulative_history_25.12e.zip'}
    assert _rows(state) == []
    assert manifest['files']['history.jsonl'] == hashlib.sha256(b'').hexdigest()
    assert 'history' not in _json(state, 'release.json'), 'a release without the file counts no history rows'


# --- the most rows a code may have (#48) ----------------------------------------------------------------------------


def _events_bound() -> int:
    """The contract's `maxItems` of a history answer's `events`, which is never cut."""
    return contract()['components']['schemas']['HistoryAnswer']['properties']['events']['maxItems']


def _rows_of(code: str, count: int) -> list[str]:
    return [f'{code}|split|12-Aug-03|C{number}' for number in range(2000000, 2000000 + count)]


def test_more_rows_of_one_code_than_the_contract_serves_fail_the_build(tmp_path: Path) -> None:
    """Given a code with one distinct row more than the contract's `maxItems` of `events` (101), another code's row
    between them and one of them written again, then the build fails naming the file, the code and the count of its
    distinct rows, and leaves nothing."""
    past = _events_bound() + 1
    rows = _rows_of('C900007', past)
    history = write_history(tmp_path, *rows[:50], GOOD, *rows[50:], rows[0])

    _refused(tmp_path, history, history.name, 'C900007', str(past))


def test_as_many_rows_of_one_code_as_the_contract_serves_build_however_often_one_is_written(tmp_path: Path) -> None:
    """Given a code with exactly the contract's `maxItems` of distinct rows and one of them written again, then the
    build holds them all."""
    rows = _rows_of('C900007', _events_bound())

    state = _built(tmp_path, *rows, rows[0])

    assert len(_rows(state)) == _events_bound()


def test_the_bound_on_rows_is_each_codes_own(tmp_path: Path) -> None:
    """Given one row more than the bound spread over two codes, then the build holds them all."""
    past = _events_bound() + 1

    state = _built(tmp_path, *_rows_of('C900007', past // 2), *_rows_of('C900008', past - past // 2))

    assert len(_rows(state)) == past


def _predecessors_bound() -> int:
    """The contract's `maxItems` of a history answer's `predecessors`, which is never cut."""
    return contract()['components']['schemas']['HistoryAnswer']['properties']['predecessors']['maxItems']


def _merged_into(code: str, count: int) -> list[str]:
    return [f'C{number}|merge|12-Aug-03|{code}' for number in range(2000000, 2000000 + count)]


def test_more_codes_merged_into_one_than_the_contract_serves_fail_the_build(tmp_path: Path) -> None:
    """Given one merge into a code more than the contract's `maxItems` of `predecessors`, then the build fails naming
    the file, the code and the count, and leaves nothing."""
    past = _predecessors_bound() + 1
    history = write_history(tmp_path, *_merged_into('C900007', past))

    _refused(tmp_path, history, history.name, 'C900007', str(past))


def test_as_many_merges_into_one_code_as_the_contract_serves_build(tmp_path: Path) -> None:
    """Given exactly the contract's `maxItems` of merges into a code, beside its own merge row, then the build holds
    them all."""
    rows = [*_merged_into('C900007', _predecessors_bound()), 'C900007|merge|12-Aug-03|C900007']

    state = _built(tmp_path, *rows)

    assert len(_rows(state)) == _predecessors_bound() + 1


# --- dates --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('date', ['29-Sep-26', '01-Jan-27', '31-Dec-99'])
def test_a_history_date_after_the_release_fails_the_build(tmp_path: Path, date: str) -> None:
    """Given a row dated after the release's dc:date, `99` read as 2099 and never 1999, then the build fails."""
    _refused(tmp_path, write_history(tmp_path, GOOD, f'C900001|retire|{date}|null'), 'line 2')


@pytest.mark.parametrize('date', ['28 September 2026', 'Sep 28, 2026', '2026-09-28', '', None])
def test_a_release_date_that_does_not_parse_fails_a_build_with_history(tmp_path: Path, date: str | None) -> None:
    """Given a history file and a dc:date that is not `<Month> <day>, <year>`, or none, then the build fails naming
    the date."""
    _refused(tmp_path, write_history(tmp_path, GOOD), 'date', text=document(klass('C900001'), date=date))


@pytest.mark.parametrize('date', ['28 September 2026', None])
def test_a_release_date_is_not_read_for_a_build_without_history(tmp_path: Path, date: str | None) -> None:
    """Given no history file, then a release whose date does not parse, or has none, builds as before."""
    state = build_document(tmp_path, document(klass('C900001'), date=date), history=None)

    assert _json(state, 'release.json')['date'] == date


@pytest.mark.parametrize('month', ['aug', 'AUG', 'Okt', 'Mai', 'August'])
def test_a_month_written_any_other_way_fails_the_build_naming_the_line(tmp_path: Path, month: str) -> None:
    """Given a month in another case, another language or in full, then the build fails naming the line."""
    _refused(tmp_path, write_history(tmp_path, GOOD, f'C900001|retire|12-{month}-03|null'), 'line 2')


@pytest.mark.parametrize('date', ['september 28, 2026', 'SEPTEMBER 28, 2026', 'Oktober 28, 2026', 'Sep 28, 2026'])
def test_a_release_month_written_any_other_way_fails_the_build(tmp_path: Path, date: str) -> None:
    _refused(tmp_path, write_history(tmp_path, GOOD), date, text=document(klass('C900001'), date=date))


def test_dates_are_read_by_english_month_names_whatever_the_locale(tmp_path: Path) -> None:
    """Given a process whose LC_TIME is not English, then the release's `December` and the history's `Mar`, `May`,
    `Oct` and `Dec` give the same ISO dates. Skipped where no such locale is installed (CI's runners): there the
    reader is held by calling no function that reads the locale, as it reads month names from its own table."""
    previous = locale.setlocale(locale.LC_TIME)
    for name in ('de_DE.UTF-8', 'fr_FR.UTF-8', 'es_ES.UTF-8'):
        try:
            _ = locale.setlocale(locale.LC_TIME, name)
            break
        except locale.Error:
            continue
    else:
        pytest.skip('no de_DE, fr_FR or es_ES locale is installed, so no non-English LC_TIME can be set')
    try:
        state = _built(
            tmp_path,
            'C900001|create|05-Mar-26|null',
            'C900001|split|10-May-26|C900001',
            'C900001|merge|01-Oct-26|C900001',
            'C900001|retire|28-Dec-26|null',
            text=document(klass('C900001'), date='December 28, 2026'),
        )
    finally:
        _ = locale.setlocale(locale.LC_TIME, previous)

    assert [row['date'] for row in _rows(state)] == ['2026-03-05', '2026-05-10', '2026-10-01', '2026-12-28']


# --- malformed lines ----------------------------------------------------------------------------------------------

LONG: Final = 'C' + '1' * 10
MALFORMED: Final = {
    'five fields': 'C900001||create|12-Aug-03|null',
    'seven fields': 'C900001||create|12-Aug-03|null||',
    'field two filled': 'C900001|x|create|12-Aug-03|null|',
    'field six filled': 'C900001||create|12-Aug-03|null|x',
    'an empty line': '',
    'no code': '||create|12-Aug-03|null|',
    'a code of another letter': 'R100||create|12-Aug-03|null|',
    'a code with a leading zero': 'C01||create|12-Aug-03|null|',
    'a code past the length bound': f'{LONG}||create|12-Aug-03|null|',
    'an unknown action': 'C900001||rename|12-Aug-03|null|',
    'an action in another case': 'C900001||Create|12-Aug-03|null|',
    'an ISO date': 'C900001||create|2003-08-12|null|',
    'a four-digit year': 'C900001||create|12-Aug-2003|null|',
    'a day the month lacks': 'C900001||create|31-Feb-03|null|',
    'no date': 'C900001||create||null|',
    'no reference': 'C900001||create|12-Aug-03||',
    'a reference that is no code': 'C900001||merge|12-Aug-03|none|',
    'a reference past the length bound': f'C900001||merge|12-Aug-03|{LONG}|',
}


@pytest.mark.parametrize('which', MALFORMED)
def test_a_malformed_line_fails_the_build_naming_its_number(tmp_path: Path, which: str) -> None:
    """Given two good lines and then a malformed one, then the build fails naming line 3 and leaves nothing."""
    data = history_bytes(GOOD, 'C900001|retire|13-Aug-03|null') + f'{MALFORMED[which]}\n'.encode()

    _refused(tmp_path, write_history(tmp_path, data=data), 'line 3')


def test_a_line_that_is_not_utf8_fails_the_build_naming_its_number(tmp_path: Path) -> None:
    data = history_bytes(GOOD) + b'C900001||create|12-Aug-03|null\xff|\n'

    _refused(tmp_path, write_history(tmp_path, data=data), 'line 2')


def test_a_modify_line_fails_the_build_naming_its_number(tmp_path: Path) -> None:
    """Given a `modify` line, which the full history holds and the subset file does not, then the build fails naming
    the line: the wrong file is never read as if its edits were not there."""
    _refused(tmp_path, write_history(tmp_path, GOOD, 'C900001|modify|13-Aug-03|null'), 'line 2', 'modify')


# --- the archive --------------------------------------------------------------------------------------------------


def _members(*names: str) -> Callable[[Path], Path]:
    return lambda path: write_zip(path, [(name, history_bytes(GOOD)) for name in names])


def _not_a_zip(path: Path) -> Path:
    _ = path.write_bytes(history_bytes(GOOD))
    return path


def _missing(path: Path) -> Path:
    return path


def _size_understated(path: Path) -> Path:
    """The member's size written, in both of its headers, as that of its first line."""
    data = history_bytes(GOOD, 'C900001|retire|13-Aug-03|null')
    raw = bytearray(write_zip(path, [(MEMBER, data)]).read_bytes())
    real, claimed = len(data).to_bytes(4, 'little'), len(history_bytes(GOOD)).to_bytes(4, 'little')
    assert raw.count(real) == 2
    _ = path.write_bytes(bytes(raw).replace(real, claimed))
    return path


def _damaged(path: Path) -> Path:
    """The first byte of the member's compressed data made an invalid deflate block."""
    raw = bytearray(write_zip(path, [(MEMBER, history_bytes(GOOD))]).read_bytes())
    raw[30 + len(MEMBER)] = 0x07
    _ = path.write_bytes(bytes(raw))
    return path


def _patched(local: int, central: int, value: int) -> Callable[[Path], Path]:
    """The member's two-byte field at `local` in its local header and at `central` in its central one set to `value`
    (flags: 6 and 8; compression method: 8 and 10)."""

    def patch(path: Path) -> Path:
        raw = bytearray(write_zip(path, [(MEMBER, history_bytes(GOOD))]).read_bytes())
        start = raw.index(b'PK\x01\x02')
        for offset in (local, start + central):
            raw[offset : offset + 2] = value.to_bytes(2, 'little')
        _ = path.write_bytes(bytes(raw))
        return path

    return patch


ARCHIVES: Final[dict[str, Callable[[Path], Path]]] = {
    'the member of another release': _members('subset_cumulative_history_26.08a.txt'),
    'no member': _members(),
    'two members': _members(MEMBER, 'ReadMe_history.txt'),
    'a directory beside the member': _members(MEMBER, 'history/'),
    'the member in a directory': _members(f'history/{MEMBER}'),
    'the member by a parent path': _members(f'../{MEMBER}'),
    'the member by an absolute path': _members(f'/{MEMBER}'),
    'not a zip': _not_a_zip,
    'no such file': _missing,
    'a header that understates the size': _size_understated,
    'damaged data': _damaged,
    'an encrypted member': _patched(6, 8, 0x1),
    'a compression method zipfile cannot read': _patched(8, 10, 99),
}


@pytest.mark.parametrize('which', ARCHIVES)
def test_an_archive_that_is_not_the_releases_one_history_file_fails_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    """Given an archive with another member, more than one, one behind a path, one that cannot be read, or none at
    all, then the build fails naming the file and nothing is written or extracted."""
    elsewhere = tmp_path.parent / f'{tmp_path.name}-cwd'
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    history = ARCHIVES[which](tmp_path / 'subset_cumulative_history_26.09d.zip')

    _refused(tmp_path, history, history.name)

    assert not list(elsewhere.iterdir())
    assert not (tmp_path.parent / MEMBER).exists()


def _member_of(size: int) -> tuple[bytes, int]:
    """A history file of exactly `size` bytes, all good lines, mostly one line over and over; its distinct lines."""
    line = b'C1||create|12-Aug-03|null|\n'
    count, short = divmod(size, len(line))
    wider = [b'C1' + b'0' * width + line[2:] for width in [8] * (short // 8) + ([short % 8] if short % 8 else [])]
    data = b''.join(wider) + line * (count - len(wider))
    assert len(data) == size
    return data, len(set(wider)) + 1


def test_a_member_of_exactly_the_byte_bound_is_read(tmp_path: Path) -> None:
    data, distinct = _member_of(ncit_history.MAX_HISTORY_BYTES)

    state = build_document(tmp_path, RELEASE, history=write_history(tmp_path, data=data))

    assert len(_rows(state)) == distinct


def test_a_member_one_byte_past_the_bound_fails_the_build(tmp_path: Path) -> None:
    """Given a member of MAX_HISTORY_BYTES + 1 bytes, every line good, so only its size can refuse it."""
    data, _ = _member_of(ncit_history.MAX_HISTORY_BYTES + 1)
    history = write_history(tmp_path, data=data)
    with zipfile.ZipFile(history) as archive:
        assert archive.getinfo(MEMBER).file_size == ncit_history.MAX_HISTORY_BYTES + 1

    _refused(tmp_path, history, history.name)


# --- the shapes 26.09d's file writes besides the plain one (advisor's rulings on #40) ------------------------------


def _history_record(state: Path) -> dict[str, Any]:
    return _json(state, 'release.json')['history']


def test_a_reference_written_with_ascii_spaces_is_read_trimmed_and_counted(tmp_path: Path) -> None:
    """Given a split whose reference is written ' C900002' (as 344 lines of 26.09d's file are), one written with a
    trailing space, and a spaced ' null', then the references are read without the spaces, the null as none, and
    release.json counts the three lines."""
    data = (
        b'C900001||split|01-Jan-10| C900002|\n'
        + b'C900001||split|01-Jan-10|C900003 |\n'
        + b'C900001||retire|02-Jan-10| null|\n'
    )
    state = _built(tmp_path, data=data)

    assert _rows(state) == [
        _row('C900001', 'split', '2010-01-01', 0, 'C900002'),
        _row('C900001', 'split', '2010-01-01', 1, 'C900003'),
        _row('C900001', 'retire', '2010-01-02', 2),
    ]
    assert _history_record(state)['referencesWithSpace'] == 3


@pytest.mark.parametrize(
    'line',
    [
        'C900001||split|01-Jan-10|\tC900002|',
        'C900001||split|01-Jan-10|\u00a0C900002|',
        'C900001||split|01-Jan-10|C900 002|',
        ' C900001||split|01-Jan-10|C900002|',
        'C900001|| split|01-Jan-10|C900002|',
        'C900001||split| 01-Jan-10|C900002|',
    ],
    ids=['a tab', 'a non-breaking space', 'a space inside', 'a spaced code', 'a spaced action', 'a spaced date'],
)
def test_any_other_space_fails_the_build_naming_the_line(tmp_path: Path, line: str) -> None:
    """Only ASCII spaces around the reference are read past; any other space fails the build."""
    _refused(tmp_path, write_history(tmp_path, data=history_bytes(GOOD) + f'{line}\n'.encode()), 'line 2')


def test_a_retire_reference_that_is_no_concept_code_is_kept_as_text(tmp_path: Path) -> None:
    """Given retire lines whose reference is K22 or ROOT (as 26.09d's file writes ten), then each row keeps it as
    written in `referenceText`, never in `reference` and never read as none, and release.json lists their codes."""
    state = _built(
        tmp_path,
        'C900001|retire|01-Jan-10|K22',
        'C900002|retire|01-Jan-10|ROOT',
        'C900003|retire|01-Jan-10|C900001',
    )

    rows = _rows(state)
    assert rows[:2] == [
        {'code': 'C900001', 'action': 'retire', 'date': '2010-01-01', 'position': 0, 'referenceText': 'K22'},
        {'code': 'C900002', 'action': 'retire', 'date': '2010-01-01', 'position': 0, 'referenceText': 'ROOT'},
    ]
    assert not [row for row in rows if 'reference' in row and 'referenceText' in row]
    assert _history_record(state)['referencesNotCodes'] == ['C900001', 'C900002']


@pytest.mark.parametrize(
    'line',
    [
        'C900001||retire|01-Jan-10|none|',
        'C900001||retire|01-Jan-10|K2345678901|',
        'C900001||retire|01-Jan-10|K 22|',
        'C900001||split|01-Jan-10|K22|',
        'C900001||merge|01-Jan-10|ROOT|',
    ],
    ids=['lowercase', 'eleven characters', 'a space inside', 'on a split', 'on a merge'],
)
def test_a_non_code_reference_of_another_form_or_action_fails_the_build(tmp_path: Path, line: str) -> None:
    _refused(tmp_path, write_history(tmp_path, data=history_bytes(GOOD) + f'{line}\n'.encode()), 'line 2')


UUID: Final = '513ec825-e04e-4e83-81bf-a372c135d789'


def test_a_create_line_for_a_uuid_is_no_row_and_is_listed_verbatim(tmp_path: Path) -> None:
    """Given a create line whose code is a UUID (as five lines of 26.09d's file are), written twice, then it is no
    history row, and release.json lists it once, with both its line numbers and its text as written."""
    data = history_bytes(GOOD) + f'{UUID}||create|15-Jun-17|null|\n'.encode() * 2
    state = _built(tmp_path, data=data)

    assert [row['code'] for row in _rows(state)] == ['C900001']
    assert _history_record(state)['unreadLines'] == [{'lines': [2, 3], 'text': f'{UUID}||create|15-Jun-17|null|'}]


def test_more_unread_lines_than_the_bound_fail_the_build(tmp_path: Path) -> None:
    """Given MAX_UNREAD_LINES distinct UUID create lines, the build holds; one more fails it, naming the bound: a file
    of a new form cannot pass as mostly unread."""

    def uuid_lines(count: int) -> bytes:
        return b''.join(
            f'{number:08x}-0000-0000-0000-000000000000||create|15-Jun-17|null|\n'.encode() for number in range(count)
        )

    at, past = tmp_path / 'at', tmp_path / 'past'
    at.mkdir()
    past.mkdir()
    state = _built(at, data=history_bytes(GOOD) + uuid_lines(ncit_history.MAX_UNREAD_LINES))
    assert len(_history_record(state)['unreadLines']) == ncit_history.MAX_UNREAD_LINES
    history = write_history(past, data=history_bytes(GOOD) + uuid_lines(ncit_history.MAX_UNREAD_LINES + 1))
    _refused(past, history, str(ncit_history.MAX_UNREAD_LINES))


@pytest.mark.parametrize(
    'line',
    [
        f'{UUID}||retire|15-Jun-17|null|',
        f'{UUID.upper()}||create|15-Jun-17|null|',
        f'{UUID}||create|15-Jun-17|C900001|',
        f'{UUID[:-1]}||create|15-Jun-17|null|',
    ],
    ids=['another action', 'uppercase', 'with a reference', 'one digit short'],
)
def test_a_uuid_line_of_another_form_fails_the_build(tmp_path: Path, line: str) -> None:
    _refused(tmp_path, write_history(tmp_path, data=history_bytes(GOOD) + f'{line}\n'.encode()), 'line 2')


@pytest.mark.parametrize(
    'data',
    [b'', f'{UUID}||create|15-Jun-17|null|\n'.encode()],
    ids=['an empty member', 'only unread lines'],
)
def test_a_history_file_without_a_row_fails_the_build(tmp_path: Path, data: bytes) -> None:
    """Given the release's history file holding no row, then the build fails naming the file: a release's history
    with none at all is in doubt, and a release without the file is built --without-history."""
    history = write_history(tmp_path, data=data)

    _refused(tmp_path, history, history.name, 'no row')


def test_the_last_line_written_again_without_its_newline_is_one_row(tmp_path: Path) -> None:
    """Given a line written again as the file's last line, without the newline, then it is one row and one repeat."""
    state = _built(tmp_path, data=history_bytes(GOOD) + history_bytes(GOOD).removesuffix(b'\n'))

    assert _rows(state) == [_row('C900001', 'create', '2003-08-12', 0)]
    assert _history_record(state)['duplicates'] == 1


def test_a_row_written_again_with_spaces_around_its_reference_is_one_row(tmp_path: Path) -> None:
    """Given a split written once without and once with spaces around its reference, then it is one row, where it
    first stood, and one repeat; the reference written with spaces is no row and so is not counted as one."""
    data = b'C900001||split|01-Jan-20|C900002|\nC900001||split|01-Jan-20| C900002 |\n'
    state = _built(tmp_path, data=data)

    assert _rows(state) == [_row('C900001', 'split', '2020-01-01', 0, 'C900002')]
    assert _history_record(state)['duplicates'] == 1
    assert _history_record(state)['referencesWithSpace'] == 0


def test_unread_lines_are_bounded_counting_every_line_written_again(tmp_path: Path) -> None:
    """Given one UUID create line written MAX_UNREAD_LINES times, the build holds and lists its line numbers; written
    once more, the build fails naming the bound: the record a small file can make stays small."""
    line = f'{UUID}||create|15-Jun-17|null|\n'.encode()
    at, past = tmp_path / 'at', tmp_path / 'past'
    at.mkdir()
    past.mkdir()
    state = _built(at, data=history_bytes(GOOD) + line * ncit_history.MAX_UNREAD_LINES)
    assert len(_history_record(state)['unreadLines'][0]['lines']) == ncit_history.MAX_UNREAD_LINES
    history = write_history(past, data=history_bytes(GOOD) + line * (ncit_history.MAX_UNREAD_LINES + 1))
    _refused(past, history, str(ncit_history.MAX_UNREAD_LINES))


@pytest.mark.parametrize(
    ('date', 'fragment'),
    [('99-Xyz-99', 'no day'), ('31-Feb-17', 'no day'), ('29-Sep-26', 'after the release')],
    ids=['no month', 'no such day', 'after the release'],
)
def test_a_uuid_line_dated_as_no_row_may_be_fails_the_build(tmp_path: Path, date: str, fragment: str) -> None:
    """Given a UUID create line with a date that is no day, or one after the release, then the build fails naming
    the line, as for a row: every line is dated dd-Mon-yy no later than the release (D27)."""
    data = history_bytes(GOOD) + f'{UUID}||create|{date}|null|\n'.encode()

    _refused(tmp_path, write_history(tmp_path, data=data), 'line 2', fragment)


def test_a_member_of_exactly_the_bound_ending_without_a_newline_is_read_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a member of exactly MAX_HISTORY_BYTES whose last line has no newline, then its last row is read whole:
    the bound counts bytes, it never cuts the last line short."""
    data = history_bytes(GOOD) + b'C900001||retire|13-Aug-03|null|'
    monkeypatch.setattr(ncit_history, 'MAX_HISTORY_BYTES', len(data))

    state = _built(tmp_path, data=data)

    assert [row['action'] for row in _rows(state)] == ['create', 'retire']
