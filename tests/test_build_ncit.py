# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `oncospec.ncit.build`: an NCIt OWL release file in, a content state out.

Most tests build the committed fixture `tests/fixtures/ncit/ncit-26.09d-fixture.owl`, cut verbatim from NCIt 26.09d.
Every expected value below was read from that file, never taken from the builder's output. The fixture does not hold
every element kind the release has (object properties, other datatypes, `owl:disjointWith`, `rdfs:comment` in a class,
a concept given as a top-level `rdf:Description`, unknown elements and attributes), so the refusal and the
"still works" tests build SYNTHETIC documents: the fixture's own prolog, ontology, annotation properties and
`Concept_Status-enum` datatype plus one snippet in the release's layout.
"""

import hashlib
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from xml.etree import ElementTree

import pytest

from oncospec.ncit import BuildError
from oncospec.ncit import build

if TYPE_CHECKING:
    from collections.abc import Sequence

NS: Final = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
HERE: Final = Path(__file__).parent
FIXTURE: Final = HERE / 'fixtures' / 'ncit' / 'ncit-26.09d-fixture.owl'
FIXTURE_CODES: Final = HERE / 'fixtures' / 'ncit' / 'fixture-codes.txt'
FIXTURE_TEXT: Final = FIXTURE.read_text(encoding='utf-8')
XSD_STRING: Final = 'http://www.w3.org/2001/XMLSchema#string'
XSD_BOOLEAN: Final = 'http://www.w3.org/2001/XMLSchema#boolean'

# Everything in the fixture before its first concept: prolog, ontology, annotation properties and their axioms, the
# non-concept descriptions and the `Concept_Status-enum` datatype. Synthetic documents start from it.
PREFIX: Final = FIXTURE_TEXT[: FIXTURE_TEXT.index('    <owl:Class rdf:about=')]

type Entry = dict[str, Any]

_FIXTURE_STATES: dict[str, Path] = {}


# --- helpers -------------------------------------------------------------------------------------------------------


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture_state(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build the fixture once per session; the tests that read it never write to it."""
    if 'state' not in _FIXTURE_STATES:
        state = tmp_path_factory.mktemp('fixture-state') / 'state'
        build(FIXTURE, state)
        _FIXTURE_STATES['state'] = state
    return _FIXTURE_STATES['state']


def concepts(state: Path) -> dict[str, dict[str, Any]]:
    lines = (state / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()
    return {obj['code']: obj for obj in map(json.loads, lines)}


def concept_codes(state: Path) -> list[str]:
    lines = (state / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()
    return [json.loads(line)['code'] for line in lines]


def entries(concept: dict[str, Any], code: str) -> list[Entry]:
    return [entry for entry in concept['annotations'] if entry['code'] == code]


def q(code: str, type_: str, value: str) -> Entry:
    return {'code': code, 'type': type_, 'value': value}


def synthetic(body: str, *, prefix: str = PREFIX) -> str:
    return f'{prefix}{body}</rdf:RDF>\n'


def klass(code: str, children: str) -> str:
    return f'    <owl:Class rdf:about="{NS}{code}">\n{children}        <NHC0>{code}</NHC0>\n    </owl:Class>\n'


def axiom(source: str, prop: str, target: str, qualifiers: str) -> str:
    return (
        '    <owl:Axiom>\n'
        f'        <owl:annotatedSource rdf:resource="{NS}{source}"/>\n'
        f'        <owl:annotatedProperty rdf:resource="{NS}{prop}"/>\n'
        f'        <owl:annotatedTarget>{target}</owl:annotatedTarget>\n'
        f'{qualifiers}    </owl:Axiom>\n'
    )


def build_text(tmp_path: Path, text: str) -> Path:
    source = tmp_path / 'source.owl'
    _ = source.write_text(text, encoding='utf-8')
    state = tmp_path / 'state'
    build(source, state)
    return state


def assert_refused(tmp_path: Path, text: str, *fragments: str) -> None:
    source = tmp_path / 'source.owl'
    _ = source.write_text(text, encoding='utf-8')
    state = tmp_path / 'state'
    with pytest.raises(BuildError) as refusal:
        build(source, state)
    for fragment in fragments:
        assert fragment in str(refusal.value)
    assert not (state / 'manifest.json').exists()


def source_annotation_counts() -> dict[str, int]:
    """Independent count, from the fixture's XML, of annotation values per top-level class."""
    counts: dict[str, int] = {}
    wanted = {
        '{http://www.w3.org/2000/01/rdf-schema#}label',
        '{http://www.w3.org/2000/01/rdf-schema#}comment',
        '{http://www.geneontology.org/formats/oboInOwl#}hasDbXref',
        '{http://www.w3.org/2002/07/owl#}deprecated',
    }
    root = ElementTree.parse(FIXTURE).getroot()  # noqa: S314
    for cls in root.findall('{http://www.w3.org/2002/07/owl#}Class'):
        code = cls.findtext(f'{{{NS}}}NHC0')
        assert code is not None
        counts[code] = sum(1 for c in cls if c.tag in wanted or re.fullmatch(rf'{{{NS}}}P\d+', c.tag))
    return counts


# --- the fixture build ---------------------------------------------------------------------------------------------


def test_state_holds_one_concept_per_top_level_class_in_numeric_code_order(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Given the 30-class fixture, then concepts.jsonl lists those 30 codes by the number in the code.

    The file lists C118464 first and the nested `owl:Class` blocks inside `owl:equivalentClass` are not concepts.
    """
    expected = sorted(FIXTURE_CODES.read_text(encoding='utf-8').split(), key=lambda code: int(code[1:]))
    codes = concept_codes(fixture_state(tmp_path_factory))
    assert codes == expected
    assert len(codes) == 30
    assert codes.index('C2991') < codes.index('C12578')


def test_a_concept_lists_its_annotations_in_the_files_order(tmp_path_factory: pytest.TempPathFactory) -> None:
    """C9292: every P-element (typed by its declaration's label), rdfs:label and hasDbXref, as the file has them.

    The file sorts P-elements as text (P366 before P90), so this is not code order. NHC0, rdfs:subClassOf-like links
    (`owl:equivalentClass`, A8) are not annotations.
    """
    concept = concepts(fixture_state(tmp_path_factory))['C9292']
    shape = [(a['code'], a['type'], a['value'][:14]) for a in concept['annotations']]
    assert shape == [
        ('P106', 'Semantic_Type', 'Neoplastic Pro'),
        ('P107', 'Display_Name', 'Solid Tumor'),
        ('P108', 'Preferred_Name', 'Solid Neoplasm'),
        ('P207', 'UMLS_CUI', 'C0280100'),
        ('P322', 'Contributing_Source', 'CPTAC'),
        ('P322', 'Contributing_Source', 'CTEP'),
        ('P322', 'Contributing_Source', 'CTRP'),
        ('P322', 'Contributing_Source', 'FDA'),
        ('P325', 'ALT_DEFINITION', 'Abnormal mass '),
        ('P325', 'ALT_DEFINITION', 'An abnormal ma'),
        ('P363', 'Neoplastic_Status', 'Undetermined'),
        ('P366', 'Legacy Concept Name', 'Solid_Neoplasm'),
        ('P90', 'FULL_SYN', 'Solid Neoplasm'),
        ('P90', 'FULL_SYN', 'Solid Tumor'),
        ('P90', 'FULL_SYN', 'Solid Tumour'),
        ('P90', 'FULL_SYN', 'Solid tumor, N'),
        ('P90', 'FULL_SYN', 'solid tumor'),
        ('P97', 'DEFINITION', 'A benign or ma'),
        ('oboInOwl:hasDbXref', 'hasDbXref', 'IMDRF:E1804'),
        ('rdfs:label', 'label', 'Solid Neoplasm'),
    ]


def test_an_annotation_without_axioms_has_exactly_code_type_and_value(tmp_path_factory: pytest.TempPathFactory) -> None:
    """C9292's UMLS CUI, cross reference and label: no `axioms`, no null, no default key."""
    concept = concepts(fixture_state(tmp_path_factory))['C9292']
    assert entries(concept, 'P207') == [q('P207', 'UMLS_CUI', 'C0280100')]
    assert entries(concept, 'oboInOwl:hasDbXref') == [q('oboInOwl:hasDbXref', 'hasDbXref', 'IMDRF:E1804')]
    assert entries(concept, 'rdfs:label') == [q('rdfs:label', 'label', 'Solid Neoplasm')]


def test_a_synonym_carries_one_qualifier_list_per_axiom(tmp_path_factory: pytest.TempPathFactory) -> None:
    """C9292's FULL_SYN values: 'Solid Neoplasm' is given by CPTAC and by NCI, so it is one entry with two lists."""
    synonyms = entries(concepts(fixture_state(tmp_path_factory))['C9292'], 'P90')

    def term(*pairs: tuple[str, str, str]) -> list[Entry]:
        return [q(code, type_, value) for code, type_, value in pairs]

    assert [(s['value'], s['axioms']) for s in synonyms] == [
        (
            'Solid Neoplasm',
            [
                [q('P383', 'Term Type', 'PT'), q('P384', 'Term Source', 'CPTAC')],
                [q('P383', 'Term Type', 'PT'), q('P384', 'Term Source', 'NCI')],
            ],
        ),
        (
            'Solid Tumor',
            [
                [q('P383', 'Term Type', 'DN'), q('P384', 'Term Source', 'CTRP')],
                [q('P383', 'Term Type', 'SY'), q('P384', 'Term Source', 'NCI')],
            ],
        ),
        (
            'Solid Tumour',
            [
                term(
                    ('P383', 'Term Type', 'PT'),
                    ('P384', 'Term Source', 'FDA'),
                    ('P385', 'Source Code', '4552'),
                    ('P386', 'Subsource Name', 'CDRH'),
                ),
            ],
        ),
        (
            'Solid tumor, NOS',
            [
                term(
                    ('P383', 'Term Type', 'PT'),
                    ('P384', 'Term Source', 'CTEP'),
                    ('P385', 'Source Code', '10029000'),
                    ('P386', 'Subsource Name', 'SDC'),
                ),
            ],
        ),
        (
            'solid tumor',
            [
                term(
                    ('P383', 'Term Type', 'PT'),
                    ('P384', 'Term Source', 'NCI-GLOSS'),
                    ('P385', 'Source Code', 'CDR0000045301'),
                ),
            ],
        ),
    ]


def test_definitions_carry_their_qualifiers_and_keep_the_sources_text(tmp_path_factory: pytest.TempPathFactory) -> None:
    """C9292's P97 and its two P325 definitions, with the double spaces and the axiom qualifiers as written."""
    concept = concepts(fixture_state(tmp_path_factory))['C9292']
    (definition,) = entries(concept, 'P97')
    assert definition['type'] == 'DEFINITION'
    assert definition['value'] == (
        'A benign or malignant neoplasm arising from tissues that do not include fluid areas.  Representative '
        'examples include epithelial neoplasms (e.g. lung carcinoma, prostate carcinoma, breast carcinoma, colon '
        'carcinoma), and neoplasms arising from the soft tissues and bones (e.g. leiomyosarcoma, liposarcoma, '
        'chondrosarcoma, osteosarcoma).  Neoplasms originating from the blood or bone marrow (leukemias and '
        'myeloproliferative disorders) are not considered solid tumors.'
    )
    assert definition['axioms'] == [[q('P378', 'Definition Source', 'NCI')]]
    first, second = entries(concept, 'P325')
    assert first['value'].startswith('Abnormal mass of tissue that usually does not contain cysts or liquid areas.')
    assert first['axioms'] == [[q('P378', 'Definition Source', 'FDA'), q('P381', 'attribution', 'CDRH')]]
    assert second['value'].startswith('An abnormal mass of tissue that usually does not contain cysts or liquid areas.')
    assert second['axioms'] == [[q('P378', 'Definition Source', 'NCI-GLOSS')]]


def test_xml_entities_in_values_are_decoded(tmp_path_factory: pytest.TempPathFactory) -> None:
    """C118464's P325 is written `National Children&apos;s Study` in the file."""
    (definition,) = entries(concepts(fixture_state(tmp_path_factory))['C118464'], 'P325')
    assert definition['value'].startswith("Terminology developed by the National Children's Study")


def test_a_retired_concept_has_its_status_and_deprecation(tmp_path_factory: pytest.TempPathFactory) -> None:
    """C13111 (Retired_Concept): P310 with its type, `owl:deprecated` as written, both P98 notes in order."""
    concept = concepts(fixture_state(tmp_path_factory))['C13111']
    assert entries(concept, 'P310') == [q('P310', 'Concept_Status', 'Retired_Concept')]
    assert entries(concept, 'owl:deprecated') == [q('owl:deprecated', 'deprecated', 'true')]
    assert [a['value'] for a in entries(concept, 'P98')] == [
        'not used in Protege',
        'preretire_annotation|not used in Protege',
    ]
    assert entries(concept, 'P90')[0]['value'] == 'Deleted Anatomy Concepts'


def test_a_concept_without_a_status_has_no_status_anywhere(tmp_path_factory: pytest.TempPathFactory) -> None:
    """C9292 has no P310 in the file: no P310 entry and no Concept_Status in its record (no invented default)."""
    state = fixture_state(tmp_path_factory)
    concept = concepts(state)['C9292']
    assert entries(concept, 'P310') == []
    line = next(line for line in (state / 'concepts.jsonl').read_text(encoding='utf-8').splitlines() if 'C9292' in line)
    assert 'P310' not in line
    assert 'Concept_Status' not in line


def test_only_the_three_statused_concepts_carry_a_status(tmp_path_factory: pytest.TempPathFactory) -> None:
    """The file has P310 on exactly three classes: C13111, C15368 (Retired_Concept) and C3263 (Header_Concept)."""
    statuses = {
        code: [a['value'] for a in entries(concept, 'P310')]
        for code, concept in concepts(fixture_state(tmp_path_factory)).items()
        if entries(concept, 'P310')
    }
    assert statuses == {'C13111': ['Retired_Concept'], 'C15368': ['Retired_Concept'], 'C3263': ['Header_Concept']}


def test_class_expressions_and_links_are_not_in_the_state(tmp_path_factory: pytest.TempPathFactory) -> None:
    """Milestone 0.2 ignores subClassOf, equivalentClass, disjointWith and A-links; milestone 0.3 serves them.

    C9292's equivalentClass names C190106, C36182, C12555 and C41168; C118464's subClassOf names C90259. A concept
    holds only `code` and `annotations`, and an annotation code is a P-code or one of the four named elements.
    """
    state = fixture_state(tmp_path_factory)
    text = (state / 'concepts.jsonl').read_text(encoding='utf-8')
    for code in ('C190106', 'C36182', 'C12555', 'C41168', 'C90259'):
        assert f'"{code}"' not in text
    for concept in concepts(state).values():
        assert set(concept) == {'code', 'annotations'}
        for annotation in concept['annotations']:
            assert re.fullmatch(r'P\d+|rdfs:label|oboInOwl:hasDbXref|owl:deprecated|rdfs:comment', annotation['code'])


def test_every_annotation_and_every_concept_axiom_of_the_source_is_in_the_state(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Nothing is dropped: per concept the entry count equals the source's element count; axiom lists equal the axioms.

    The source side is counted from the XML and from the `annotatedSource` lines, not by the builder's logic.
    Entry shape is the contract: only code, type, value and a non-empty `axioms`, no nulls.
    """
    loaded = concepts(fixture_state(tmp_path_factory))
    assert {code: len(c['annotations']) for code, c in loaded.items()} == source_annotation_counts()
    axiom_lists = sum(len(a.get('axioms', [])) for c in loaded.values() for a in c['annotations'])
    concept_axioms = len(re.findall(rf'<owl:annotatedSource rdf:resource="{NS}C\d+"/>', FIXTURE_TEXT))
    assert axiom_lists == concept_axioms
    for concept in loaded.values():
        for annotation in concept['annotations']:
            assert set(annotation) in ({'code', 'type', 'value'}, {'code', 'type', 'value', 'axioms'})
            assert annotation.get('axioms', [[]]) != []
            assert None not in annotation.values()


# --- release.json and manifest.json --------------------------------------------------------------------------------


def test_release_json_states_version_date_properties_and_statuses(tmp_path_factory: pytest.TempPathFactory) -> None:
    """release.json: 26.09d, the date as written, every P-property's label, the six statuses in the file's order."""
    release = json.loads((fixture_state(tmp_path_factory) / 'release.json').read_text(encoding='utf-8'))
    assert set(release) == {'terminology', 'version', 'date', 'annotationProperties', 'conceptStatuses'}
    assert release['terminology'] == 'ncit'
    assert release['version'] == '26.09d'
    assert release['date'] == 'September 28, 2026'
    assert release['conceptStatuses'] == [
        'Concept_Pending_Approval',
        'Deprecated_Concept',
        'Header_Concept',
        'Obsolete_Concept',
        'Provisional_Concept',
        'Retired_Concept',
    ]
    properties = release['annotationProperties']
    assert properties['P90'] == 'FULL_SYN'
    assert properties['P310'] == 'Concept_Status'
    assert properties['P383'] == 'Term Type'
    declared = {
        match[0]: match[1]
        for match in re.findall(
            rf'<owl:AnnotationProperty rdf:about="{NS}(P\d+)">.*?<rdfs:label>(.*?)</rdfs:label>',
            FIXTURE_TEXT,
            re.DOTALL,
        )
    }
    assert len(declared) == 90
    assert {code: label for code, label in properties.items() if re.fullmatch(r'P\d+', code)} == declared


def test_manifest_names_the_source_and_checksums_the_files_as_written(tmp_path_factory: pytest.TempPathFactory) -> None:
    """manifest.json: terminology, version, the source's name, size and SHA-256, and each output file's SHA-256."""
    state = fixture_state(tmp_path_factory)
    manifest = json.loads((state / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest == {
        'terminology': 'ncit',
        'version': '26.09d',
        'source': {'name': FIXTURE.name, 'bytes': FIXTURE.stat().st_size, 'sha256': sha256(FIXTURE)},
        'files': {'concepts.jsonl': sha256(state / 'concepts.jsonl'), 'release.json': sha256(state / 'release.json')},
    }


def test_the_state_holds_exactly_the_three_files(tmp_path_factory: pytest.TempPathFactory) -> None:
    assert sorted(p.name for p in fixture_state(tmp_path_factory).iterdir()) == [
        'concepts.jsonl',
        'manifest.json',
        'release.json',
    ]


def test_building_the_same_source_twice_gives_byte_identical_files(tmp_path: Path) -> None:
    build(FIXTURE, tmp_path / 'one')
    build(FIXTURE, tmp_path / 'two')
    for name in ('concepts.jsonl', 'release.json', 'manifest.json'):
        assert (tmp_path / 'one' / name).read_bytes() == (tmp_path / 'two' / name).read_bytes()


# --- the state directory -------------------------------------------------------------------------------------------


def test_build_creates_the_state_directory_and_accepts_an_empty_one(tmp_path: Path) -> None:
    empty = tmp_path / 'empty'
    empty.mkdir()
    build(FIXTURE, empty)
    build(FIXTURE, tmp_path / 'absent')
    assert (empty / 'manifest.json').is_file()
    assert (tmp_path / 'absent' / 'manifest.json').is_file()


def test_a_published_state_is_never_changed(tmp_path: Path) -> None:
    """Given a built state, when another build targets it, then BuildError and no byte changes; so for a stray file."""
    state = tmp_path / 'state'
    build(FIXTURE, state)
    before = {p.name: p.read_bytes() for p in state.iterdir()}
    with pytest.raises(BuildError):
        build(FIXTURE, state)
    assert {p.name: p.read_bytes() for p in state.iterdir()} == before

    other = tmp_path / 'other'
    other.mkdir()
    _ = (other / 'notes.txt').write_text('mine', encoding='utf-8')
    with pytest.raises(BuildError):
        build(FIXTURE, other)
    assert [p.name for p in other.iterdir()] == ['notes.txt']


# --- synthetic documents: what is accepted -------------------------------------------------------------------------

ACCEPTED_CLASS: Final = f"""    <owl:ObjectProperty rdf:about="{NS}R900">
        <NHC0>R900</NHC0>
        <rdfs:label>R900</rdfs:label>
    </owl:ObjectProperty>
    <rdfs:Datatype rdf:about="{NS}Other-enum"/>
    <owl:Class rdf:about="{NS}C900001">
        <rdfs:subClassOf rdf:resource="{NS}C900009"/>
        <owl:disjointWith rdf:resource="{NS}C900008"/>
        <owl:equivalentClass>
            <owl:Class>
                <owl:intersectionOf rdf:parseType="Collection">
                    <rdf:Description rdf:about="{NS}C900007"/>
                </owl:intersectionOf>
            </owl:Class>
        </owl:equivalentClass>
        <NHC0>C900001</NHC0>
        <A8 rdf:resource="{NS}C900006"/>
        <P108>Synthetic &amp; Concept</P108>
        <P90>Synthetic Synonym</P90>
        <P97 rdf:datatype="{XSD_STRING}">Synthetic definition</P97>
        <P310>Header_Concept</P310>
        <rdfs:comment>Synthetic comment</rdfs:comment>
        <rdfs:label>Synthetic Concept</rdfs:label>
        <owl:deprecated rdf:datatype="{XSD_BOOLEAN}">true</owl:deprecated>
    </owl:Class>
{axiom('C900001', 'P90', 'Synthetic Synonym', '        <P384>NCI</P384>\n        <P383>PT</P383>\n')}"""


def test_synthetic_kinds_the_fixture_lacks_are_built_or_ignored_not_refused(tmp_path: Path) -> None:
    """SYNTHETIC snippet in the release's layout: object property, other datatype, disjointWith, rdfs:comment.

    Given each of them, then the build succeeds, the comment is an annotation, the links are absent, an attribute
    `rdf:datatype` is not part of the value, and axiom qualifiers keep the axiom's order (P384 before P383).
    """
    state = build_text(tmp_path, synthetic(ACCEPTED_CLASS))
    concept = concepts(state)['C900001']
    assert concept['annotations'] == [
        q('P108', 'Preferred_Name', 'Synthetic & Concept'),
        {
            **q('P90', 'FULL_SYN', 'Synthetic Synonym'),
            'axioms': [[q('P384', 'Term Source', 'NCI'), q('P383', 'Term Type', 'PT')]],
        },
        q('P97', 'DEFINITION', 'Synthetic definition'),
        q('P310', 'Concept_Status', 'Header_Concept'),
        q('rdfs:comment', 'comment', 'Synthetic comment'),
        q('rdfs:label', 'label', 'Synthetic Concept'),
        q('owl:deprecated', 'deprecated', 'true'),
    ]
    text = (state / 'concepts.jsonl').read_text(encoding='utf-8')
    for linked in ('C900009', 'C900008', 'C900007', 'C900006'):
        assert linked not in text


def test_a_synthetic_concept_sorts_by_its_number_among_the_fixture_concepts(tmp_path: Path) -> None:
    """SYNTHETIC: C900001, written before the fixture's classes, is listed after C223537, the highest fixture code."""
    text = synthetic(
        ACCEPTED_CLASS + FIXTURE_TEXT[FIXTURE_TEXT.index('    <owl:Class rdf:about=') : -len('</rdf:RDF>\n')]
    )
    codes = concept_codes(build_text(tmp_path, text))
    assert codes[-1] == 'C900001'
    assert len(codes) == 31


# --- synthetic documents: what is refused --------------------------------------------------------------------------

GOOD_CLASS: Final = klass('C900001', '        <P108>Synthetic</P108>\n        <P90>Synthetic Synonym</P90>\n')
VERSION_LINE: Final = '<owl:versionInfo>26.09d</owl:versionInfo>'


def test_the_synthetic_baseline_builds(tmp_path: Path) -> None:
    """The documents the refusal tests alter are themselves valid: each refusal is its one change."""
    assert concept_codes(build_text(tmp_path, synthetic(GOOD_CLASS))) == ['C900001']


def test_a_release_without_a_version_is_refused(tmp_path: Path) -> None:
    assert_refused(tmp_path, synthetic(GOOD_CLASS, prefix=PREFIX.replace(VERSION_LINE, '')), 'versionInfo')


def test_a_status_outside_the_declared_enum_is_refused_by_concept_and_value(tmp_path: Path) -> None:
    text = synthetic(klass('C900001', '        <P310>Bogus_Status</P310>\n'))
    assert_refused(tmp_path, text, 'C900001', 'Bogus_Status')


def test_a_status_without_the_enum_datatype_is_refused(tmp_path: Path) -> None:
    start = PREFIX.index('    <rdfs:Datatype rdf:about=')
    end = PREFIX.rindex('</rdfs:Datatype>') + len('</rdfs:Datatype>\n')
    prefix = PREFIX[:start] + PREFIX[end:]
    assert 'Concept_Status-enum">' not in prefix
    assert_refused(
        tmp_path, synthetic(klass('C900001', '        <P310>Header_Concept</P310>\n'), prefix=prefix), 'C900001'
    )


def test_an_unknown_element_in_a_class_is_refused_by_concept_and_name(tmp_path: Path) -> None:
    text = synthetic(klass('C900001', '        <owl:unknownKind>x</owl:unknownKind>\n'))
    assert_refused(tmp_path, text, 'C900001', 'unknownKind')


def test_an_unknown_element_in_an_axiom_is_refused_by_concept_and_name(tmp_path: Path) -> None:
    text = synthetic(
        GOOD_CLASS + axiom('C900001', 'P90', 'Synthetic Synonym', '        <owl:unknownKind>x</owl:unknownKind>\n')
    )
    assert_refused(tmp_path, text, 'C900001', 'unknownKind')


@pytest.mark.parametrize(
    ('child', 'fragments'),
    [
        ('<P108 xml:lang="en">Synthetic</P108>', ('C900001', 'P108', 'lang')),
        (f'<P108 rdf:resource="{NS}C900002"/>', ('C900001', 'P108', 'resource')),
        (f'<rdfs:label rdf:datatype="{XSD_STRING}">Synthetic</rdfs:label>', ('C900001', 'label', 'datatype')),
        (f'<rdfs:subClassOf rdf:datatype="{XSD_STRING}"/>', ('C900001', 'subClassOf', 'datatype')),
    ],
    ids=['xml:lang on a P-element', 'resource on a P-element', 'datatype on rdfs:label', 'datatype on a link'],
)
def test_an_unexpected_attribute_on_a_class_child_is_refused(
    tmp_path: Path, child: str, fragments: Sequence[str]
) -> None:
    assert_refused(tmp_path, synthetic(klass('C900001', f'        {child}\n')), *fragments)


def test_an_unexpected_attribute_on_an_axiom_child_is_refused(tmp_path: Path) -> None:
    text = synthetic(
        GOOD_CLASS + axiom('C900001', 'P90', 'Synthetic Synonym', '        <P383 xml:lang="en">PT</P383>\n')
    )
    assert_refused(tmp_path, text, 'C900001', 'P383', 'lang')


def test_an_unknown_top_level_element_is_refused(tmp_path: Path) -> None:
    text = synthetic(GOOD_CLASS + f'    <owl:NamedIndividual rdf:about="{NS}X900"/>\n')
    assert_refused(tmp_path, text, 'NamedIndividual')


def test_a_concept_given_as_a_top_level_description_is_refused_by_code(tmp_path: Path) -> None:
    """SYNTHETIC copy of the release's one case (C210483): refused in milestone 0.2, never dropped silently."""
    description = (
        f'    <rdf:Description rdf:about="{NS}C900002">\n        <P108>Described</P108>\n    </rdf:Description>\n'
    )
    assert_refused(tmp_path, synthetic(GOOD_CLASS + description), 'C900002')


@pytest.mark.parametrize(
    ('prop', 'target'),
    [('P90', 'Not Asserted'), ('P97', 'Synthetic Synonym')],
    ids=['target the class lacks', 'property the class does not assert for that target'],
)
def test_an_axiom_the_class_does_not_assert_is_refused(tmp_path: Path, prop: str, target: str) -> None:
    text = synthetic(GOOD_CLASS + axiom('C900001', prop, target, '        <P383>PT</P383>\n'))
    assert_refused(tmp_path, text, 'C900001', target)


# --- review findings on PR #12: content the builder must not drop or rename silently (synthetic documents) -------


def test_an_axiom_before_its_class_is_kept(tmp_path: Path) -> None:
    """SYNTHETIC: the OWL API writes axioms after their class; an axiom written first still belongs to it."""
    early = axiom('C900001', 'P90', 'Synthetic Synonym', '        <P384>NCI</P384>\n')

    state = build_text(tmp_path, synthetic(early + GOOD_CLASS))

    synonym = next(e for e in entries(concepts(state)['C900001'], 'P90') if e['value'] == 'Synthetic Synonym')
    assert synonym['axioms'] == [[q('P384', 'Term Source', 'NCI')]]


def test_an_axiom_on_a_concept_the_release_never_defines_is_refused(tmp_path: Path) -> None:
    """SYNTHETIC: an axiom whose source is a concept code with no class is content without a home."""
    orphan = axiom('C900009', 'P90', 'Nowhere', '        <P384>NCI</P384>\n')
    assert_refused(tmp_path, synthetic(GOOD_CLASS + orphan), 'C900009')


@pytest.mark.parametrize(
    'body',
    [
        klass('C900001', '        <P90>Alpha<rdf:Description><P384>hidden</P384></rdf:Description></P90>\n'),
        klass('C900001', '        <rdfs:label>Alpha<P384>hidden</P384></rdfs:label>\n'),
        klass('C900001', '        <P90>Alpha</P90>\n')
        + axiom('C900001', 'P90', 'Alpha', '        <P384>NCI<P383>hidden</P383></P384>\n'),
        klass('C900001', '        <P90>Alpha</P90>\n')
        + axiom('C900001', 'P90', 'Alpha<P383>hidden</P383>', '        <P384>NCI</P384>\n'),
    ],
    ids=['in-a-P-element', 'in-a-named-element', 'in-a-qualifier', 'in-an-annotated-target'],
)
def test_an_element_nested_in_a_value_is_refused(tmp_path: Path, body: str) -> None:
    """SYNTHETIC: a served value, a qualifier or an annotated target holds text only; nested content is refused."""
    assert_refused(tmp_path, synthetic(body), 'C900001', 'nested')


def test_two_classes_with_one_code_are_refused(tmp_path: Path) -> None:
    """SYNTHETIC: a second class for the same code would replace the first."""
    second = klass('C900001', '        <P108>Other</P108>\n')
    assert_refused(tmp_path, synthetic(GOOD_CLASS + second), 'C900001', 'twice')


def test_a_class_whose_code_disagrees_with_its_iri_is_refused(tmp_path: Path) -> None:
    """SYNTHETIC: NHC0 and rdf:about must name the same concept; neither wins silently."""
    text = synthetic(GOOD_CLASS.replace('<NHC0>C900001</NHC0>', '<NHC0>C900002</NHC0>'))
    assert_refused(tmp_path, text, 'C900001', 'C900002')


def test_a_class_without_a_code_is_refused(tmp_path: Path) -> None:
    """SYNTHETIC: a class with no NHC0 has no code of its own to be served under."""
    assert_refused(tmp_path, synthetic(GOOD_CLASS.replace('        <NHC0>C900001</NHC0>\n', '')), 'C900001', 'NHC0')


def test_a_class_whose_code_is_not_a_concept_code_is_refused(tmp_path: Path) -> None:
    """SYNTHETIC: codes are C followed by digits; anything else is a refusal, not a crash."""
    text = synthetic(klass('X900001', '        <P108>Odd</P108>\n'))
    assert_refused(tmp_path, text, 'X900001')
