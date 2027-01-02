"""Read an NCIt release's `subset_cumulative_history_<v>.zip` into history rows (#40, by #48's design).

The file is an untrusted archive. Its one member must be named `subset_cumulative_history_<v>.txt` for the release's
own version, with no path, and it is read as a stream: never extracted, and at most `MAX_HISTORY_BYTES` of it,
whatever the zip's header claims; the file must be a regular file, with no bytes before its member. Each line is
`code||action|date|reference|`: ReadMe_history.txt names the fields `conceptcode|editaction|editdate|referencecode`,
and the file writes two more, always empty. The actions are the four the subset file holds (create, merge, split,
retire). A date `dd-Mon-yy` is read with English month names, never through the process's locale, `yy` as 20yy,
and none may lie after the release's own date. A row written again, however its reference is spaced, is one row,
where it first stood. Any other line fails the build, naming its number, and so does a file with no row, or with more
than `MAX_ROWS` for one code.
"""

from collections import Counter
from dataclasses import dataclass
from dataclasses import field
from datetime import date
import hashlib
import re
from typing import TYPE_CHECKING
from typing import Final
import zipfile
import zlib

from oncospec.ncit_parents import number
from oncospec.sources import check_zip_members
from oncospec.sources import check_zip_start
from oncospec.sources import open_regular
from oncospec.sources import quoted
from oncospec.states import BuildError

if TYPE_CHECKING:
    from collections.abc import Collection
    from pathlib import Path
    from typing import IO

MAX_HISTORY_BYTES = 64 * 1024 * 1024
"""The most bytes of the history member read; past it the build fails, whatever the zip's header claims."""
MAX_UNREAD_LINES = 100
"""The most lines read as no row, each repeat counted (a UUID's create; 26.09d writes 5); past it the build fails, so
a file of a new form cannot pass as mostly unread, and the line numbers listed stay few."""
MAX_ROWS = 100
"""The most rows one code may have (26.09d: 58), and the most merges of other codes into one (26.09d: 4): the
contract's bounds on the two lists A7 serves whole. Past either the build fails, so no list is cut."""

_MONTHS: Final = (
    'January',
    'February',
    'March',
    'April',
    'May',
    'June',
    'July',
    'August',
    'September',
    'October',
    'November',
    'December',
)
_SHORT: Final = {name[:3]: number for number, name in enumerate(_MONTHS, 1)}
_FULL: Final = {name: number for number, name in enumerate(_MONTHS, 1)}
_ACTIONS: Final = ('create', 'merge', 'split', 'retire')
_RELEASE_DATE: Final = re.compile(r'([A-Za-z]+) ([0-9]{1,2}), ([0-9]{4})')


def file_name(version: str) -> str:
    """The name EVS gives the history file of the release `version`."""
    return f'subset_cumulative_history_{version}.zip'


def release_date(written: str | None) -> date:
    """The release's `dc:date`, written `<Month> <day>, <year>` with the month's English name in full."""
    matched = _RELEASE_DATE.fullmatch(written or '')
    day = None if matched is None else _day(int(matched[3]), _FULL.get(matched[1]), int(matched[2]))
    if day is None:
        raise BuildError(
            f'the release date (dc:date) {quoted(str(written))} is not "<Month> <day>, <year>", so the history '
            + 'dates cannot be checked against it'
        )
    return day


def _day(year: int, month: int | None, day: int) -> date | None:
    if month is None:
        return None
    try:
        return date(year, month, day)
    except ValueError:  # a day the month lacks
        return None


@dataclass(frozen=True)
class History:
    """What a state records of the release's history: the file read (or the one it lacks), its rows and counts."""

    file: dict[str, object]
    rows: list[dict[str, object]] = field(default_factory=list)
    counts: dict[str, object] | None = None


def history(
    path: Path,
    version: str,
    written: str | None,
    concepts: tuple[Collection[str], Collection[str]],
    code: re.Pattern[str],
) -> History:
    """The history file `path` of the release `version`, dated `written`, whose concepts and active concepts are
    `concepts`: its name, size, SHA-256 and member, its rows, and what the release's record says of them: the rows,
    the rows written again, the rows whose reference is written with spaces, the codes with a reference that is no
    code, the lines read as no row, the codes with rows but no concept, the active concepts merged into another
    code."""
    latest = release_date(written)
    try:
        with open_regular(path) as handle:
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
            size = handle.tell()
            _ = handle.seek(0)
            reading = _read(handle, path.name, version, (latest, code))
    except OSError as error:
        raise BuildError(f'{path.name}: {error.strerror or error}') from error
    rows, (known, active) = reading.rows, concepts
    merged = {row['code'] for row in rows if row['action'] == 'merge' and row.get('reference') != row['code']}
    counts: dict[str, object] = {
        'rows': len(rows),
        'duplicates': reading.duplicates,
        'referencesWithSpace': reading.spaced,
        'referencesNotCodes': _by_number({str(row['code']) for row in rows if 'referenceText' in row}),
        'unreadLines': [{'lines': lines, 'text': text} for text, lines in reading.unread.items()],
        'codesWithoutConcept': _by_number({str(row['code']) for row in rows} - set(known)),
        'activeWithMerge': _by_number({str(subject) for subject in merged} & set(active)),
    }
    file: dict[str, object] = {'name': path.name, 'bytes': size, 'sha256': digest, 'member': _member(version)}
    return History(file, rows, counts)


def _by_number(codes: set[str]) -> list[str]:
    return sorted(codes, key=number)


def _member(version: str) -> str:
    return f'subset_cumulative_history_{version}.txt'


class _LineError(Exception):
    """A line of the member, or the member's length, that the history file cannot hold."""


@dataclass
class _Reading:
    """The rows read, the rows written again, the rows whose reference is written with spaces, and the lines read as
    no row (a UUID's create), by text, with their numbers."""

    rows: list[dict[str, object]] = field(default_factory=list)
    duplicates: int = 0
    spaced: int = 0
    unread: dict[str, list[int]] = field(default_factory=dict)


def _read(handle: IO[bytes], name: str, version: str, bounds: tuple[date, re.Pattern[str]]) -> _Reading:
    """The rows of the history file `name` of the release `version`, open as `handle`, each dated no later than the
    first of `bounds`, each code and reference one that the second matches; at least one, and at most `MAX_ROWS` of one
    code and of merges into one. An encrypted member, or one compressed by a method zipfile lacks, is as unreadable as
    a damaged one."""
    member = _member(version)
    check_zip_start(handle, name)
    try:
        with zipfile.ZipFile(handle) as archive:
            check_zip_members(archive, name)
            names = archive.namelist()
            if names != [member]:
                raise BuildError(f'{name}: holds {quoted(str(names))}, not the one member {member!r}')
            with archive.open(member) as stream:
                reading = _rows(stream, *bounds)
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError) as error:
        raise BuildError(f'{name}: not a readable history archive: {error}') from error
    except _LineError as error:
        raise BuildError(f'{name}: {error}') from error
    _check_rows(reading.rows, name)
    return reading


def _check_rows(rows: list[dict[str, object]], name: str) -> None:
    if not rows:
        raise BuildError(f'{name}: holds no row; a release without history is built --without-history')
    [(code, count)] = Counter(str(row['code']) for row in rows).most_common(1)
    if count > MAX_ROWS:
        raise BuildError(f'{name}: holds {count} rows of {code}, more than the {MAX_ROWS} a code may have')
    merged = Counter(
        str(row['reference'])
        for row in rows
        if row['action'] == 'merge' and 'reference' in row and row['reference'] != row['code']
    )
    for code, count in merged.most_common(1):
        if count > MAX_ROWS:
            raise BuildError(f'{name}: holds {count} merges into {code}, more than the {MAX_ROWS} a code may have')


# A create line of a UUID: no concept's history, read as no row and listed (26.09d writes five, from 2017 and 2018).
_UUID_CREATE: Final = re.compile(
    r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\|\|create\|([0-9]{2})-([A-Za-z]{3})-([0-9]{2})\|null\|'
)
_TEXT: Final = '[A-Z][A-Z0-9]{0,9}'  # a retire reference that is no code (26.09d: K22, ROOT), kept as written


def _rows(stream: IO[bytes], latest: date, code: re.Pattern[str]) -> _Reading:
    reading = _Reading()
    seen: set[tuple[tuple[str, object], ...]] = set()
    positions: dict[str, int] = {}
    read = number = 0
    form = re.compile(
        rf'({code.pattern})\|\|({"|".join(_ACTIONS)})\|([0-9]{{2}})-([A-Za-z]{{3}})-([0-9]{{2}})\|'
        + rf'( *)(null|{code.pattern}|{_TEXT})( *)\|'
    )
    while line := stream.readline(MAX_HISTORY_BYTES + 1 - read):
        read += len(line)
        if read > MAX_HISTORY_BYTES:
            raise _LineError(f'the member is longer than {MAX_HISTORY_BYTES} bytes')
        number += 1
        text = _text(line, number)
        if uuid := _UUID_CREATE.fullmatch(text):
            _ = _date(uuid.groups(), number, latest)
            _unread(reading, text, number)
            continue
        subject, row, spaced = _row(text, number, latest, (form, code))
        if (key := tuple(row.items())) in seen:
            reading.duplicates += 1
        else:
            seen.add(key)
            row['position'] = positions.get(subject, 0)
            positions[subject] = positions.get(subject, 0) + 1
            reading.rows.append(row)
            reading.spaced += spaced
    return reading


def _unread(reading: _Reading, text: str, number: int) -> None:
    reading.unread.setdefault(text, []).append(number)
    if sum(map(len, reading.unread.values())) > MAX_UNREAD_LINES:
        raise _LineError(f'more than {MAX_UNREAD_LINES} lines are read as no row (line {number})')


def _text(line: bytes, number: int) -> str:
    try:
        return line.decode('utf-8').removesuffix('\n')
    except UnicodeDecodeError as error:
        raise _LineError(f'line {number} is not UTF-8') from error


def _row(
    text: str, number: int, latest: date, patterns: tuple[re.Pattern[str], re.Pattern[str]]
) -> tuple[str, dict[str, object], bool]:
    """The row of the line `text`, and whether its reference is written with spaces."""
    form, code = patterns
    matched = form.fullmatch(text)
    if matched is None:
        raise _LineError(
            f'line {number} is not code||action|date|reference| with a concept code, one of {", ".join(_ACTIONS)}, '
            + f'dd-Mon-yy and null or a concept code: {quoted(text)}'
        )
    subject, action, day_text, month, year, before, reference, after = matched.groups()
    day = _date((day_text, month, year), number, latest)
    row: dict[str, object] = {'code': subject, 'action': action, 'date': day.isoformat()}
    return subject, row | _reference(reference, action, number, code), bool(before or after)


def _date(written: tuple[str, ...], number: int, latest: date) -> date:
    """The day of line `number`'s `dd-Mon-yy`, as its three parts, which must be no later than `latest`."""
    day_text, month, year = written
    day = _day(2000 + int(year), _SHORT.get(month), int(day_text))
    if day is None:
        raise _LineError(f'line {number}: the date {day_text}-{month}-{year} is no day with an English month name')
    if day > latest:
        raise _LineError(f'line {number}: the date {day.isoformat()} is after the release date {latest.isoformat()}')
    return day


def _reference(reference: str, action: str, number: int, code: re.Pattern[str]) -> dict[str, object]:
    """A code as `reference`; on a retire, text that is no code as `referenceText`, as written; `null` as nothing."""
    if reference == 'null':
        return {}
    if code.fullmatch(reference):
        return {'reference': reference}
    if action != 'retire':
        raise _LineError(f'line {number}: the reference {reference!r} is no concept code, on a {action}')
    return {'referenceText': reference}
