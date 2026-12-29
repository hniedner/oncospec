"""Cut the history rows of a small NCIt fixture, verbatim, from a release's `subset_cumulative_history_<v>.zip`.

Usage: python scripts/cut_history_fixture.py <subset_cumulative_history_<v>.zip> <codes.txt> <out.zip>

The cut keeps every line whose code is listed or is referenced by a listed code's line (one step, so a merge's
survivor and a split's new code have their own rows), byte for byte and in the file's order. It writes one member,
named as the source's, with a fixed timestamp and compression, so the same cut is the same bytes at any time.
"""

from pathlib import Path
import sys
from typing import TYPE_CHECKING
import zipfile

if TYPE_CHECKING:
    from collections.abc import Sequence

_TIMESTAMP = (2026, 9, 29, 0, 0, 0)


def cut(source: Path, codes: set[str], out: Path) -> None:
    with zipfile.ZipFile(source) as archive:
        (member,) = archive.namelist()
        lines = archive.read(member).splitlines(keepends=True)
    fields = [line.decode('utf-8').split('|') for line in lines]
    reached = codes | {row[4].strip(' ') for row in fields if row[0] in codes and row[4].strip(' ') != 'null'}
    kept = b''.join(line for line, row in zip(lines, fields, strict=True) if row[0] in reached)
    with zipfile.ZipFile(out, 'w') as archive:
        info = zipfile.ZipInfo(member, date_time=_TIMESTAMP)
        archive.writestr(info, kept, zipfile.ZIP_DEFLATED, 9)


def main(argv: Sequence[str]) -> int:
    """`cut_history_fixture.py <source.zip> <codes.txt> <out.zip>`: 0 on success."""
    source, codes, out = argv
    cut(Path(source), set(Path(codes).read_text(encoding='utf-8').split()), Path(out))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
