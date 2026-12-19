"""Behaviour of scripts/cut_fixture.py: cut a small NCIt fixture, verbatim, from a published OWL release file.

The tests never read the 753 MB release file. They cut from tests/fixtures/cut/mini-ncit.owl, whose blocks are copied
verbatim from NCIt 26.09d (prolog, ontology, annotation property A1, the two rdfs descriptions, the
`Concept_Status-enum` datatype, object property R100, classes C92919 and C9292 with their axioms, the trailing
descriptions). C9292 holds a nested `owl:Class` inside `owl:equivalentClass`. Licensed content is never copied from the
release: tests that need it add a synthetic class with an obviously fake value.
"""

from pathlib import Path
from typing import TYPE_CHECKING
from typing import Final

from defusedxml import ElementTree
import pytest

from scripts.cut_fixture import cut
from scripts.cut_fixture import licensed_findings
from scripts.cut_fixture import main

if TYPE_CHECKING:
    from collections.abc import Sequence

NS: Final = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
OWL: Final = '{http://www.w3.org/2002/07/owl#}'
RDF_ABOUT: Final = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about'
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


def klass(code: str, *extra: str) -> str:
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


def axiom(code: str, prop: str, target: str, *qualifiers: tuple[str, str]) -> str:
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


def with_blocks(*blocks: str) -> str:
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
    return out.read_bytes().decode('utf-8').splitlines()


def licensed_class(code: str, rule: str) -> str:
    """A synthetic class that trips one licensed-content rule; see LICENSED_CASES."""
    if rule == 'P334':
        return klass(code, '<P334>FAKE-334</P334>')
    maps_to = ('P375', 'Fake mapped term')
    if rule.startswith('maps_to:'):
        return klass(code) + axiom(code, *maps_to, ('P394', 'PT'), ('P396', rule.removeprefix('maps_to:')))
    if rule.startswith('term_source:'):
        return klass(code) + axiom(
            code, 'P90', f'Fake {code}', ('P383', 'SY'), ('P384', rule.removeprefix('term_source:'))
        )
    return klass(code) + axiom(code, 'P97', 'A fake definition.', ('P378', rule.removeprefix('definition_source:')))


def finding_value(rule: str) -> str:
    return 'FAKE-334' if rule == 'P334' else rule.split(':', 1)[1]


LICENSED_CASES: Final = [
    'P334',
    *(f'maps_to:{t}' for t in LICENSED_MAPS_TO_TARGETS),
    *(f'term_source:{s}' for s in LICENSED_SOURCES),
    *(f'definition_source:{s}' for s in LICENSED_SOURCES),
]
# One representative per rule, for the refusal through `cut`.
REFUSED_RULES: Final = ['P334', 'maps_to:MedDRA', 'term_source:ICD-10', 'definition_source:WHO']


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
    findings = licensed_findings(with_blocks(licensed_class('C900001', rule)))

    assert len(findings) == 1
    assert findings[0].startswith('C900001: ')
    assert finding_value(rule) in findings[0]


def test_only_the_target_terminology_of_a_mapping_decides_licensing() -> None:
    """Given a GDC Maps_To axiom whose target term and target code read like ICD, then nothing is reported.

    Synthetic: only P396 names the code system a mapping points into; other qualifiers are free text.
    """
    text = with_blocks(
        klass('C900001')
        + axiom('C900001', 'P375', 'ICD-like term', ('P392', 'ICD-like term'), ('P395', 'ICD10'), ('P396', 'GDC'))
    )

    assert licensed_findings(text) == []


def test_one_finding_per_piece_of_licensed_content() -> None:
    """Given licensed content in two concepts, then each piece gets its own finding naming its own concept."""
    text = with_blocks(licensed_class('C900001', 'P334'), licensed_class('C900002', 'maps_to:ICDO3'))

    findings = licensed_findings(text)

    assert len(findings) == 2
    assert sum('C900001' in f for f in findings) == 1
    assert sum('C900002' in f for f in findings) == 1


def test_two_codes_in_one_class_are_two_findings() -> None:
    """Given a class with two P334 elements, then both are reported (a refusal must name everything it found)."""
    text = with_blocks(klass('C900001', '<P334>FAKE-A</P334>', '<P334>FAKE-B</P334>'))

    findings = licensed_findings(text)

    assert len(findings) == 2
    assert any('FAKE-A' in f for f in findings)
    assert any('FAKE-B' in f for f in findings)


@pytest.mark.parametrize('source', OPEN_SOURCES)
def test_open_sources_are_not_reported(source: str) -> None:
    """Given Maps_To targets, term sources and definition sources outside the licensed list, then no finding."""
    code = 'C900001'
    text = with_blocks(
        klass(code, '<P207>C0000000</P207>'),
        axiom(code, 'P375', 'Fake mapped term', ('P394', 'PT'), ('P396', source)),
        axiom(code, 'P90', f'Fake {code}', ('P383', 'SY'), ('P384', source)),
        axiom(code, 'P97', 'A fake definition.', ('P378', source)),
    )

    assert licensed_findings(text) == []


# --- cut: what is kept and what is left out -----------------------------------------------------------------------


def test_cut_keeps_the_listed_class_and_the_fixed_parts_verbatim_and_in_source_order(tmp_path: Path) -> None:
    """Given listed C9292, then the output holds each wanted block byte-identical, in the source's order."""
    source = mini().splitlines()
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


def test_cut_leaves_out_unlisted_classes_object_properties_other_datatypes_and_their_axioms(tmp_path: Path) -> None:
    """Given only C9292, then C92919, R100, the other datatype and the axioms of all three are gone."""
    lines = run_cut(tmp_path, mini(), ['C9292'])

    assert codes_of(lines, 'Class') == ['C9292']
    assert codes_of(lines, 'ObjectProperty') == []
    assert codes_of(lines, 'Datatype') == ['Concept_Status-enum']
    sources = axiom_sources(lines)
    assert 'C9292' in sources
    assert {'C92919', 'R100'}.isdisjoint(sources)


def test_cut_keeps_annotation_properties_and_their_axioms(tmp_path: Path) -> None:
    """Given any listed code, then annotation property A1 and the axioms whose source is A1 are kept."""
    lines = run_cut(tmp_path, mini(), ['C92919'])

    assert codes_of(lines, 'AnnotationProperty') == ['A1']
    assert 'A1' in axiom_sources(lines)


def test_cut_keeps_listed_classes_in_source_order_not_list_order(tmp_path: Path) -> None:
    """Given the codes listed C9292 then C92919, then the output has C92919 first, as the source does."""
    source = mini().splitlines()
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
    source = write_source(tmp_path, with_blocks(licensed_class('C900001', rule)))

    with pytest.raises(ValueError, match='C900001') as raised:
        cut(source, ['C9292', 'C900001'], out)

    assert finding_value(rule) in str(raised.value)
    assert not out.exists()


def test_cut_ignores_licensed_content_of_concepts_that_are_not_listed(tmp_path: Path) -> None:
    """Given licensed content only in an unlisted concept, then the cut succeeds and carries none of it."""
    text = with_blocks(licensed_class('C900001', 'P334'), licensed_class('C900002', 'maps_to:MedDRA'))

    lines = run_cut(tmp_path, text, ['C9292'])

    assert codes_of(lines, 'Class') == ['C9292']
    assert 'FAKE-334' not in '\n'.join(lines)
    assert licensed_findings('\n'.join(lines)) == []


def test_cut_keeps_a_listed_concept_with_open_sources_and_its_axioms(tmp_path: Path) -> None:
    """Given a listed concept mapped to GDC, then it is not refused and its axioms are kept (the allowed case)."""
    text = with_blocks(
        klass('C900001', '<P207>C0000000</P207>'),
        axiom('C900001', 'P375', 'Fake mapped term', ('P394', 'PT'), ('P396', 'GDC')),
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
    assert codes_of(out.read_bytes().decode('utf-8').splitlines(), 'Class') == ['C92919', 'C9292']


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

    status = main([str(write_source(tmp_path, with_blocks(licensed_class('C900001', 'P334')))), str(codes), str(out)])

    assert status == 1
    err = capsys.readouterr().err
    assert 'C900001' in err
    assert 'FAKE-334' in err
    assert not out.exists()


# --- the committed fixture ----------------------------------------------------------------------------------------


def fixture_lines() -> list[str]:
    assert FIXTURE.is_file(), f'{FIXTURE} is not committed yet: cut it with scripts/cut_fixture.py'
    return FIXTURE.read_bytes().decode('utf-8').splitlines()


def test_committed_fixture_has_no_licensed_content() -> None:
    """Contract: the committed NCIt fixture carries no ICD-O, MedDRA, ICD, SNOMED or LOINC content.

    Red until the fixture is cut: the file does not exist yet, and the test says so.
    """
    assert licensed_findings('\n'.join(fixture_lines())) == []


def test_committed_fixture_holds_exactly_the_listed_codes_as_classes() -> None:
    """Contract: the fixture's top-level classes are the codes in fixture-codes.txt, once each, and no others.

    Red until the fixture is cut: the file does not exist yet, and the test says so.
    """
    listed = sorted(FIXTURE_CODES.read_text(encoding='utf-8').split())

    assert sorted(codes_of(fixture_lines(), 'Class')) == listed


def test_cut_keeps_a_self_closing_top_level_element_and_the_block_after_it(tmp_path: Path) -> None:
    """Given a self-closing annotation property (the release has five such lines, e.g. dc:date) just before a class
    that is not listed, then it is kept as its one line, the unlisted class is left out, and the listed class after it
    is kept whole. Synthetic: the mini source has no self-closing element."""
    line = '    <owl:AnnotationProperty rdf:about="http://purl.org/dc/elements/1.1/date"/>'
    opener = f'    <owl:Class rdf:about="{NS}C92919">'
    text = mini().replace(opener, line + '\n' + opener, 1)

    lines = run_cut(tmp_path, text, ['C9292'])

    assert line in lines
    assert codes_of(lines, 'Class') == ['C9292']
    assert position(lines, element(text.splitlines(), f'    <owl:Class rdf:about="{NS}C9292">'), 0) > lines.index(line)
