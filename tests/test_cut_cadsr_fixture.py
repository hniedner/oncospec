"""Behaviour of scripts/cut_cadsr_fixture.py: cut a small caDSR fixture, verbatim, from a public XML export.

The tests never read the export under data/. Each builds a small zip of members in the export's layout. Licensed
content is never copied from the export: tests that need it use an obviously fake value.
"""

import os
from pathlib import Path
import subprocess
import sys
from typing import TYPE_CHECKING
from typing import Final
import zipfile

import pytest

from scripts.cut_cadsr_fixture import main

if TYPE_CHECKING:
    from collections.abc import Mapping

SCRIPT: Final = Path(__file__).parent.parent / 'scripts' / 'cut_cadsr_fixture.py'
HEAD: Final = '<?xml version="1.0" encoding="UTF-8"?>\n<DataElementsList>\n'
TAIL: Final = '</DataElementsList>'
FIRST: Final = 'cde_xml_20260701193858_1.xml'
SECOND: Final = 'cde_xml_20260701195052_2.xml'
THIRD: Final = 'cde_xml_20260701195815_3.xml'


# --- building exports ---------------------------------------------------------------------------------------------


def row(num: int, public_id: int, version: str = '1', extra: str = '<ORIGIN/>') -> str:
    """One data element row in the export's layout, with a nested part that has its own id and version."""
    return (
        f'  <DataElement num="{num}">\n'
        '    <RAI>2.16.840.1.113883.3.26.2</RAI>\n'
        f'    <PUBLICID>{public_id}</PUBLICID>\n'
        f'    <LONGNAME>Fake element {public_id}</LONGNAME>\n'
        f'    <VERSION>{version}</VERSION>\n'
        f'    {extra}\n'
        '    <DATAELEMENTCONCEPT>\n'
        '      <PublicId>999999</PublicId>\n'
        '      <Version>9</Version>\n'
        '    </DATAELEMENTCONCEPT>\n'
        '  </DataElement>\n'
    )


def member(*rows: str) -> str:
    return HEAD + ''.join(rows) + TAIL


def write_export(tmp_path: Path, members: Mapping[str, str]) -> Path:
    path = tmp_path / 'export.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        for name, text in members.items():
            archive.writestr(name, text.encode('utf-8'))
    return path


def write_ids(tmp_path: Path, text: str) -> Path:
    path = tmp_path / 'ids.txt'
    _ = path.write_text(text, encoding='utf-8')
    return path


def run(tmp_path: Path, members: Mapping[str, str], ids: str, out: Path | None = None) -> int:
    """`main <export.zip> <ids.txt> <out-dir>`; the out-dir is `tmp_path / 'out'` unless given."""
    return main([str(write_export(tmp_path, members)), str(write_ids(tmp_path, ids)), str(out or tmp_path / 'out')])


def written(out: Path) -> dict[str, bytes]:
    """Every file under the out-dir with its bytes; empty when the out-dir was not made."""
    return {str(path.relative_to(out)): path.read_bytes() for path in out.rglob('*') if path.is_file()}


def expected(**members: str) -> dict[str, bytes]:
    names = {'first': FIRST, 'second': SECOND, 'third': THIRD}
    return {names[key]: text.encode('utf-8') for key, text in members.items()}


# --- the cut ------------------------------------------------------------------------------------------------------


def test_listed_rows_are_written_verbatim_in_member_order_between_the_members_head_and_tail(tmp_path: Path) -> None:
    """Given three rows and the third and first listed in that order, then the member written under the same name is
    its head, the first row, the third row and its tail, byte for byte (`num` kept, CR, CRLF, trailing blanks and
    non-ASCII text untouched), and the unlisted row is gone."""
    odd = '<PREFERREDDEFINITION>one\rtwo\r\nthree  \n\nZuñi ” 𠀋 &amp; &#x41;\t</PREFERREDDEFINITION>'
    first, unlisted, third = row(1, 1001, extra=odd), row(2, 1002), row(3, 1003)

    status = run(tmp_path, {FIRST: member(first, unlisted, third)}, '1003@1\n1001@1\n')

    assert status == 0
    assert written(tmp_path / 'out') == expected(first=member(first, third))


def test_a_member_without_a_listed_row_is_not_written(tmp_path: Path) -> None:
    """Given listed rows in the first and third of three members, then only those two are written, each with its own
    rows."""
    one, two, three = row(1, 1001), row(1, 1002), row(1, 1003)

    status = run(tmp_path, {FIRST: member(one), SECOND: member(two), THIRD: member(three)}, '1001@1\n1003@1\n')

    assert status == 0
    assert written(tmp_path / 'out') == expected(first=member(one), third=member(three))


def test_a_listed_row_present_twice_is_kept_every_time_in_its_own_member(tmp_path: Path) -> None:
    """Given a pair listed once but present twice in one member and once in another, then all three rows are kept."""
    early, late, other = row(1, 1001), row(3, 1001), row(7, 1001)

    status = run(tmp_path, {FIRST: member(early, row(2, 1002), late), SECOND: member(other)}, '1001@1\n')

    assert status == 0
    assert written(tmp_path / 'out') == expected(first=member(early, late), second=member(other))


def test_only_the_listed_version_of_an_id_is_kept(tmp_path: Path) -> None:
    """Given one public id in versions 2, 2.3 and 2.31, when 2.31 is listed, then only that row is kept."""
    wanted = row(3, 1001, '2.31')

    status = run(tmp_path, {FIRST: member(row(1, 1001, '2'), row(2, 1001, '2.3'), wanted)}, '1001@2.31\n')

    assert status == 0
    assert written(tmp_path / 'out') == expected(first=member(wanted))


def test_an_existing_empty_out_dir_is_filled(tmp_path: Path) -> None:
    """Given an out-dir that exists and is empty, then the cut succeeds into it (only a used one is refused)."""
    (tmp_path / 'out').mkdir()

    status = run(tmp_path, {FIRST: member(row(1, 1001))}, '1001@1\n')

    assert status == 0
    assert written(tmp_path / 'out') == expected(first=member(row(1, 1001)))


def test_the_script_run_twice_writes_byte_identical_files(tmp_path: Path) -> None:
    """Given the documented command line run twice, under different string hash seeds (so an order taken from a set
    would show), then both succeed and write the same files with the same bytes."""
    members = {
        name: member(*(row(n, 1000 * m + n) for n in range(1, 9))) for m, name in enumerate((FIRST, SECOND, THIRD), 1)
    }
    export = write_export(tmp_path, members)
    ids = write_ids(tmp_path, ''.join(f'{1000 * m + n}@1\n' for m in (3, 1, 2) for n in (8, 2, 5, 1)))

    for seed in ('1', '2'):
        done = subprocess.run(  # noqa: S603 - the interpreter running the tests, on this repository's script
            [sys.executable, str(SCRIPT), str(export), str(ids), str(tmp_path / seed)],
            env={**os.environ, 'PYTHONHASHSEED': seed},
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr

    assert sorted(written(tmp_path / '1')) == [FIRST, SECOND, THIRD]
    assert written(tmp_path / '1') == written(tmp_path / '2')


# --- the ids file -------------------------------------------------------------------------------------------------


def test_blank_lines_comment_lines_and_the_rest_of_a_line_are_ignored(tmp_path: Path) -> None:
    """Given comments (one naming another pair), blank lines and a trailing comment naming another pair, then only the
    first field of the one entry is listed."""
    ids = '# 1002@1 is only mentioned\n\n   \n1001@1  # beside 1003@1 and not-a-pair\n\n#1004\n'

    status = run(tmp_path, {FIRST: member(row(1, 1001), row(2, 1002), row(3, 1003))}, ids)

    assert status == 0
    assert written(tmp_path / 'out') == expected(first=member(row(1, 1001)))


@pytest.mark.parametrize(
    'field',
    ['7777', '7777@', '@7777', 'C7777@1', 'x1001@1', '1001@1,', '1001@1@7777', '1001@1#note', '1001-1'],
)
def test_a_field_that_is_not_id_at_version_is_refused_and_nothing_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], field: str
) -> None:
    """Given a good entry and then a line whose first field is not `<public id>@<version>`, then exit 1, stderr names
    the field and nothing is written (the line is not skipped, and no pair is read out of part of it)."""
    status = run(tmp_path, {FIRST: member(row(1, 1001), row(2, 1002))}, f'1002@1\n{field}\n')

    assert status == 1
    assert capsys.readouterr().err == f'not <public id>@<version>: {field}\n'
    assert written(tmp_path / 'out') == {}


def test_a_pair_listed_twice_is_refused_and_nothing_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given the same pair on two lines with different comments, then exit 1, stderr names it, nothing is written."""
    status = run(tmp_path, {FIRST: member(row(1, 1001))}, '1001@1  # first\n1001@1  # again\n')

    assert status == 1
    assert '1001@1' in capsys.readouterr().err
    assert written(tmp_path / 'out') == {}


# --- refusals -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    'missing',
    [
        pytest.param('7777@1', id='absent-id'),
        pytest.param('1002@2', id='absent-version'),
        pytest.param('100@1', id='prefix-of-a-present-id'),
        pytest.param('999999@9', id='only-a-nested-parts-id'),
    ],
)
def test_a_listed_pair_the_export_lacks_is_refused_and_nothing_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    """Given a present pair and one no data element has, then exit 1, stderr names the missing one and the present
    one is not written either."""
    status = run(tmp_path, {FIRST: member(row(1, 1001), row(2, 1002))}, f'1001@1\n{missing}\n')

    assert status == 1
    assert missing in capsys.readouterr().err
    assert written(tmp_path / 'out') == {}


# Where the export can carry a licensed code system's name; every value is a stand-in.
LICENSED: Final = {
    'label': '<PREFERREDNAME>MedDRA fake term</PREFERREDNAME>',
    'evs-source': '<EVS_SOURCE>MEDDRA_CODE</EVS_SOURCE>',
    'name': '<CONTEXTNAME>snomed fake</CONTEXTNAME>',
    'definition': '<PREFERREDDEFINITION>A fake\nIcd-O-3 definition.</PREFERREDDEFINITION>',
    'reference-document': '<REFERENCEDOCUMENT><URL>https://example.invalid/LOINC/x</URL></REFERENCEDOCUMENT>',
    'valid-value': '<ValidValue>\n      <VALUEMEANING>Fake SnoMed CT meaning</VALUEMEANING>\n    </ValidValue>',
    'attribute': '<ORIGIN note="loinc"/>',
    'icdo-without-hyphen': '<ORIGIN>ICDO</ORIGIN>',
    'icd-o-morphology-code': '<VALIDVALUE>8140/3</VALIDVALUE>',
    'icd-o-with-underscore': '<EVS_SOURCE>ICD_O_CODE</EVS_SOURCE>',
    'icd-o-with-space': '<LONGNAME>Fake ICD O-3 term</LONGNAME>',
    'icd-o-with-a-zero': '<LongName>Fake ICD-0-3 Morphology Codes</LongName>',
    'icd-10': '<DocumentText>Fake ICD-10 code</DocumentText>',
    'icd9': '<ORIGIN>ICD9CM</ORIGIN>',
    'who': '<ORIGIN>WHO</ORIGIN>',
    'facit': '<ORIGIN>Fake FACIT-TS-G item</ORIGIN>',
    'ajcc': '<LONGNAME>Fake ajcc Edition 7 stage</LONGNAME>',
    'american-joint-committee': '<ORIGIN>Fake American Joint Committee on Cancer</ORIGIN>',
}


@pytest.mark.parametrize('place', LICENSED)
def test_a_listed_row_naming_a_licensed_code_system_is_refused_and_nothing_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], place: str
) -> None:
    """Given a listed row with MedDRA, SNOMED, LOINC, an ICD code system (ICD-O in any spelling, ICD-9, ICD-10), FACIT,
    AJCC or American Joint Committee, in any case, or WHO anywhere in its text, then exit 1, stderr
    names its pair and no row is written."""
    members = {FIRST: member(row(1, 1001), row(2, 1002, extra=LICENSED[place]))}

    status = run(tmp_path, members, '1001@1\n1002@1\n')

    assert status == 1
    assert '1002@1' in capsys.readouterr().err
    assert written(tmp_path / 'out') == {}


MEDDRA_ELEMENTS: Final = (('3292830', '1'), ('4337066', '1.1'), ('4337095', '1.1'))


@pytest.mark.parametrize('icd_o', ['icdo-without-hyphen', 'icd-o-morphology-code'])
@pytest.mark.parametrize(('public_id', 'version'), MEDDRA_ELEMENTS)
def test_a_meddra_element_of_d25_is_kept_with_the_names_meddra_and_who_and_still_refused_for_icd_o(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], public_id: str, version: str, icd_o: str
) -> None:
    """Given one of the three MedDRA code elements of D25, naming MedDRA and WHO, then it is kept verbatim; the same
    element with ICD-O as a source label or a morphology code of ICD-O as well is refused."""
    named = LICENSED['label'] + LICENSED['who']
    kept = row(1, int(public_id), version, extra=named)
    refused = row(1, int(public_id), version, extra=named + LICENSED[icd_o])
    ids = f'{public_id}@{version}\n'
    (tmp_path / 'refused').mkdir()

    assert run(tmp_path, {FIRST: member(kept)}, ids) == 0
    assert written(tmp_path / 'out') == expected(first=member(kept))
    assert run(tmp_path / 'refused', {FIRST: member(refused)}, ids) == 1
    assert f'{public_id}@{version}' in capsys.readouterr().err
    assert written(tmp_path / 'refused' / 'out') == {}


def test_licensed_text_in_a_later_occurrence_refuses_the_whole_cut(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a pair clean in the first member and naming MedDRA in the second, then exit 1 and not even the first
    member is written: every occurrence is checked before anything is."""
    members = {FIRST: member(row(1, 1001)), SECOND: member(row(1, 1001, extra=LICENSED['label']))}

    status = run(tmp_path, members, '1001@1\n')

    assert status == 1
    assert '1001@1' in capsys.readouterr().err
    assert written(tmp_path / 'out') == {}


def test_licensed_text_in_unlisted_rows_does_not_refuse_the_cut(tmp_path: Path) -> None:
    """Given licensed names only in unlisted rows beside and after the listed one, then the cut succeeds without
    them."""
    members = {
        FIRST: member(row(1, 1001), row(2, 1002, extra=LICENSED['label'])),
        SECOND: member(row(1, 1003, extra=LICENSED['evs-source'])),
    }

    status = run(tmp_path, members, '1001@1\n')

    assert status == 0
    assert written(tmp_path / 'out') == expected(first=member(row(1, 1001)))


def test_the_word_who_in_ordinary_text_does_not_refuse_the_cut(tmp_path: Path) -> None:
    """Given a listed row whose definition says "patients who", then it is kept: only the name WHO is refused."""
    kept = row(1, 1001, extra='<PREFERREDDEFINITION>Fake: patients who smoke.</PREFERREDDEFINITION>')

    status = run(tmp_path, {FIRST: member(kept)}, '1001@1\n')

    assert status == 0
    assert written(tmp_path / 'out') == expected(first=member(kept))


@pytest.mark.parametrize('name', ['../escaped.xml', '/absolute.xml', 'sub/dir.xml'])
def test_a_member_name_that_is_not_a_plain_file_name_is_refused_and_nothing_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """Given a member, holding the listed row, whose name is a path, then exit 1, stderr names it, and nothing is
    written inside or outside the out-dir."""
    status = run(tmp_path, {FIRST: member(row(1, 1001)), name: member(row(1, 1001))}, '1001@1\n')

    assert status == 1
    assert name in capsys.readouterr().err
    assert written(tmp_path / 'out') == {}
    assert sorted(path.name for path in tmp_path.rglob('*.xml')) == []


@pytest.mark.parametrize('held', [FIRST, 'keep.txt'])
def test_an_out_dir_that_is_not_empty_is_refused_and_left_as_it_was(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], held: str
) -> None:
    """Given an out-dir holding a file (of a member's name, or another), then exit 1, stderr names the out-dir, and it
    holds that file, unchanged, and nothing else."""
    out = tmp_path / 'used-out-dir'
    out.mkdir()
    _ = (out / held).write_bytes(b'earlier')

    status = run(tmp_path, {FIRST: member(row(1, 1001))}, '1001@1\n', out)

    assert status == 1
    assert str(out) in capsys.readouterr().err
    assert written(out) == {held: b'earlier'}


BROKEN: Final = {
    'last-row-without-its-end': member(row(1, 2001), row(2, 2002).removesuffix('  </DataElement>\n')),
    'row-without-its-end-before-the-next': member(row(1, 2001).removesuffix('  </DataElement>\n'), row(2, 2002)),
    'text-between-rows': member(row(1, 2001), '  <!-- stray -->\n', row(2, 2002)),
    'no-closing-root': member(row(1, 2001)).removesuffix(TAIL),
    'crlf-line-ends': member(row(1, 2001)).replace('\n', '\r\n'),
    'text-on-the-closing-roots-line': member(row(1, 2001)).replace(TAIL, f'stray{TAIL}'),
    'row-without-its-public-id': member(row(1, 2001).replace('PUBLICID>', 'NOTANID>')),
    'row-without-its-version': member(row(1, 2001).replace('    <VERSION>1</VERSION>\n', '')),
}


@pytest.mark.parametrize('broken', BROKEN)
def test_a_member_not_in_the_exports_layout_is_refused_and_nothing_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], broken: str
) -> None:
    """Given a good member with the listed row and then a member out of layout, then exit 1, stderr names the broken
    member and nothing is written: no row is guessed at or silently dropped."""
    status = run(tmp_path, {FIRST: member(row(1, 1001)), SECOND: BROKEN[broken]}, '1001@1\n')

    assert status == 1
    assert SECOND in capsys.readouterr().err
    assert written(tmp_path / 'out') == {}
