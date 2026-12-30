"""Contract of the committed caDSR fixture, cut by scripts/cut_cadsr_fixture.py. The export is not needed."""

from pathlib import Path
import re
from typing import Final

from defusedxml import ElementTree

CADSR: Final = Path(__file__).parent / 'fixtures' / 'cadsr'
FIXTURE: Final = CADSR / '2026-07-01'
IDS: Final = CADSR / 'fixture-ids.txt'
# The rule of scripts/cut_cadsr_fixture.py: MedDRA, SNOMED, LOINC, an ICD code system (ICD followed by a digit, a
# hyphen, an underscore, a space, O or 0: the export writes ICD-O also as ICDO, ICD_O and ICD-0), the FACIT
# questionnaires and AJCC staging (advisor, #63), in any case, or WHO.
LICENSED: Final = re.compile(
    rb'(?i:icd[-_ \do]|meddra|snomed|loinc|facit|ajcc|american joint committee)|\bWHO\b|\b[89]\d{3}/\d\b'
)
# The exception of D25: these three MedDRA code elements, and in them the names MedDRA and WHO alone.
D25_PAIRS: Final = (b'3292830@1', b'4337066@1.1', b'4337095@1.1')


def members() -> dict[str, bytes]:
    """Every file of the fixture with its bytes; an absent or empty fixture fails here rather than passing."""
    found = {path.name: path.read_bytes() for path in sorted(FIXTURE.rglob('*')) if path.is_file()}
    assert found, f'no committed fixture in {FIXTURE}'
    return found


def _pair(block: bytes) -> bytes:
    """`<public id>@<version>` of the row `block`; empty for the head of a member."""
    held = [re.search(rb'<%s>([^<]*)</%s>' % (tag, tag), block) for tag in (b'PUBLICID', b'VERSION')]
    return b'@'.join(match[1] for match in held if match)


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
    """Contract: no file of the fixture names a licensed code system, in any spelling, anywhere, but for MedDRA and
    WHO in the rows of the three elements of D25."""
    found = [
        (name, match.group())
        for name, data in members().items()
        for block in re.split(rb'(?=  <DataElement )', data)
        for match in LICENSED.finditer(block)
        if not (_pair(block) in D25_PAIRS and match.group().lower() in {b'meddra', b'who'})
    ]

    assert found == []


def test_committed_fixture_keeps_the_exports_first_and_last_bytes() -> None:
    """Contract: each member is as the export writes it, so no tool has added a final newline or changed the line
    ends around the rows."""
    for name, data in members().items():
        assert data.startswith(b'<?xml version="1.0" encoding="UTF-8"?>\n<DataElementsList>\n  <DataElement '), name
        assert data.endswith(b'\n  </DataElement>\n</DataElementsList>'), name
