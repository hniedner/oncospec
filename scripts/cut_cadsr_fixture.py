"""Cut a small caDSR fixture, verbatim, from the public caDSR XML export (`releasedCDEsXML-OD.zip`).

Usage: python scripts/cut_cadsr_fixture.py <export.zip> <ids.txt> <out-dir>

The ids file lists one data element per line as `<public id>@<version>`; blank lines, lines starting with `#` and
everything after a line's first field are ignored. For each member of the export that holds a listed row, the
out-dir gets a file of the member's name: the member's head, every listed row verbatim in the member's order (a row
the export repeats is kept each time), and the member's tail. A member without a listed row is not written.

Nothing is written if a listed pair is missing or listed twice, if a listed row names a licensed code system (the
rule of scripts/cut_fixture.py; AGENTS.md; the three MedDRA code elements of docs/DECISIONS.md, D25, may name
MedDRA and WHO), if the out-dir is not empty, if a member's name is not a plain file
name, or if a member is not in the export's layout: the head `<?xml ...?>` and `<DataElementsList>` lines, rows that
start on a line `  <DataElement num="<n>">` and end on a line `  </DataElement>`, and nothing else up to
`</DataElementsList>`.
"""

from pathlib import Path
import re
import sys
from typing import TYPE_CHECKING
import zipfile

if TYPE_CHECKING:
    from collections.abc import Sequence

HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n<DataElementsList>\n'
TAIL = '</DataElementsList>'
# A row: its start line, lines that neither start a row nor end one, and its end line. A line ends with LF only.
_ROW = re.compile(r'  <DataElement num="\d+">\n(?:(?!  <DataElement num="|  </DataElement>\n).*\n)*  </DataElement>\n')
_PAIR = re.compile(r'(?P<id>\d+)@(?P<version>\d+(?:\.\d+)*)')
_PUBLIC_ID = re.compile(r'<PUBLICID>([^<]*)</PUBLICID>')
_VERSION = re.compile(r'<VERSION>([^<]*)</VERSION>')
# The licensed-content rule of scripts/cut_fixture.py, searched for anywhere in a row's text: MedDRA, SNOMED, LOINC or
# an ICD code system (ICD followed by a digit, a hyphen, an underscore, a space, O or 0: the export writes ICD-O also
# as ICDO, ICD_O and ICD-0), the FACIT questionnaires and AJCC staging (advisor, #63), in any case, or the name WHO
# (in capitals, so that the word "who" is not refused), or a morphology code of ICD-O (8140/3).
_LICENSED = re.compile(
    r'(?i:icd[-_ \do]|meddra|snomed|loinc|facit|ajcc|american joint committee)|\bWHO\b|\b[89]\d{3}/\d\b'
)
# The exception of D25: the three MedDRA code elements of the caDSR export. Their NCIt definitions also name WHO.
_D25_PAIRS = frozenset({'3292830@1', '4337066@1.1', '4337095@1.1'})
_D25_NAMES = frozenset({'meddra', 'who'})


def listed_pairs(text: str) -> list[str]:
    """The pairs of an ids file, in its order; raise ValueError on a malformed field or a pair listed twice."""
    pairs: list[str] = []
    for line in text.splitlines():
        fields = line.split()
        if not fields or fields[0].startswith('#'):
            continue
        if _PAIR.fullmatch(fields[0]) is None:
            raise ValueError(f'not <public id>@<version>: {fields[0]}')
        if fields[0] in pairs:
            raise ValueError(f'listed twice: {fields[0]}')
        pairs.append(fields[0])
    return pairs


def rows_of(name: str, text: str) -> list[str]:
    """The rows of one member, each with its lines; raise ValueError when the member is not in the export's layout."""
    body = text.removeprefix(HEAD).removesuffix(TAIL) if text.startswith(HEAD) and text.endswith(TAIL) else None
    rows = _ROW.findall(body or '')
    if body is None or ''.join(rows) != body:
        raise ValueError(f'{name}: not in the layout of an export member')
    return rows


def _pair(name: str, row: str) -> str:
    public_id, version = _PUBLIC_ID.search(row), _VERSION.search(row)
    if public_id is None or version is None:
        raise ValueError(f'{name}: a row without PUBLICID or VERSION')
    return f'{public_id[1]}@{version[1]}'


def _kept(name: str, text: str, listed: set[str]) -> list[tuple[str, str]]:
    """The listed rows of one member with their pairs; raise ValueError if one names a licensed code system."""
    if Path(name).name != name:
        raise ValueError(f'a member name that is not a plain file name: {name}')
    kept = [(pair, row) for row in rows_of(name, text) if (pair := _pair(name, row)) in listed]
    for pair, row in kept:
        if any(pair not in _D25_PAIRS or found[0].lower() not in _D25_NAMES for found in _LICENSED.finditer(row)):
            raise ValueError(f'{pair} in {name} names a licensed code system')
    return kept


def cut(export: Path, pairs: Sequence[str], out: Path) -> dict[str, str]:
    """The fixture's members for `pairs`, cut verbatim from `export`; raise ValueError if a pair is missing or a kept
    row names a licensed code system, or if the out-dir is not empty."""
    listed, found = set(pairs), set[str]()
    members: dict[str, str] = {}
    with zipfile.ZipFile(export) as archive:
        for name in archive.namelist():
            kept = _kept(name, archive.read(name).decode('utf-8'), listed)
            found.update(pair for pair, _ in kept)
            if kept:
                members[name] = HEAD + ''.join(row for _, row in kept) + TAIL
    missing = [pair for pair in pairs if pair not in found]
    if missing:
        raise ValueError(f'not a data element of {export}: {", ".join(missing)}')
    if out.exists() and any(out.iterdir()):
        raise ValueError(f'the out-dir is not empty: {out}')
    return members


def main(argv: Sequence[str]) -> int:
    """`cut_cadsr_fixture.py <export.zip> <ids.txt> <out-dir>`: 0 on success, 1 with the reason on stderr."""
    export, ids, out_dir = argv
    out = Path(out_dir)
    try:
        members = cut(Path(export), listed_pairs(Path(ids).read_text(encoding='utf-8')), out)
    except ValueError as error:
        _ = sys.stderr.write(f'{error}\n')
        return 1
    out.mkdir(exist_ok=True)
    for name, text in members.items():
        _ = (out / name).write_text(text, encoding='utf-8', newline='')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
