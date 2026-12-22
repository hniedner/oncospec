"""Contract of the committed caDSR fixture, cut by scripts/cut_cadsr_fixture.py. The export is not needed."""

from pathlib import Path
import re
from typing import Final

from defusedxml import ElementTree

CADSR: Final = Path(__file__).parent / 'fixtures' / 'cadsr'
FIXTURE: Final = CADSR / '2026-07-01'
IDS: Final = CADSR / 'fixture-ids.txt'
# ICD-O is also written ICDO, ICD_O and ICD O (the export holds the first two).
LICENSED: Final = re.compile(rb'meddra|snomed|icd[-_ ]?o|loinc', re.IGNORECASE)


def members() -> dict[str, bytes]:
    """Every file of the fixture with its bytes; an absent or empty fixture fails here rather than passing."""
    found = {path.name: path.read_bytes() for path in sorted(FIXTURE.rglob('*')) if path.is_file()}
    assert found, f'no committed fixture in {FIXTURE}'
    return found


def test_committed_fixture_holds_every_listed_pair_and_no_other() -> None:
    """Contract: the data elements of the fixture are the pairs of fixture-ids.txt."""
    lines = (line.split() for line in IDS.read_text(encoding='utf-8').splitlines())
    listed = {fields[0] for fields in lines if fields and not fields[0].startswith('#')}

    held = {
        f'{element.findtext("PUBLICID")}@{element.findtext("VERSION")}'
        for data in members().values()
        for element in ElementTree.fromstring(data).findall('DataElement')
    }

    assert held == listed


def test_committed_fixture_names_no_licensed_code_system() -> None:
    """Contract: no file of the fixture holds MedDRA, SNOMED, ICD-O (any spelling) or LOINC, in any case, anywhere."""
    found = [(name, match.group()) for name, data in members().items() for match in LICENSED.finditer(data)]

    assert found == []


def test_committed_fixture_keeps_the_exports_first_and_last_bytes() -> None:
    """Contract: each member is as the export writes it, so no tool has added a final newline or changed the line
    ends around the rows."""
    for name, data in members().items():
        assert data.startswith(b'<?xml version="1.0" encoding="UTF-8"?>\n<DataElementsList>\n  <DataElement '), name
        assert data.endswith(b'\n  </DataElement>\n</DataElementsList>'), name
