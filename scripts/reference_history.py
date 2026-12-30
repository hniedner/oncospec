"""An independent reading of an NCIt history file, for `scripts/check_a7.py` (#48).

It shares no code with the builder or the service, and its author had not seen theirs. The file is
`subset_cumulative_history_<v>.zip`: one text member, read as a stream. Its shapes come from `docs/DECISIONS.md` (D27)
and #47, which quotes EVS's `ReadMe_history.txt` (`conceptcode|editaction|editdate|referencecode`):

- A line is `code||action|date|reference|`. The code is a concept code of at most 10 characters, the action create,
  merge, split or retire. D27 ties no action to a kind of reference, so a create with a code would be read as well.
- The date is `dd-Mon-yy`, with English month names, and `yy` is 20yy.
- The reference is `null` (none) or a concept code, on any action with or without ASCII spaces around it.
- A retire's reference may instead be `[A-Z][A-Z0-9]{0,9}` that is no code (`K22`, `ROOT`): kept as written, as `text`.
  D27 has spaces only around a code or `null`, so such a text with spaces is refused.
- A create of a lowercase UUID with the reference `null` is no row of a concept. Its date is still read.

Every other line is refused by its number. The build's own limits (rows of one code, UUID lines, the file's size, no
date after the release's) are not repeated here.
"""

from __future__ import annotations

import dataclasses
import datetime
import re
from typing import TYPE_CHECKING
import zipfile

if TYPE_CHECKING:
    from pathlib import Path

CODE = r'C[1-9][0-9]{0,8}'
UUID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
DATE = rf'([0-9]{{2}})-({"|".join(MONTHS)})-([0-9]{{2}})'
LINE = re.compile(rf'([^|]*)\|\|(create|merge|split|retire)\|{DATE}\|([^|]*)\|')


@dataclasses.dataclass(frozen=True, slots=True)
class Row:
    """One row of a concept: its action, its ISO date, and the code it refers to or a retire's text that is no code."""

    action: str
    date: str
    reference: str | None
    text: str | None


def read_history(path: Path) -> dict[str, list[Row]]:
    """Each concept code's rows in the file's order, a row written again counted once, where it first stood."""
    rows: dict[str, dict[Row, None]] = {}
    with zipfile.ZipFile(path) as archive:
        [member] = archive.namelist()
        with archive.open(member) as lines:
            for number, raw in enumerate(lines, 1):
                line = raw.decode('ascii', 'replace').removesuffix('\n')
                try:
                    code, row = _read_line(line)
                except ValueError as error:
                    message = f'line {number}: {error}: {line!r}'
                    raise ValueError(message) from error
                if code is not None:
                    rows.setdefault(code, {}).setdefault(row)
    return {code: list(distinct) for code, distinct in rows.items()}


def replacements(rows: list[Row], code: str) -> list[Row]:
    """The merge rows that refer to another code than `code`, in order: a merge also writes a row for the survivor."""
    return [row for row in rows if row.action == 'merge' and row.reference not in {None, code}]


def _read_line(line: str) -> tuple[str | None, Row]:
    """The line's concept code, None for a UUID, and its row."""
    match = LINE.fullmatch(line)
    if match is None:
        message = 'not code||action|dd-Mon-yy|reference|'
        raise ValueError(message)
    subject, action, day, month, year, written = match.groups()
    date = datetime.date(2000 + int(year), MONTHS.index(month) + 1, int(day)).isoformat()
    if action == 'create' and written == 'null' and re.fullmatch(UUID, subject):
        return None, Row(action, date, None, None)
    if not re.fullmatch(CODE, subject):
        message = 'no concept code'
        raise ValueError(message)
    return subject, Row(action, date, *_reference(action, written))


def _reference(action: str, written: str) -> tuple[str | None, str | None]:
    """The reference field as a concept code or, on a retire, as a text that is no code."""
    reference = written.strip(' ')
    if reference == 'null':
        return None, None
    if re.fullmatch(CODE, reference):
        return reference, None
    if action == 'retire' and re.fullmatch(r'[A-Z][A-Z0-9]{0,9}', written):
        return None, written
    message = 'no reference this action can have'
    raise ValueError(message)
