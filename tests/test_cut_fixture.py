"""Behaviour of scripts/cut_fixture.py: cut a small NCIt fixture, verbatim, from a published OWL release file.

The tests never read the 753 MB release file. They cut from tests/fixtures/cut/mini-ncit.owl, whose blocks are copied
verbatim from NCIt 26.09d (prolog, ontology, annotation property A1, the two rdfs descriptions, the
`Concept_Status-enum` datatype, object property R100, the two real classes C92919 and C9292 with their axioms, the
trailing descriptions), except the `Contributing_Source-enum` datatype, which is cut down to its one item NCI.
C9292 holds a nested `owl:Class` inside `owl:equivalentClass`. Licensed content is never copied from the release:
tests that need it add a class from the `fake_*` helpers, with an obviously fake value.
"""

from pathlib import Path
import re
from typing import TYPE_CHECKING
from typing import Final

from defusedxml import ElementTree
import pytest

from scripts.cut_fixture import cut
from scripts.cut_fixture import licensed_findings
from scripts.cut_fixture import main

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Sequence

NS: Final = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
OWL: Final = '{http://www.w3.org/2002/07/owl#}'
RDF_ABOUT: Final = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about'
RDF_RESOURCE: Final = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource'
HERE: Final = Path(__file__).parent
MINI: Final = HERE / 'fixtures' / 'cut' / 'mini-ncit.owl'
FIXTURE: Final = HERE / 'fixtures' / 'ncit' / 'ncit-26.09d-fixture.owl'
FIXTURE_CODES: Final = HERE / 'fixtures' / 'ncit' / 'fixture-codes.txt'

# Licensed-content rules: (axiom property, qualifier tag, value). Every value is a stand-in the rule must catch.
LICENSED_MAPS_TO_TARGETS: Final = [
    'MedDRA',
    'ICDO3',
    'ICD10CM 2017',
    'ICD9CM 2014',
    'ICD10 2016',
    'ICD-FAKE',
    'MedDRA-FAKE',
    'SNOMED-FAKE',
    'LOINC-FAKE',
]
LICENSED_SOURCES: Final = ['ICD-10', 'WHO', 'ICDO3', 'ICD-FAKE', 'MedDRA-FAKE', 'SNOMED-FAKE', 'LOINC-FAKE']
OPEN_SOURCES: Final = [
    'NCI',
    'MeSH',
    'GDC',
    'CTRP',
    'UMLS',
    'IMDRF',
    'UBERON',
    'ICDC',
]  # ICDC: Integrated Canine Data Commons


# --- building sources ---------------------------------------------------------------------------------------------


def mini() -> str:
    return MINI.read_bytes().decode('utf-8')


def fake_class(code: str, *extra: str) -> str:
    """A top-level class block in the release's layout; `extra` are further child element lines."""
    children = ''.join(f'        {line}\n' for line in extra)
    return (
        f'    <!-- {NS}{code} -->\n\n'
        f'    <owl:Class rdf:about="{NS}{code}">\n'
        f'        <NHC0>{code}</NHC0>\n'
        f'{children}'
        f'        <P90>Fake {code}</P90>\n'
        f'        <rdfs:label>Fake {code}</rdfs:label>\n'
        f'    </owl:Class>\n'
    )


def fake_axiom(code: str, prop: str, target: str, *qualifiers: tuple[str, str]) -> str:
    """A top-level `owl:Axiom` on `code` in the release's layout."""
    quals = ''.join(f'        <{tag}>{value}</{tag}>\n' for tag, value in qualifiers)
    return (
        '    <owl:Axiom>\n'
        f'        <owl:annotatedSource rdf:resource="{NS}{code}"/>\n'
        f'        <owl:annotatedProperty rdf:resource="{NS}{prop}"/>\n'
        f'        <owl:annotatedTarget>{target}</owl:annotatedTarget>\n'
        f'{quals}'
        '    </owl:Axiom>\n'
    )


def with_fake_blocks(*blocks: str) -> str:
    """The mini source with extra top-level blocks added before the closing `rdf:RDF`."""
    text = mini()
    assert text.count('</rdf:RDF>') == 1
    return text.replace('</rdf:RDF>', ''.join(blocks) + '</rdf:RDF>')


def write_source(tmp_path: Path, text: str) -> Path:
    path = tmp_path / 'source.owl'
    _ = path.write_bytes(text.encode('utf-8'))
    return path


def run_cut(tmp_path: Path, text: str, codes: Sequence[str]) -> list[str]:
    """Cut `codes` from `text` and return the output's lines."""
    out = tmp_path / 'out.owl'
    cut(write_source(tmp_path, text), codes, out)
    return out.read_bytes().decode('utf-8').split('\n')


def with_fake_line_before(text: str, opener: str, line: str) -> str:
    """`text` with the fake top-level `line` added before the line `opener` (the mini source lacks that shape)."""
    return text.replace(opener, line + '\n' + opener, 1)


def fake_licensed_class(code: str, rule: str) -> str:
    """A fake class that trips one licensed-content rule, given as `kind:value`; see LICENSED_CASES."""
    kind, _, value = rule.partition(':')
    return _FAKE_CLASSES[kind](code, value)


def _fake_with_axiom(code: str, prop: str, target: str, *qualifiers: tuple[str, str]) -> str:
    return fake_class(code) + fake_axiom(code, prop, target, *qualifiers)


_FAKE_CLASSES: Final[dict[str, Callable[[str, str], str]]] = {
    'P334': lambda code, _value: fake_class(code, '<P334>FAKE-334</P334>'),
    'contributing_source': lambda code, value: fake_class(code, f'<P322>{value}</P322>'),
    'maps_to': lambda code, value: _fake_with_axiom(code, 'P375', 'Fake mapped term', ('P394', 'PT'), ('P396', value)),
    'term_source': lambda code, value: _fake_with_axiom(code, 'P90', f'Fake {code}', ('P383', 'SY'), ('P384', value)),
    'subsource': lambda code, value: _fake_with_axiom(
        code, 'P90', f'Fake {code}', ('P383', 'SY'), ('P385', 'FAKE-1'), ('P386', value)
    ),
    'definition_source': lambda code, value: _fake_with_axiom(code, 'P97', 'A fake definition.', ('P378', value)),
}


def finding_value(rule: str) -> str:
    return 'FAKE-334' if rule == 'P334' else rule.split(':', 1)[1]


# The sources are stand-ins and the names the release uses for them (ICD-10 CM, SNOMED CT, LOINC, MedDRA).
LICENSED_NAMES: Final = [*LICENSED_SOURCES, 'ICD-10 CM', 'SNOMED CT', 'LOINC', 'MedDRA']
# Written other than as the list has them: the rule compares stripped and case-folded.
SPELLED_OTHERWISE: Final = [
    'term_source:who',
    'term_source:WHO ',
    'term_source:MEDDRA',
    'term_source: MedDRA',
    'definition_source:who',
    'definition_source:icd-10',
    'maps_to:icdo3',
    'maps_to: ICDO3',
    'maps_to:icd10cm 2017',
    'maps_to:meddra ',
    'subsource:snomed ct',
    'subsource: loinc',
    'contributing_source:MEDDRA',
    'contributing_source:who',
]
LICENSED_CASES: Final = [
    'P334',
    *(f'maps_to:{t}' for t in LICENSED_MAPS_TO_TARGETS),
    *(f'term_source:{s}' for s in LICENSED_SOURCES),
    *(f'definition_source:{s}' for s in LICENSED_SOURCES),
    *(f'subsource:{s}' for s in LICENSED_NAMES),
    *(f'contributing_source:{s}' for s in LICENSED_NAMES),
    *SPELLED_OTHERWISE,
]
# One representative per rule, for the refusal through `cut`.
REFUSED_RULES: Final = [
    'P334',
    'maps_to:MedDRA',
    'term_source:ICD-10',
    'definition_source:WHO',
    'subsource:LOINC',
    'contributing_source:MedDRA',
]


# --- reading outputs ----------------------------------------------------------------------------------------------


def element(lines: list[str], opener: str) -> list[str]:
    """The lines of the top-level element that starts with the line `opener`, up to its 4-space closing tag."""
    start = lines.index(opener)
    closing = '    </' + opener.split(maxsplit=1)[0].removeprefix('<') + '>'
    return lines[start : lines.index(closing, start) + 1]


def axioms_of(lines: list[str], code: str) -> list[list[str]]:
    """Every top-level `owl:Axiom` block in `lines` whose annotatedSource is `code`."""
    source = f'        <owl:annotatedSource rdf:resource="{NS}{code}"/>'
    blocks: list[list[str]] = []
    for i, line in enumerate(lines):
        if line == '    <owl:Axiom>' and lines[i + 1] == source:
            blocks.append(lines[i : lines.index('    </owl:Axiom>', i) + 1])
    return blocks


def position(lines: list[str], block: list[str], start: int) -> int:
    """Where `block` occurs in `lines` as consecutive identical lines at or after `start`; -1 if it does not."""
    for i in range(start, len(lines) - len(block) + 1):
        if lines[i : i + len(block)] == block:
            return i
    return -1


def top_level(lines: list[str]) -> list[tuple[str, str]]:
    """Parse the output (so it must be well-formed): (local tag, rdf:about) of each top-level non-axiom element."""
    root = ElementTree.fromstring('\n'.join(lines).encode('utf-8'))
    return [
        (child.tag.rsplit('}', 1)[-1], child.get(RDF_ABOUT, '').removeprefix(NS))
        for child in root
        if child.tag != f'{OWL}Axiom'
    ]


def axiom_sources(lines: list[str]) -> set[str]:
    root = ElementTree.fromstring('\n'.join(lines).encode('utf-8'))
    sources: set[str] = set()
    for ax in root.iter(f'{OWL}Axiom'):
        source = ax.find(f'{OWL}annotatedSource')
        assert source is not None
        sources.add(source.get('{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource', '').removeprefix(NS))
    return sources


def codes_of(lines: list[str], tag: str) -> list[str]:
    return [about for t, about in top_level(lines) if t == tag]


# --- licensed_findings --------------------------------------------------------------------------------------------


def test_real_unlicensed_content_has_no_findings() -> None:
    """Given NCIt blocks with only open sources (NCI, UMLS_CUI), when checked, then nothing is reported."""
    assert licensed_findings(mini()) == []


@pytest.mark.parametrize('rule', LICENSED_CASES)
def test_each_licensed_rule_is_reported_with_concept_and_value(rule: str) -> None:
    """Given a class that trips one licensed rule, then exactly one finding names the code and the value found."""
    findings = licensed_findings(with_fake_blocks(fake_licensed_class('C900001', rule)))

    assert len(findings) == 1
    assert findings[0].startswith('C900001: ')
    assert finding_value(rule) in findings[0]


def test_only_the_target_terminology_of_a_mapping_decides_licensing() -> None:
    """Given a GDC Maps_To axiom whose target term and target code read like ICD, then nothing is reported.

    Only P396 names the code system a mapping points into; other qualifiers are free text.
    """
    text = with_fake_blocks(
        fake_class('C900001')
        + fake_axiom('C900001', 'P375', 'ICD-like term', ('P392', 'ICD-like term'), ('P395', 'ICD10'), ('P396', 'GDC'))
    )

    assert licensed_findings(text) == []


def test_one_finding_per_piece_of_licensed_content() -> None:
    """Given licensed content in two concepts, then each piece gets its own finding naming its own concept."""
    text = with_fake_blocks(fake_licensed_class('C900001', 'P334'), fake_licensed_class('C900002', 'maps_to:ICDO3'))

    findings = licensed_findings(text)

    assert len(findings) == 2
    assert sum('C900001' in f for f in findings) == 1
    assert sum('C900002' in f for f in findings) == 1


def test_two_codes_in_one_class_are_two_findings() -> None:
    """Given a class with two P334 elements, then both are reported (a refusal must name everything it found)."""
    text = with_fake_blocks(fake_class('C900001', '<P334>FAKE-A</P334>', '<P334>FAKE-B</P334>'))

    findings = licensed_findings(text)

    assert len(findings) == 2
    assert any('FAKE-A' in f for f in findings)
    assert any('FAKE-B' in f for f in findings)


@pytest.mark.parametrize('source', OPEN_SOURCES)
def test_open_sources_are_not_reported(source: str) -> None:
    """Given Maps_To targets, term sources and definition sources outside the licensed list, then no finding."""
    code = 'C900001'
    text = with_fake_blocks(
        fake_class(code, '<P207>C0000000</P207>', f'<P322>{source}</P322>'),
        fake_axiom(code, 'P90', f'Fake {code}', ('P383', 'SY'), ('P385', 'FAKE-1'), ('P386', source)),
        fake_axiom(code, 'P375', 'Fake mapped term', ('P394', 'PT'), ('P396', source)),
        fake_axiom(code, 'P90', f'Fake {code}', ('P383', 'SY'), ('P384', source)),
        fake_axiom(code, 'P97', 'A fake definition.', ('P378', source)),
    )

    assert licensed_findings(text) == []


# --- cut: what is kept and what is left out -----------------------------------------------------------------------


def test_cut_keeps_the_listed_class_and_the_fixed_parts_verbatim_and_in_source_order(tmp_path: Path) -> None:
    """Given listed C9292, then the output holds each wanted block byte-identical, in the source's order."""
    source = mini().split('\n')
    wanted = [
        source[: source.index('    </owl:Ontology>') + 1],
        element(source, f'    <owl:AnnotationProperty rdf:about="{NS}A1">'),
        *axioms_of(source, 'A1'),
        element(source, '    <rdf:Description rdf:about="http://www.w3.org/2000/01/rdf-schema#comment">'),
        element(source, '    <rdf:Description rdf:about="http://www.w3.org/2000/01/rdf-schema#label">'),
        element(source, f'    <rdfs:Datatype rdf:about="{NS}Concept_Status-enum">'),
        element(source, f'    <owl:Class rdf:about="{NS}C9292">'),
        *axioms_of(source, 'C9292'),
        element(source, f'    <rdf:Description rdf:about="{NS}term-group">'),
        element(source, f'    <rdf:Description rdf:about="{NS}term-source">'),
    ]
    assert len(axioms_of(source, 'A1')) == 2
    assert len(axioms_of(source, 'C9292')) > 1

    lines = run_cut(tmp_path, mini(), ['C9292'])

    at = 0
    for block in wanted:
        found = position(lines, block, at)
        assert found >= at, f'block not verbatim or out of order: {block[0].strip()}'
        at = found + len(block)
    assert [line for line in lines if line.strip()][-1] == '</rdf:RDF>'


def test_cut_output_is_well_formed_and_keeps_a_class_whole_past_its_nested_class(tmp_path: Path) -> None:
    """Given C9292, whose `owl:equivalentClass` holds a nested `owl:Class`, the block does not end at the nested close.

    The children that follow the nested class (here NHC0) are still inside the top-level class.
    """
    lines = run_cut(tmp_path, mini(), ['C9292'])

    root = ElementTree.fromstring('\n'.join(lines).encode('utf-8'))
    classes = [c for c in root if c.tag == f'{OWL}Class']
    assert len(classes) == 1
    assert classes[0].findtext(f'{{{NS}}}NHC0') == 'C9292'
    assert classes[0].find(f'{OWL}equivalentClass/{OWL}Class') is not None


def test_cut_leaves_out_unlisted_classes_and_other_datatypes_and_their_axioms(tmp_path: Path) -> None:
    """Given only C9292, then C92919, the other datatype and the axioms of both are gone."""
    lines = run_cut(tmp_path, mini(), ['C9292'])

    assert codes_of(lines, 'Class') == ['C9292']
    assert codes_of(lines, 'Datatype') == ['Concept_Status-enum']
    sources = axiom_sources(lines)
    assert 'C9292' in sources
    assert 'C92919' not in sources


def test_cut_keeps_every_object_property_and_its_axioms_verbatim_and_in_source_order(tmp_path: Path) -> None:
    """Given two object properties, neither of them named by the listed class, then both blocks and R100's axioms are
    kept byte for byte, in the source's order: the fixture's restrictions stay declared roles."""
    second = f'    <owl:ObjectProperty rdf:about="{NS}R900">\n        <NHC0>R900</NHC0>\n    </owl:ObjectProperty>\n'
    text = with_fake_blocks(second)
    source = text.split('\n')
    wanted = [
        element(source, f'    <owl:ObjectProperty rdf:about="{NS}R100">'),
        *axioms_of(source, 'R100'),
        element(source, f'    <owl:ObjectProperty rdf:about="{NS}R900">'),
    ]
    assert len(wanted) == 4

    lines = run_cut(tmp_path, text, ['C9292'])

    assert codes_of(lines, 'ObjectProperty') == ['R100', 'R900']
    at = 0
    for block in wanted:
        found = position(lines, block, at)
        assert found >= at, f'block not verbatim or out of order: {block[0].strip()}'
        at = found + len(block)


def test_cut_keeps_listed_classes_in_source_order_not_list_order(tmp_path: Path) -> None:
    """Given the codes listed C9292 then C92919, then the output has C92919 first, as the source does."""
    source = mini().split('\n')
    assert source.index(f'    <owl:Class rdf:about="{NS}C92919">') < source.index(
        f'    <owl:Class rdf:about="{NS}C9292">'
    )

    lines = run_cut(tmp_path, mini(), ['C9292', 'C92919'])

    assert codes_of(lines, 'Class') == ['C92919', 'C9292']
    assert {'C92919', 'C9292'} <= axiom_sources(lines)


# --- cut: refusals ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    'missing',
    [
        pytest.param('C9999999', id='absent'),
        pytest.param('C929', id='prefix-of-a-present-code'),
        pytest.param('C37932', id='only-referenced-as-a-parent'),
    ],
)
def test_cut_refuses_a_code_the_source_lacks_and_writes_nothing(tmp_path: Path, missing: str) -> None:
    """Given a listed code with no class block, then ValueError names it and `out` is not created.

    The other listed code is present, so a half-written file would show.
    """
    out = tmp_path / 'out.owl'

    with pytest.raises(ValueError, match=missing):
        cut(write_source(tmp_path, mini()), ['C9292', missing], out)

    assert not out.exists()


@pytest.mark.parametrize('rule', REFUSED_RULES)
def test_cut_refuses_a_listed_concept_with_licensed_content_and_writes_nothing(tmp_path: Path, rule: str) -> None:
    """Given a listed concept that trips a licensed rule, then ValueError names the code and finding; no output."""
    out = tmp_path / 'out.owl'
    source = write_source(tmp_path, with_fake_blocks(fake_licensed_class('C900001', rule)))

    with pytest.raises(ValueError, match='C900001') as raised:
        cut(source, ['C9292', 'C900001'], out)

    assert finding_value(rule) in str(raised.value)
    assert not out.exists()


def test_cut_ignores_licensed_content_of_concepts_that_are_not_listed(tmp_path: Path) -> None:
    """Given licensed content only in an unlisted concept, then the cut succeeds and carries none of it."""
    text = with_fake_blocks(fake_licensed_class('C900001', 'P334'), fake_licensed_class('C900002', 'maps_to:MedDRA'))

    lines = run_cut(tmp_path, text, ['C9292'])

    assert codes_of(lines, 'Class') == ['C9292']
    assert 'FAKE-334' not in '\n'.join(lines)
    assert licensed_findings('\n'.join(lines)) == []


def test_cut_keeps_a_listed_concept_with_open_sources_and_its_axioms(tmp_path: Path) -> None:
    """Given a listed concept mapped to GDC, then it is not refused and its axioms are kept (the allowed case)."""
    text = with_fake_blocks(
        fake_class('C900001', '<P207>C0000000</P207>'),
        fake_axiom('C900001', 'P375', 'Fake mapped term', ('P394', 'PT'), ('P396', 'GDC')),
    )

    lines = run_cut(tmp_path, text, ['C900001'])

    assert codes_of(lines, 'Class') == ['C900001']
    assert len(axioms_of(lines, 'C900001')) == 1


# --- main ---------------------------------------------------------------------------------------------------------


def test_main_cuts_the_codes_in_the_file_and_returns_zero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Given `<source> <codes.txt> <out>` with one code per line, then out holds exactly those classes; exit 0."""
    codes = tmp_path / 'codes.txt'
    _ = codes.write_text('C9292\nC92919\n', encoding='utf-8')
    out = tmp_path / 'out.owl'

    status = main([str(write_source(tmp_path, mini())), str(codes), str(out)])

    assert status == 0
    assert capsys.readouterr().err == ''
    assert codes_of(out.read_bytes().decode('utf-8').split('\n'), 'Class') == ['C92919', 'C9292']


def test_main_reports_a_missing_code_on_stderr_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a code the source lacks, then stderr names it, the exit is 1 and nothing is written."""
    codes = tmp_path / 'codes.txt'
    _ = codes.write_text('C9292\nC9999999\n', encoding='utf-8')
    out = tmp_path / 'out.owl'

    status = main([str(write_source(tmp_path, mini())), str(codes), str(out)])

    assert status == 1
    assert 'C9999999' in capsys.readouterr().err
    assert not out.exists()


def test_main_reports_licensed_content_on_stderr_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a listed concept with licensed content, then stderr names the code and finding, exit 1, no output."""
    codes = tmp_path / 'codes.txt'
    _ = codes.write_text('C900001\n', encoding='utf-8')
    out = tmp_path / 'out.owl'

    status = main(
        [str(write_source(tmp_path, with_fake_blocks(fake_licensed_class('C900001', 'P334')))), str(codes), str(out)]
    )

    assert status == 1
    err = capsys.readouterr().err
    assert 'C900001' in err
    assert 'FAKE-334' in err
    assert not out.exists()


# --- the committed fixture ----------------------------------------------------------------------------------------


def fixture_lines() -> list[str]:
    return FIXTURE.read_bytes().decode('utf-8').split('\n')


def test_committed_fixture_has_no_licensed_content() -> None:
    """Contract: the committed NCIt fixture carries no ICD-O, MedDRA, ICD, SNOMED or LOINC content."""
    assert licensed_findings('\n'.join(fixture_lines())) == []


# Names of licensed code systems and sources, matched in any text or attribute of the file without the cut script's
# own rule. WHO is matched in capitals only: "who" is an English word in definitions.
LICENSED_NAME: Final = re.compile(r'(?i:meddra|snomed|loinc|icd[-_ ]?(?:10|9|o))|\bWHO\b')
# The texts that name a licensed code system but carry none of its content, each with its subject: the P334
# declaration itself, and C176985, "Histology ICD-O Morphology Code", a GDC data element about ICD-O morphology codes.
NAMES_BUT_CARRIES_NONE: Final = frozenset(
    {
        ('P334', 'ICD-O-3 Code'),
        ('P334', 'ICD-O-3_Code'),
        ('P334', 'A property representing the matching ICD-O-3 code for the NCI Thesaurus concept.'),
        ('C176985', 'Histology ICD-O Morphology Code'),
        ('C176985', 'HIST_ICD_O_MORPH'),
        ('C176985', 'Codes for the histologic type of the tumor being reported using ICD-O.'),
    }
)


def test_committed_fixture_names_no_licensed_code_system_outside_the_known_texts() -> None:
    """Contract, checked independently of `licensed_findings`: no text or attribute anywhere in the committed fixture
    mentions MedDRA, SNOMED, LOINC, ICD-10, ICD-9, ICD-O or WHO, except the six known texts that only name one.
    Each must still be there: a stale exemption fails."""
    mentions: list[tuple[str, str]] = []
    for block in ElementTree.fromstring(FIXTURE.read_bytes()):
        source = block.find(f'{OWL}annotatedSource')
        subject = (block.get(RDF_ABOUT) or ('' if source is None else source.get(RDF_RESOURCE, ''))).removeprefix(NS)
        texts = [text for node in block.iter() for text in (node.text, *node.attrib.values()) if text]
        mentions += [(subject, text) for text in texts if LICENSED_NAME.search(text)]

    assert set(mentions) == NAMES_BUT_CARRIES_NONE


def test_committed_fixture_holds_exactly_the_listed_codes_as_classes() -> None:
    """Contract: the fixture's top-level classes are the codes in fixture-codes.txt, once each, and no others."""
    listed = sorted(FIXTURE_CODES.read_text(encoding='utf-8').split())

    assert sorted(codes_of(fixture_lines(), 'Class')) == listed


def test_cut_keeps_a_self_closing_top_level_element_and_the_block_after_it(tmp_path: Path) -> None:
    """Given a self-closing annotation property (the release has five self-closing top-level lines: two annotation
    properties such as dc:date and three datatypes) just before a class that is not listed, then it is kept as its one
    line, the unlisted class is left out, and the listed class after it is kept whole."""
    line = '    <owl:AnnotationProperty rdf:about="http://purl.org/dc/elements/1.1/date"/>'
    opener = f'    <owl:Class rdf:about="{NS}C92919">'
    text = with_fake_line_before(mini(), opener, line)

    lines = run_cut(tmp_path, text, ['C9292'])

    assert line in lines
    assert codes_of(lines, 'Class') == ['C9292']
    assert position(lines, element(text.split('\n'), f'    <owl:Class rdf:about="{NS}C9292">'), 0) > lines.index(line)


# --- cut: what a layout reading must not guess ------------------------------------------------------------------


def axiom_text(*lines: str) -> str:
    return ''.join(f'{line}\n' for line in lines)


UNREADABLE_AXIOMS: Final = {
    'self-closing': '    <owl:Axiom/>\n',
    'source-on-the-third-line': axiom_text(
        '    <owl:Axiom>',
        f'        <owl:annotatedProperty rdf:resource="{NS}P90"/>',
        f'        <owl:annotatedSource rdf:resource="{NS}C9292"/>',
        '        <owl:annotatedTarget>Fake</owl:annotatedTarget>',
        '    </owl:Axiom>',
    ),
}


@pytest.mark.parametrize('block', UNREADABLE_AXIOMS)
def test_cut_refuses_an_axiom_whose_source_is_not_on_its_second_line_and_writes_nothing(
    tmp_path: Path, block: str
) -> None:
    """Given an axiom block the layout reading cannot get a source from, then ValueError and no output.

    Dropping it would lose content silently (it may be a listed concept's axiom); searching further down the block
    would read what the layout does not promise.
    """
    out = tmp_path / 'out.owl'
    source = write_source(tmp_path, with_fake_blocks(UNREADABLE_AXIOMS[block]))

    with pytest.raises(ValueError, match='Axiom'):
        cut(source, ['C9292'], out)

    assert not out.exists()


def test_main_reports_an_unreadable_axiom_on_one_line_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    codes = tmp_path / 'codes.txt'
    _ = codes.write_text('C9292\n', encoding='utf-8')
    out = tmp_path / 'out.owl'

    status = main(
        [str(write_source(tmp_path, with_fake_blocks(UNREADABLE_AXIOMS['self-closing']))), str(codes), str(out)]
    )

    assert status == 1
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert not out.exists()


def test_cut_keeps_carriage_returns_inside_a_value_byte_for_byte(tmp_path: Path) -> None:
    """Given a value with a lone CR and a CRLF in it, then the output holds those bytes, not translated newlines."""
    value = '<P97>one\rtwo\r\nthree</P97>'

    lines = run_cut(tmp_path, with_fake_blocks(fake_class('C900001', value)), ['C900001'])

    assert value in '\n'.join(lines)


def test_cut_keeps_non_ascii_text_byte_for_byte(tmp_path: Path) -> None:
    """Given a kept value with characters of two, three and four bytes in UTF-8, then the output holds the same bytes:
    a source read as Latin-1, or as ASCII with replacement, would write others."""
    value = '<P90>Zuñi ” Apabhraṃśa 𠀋</P90>'
    out = tmp_path / 'out.owl'

    cut(write_source(tmp_path, with_fake_blocks(fake_class('C900001', value))), ['C900001'], out)

    assert value.encode('utf-8') in out.read_bytes()


def test_cut_keeps_a_description_of_a_non_concept_and_leaves_out_one_of_a_concept(tmp_path: Path) -> None:
    """Given two top-level descriptions, one of a non-concept and one of a concept, then only the first is kept."""

    def description(subject: str) -> str:
        return (
            f'    <rdf:Description rdf:about="{NS}{subject}">\n'
            '        <rdfs:label>Fake description</rdfs:label>\n'
            '    </rdf:Description>\n'
        )

    lines = run_cut(tmp_path, with_fake_blocks(description('fake-group'), description('C900002')), ['C9292'])

    assert description('fake-group') in '\n'.join(lines)
    assert 'C900002' not in '\n'.join(lines)
