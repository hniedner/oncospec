"""`scripts.reference_history` (#48): A7's reference reading of a history file, on small files each test writes."""

from typing import TYPE_CHECKING
import zipfile

import pytest

from scripts.reference_history import Row
from scripts.reference_history import read_history
from scripts.reference_history import replacements

if TYPE_CHECKING:
    from pathlib import Path

UUID = '513ec825-e04e-4e83-81bf-a372c135d789'
GOOD = 'C10||create|12-Aug-03|null|'


def history(tmp_path: Path, *lines: str) -> Path:
    """A history file of these lines, zipped as EVS publishes it."""
    path = tmp_path / 'history.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('history.txt', ''.join(f'{line}\n' for line in lines))
    return path


def test_each_action_is_a_row_of_its_code_with_its_iso_date_and_reference(tmp_path: Path) -> None:
    """Given a create, split, merge and retire of two codes, then each code has its own rows, dated in 20yy, `null`
    read as no reference."""
    path = history(
        tmp_path,
        GOOD,
        'C10||split|29-Feb-04|C11|',
        'C20||retire|01-Dec-26|C30|',
        'C10||merge|30-Nov-20|C12|',
        'C20||retire|02-Dec-26|null|',
    )

    assert read_history(path) == {
        'C10': [
            Row('create', '2003-08-12', None, None),
            Row('split', '2004-02-29', 'C11', None),
            Row('merge', '2020-11-30', 'C12', None),
        ],
        'C20': [Row('retire', '2026-12-01', 'C30', None), Row('retire', '2026-12-02', None, None)],
    }


@pytest.mark.parametrize(
    ('month', 'number'),
    [
        ('Jan', '01'),
        ('Feb', '02'),
        ('Mar', '03'),
        ('Apr', '04'),
        ('May', '05'),
        ('Jun', '06'),
        ('Jul', '07'),
        ('Aug', '08'),
        ('Sep', '09'),
        ('Oct', '10'),
        ('Nov', '11'),
        ('Dec', '12'),
    ],
)
def test_a_month_is_read_by_its_english_name(tmp_path: Path, month: str, number: str) -> None:
    """Given a date in each month, then its ISO date has that month's number."""
    rows = read_history(history(tmp_path, f'C10||create|05-{month}-09|null|'))

    assert rows['C10'][0].date == f'2009-{number}-05'


def test_a_row_written_again_counts_once_where_it_first_stood(tmp_path: Path) -> None:
    """Given a split row repeated after another row, once with a space before its reference, then it is one row, in
    its first place; the same row of another code is that code's own."""
    path = history(
        tmp_path,
        'C10||split|28-Jul-06|C11|',
        GOOD,
        'C10||split|28-Jul-06|C11|',
        'C10||split|28-Jul-06| C11|',
        'C20||split|28-Jul-06|C11|',
    )
    split = Row('split', '2006-07-28', 'C11', None)

    assert read_history(path) == {'C10': [split, Row('create', '2003-08-12', None, None)], 'C20': [split]}


@pytest.mark.parametrize(
    ('written', 'reference'), [(' C11', 'C11'), ('C11 ', 'C11'), ('  C11  ', 'C11'), (' null ', None)]
)
def test_spaces_around_a_reference_are_no_part_of_it(tmp_path: Path, written: str, reference: str | None) -> None:
    """Given a reference with spaces before or after it, then it is read without them."""
    rows = read_history(history(tmp_path, f'C10||split|28-Jul-06|{written}|'))

    assert rows == {'C10': [Row('split', '2006-07-28', reference, None)]}


@pytest.mark.parametrize('text', ['K22', 'ROOT', 'ABCDEFGHI9'])
def test_a_retire_reference_that_is_no_code_is_kept_as_text(tmp_path: Path, text: str) -> None:
    """Given a retire whose reference is no concept code, then it is the row's text and not its reference."""
    rows = read_history(history(tmp_path, f'C10||retire|21-Sep-09|{text}|'))

    assert rows == {'C10': [Row('retire', '2009-09-21', None, text)]}


def test_a_create_of_a_uuid_is_no_row(tmp_path: Path) -> None:
    """Given a create line of a UUID among a concept's, then only the concept has rows."""
    assert list(read_history(history(tmp_path, f'{UUID}||create|15-Jun-17|null|', GOOD))) == ['C10']


def test_rows_keep_the_files_order_where_their_dates_do_not_ascend(tmp_path: Path) -> None:
    """Given a later date written before an earlier one, then the rows stand as written."""
    rows = read_history(history(tmp_path, 'C10||retire|01-Jan-20|null|', GOOD))

    assert [row.date for row in rows['C10']] == ['2020-01-01', '2003-08-12']


def test_a_code_merged_into_two_survivors_has_both_as_replacements_in_order(tmp_path: Path) -> None:
    """Given a code with two merges into others, one into itself, and a split and a retire that name other codes, then
    its replacements are the two merges alone, in the file's order."""
    path = history(
        tmp_path,
        'C10||split|28-Jul-06|C11|',
        'C10||merge|30-Nov-20|C13|',
        'C10||merge|30-Nov-20|C10|',
        'C10||merge|30-Nov-20|C12|',
        'C10||retire|30-Nov-20|C14|',
    )

    assert replacements(read_history(path)['C10'], 'C10') == [
        Row('merge', '2020-11-30', 'C13', None),
        Row('merge', '2020-11-30', 'C12', None),
    ]


@pytest.mark.parametrize('reference', ['C10', 'null'])
def test_a_merge_that_names_no_other_code_is_no_replacement(tmp_path: Path, reference: str) -> None:
    """Given a survivor's own merge row, or a merge without a reference, then there is no replacement."""
    rows = read_history(history(tmp_path, f'C10||merge|30-Nov-20|{reference}|'))

    assert len(rows['C10']) == 1
    assert replacements(rows['C10'], 'C10') == []


@pytest.mark.parametrize(
    'line',
    [
        '',
        'C10||modify|12-Aug-03|null|',
        'C10|x|create|12-Aug-03|null|',
        'C10||create|12-Aug-03|null',
        'C10||create|12-Aug-03|null|x',
        'C10||create|12-Aug-03|null|\r',
        'C10||create|12-Aug-2003|null|',
        'C10||create|12-Okt-03|null|',
        'C10||create|31-Feb-03|null|',
        ' C10||create|12-Aug-03|null|',
        'C1234567890||create|12-Aug-03|null|',
        'X10||create|12-Aug-03|null|',
        'C10||create|12-Aug-03||',
        'C10||split|12-Aug-03|\tC11|',
        'C10||split|12-Aug-03|C1\u0661|',
        'C10||split|12-Aug-03|K22|',
        'C10||retire|12-Aug-03| K22|',
        'C10||retire|12-Aug-03|ABCDEFGHIJK|',
        'C10||retire|12-Aug-03|root|',
        f'{UUID}||retire|12-Aug-03|null|',
        f'{UUID}||create|12-Aug-03|C11|',
        f'{UUID.upper()}||create|12-Aug-03|null|',
        f'{UUID}||create|31-Feb-03|null|',
    ],
)
def test_a_line_of_another_shape_is_refused_by_its_number(tmp_path: Path, line: str) -> None:
    """Given a line of no documented shape after a good one, then the reading fails, names line 2 and says why."""
    reasons = 'not code|no concept code|no reference|day '
    with pytest.raises(ValueError, match=rf'^line 2: (?:{reasons})'):
        _ = read_history(history(tmp_path, GOOD, line, GOOD))
