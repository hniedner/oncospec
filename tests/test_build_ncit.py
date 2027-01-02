# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `oncospec.ncit.build`: an NCIt OWL release file in, a content state out.

Most tests build the committed fixture `tests/fixtures/ncit/ncit-26.09d-fixture.owl`, cut verbatim from NCIt 26.09d.
Every expected value below was read from that file, never taken from the builder's output. The fixture does not hold
every element kind the release has (object properties, other datatypes, `owl:disjointWith`, `rdfs:comment` in a class,
a concept given as a top-level `rdf:Description`, unknown elements and attributes), so the refusal and the
"still works" tests build documents from the `synthetic*` helpers: the fixture's own prolog, ontology, annotation
properties and `Concept_Status-enum` datatype plus one snippet in the release's layout.
"""

import hashlib
import json
from pathlib import Path
import re
import resource
import signal
import tempfile
import tracemalloc
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from xml.etree import ElementTree

import pytest

from oncospec.ncit import build
from oncospec.states import BuildError
from tests.ncit_support import defining
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import role
from tests.store_support import HISTORY
from tests.store_support import STATE_FILES

if TYPE_CHECKING:
    from collections.abc import Sequence

NS: Final = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
OWL: Final = '{http://www.w3.org/2002/07/owl#}'
RDFS: Final = '{http://www.w3.org/2000/01/rdf-schema#}'
RDF: Final = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
RDF_ABOUT: Final = f'{RDF}about'
RDF_RESOURCE: Final = f'{RDF}resource'
HERE: Final = Path(__file__).parent
FIXTURE: Final = HERE / 'fixtures' / 'ncit' / 'ncit-26.09d-fixture.owl'
FIXTURE_CODES: Final = HERE / 'fixtures' / 'ncit' / 'fixture-codes.txt'
FIXTURE_TEXT: Final = FIXTURE.read_text(encoding='utf-8')
XSD_STRING: Final = 'http://www.w3.org/2001/XMLSchema#string'
XSD_BOOLEAN: Final = 'http://www.w3.org/2001/XMLSchema#boolean'

# Everything in the fixture before its first concept: prolog, ontology, annotation properties and their axioms, the
# non-concept descriptions and the `Concept_Status-enum` datatype. Synthetic documents start from it.
# The roles of the class expressions below, which the release does not declare.
PREFIX: Final = FIXTURE_TEXT[: FIXTURE_TEXT.index('    <owl:Class rdf:about=')] + ''.join(map(role, ('R1', 'R2', 'R3')))

type Entry = dict[str, Any]


# --- helpers -------------------------------------------------------------------------------------------------------


@pytest.fixture
def fixture_state(tmp_path: Path) -> Path:
    """The fixture, built for each test that reads it.

    Not session-scoped: mutmut credits a function to the tests during which it runs, so a state built once would be
    credited to its first reader only, and a mutant that only a later reader catches would be reported as surviving.
    """
    state = tmp_path / 'state'
    build(FIXTURE, state, history=HISTORY)
    return state


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def concepts(state: Path) -> dict[str, dict[str, Any]]:
    lines = (state / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()
    return {obj['code']: obj for obj in map(json.loads, lines)}


def concept_codes(state: Path) -> list[str]:
    lines = (state / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()
    return [json.loads(line)['code'] for line in lines]


def jsonl(state: Path, name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (state / name).read_text(encoding='utf-8').splitlines()]


def intersection(member: int) -> dict[str, Any]:
    """One step of a role's `nesting`: the item at position `member` of an `owl:intersectionOf` holds the role."""
    return {'operator': 'intersectionOf', 'member': member}


def union(member: int) -> dict[str, Any]:
    return {'operator': 'unionOf', 'member': member}


def entries(concept: dict[str, Any], code: str) -> list[Entry]:
    return [entry for entry in concept['annotations'] if entry['code'] == code]


def q(code: str, type_: str, value: str) -> Entry:
    return {'code': code, 'type': type_, 'value': value}


def synthetic(body: str, *, prefix: str = PREFIX) -> str:
    """A synthetic document: `prefix` (the fixture's own head), then `body`."""
    return f'{prefix}{body}</rdf:RDF>\n'


def synthetic_class(code: str, children: str, *, opening: str | None = None) -> str:
    """A synthetic top-level class in the release's layout; `children` are whole lines, NHC0 comes last."""
    opening = f'<owl:Class rdf:about="{NS}{code}">' if opening is None else opening
    return f'    {opening}\n{children}        <NHC0>{code}</NHC0>\n    </owl:Class>\n'


def synthetic_axiom(source: str, prop: str, target: str, qualifiers: str, *, resource: str | None = None) -> str:
    """A synthetic top-level axiom; `resource` replaces the IRI built from `source`."""
    iri = f'{NS}{source}' if resource is None else resource
    return (
        '    <owl:Axiom>\n'
        f'        <owl:annotatedSource rdf:resource="{iri}"/>\n'
        f'        <owl:annotatedProperty rdf:resource="{NS}{prop}"/>\n'
        f'        <owl:annotatedTarget>{target}</owl:annotatedTarget>\n'
        f'{qualifiers}    </owl:Axiom>\n'
    )


def write_source(tmp_path: Path, text: str, name: str = 'source.owl') -> Path:
    source = tmp_path / name
    _ = source.write_bytes(text.encode('utf-8'))
    return source


def build_text(tmp_path: Path, text: str, name: str = 'source.owl') -> Path:
    state = tmp_path / 'state'
    build(write_source(tmp_path, text, name), state, history=None)
    return state


def assert_nothing_usable_left(tmp_path: Path) -> None:
    """After a build that did not succeed: the state directory is absent or empty and nothing else was left beside
    the source (no temporary sibling directory)."""
    state = tmp_path / 'state'
    assert not state.exists() or not any(state.iterdir())
    assert {p.name for p in tmp_path.iterdir()} <= {'source.owl', 'state'}


def assert_refused(tmp_path: Path, text: str, *fragments: str) -> None:
    source = write_source(tmp_path, text)
    with pytest.raises(BuildError) as refusal:
        build(source, tmp_path / 'state', history=None)
    for fragment in fragments:
        assert fragment in str(refusal.value)
    assert_nothing_usable_left(tmp_path)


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
        counts[code] = sum(1 for c in cls if c.tag in wanted or re.fullmatch(rf'{{{NS}}}(P\d+|NHC0)', c.tag))
    return counts


# --- the fixture build ---------------------------------------------------------------------------------------------


def test_state_holds_one_concept_per_top_level_class_in_numeric_code_order(fixture_state: Path) -> None:
    """Given the fixture, then concepts.jsonl lists the codes of fixture-codes.txt by the number in the code.

    The file lists C118464 first and the nested `owl:Class` blocks inside `owl:equivalentClass` are not concepts.
    The order is by the number, not as text: C2991 comes before C12578.
    """
    listed = FIXTURE_CODES.read_text(encoding='utf-8').split()
    codes = concept_codes(fixture_state)
    assert codes == sorted(listed, key=lambda code: (len(code), code))
    assert len(codes) == len(listed)
    assert codes.index('C2991') < codes.index('C12578')


def test_a_concept_lists_its_annotations_in_the_files_order(fixture_state: Path) -> None:
    """C9292: NHC0, every P-element, rdfs:label and hasDbXref, as the file has them, each typed by the label its
    property is declared with (`code`, `xRef`; rdfs:label has no declaration and keeps its local name).

    The file sorts P-elements as text (P366 before P90), so this is not code order. rdfs:subClassOf-like links
    (`owl:equivalentClass`, A8) are not annotations.
    """
    concept = concepts(fixture_state)['C9292']
    shape = [(a['code'], a['type'], a['value'][:14]) for a in concept['annotations']]
    assert shape == [
        ('NHC0', 'code', 'C9292'),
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
        ('oboInOwl:hasDbXref', 'xRef', 'IMDRF:E1804'),
        ('rdfs:label', 'label', 'Solid Neoplasm'),
    ]


def test_a_synonym_carries_one_qualifier_list_per_axiom(fixture_state: Path) -> None:
    """C9292's FULL_SYN values: 'Solid Neoplasm' is given by CPTAC and by NCI, so it is one entry with two lists."""
    synonyms = entries(concepts(fixture_state)['C9292'], 'P90')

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


def test_definitions_carry_their_qualifiers_and_keep_the_sources_text(fixture_state: Path) -> None:
    """C9292's P97 and its two P325 definitions, with the double spaces and the axiom qualifiers as written."""
    concept = concepts(fixture_state)['C9292']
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


def test_a_retired_concept_has_its_status_and_deprecation(fixture_state: Path) -> None:
    """C13111 (Retired_Concept): P310 with its type, `owl:deprecated` as written, both P98 notes in order."""
    concept = concepts(fixture_state)['C13111']
    assert entries(concept, 'P310') == [q('P310', 'Concept_Status', 'Retired_Concept')]
    assert entries(concept, 'owl:deprecated') == [
        {**q('owl:deprecated', 'deprecated', 'true'), 'datatype': XSD_BOOLEAN}
    ]
    assert [a['value'] for a in entries(concept, 'P98')] == [
        'not used in Protege',
        'preretire_annotation|not used in Protege',
    ]
    assert entries(concept, 'P90')[0]['value'] == 'Deleted Anatomy Concepts'


def source_parents(cls: ElementTree.Element) -> list[tuple[str, bool]]:
    """The parents of one class in the XML: `subClassOf` resources (not defining) and the named classes directly in
    the intersection of an `equivalentClass` (defining)."""
    found: list[tuple[str, bool]] = []
    for child in cls:
        if child.tag == f'{RDFS}subClassOf' and RDF_RESOURCE in child.attrib:
            found.append((child.get(RDF_RESOURCE, '').removeprefix(NS), False))
        for intersection in child.iter(f'{OWL}intersectionOf') if child.tag == f'{OWL}equivalentClass' else ():
            found += [(m.get(RDF_ABOUT, '').removeprefix(NS), True) for m in intersection.findall(f'{RDF}Description')]
    return found


def source_associations(cls: ElementTree.Element) -> list[tuple[str, str]]:
    """The (A-code, target) of each A-element of one class in the XML that names a resource."""
    a_code = re.compile(rf'{{{re.escape(NS)}}}(A\d+)')
    return [
        (a_code.fullmatch(child.tag)[1], child.get(RDF_RESOURCE, '').removeprefix(NS))  # pyright: ignore[reportOptionalSubscript]
        for child in cls
        if a_code.fullmatch(child.tag) and RDF_RESOURCE in child.attrib
    ]


def source_classes() -> list[tuple[str, ElementTree.Element]]:
    """The fixture's top-level classes by code number, read from the XML."""
    classes = ElementTree.parse(FIXTURE).getroot().findall(f'{OWL}Class')  # noqa: S314
    pairs = [(cls.get(RDF_ABOUT, '').removeprefix(NS), cls) for cls in classes]
    return sorted(pairs, key=lambda pair: int(pair[0][1:]))


def test_the_fixtures_parents_are_its_subclass_links_and_the_named_classes_of_its_definitions(
    fixture_state: Path,
) -> None:
    """C118464's `subClassOf` names C90259 (not defining); C9292's definition names C7062 (defining). Over the whole
    fixture the lines are the distinct edges of an independent reading of the XML, by code number, then file order."""
    lines = jsonl(fixture_state, 'parents.jsonl')

    assert {'code': 'C118464', 'parent': 'C90259', 'defining': False} in lines
    assert {'code': 'C9292', 'parent': 'C7062', 'defining': True} in lines
    expected = [
        (code, parent, defining)
        for code, cls in source_classes()
        for parent, defining in dict.fromkeys(source_parents(cls))
    ]
    assert [(line['code'], line['parent'], line['defining']) for line in lines] == expected
    assert all(set(line) == {'code', 'parent', 'defining'} for line in lines)


def test_the_fixtures_roles_are_its_restrictions_with_their_place_in_the_class(fixture_state: Path) -> None:
    """C9292's definition is an intersection of C7062 and six restrictions, so the six are members 1 to 6 of the
    first intersection of its first expression (`expression` 0); the file has no other restriction in the fixture
    than those that the independent count finds."""
    roles = jsonl(fixture_state, 'roles.jsonl')

    assert [role for role in roles if role['code'] == 'C9292'] == [
        {
            'code': 'C9292',
            'role': role,
            'target': target,
            'in': 'equivalentClass',
            'expression': 0,
            'nesting': [intersection(k)],
        }
        for k, (role, target) in enumerate(
            [
                ('R108', 'C190106'),
                ('R108', 'C36182'),
                ('R112', 'C12555'),
                ('R112', 'C12578'),
                ('R137', 'C41168'),
                ('R138', 'C32725'),
            ],
            start=1,
        )
    ]
    assert len(roles) == sum(len(list(cls.iter(f'{OWL}Restriction'))) for _, cls in source_classes())


def test_the_fixtures_associations_are_its_a_links_in_the_files_order(fixture_state: Path) -> None:
    """C9292 has A8 links to C102905, C103095 and C116977 first; over the whole fixture the lines are the independent
    reading of the XML (one per A-element that names a concept)."""
    lines = jsonl(fixture_state, 'associations.jsonl')

    assert [line['target'] for line in lines if line['code'] == 'C9292'][:3] == ['C102905', 'C103095', 'C116977']
    expected = [(code, a, target) for code, cls in source_classes() for a, target in source_associations(cls)]
    assert [(line['code'], line['association'], line['target']) for line in lines] == expected
    assert all(set(line) == {'code', 'association', 'target'} for line in lines)


def test_every_annotation_and_every_concept_axiom_of_the_source_is_in_the_state(fixture_state: Path) -> None:
    """Nothing is dropped: per concept the entry count equals the source's element count; axiom lists equal the axioms.

    The source side is counted from the XML and from the `annotatedSource` lines, not by the builder's logic.
    Entry shape is the contract: code, type and value, plus a `datatype` and a non-empty `axioms` where there are
    any; no nulls and no default key.
    """
    loaded = concepts(fixture_state)
    assert {code: len(c['annotations']) for code, c in loaded.items()} == source_annotation_counts()
    axiom_lists = sum(len(a.get('axioms', [])) for c in loaded.values() for a in c['annotations'])
    concept_axioms = len(re.findall(rf'<owl:annotatedSource rdf:resource="{NS}C\d+"/>', FIXTURE_TEXT))
    assert axiom_lists == concept_axioms
    for concept in loaded.values():
        for annotation in concept['annotations']:
            assert {'code', 'type', 'value'} <= set(annotation) <= {'code', 'type', 'value', 'datatype', 'axioms'}
            assert annotation.get('axioms', [[]]) != []
            assert None not in annotation.values()


# --- release.json and manifest.json --------------------------------------------------------------------------------


def test_release_json_states_version_date_properties_and_statuses(fixture_state: Path) -> None:
    """release.json: 26.09d, the date as written, every P-property's label and the six statuses."""
    release = json.loads((fixture_state / 'release.json').read_text(encoding='utf-8'))
    assert set(release) == {
        'terminology',
        'version',
        'date',
        'annotationProperties',
        'conceptStatuses',
        'undeclaredSubjects',
        'semanticTypes',
        'semanticTypesOutsideEnum',
        'semanticTypesUnlisted',
        'history',
    }
    assert release['undeclaredSubjects'] == []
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


def test_release_json_holds_the_non_p_annotation_properties_of_the_source(fixture_state: Path) -> None:
    """The 56 labelled annotation properties that are not P-codes (the A-links, NHC0, xRef, ...) are all declared.

    Counted from the fixture's XML: 61 are not P-codes and five of those (dc:date, protege:readOnly, ...) have no
    label, so are not listed. The ones outside the NCIt namespace keep their whole IRI as key.
    """
    expected: dict[str, str] = {}
    for declaration in ElementTree.parse(FIXTURE).getroot().findall(f'{OWL}AnnotationProperty'):  # noqa: S314
        key = declaration.get(RDF_ABOUT, '').removeprefix(NS)
        label = declaration.findtext(f'{RDFS}label')
        if label is not None and not re.fullmatch(r'P\d+', key):
            expected[key] = label
    release = json.loads((fixture_state / 'release.json').read_text(encoding='utf-8'))
    assert len(expected) == 56
    assert {k: v for k, v in release['annotationProperties'].items() if not re.fullmatch(r'P\d+', k)} == expected


def test_a_source_without_dc_date_gets_no_date(tmp_path: Path) -> None:
    """The release states no date: release.json states none either (absent or null), never a default or ''."""
    text = synthetic(GOOD_CLASS, prefix=re.sub(r'\s*<dc:date>.*?</dc:date>', '', PREFIX))
    assert 'dc:date>' not in text.split('<owl:Ontology')[1].split('</owl:Ontology>')[0]
    state = build_text(tmp_path, text)
    assert json.loads((state / 'release.json').read_text(encoding='utf-8')).get('date') is None


def test_the_concept_statuses_keep_the_order_the_release_declares(tmp_path: Path) -> None:
    """Given an enum written in a non-alphabetical order, then release.json lists the statuses in that order."""
    swap = {'Concept_Pending_Approval': 'Retired_Concept', 'Retired_Concept': 'Concept_Pending_Approval'}
    prefix = re.sub(r'<rdf:first>(\w+)</rdf:first>', lambda m: f'<rdf:first>{swap.get(m[1], m[1])}</rdf:first>', PREFIX)
    state = build_text(tmp_path, synthetic(GOOD_CLASS, prefix=prefix))
    statuses = json.loads((state / 'release.json').read_text(encoding='utf-8'))['conceptStatuses']
    assert statuses == [
        'Retired_Concept',
        'Deprecated_Concept',
        'Header_Concept',
        'Obsolete_Concept',
        'Provisional_Concept',
        'Concept_Pending_Approval',
    ]


def test_manifest_names_the_source_and_checksums_the_files_as_written(fixture_state: Path) -> None:
    """manifest.json: its format (4, which the loader checks), terminology, version, the source's and the history
    file's name, size and SHA-256 (and its member), and each output file's SHA-256."""
    state = fixture_state
    manifest = json.loads((state / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['format'] == 4
    assert manifest == {
        'format': 4,
        'terminology': 'ncit',
        'version': '26.09d',
        'source': {'name': FIXTURE.name, 'bytes': FIXTURE.stat().st_size, 'sha256': sha256(FIXTURE)},
        'history': {
            'name': HISTORY.name,
            'bytes': HISTORY.stat().st_size,
            'sha256': sha256(HISTORY),
            'member': 'subset_cumulative_history_26.09d.txt',
        },
        'files': {name: sha256(state / name) for name in STATE_FILES if name != 'manifest.json'},
    }


GOLDEN_C165258: Final = (
    '{"code":"C165258","annotations":[{"code":"NHC0","type":"code","value":"C165258"},'
    '{"code":"P106","type":"Semantic_Type","value":"Intellectual Product"},'
    '{"code":"P107","type":"Display_Name","value":"Cellosaurus Disease Terminology"},'
    '{"code":"P108","type":"Preferred_Name","value":"Cellosaurus Disease Terminology"},'
    '{"code":"P208","type":"NCI_META_CUI","value":"CL978558"},'
    '{"code":"P322","type":"Contributing_Source","value":"Cellosaurus"},'
    '{"code":"P372","type":"Publish_Value_Set","value":"Yes"},'
    '{"code":"P376","type":"Term_Browser_Value_Set_Description","value":"<p>The Cellosaurus Disease Termi'
    'nology is a set of terms used to annotate cell lines originating from a diseased patient or animal. '
    'For inherited diseases, the relevant terms are only applied to cell lines originating from individua'
    'ls suffering or at risk for a disease and not for individuals that are carriers for such disease. Fo'
    'r cancers, the relevant terms are only applied to cell lines established from a cancerous tissue. </'
    'p<p>The<a href=\\"https://www.cellosaurus.org\\"> Cellosaurus</a> is developed by <a href=\\"https://ww'
    'w.sib.swiss/amos-bairoch-lydie-lane-group\\"> Dr. Amos Bairoch</a> of the CALIPHO group at the <a hre'
    'f=\u201dhttps://www.sib.swiss\u201d>Swiss Institute of Bioinformatics.</a></p>"},'
    '{"code":"P90","type":"FULL_SYN","value":"Cellosaurus Disease Terminology","axioms":[[{"code":"P383",'
    '"type":"Term Type","value":"PT"},{"code":"P384","type":"Term Source","value":"NCI"}]]},'
    '{"code":"P97","type":"DEFINITION","value":"The Cellosaurus Disease Terminology is a set of terms use'
    'd to annotate cell lines originating from a diseased patient or animal. For inherited diseases, the '
    'relevant terms are only applied to cell lines originating from individuals suffering or at risk for '
    'a disease and not for individuals that are carriers for such disease. For cancers, the relevant term'
    's are only applied to cell lines established from a cancerous tissue. The Cellosaurus is developed b'
    'y Dr. Amos Bairoch of the CALIPHO group at the Swiss Institute of Bioinformatics.","axioms":[[{"code'
    '":"P378","type":"Definition Source","value":"NCI"}]]},'
    '{"code":"rdfs:label","type":"label","value":"Cellosaurus Disease Terminology"}]}\n'
)


def test_a_concept_line_is_written_in_exactly_these_bytes(fixture_state: Path) -> None:
    """Contract: concepts.jsonl is read by byte (its checksum, the loader's line numbers, content comparison), so one
    line is pinned whole: C165258, which has a non-ASCII value (the typographic quotes in P376, as UTF-8 and not as an
    escape), values with a JSON escape (the straight quotes) and two axioms. Compact separators, key order
    (code, type, value, axioms) and the line ending are part of it. Checked by hand against the fixture's OWL:
    its P376 (entities decoded), P90 and P97 with their P383/P384 and P378 qualifiers."""
    lines = (fixture_state / 'concepts.jsonl').read_bytes().splitlines(keepends=True)

    assert [line for line in lines if line.startswith(b'{"code":"C165258"')] == [GOLDEN_C165258.encode('utf-8')]


def test_building_the_same_source_twice_gives_byte_identical_files(tmp_path: Path) -> None:
    build(FIXTURE, tmp_path / 'one', history=HISTORY)
    build(FIXTURE, tmp_path / 'two', history=HISTORY)
    assert sorted(p.name for p in (tmp_path / 'one').iterdir()) == STATE_FILES
    for name in STATE_FILES:
        assert (tmp_path / 'one' / name).read_bytes() == (tmp_path / 'two' / name).read_bytes()


# --- the state directory -------------------------------------------------------------------------------------------


def test_build_creates_the_state_directory_and_accepts_an_empty_one(tmp_path: Path) -> None:
    """Given an empty directory, or a path whose parents do not exist yet, then the state is built there."""
    empty = tmp_path / 'empty'
    empty.mkdir()
    build(FIXTURE, empty, history=HISTORY)
    build(FIXTURE, tmp_path / 'absent' / 'states' / 'ncit', history=HISTORY)
    assert (empty / 'manifest.json').is_file()
    assert (tmp_path / 'absent' / 'states' / 'ncit' / 'manifest.json').is_file()


def test_the_state_is_written_beside_its_target_not_in_the_system_temporary_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a system temporary directory that cannot be written there (a tmpfs `/tmp` is another filesystem, from
    which a rename into place fails), when a state is built, then it is built: its files are written in a sibling of
    the target and renamed into place."""
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path / 'no-such-temporary-directory'))

    build(FIXTURE, tmp_path / 'state', history=HISTORY)

    assert sorted(p.name for p in (tmp_path / 'state').iterdir()) == STATE_FILES


def test_a_published_state_is_never_changed(tmp_path: Path) -> None:
    """Given a built state, when another build targets it, then BuildError and no byte changes; so for a stray file."""
    state = tmp_path / 'state'
    build(FIXTURE, state, history=HISTORY)
    before = {p.name: p.read_bytes() for p in state.iterdir()}
    with pytest.raises(BuildError, match='not empty'):
        build(FIXTURE, state, history=HISTORY)
    assert {p.name: p.read_bytes() for p in state.iterdir()} == before

    other = tmp_path / 'other'
    other.mkdir()
    _ = (other / 'notes.txt').write_text('mine', encoding='utf-8')
    with pytest.raises(BuildError):
        build(FIXTURE, other, history=HISTORY)
    assert [p.name for p in other.iterdir()] == ['notes.txt']


# --- synthetic documents: what is accepted -------------------------------------------------------------------------

OBJECT_PROPERTY: Final = f"""    <owl:ObjectProperty rdf:about="{NS}R900">
        <NHC0>R900</NHC0>
        <rdfs:label>R900</rdfs:label>
    </owl:ObjectProperty>
"""
ACCEPTED_CLASS: Final = f"""{OBJECT_PROPERTY}    <rdfs:Datatype rdf:about="{NS}Other-enum"/>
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
{synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', '        <P384>NCI</P384>\n        <P383>PT</P383>\n')}"""


def test_kinds_the_fixture_lacks_are_built_or_ignored_not_refused(tmp_path: Path) -> None:
    """Given an object property, another datatype, disjointWith and rdfs:comment, then the build succeeds.

    The comment is an annotation, the links are absent, an `rdf:datatype` is recorded beside the value and not in
    it, and axiom qualifiers keep the axiom's order (P384 before P383).
    """
    state = build_text(tmp_path, synthetic(ACCEPTED_CLASS))
    concept = concepts(state)['C900001']
    assert concept['annotations'] == [
        q('NHC0', 'code', 'C900001'),
        q('P108', 'Preferred_Name', 'Synthetic & Concept'),
        {
            **q('P90', 'FULL_SYN', 'Synthetic Synonym'),
            'axioms': [[q('P384', 'Term Source', 'NCI'), q('P383', 'Term Type', 'PT')]],
        },
        {**q('P97', 'DEFINITION', 'Synthetic definition'), 'datatype': XSD_STRING},
        q('P310', 'Concept_Status', 'Header_Concept'),
        q('rdfs:comment', 'comment', 'Synthetic comment'),
        q('rdfs:label', 'label', 'Synthetic Concept'),
        {**q('owl:deprecated', 'deprecated', 'true'), 'datatype': XSD_BOOLEAN},
    ]


def test_a_datatype_is_recorded_as_written_on_a_value_and_on_a_qualifier(tmp_path: Path) -> None:
    """Given `rdf:datatype` on a P-element and on an axiom qualifier, then the entry or qualifier has `datatype`.

    The value is the whole IRI as written (an IRI no vocabulary knows, so shortening or a lookup would show), and
    an element without the attribute gets no `datatype` key at all.
    """
    custom = 'http://example.org/datatypes#code'
    children = f'        <P97 rdf:datatype="{custom}">Typed</P97>\n        <P90>Alpha</P90>\n'
    qualifiers = f'        <P383 rdf:datatype="{custom}">PT</P383>\n        <P384>NCI</P384>\n'
    text = synthetic(synthetic_class('C900001', children) + synthetic_axiom('C900001', 'P90', 'Alpha', qualifiers))

    annotations = concepts(build_text(tmp_path, text))['C900001']['annotations']

    assert annotations == [
        {**q('P97', 'DEFINITION', 'Typed'), 'datatype': custom},
        {
            **q('P90', 'FULL_SYN', 'Alpha'),
            'axioms': [[{**q('P383', 'Term Type', 'PT'), 'datatype': custom}, q('P384', 'Term Source', 'NCI')]],
        },
        q('NHC0', 'code', 'C900001'),
    ]


# --- non-ASCII text, line endings, size and the files written -------------------------------------------------------


def test_non_ascii_text_is_written_as_utf_8_and_the_manifest_counts_bytes(tmp_path: Path) -> None:
    """Given non-ASCII in a value, the date and the source's file name, then every file holds it as UTF-8 text.

    The fixture's only non-ASCII character is a ” in one value of C165258, so this document is synthetic: 'Zuñi' (as
    C44849 has it, ñ is two bytes) and 'Apabhraṃśa' (ṃ is not in Latin-1), in a value, a qualifier, the date and the
    source's file name. It must catch
    `ensure_ascii=True` (escapes in the files), a size counted in characters, and a write in another encoding
    (the checksums are of the bytes on disk).
    """
    children = '        <P90>Zuñi</P90>\n        <P97>Apabhraṃśa</P97>\n'
    qualifiers = '        <P384>Zuñi source</P384>\n'
    text = synthetic(
        synthetic_class('C900001', children) + synthetic_axiom('C900001', 'P90', 'Zuñi', qualifiers),
        prefix=PREFIX.replace('September 28, 2026', 'Septembér 28, 2026'),
    )

    state = build_text(tmp_path, text, name='zuñi.owl')

    values = [a['value'] for a in concepts(state)['C900001']['annotations']]
    assert values == ['Zuñi', 'Apabhraṃśa', 'C900001']
    for name in ('concepts.jsonl', 'release.json', 'manifest.json', 'names.jsonl'):
        data = (state / name).read_bytes()
        assert b'\\u' not in data
        assert data.decode('utf-8')
    assert 'Septembér 28, 2026'.encode() in (state / 'release.json').read_bytes()
    assert 'Zuñi source'.encode() in (state / 'concepts.jsonl').read_bytes()
    assert 'Zuñi'.encode() in (state / 'names.jsonl').read_bytes()
    manifest = json.loads((state / 'manifest.json').read_text(encoding='utf-8'))
    source = tmp_path / 'zuñi.owl'
    assert manifest['source'] == {'name': 'zuñi.owl', 'bytes': len(source.read_bytes()), 'sha256': sha256(source)}
    assert len(source.read_bytes()) > len(source.read_text(encoding='utf-8'))
    assert manifest['files'] == {name: sha256(state / name) for name in STATE_FILES if name != 'manifest.json'}


def test_an_empty_value_is_served_as_the_empty_text_it_is(tmp_path: Path) -> None:
    """Given a value and a qualifier written as empty elements, then each is served as '', never as a default."""
    text = synthetic(
        synthetic_class('C900001', '        <P90/>\n        <P108>Synthetic</P108>\n')
        + synthetic_axiom('C900001', 'P90', '', '        <P384></P384>\n')
    )
    annotations = concepts(build_text(tmp_path, text))['C900001']['annotations']
    assert annotations[0] == {**q('P90', 'FULL_SYN', ''), 'axioms': [[q('P384', 'Term Source', '')]]}


def test_a_class_and_an_axiom_without_whitespace_between_elements_build_alike(tmp_path: Path) -> None:
    """The layout is not part of the content: a class and its axiom on one line each give the same state."""
    laid_out = synthetic(GOOD_CLASS + synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', ONE_QUALIFIER))
    compact = synthetic(
        ''.join(
            [
                f'<owl:Class rdf:about="{NS}C900001"><P108>Synthetic</P108><P90>Synthetic Synonym</P90>',
                '<NHC0>C900001</NHC0></owl:Class>',
                f'<owl:Axiom><owl:annotatedSource rdf:resource="{NS}C900001"/>',
                f'<owl:annotatedProperty rdf:resource="{NS}P90"/>',
                '<owl:annotatedTarget>Synthetic Synonym</owl:annotatedTarget><P383>PT</P383></owl:Axiom>\n',
            ]
        )
    )
    one, two = tmp_path / 'one', tmp_path / 'two'
    one.mkdir()
    two.mkdir()
    assert concepts(build_text(one, laid_out)) == concepts(build_text(two, compact))


def test_the_source_hash_and_size_are_those_of_the_files_bytes(tmp_path: Path) -> None:
    """Given a source with CRLF line endings, then the manifest's size and SHA-256 are of the bytes as they are."""
    source = tmp_path / 'source.owl'
    _ = source.write_bytes(synthetic(GOOD_CLASS).replace('\n', '\r\n').encode('utf-8'))
    state = tmp_path / 'state'

    build(source, state, history=None)

    manifest = json.loads((state / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['source']['bytes'] == source.stat().st_size
    assert manifest['source']['sha256'] == sha256(source)
    assert concept_codes(state) == ['C900001']


def test_a_large_source_is_built_without_being_held_in_memory(tmp_path: Path) -> None:
    """Given a source of over 16 MB, then the Python-side peak while building stays under a quarter of its size.

    The release is 753 MB: hashing or parsing it whole is not an option. The padding is 40,000 small descriptions of
    one non-concept subject, which are read and dropped one at a time, so only code that holds the file (to hash it
    or to parse it whole) reaches the limit. It cannot see memory that C code allocates.
    """
    comment = 'x' * 300
    description = (
        f'    <rdf:Description rdf:about="{NS}padding">\n        <rdfs:comment>{comment}</rdfs:comment>\n'
        '    </rdf:Description>\n'
    )
    source = write_source(tmp_path, synthetic(GOOD_CLASS + description * 40_000))
    size = source.stat().st_size
    tracemalloc.start()
    try:
        build(source, tmp_path / 'state', history=None)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert size > 16 * 1024 * 1024
    assert peak < size // 4


def test_a_write_that_fails_part_way_leaves_no_state(tmp_path: Path) -> None:
    """Given a file-size limit that the first output file exceeds, then the build fails and leaves nothing behind.

    A full disk or a killed process looks the same to the next reader: a directory that may hold a partial file.
    The limit is the operating system's, so it holds for any way of writing; it is lifted again afterwards.
    """
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    previous = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (4096, hard))
    try:
        with pytest.raises((OSError, BuildError)):
            build(FIXTURE, tmp_path / 'state', history=HISTORY)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        _ = signal.signal(signal.SIGXFSZ, previous)
    assert {p.name for p in tmp_path.iterdir()} == set()


def test_a_successful_build_leaves_only_the_state_beside_the_source(tmp_path: Path) -> None:
    """Given a built state, then the directory around it holds the source and the state, no temporary directory."""
    state = build_text(tmp_path, synthetic(GOOD_CLASS))
    assert {p.name for p in tmp_path.iterdir()} == {'source.owl', 'state'}
    assert sorted(p.name for p in state.iterdir()) == STATE_FILES


def test_a_refused_build_leaves_a_given_empty_state_directory_empty(tmp_path: Path) -> None:
    """Given an existing empty state directory and a document that is refused, then it is still there and empty."""
    state = tmp_path / 'state'
    state.mkdir()
    assert_refused(tmp_path, synthetic(synthetic_class('C900001', '        <owl:unknownKind>x</owl:unknownKind>\n')))
    assert state.is_dir()
    assert not any(state.iterdir())


# --- sources and state paths that cannot be used ------------------------------------------------------------------


def synthetic_unusable(tmp_path: Path, kind: str) -> tuple[Path, Path, str]:
    """A synthetic (source, state, fragment of the reason) the build cannot use, for each way that happens."""
    good = synthetic(GOOD_CLASS)
    state = tmp_path / 'state'
    if kind == 'truncated':
        return write_source(tmp_path, good[: -len('</owl:Class>\n</rdf:RDF>\n') - 10]), state, 'source.owl'
    if kind == 'entity declaration':
        prolog, rest = good.split('\n', 1)
        declared = f'{prolog}\n<!DOCTYPE rdf:RDF [<!ENTITY e "x">]>\n{rest}'
        return write_source(tmp_path, declared), state, 'source.owl'
    if kind == 'missing source':
        return tmp_path / 'nowhere.owl', state, 'nowhere.owl'
    _ = state.write_text('mine', encoding='utf-8')
    return write_source(tmp_path, good), state, 'state'


UNUSABLE: Final = ['truncated', 'entity declaration', 'missing source', 'state is a file']


@pytest.mark.parametrize('kind', UNUSABLE)
def test_an_unusable_source_or_state_path_is_a_build_error_naming_it(tmp_path: Path, kind: str) -> None:
    source, state, fragment = synthetic_unusable(tmp_path, kind)

    with pytest.raises(BuildError) as refusal:
        build(source, state, history=None)

    assert fragment in str(refusal.value)


# --- synthetic documents: what is refused --------------------------------------------------------------------------

GOOD_CLASS: Final = synthetic_class('C900001', '        <P108>Synthetic</P108>\n        <P90>Synthetic Synonym</P90>\n')
VERSION_LINE: Final = '<owl:versionInfo>26.09d</owl:versionInfo>'
ONE_QUALIFIER: Final = '        <P383>PT</P383>\n'


@pytest.mark.parametrize(
    'replacement',
    ['', '<owl:versionInfo></owl:versionInfo>', '<owl:versionInfo/>', '<owl:versionInfo> \n </owl:versionInfo>'],
    ids=['absent', 'empty', 'self-closing', 'white space only'],
)
def test_a_release_without_a_version_is_refused(tmp_path: Path, replacement: str) -> None:
    assert_refused(tmp_path, synthetic(GOOD_CLASS, prefix=PREFIX.replace(VERSION_LINE, replacement)), 'versionInfo')


def test_a_document_whose_root_is_not_rdf_rdf_is_refused(tmp_path: Path) -> None:
    text = synthetic(GOOD_CLASS).replace('<rdf:RDF', '<rdf:Bag', 1).replace('</rdf:RDF>', '</rdf:Bag>')
    assert_refused(tmp_path, text, 'Bag')


def test_a_status_outside_the_declared_enum_is_refused_by_concept_and_value(tmp_path: Path) -> None:
    text = synthetic(synthetic_class('C900001', '        <P310>Bogus_Status</P310>\n'))
    assert_refused(tmp_path, text, 'C900001', 'Bogus_Status')


def test_a_status_without_the_enum_datatype_is_refused(tmp_path: Path) -> None:
    start = PREFIX.index('    <rdfs:Datatype rdf:about=')
    end = PREFIX.rindex('</rdfs:Datatype>') + len('</rdfs:Datatype>\n')
    prefix = PREFIX[:start] + PREFIX[end:]
    assert 'Concept_Status-enum">' not in prefix
    text = synthetic(synthetic_class('C900001', '        <P310>Header_Concept</P310>\n'), prefix=prefix)
    assert_refused(tmp_path, text, 'C900001')


def test_an_unknown_element_in_a_class_is_refused_by_concept_and_name(tmp_path: Path) -> None:
    text = synthetic(synthetic_class('C900001', '        <owl:unknownKind>x</owl:unknownKind>\n'))
    assert_refused(tmp_path, text, 'C900001', 'unknownKind')


def test_an_unknown_element_in_an_axiom_is_refused_by_concept_and_name(tmp_path: Path) -> None:
    unknown = '        <owl:unknownKind>x</owl:unknownKind>\n'
    assert_refused(
        tmp_path,
        synthetic(GOOD_CLASS + synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', unknown)),
        'C900001',
        'unknownKind',
    )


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
    assert_refused(tmp_path, synthetic(synthetic_class('C900001', f'        {child}\n')), *fragments)


def test_an_unexpected_attribute_on_an_axiom_child_is_refused(tmp_path: Path) -> None:
    text = synthetic(
        GOOD_CLASS + synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', '        <P383 xml:lang="en">PT</P383>\n')
    )
    assert_refused(tmp_path, text, 'C900001', 'P383', 'lang')


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        (f'{NS}C900001"/>', f'{NS}C900001" xml:lang="en"/>'),
        (f'{NS}C900001"/>', f'{NS}C900001" rdf:datatype="{XSD_STRING}"/>'),
        (f'{NS}P90"/>', f'{NS}P90" rdf:datatype="{XSD_STRING}"/>'),
        ('<owl:annotatedTarget>', '<owl:annotatedTarget xml:lang="en">'),
        ('<owl:annotatedTarget>', f'<owl:annotatedTarget rdf:resource="{NS}C900002">'),
    ],
    ids=[
        'lang on annotatedSource',
        'datatype on annotatedSource',
        'datatype on annotatedProperty',
        'lang on annotatedTarget',
        'resource on target',
    ],
)
def test_an_unexpected_attribute_on_an_annotated_part_is_refused(tmp_path: Path, old: str, new: str) -> None:
    axiom = synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', ONE_QUALIFIER)
    assert old in axiom
    assert_refused(tmp_path, synthetic(GOOD_CLASS + axiom.replace(old, new, 1)), 'C900001')


@pytest.mark.parametrize('where', ['class', 'axiom'])
def test_a_property_without_a_declaration_is_refused_by_concept_and_code(tmp_path: Path, where: str) -> None:
    """P999 is declared nowhere: its type would have to be invented, so the build stops."""
    if where == 'class':
        text = synthetic(synthetic_class('C900001', '        <P999>x</P999>\n'))
    else:
        text = synthetic(
            GOOD_CLASS + synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', '        <P999>x</P999>\n')
        )
    assert_refused(tmp_path, text, 'C900001', 'P999')


def test_an_unknown_top_level_element_is_refused(tmp_path: Path) -> None:
    text = synthetic(GOOD_CLASS + f'    <owl:NamedIndividual rdf:about="{NS}X900"/>\n')
    assert_refused(tmp_path, text, 'NamedIndividual')


def test_a_described_subject_the_file_does_not_declare_is_named_in_the_record_and_is_no_concept(
    tmp_path: Path,
) -> None:
    """Given a top-level `rdf:Description` of a concept-shaped subject with P90, rdfs:label and P108 and no type
    (C210483 in 26.09d), and an axiom on it, when the release is built, then it builds; the subject is in no concept
    and no names row, and release.json names it with its three annotations and one axiom."""
    description = (
        f'    <rdf:Description rdf:about="{NS}C900002">\n        <P90>Described</P90>\n'
        '        <rdfs:label>Described</rdfs:label>\n        <P108>Described</P108>\n    </rdf:Description>\n'
    )
    axiom = synthetic_axiom('C900002', 'P90', 'Described', '        <P384>NCI</P384>\n')

    state = build_text(tmp_path, synthetic(GOOD_CLASS + description + axiom))

    assert concept_codes(state) == ['C900001']
    assert {row['code'] for row in jsonl(state, 'names.jsonl')} == {'C900001'}
    release = json.loads((state / 'release.json').read_text(encoding='utf-8'))
    assert release['undeclaredSubjects'] == [{'subject': 'C900002', 'annotations': 3, 'axioms': 1}]


@pytest.mark.parametrize(
    ('prop', 'target'),
    [('P90', 'Not Asserted'), ('P97', 'Synthetic Synonym')],
    ids=['target the class lacks', 'property the class does not assert for that target'],
)
def test_an_axiom_the_class_does_not_assert_is_refused(tmp_path: Path, prop: str, target: str) -> None:
    text = synthetic(GOOD_CLASS + synthetic_axiom('C900001', prop, target, ONE_QUALIFIER))
    assert_refused(tmp_path, text, 'C900001', target)


# --- axioms: whose they are -----------------------------------------------------------------------------------------


def test_an_axiom_before_its_class_is_kept(tmp_path: Path) -> None:
    """The OWL API writes axioms after their class; an axiom written first still belongs to it."""
    early = synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', '        <P384>NCI</P384>\n')

    state = build_text(tmp_path, synthetic(early + GOOD_CLASS))

    synonym = next(e for e in entries(concepts(state)['C900001'], 'P90') if e['value'] == 'Synthetic Synonym')
    assert synonym['axioms'] == [[q('P384', 'Term Source', 'NCI')]]


def test_an_axiom_on_a_concept_the_release_never_defines_is_refused(tmp_path: Path) -> None:
    """An axiom whose source is a concept code with no class is content without a home."""
    orphan = synthetic_axiom('C900009', 'P90', 'Nowhere', '        <P384>NCI</P384>\n')
    assert_refused(tmp_path, synthetic(GOOD_CLASS + orphan), 'C900009')


@pytest.mark.parametrize(
    'resource',
    ['C900001', '#C900001', 'http://example.org/ns#C900001'],
    ids=['relative IRI', 'fragment only', 'another namespace'],
)
def test_an_axiom_whose_source_is_not_an_iri_of_the_release_is_refused(tmp_path: Path, resource: str) -> None:
    """A source that only looks like C900001 is not the concept: it is refused, not attached and not ignored."""
    axiom = synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', '        <P384>NCI</P384>\n', resource=resource)
    assert_refused(tmp_path, synthetic(GOOD_CLASS + axiom), 'C900001')


def test_an_axiom_on_a_non_concept_subject_that_comes_later_is_refused(tmp_path: Path) -> None:
    """R900 is an object property, but the axiom names it before the document does: it cannot be told from a typo."""
    early = synthetic_axiom('R900', 'P90', 'Elsewhere', ONE_QUALIFIER)
    assert_refused(tmp_path, synthetic(early + OBJECT_PROPERTY + GOOD_CLASS), 'R900')


@pytest.mark.parametrize(
    ('subject', 'name'),
    [
        (OBJECT_PROPERTY, 'R900'),
        (f'    <rdf:Description rdf:about="{NS}R900"/>\n', 'R900'),
        (f'    <rdfs:Datatype rdf:about="{NS}Other-enum"/>\n', 'Other-enum'),
    ],
    ids=['object property', 'description', 'datatype'],
)
def test_an_axiom_on_a_non_concept_subject_seen_earlier_is_ignored(tmp_path: Path, subject: str, name: str) -> None:
    """Axioms on an object property, a description or a datatype are not concept content; the concept next to them is
    built."""
    axiom = synthetic_axiom(name, 'P90', 'Elsewhere', '        <P384>Nobody</P384>\n')

    state = build_text(tmp_path, synthetic(subject + axiom + GOOD_CLASS))

    assert concept_codes(state) == ['C900001']
    text = (state / 'concepts.jsonl').read_text(encoding='utf-8')
    assert 'Elsewhere' not in text
    assert 'Nobody' not in text


# --- children, text and attributes ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('body', 'nested'),
    [
        (
            synthetic_class('C900001', '        <P90>Alpha<rdf:Description><P384>x</P384></rdf:Description></P90>\n'),
            'Description',
        ),
        (synthetic_class('C900001', '        <rdfs:label>Alpha<P384>hidden</P384></rdfs:label>\n'), 'P384'),
        (
            synthetic_class('C900001', '        <P90>Alpha</P90>\n')
            + synthetic_axiom('C900001', 'P90', 'Alpha', '        <P384>NCI<P383>hidden</P383></P384>\n'),
            'P383',
        ),
        (
            synthetic_class('C900001', '        <P90>Alpha</P90>\n')
            + synthetic_axiom('C900001', 'P90', 'Alpha<P383>hidden</P383>', '        <P384>NCI</P384>\n'),
            'P383',
        ),
    ],
    ids=['in-a-P-element', 'in-a-named-element', 'in-a-qualifier', 'in-the-target'],
)
def test_an_element_nested_in_a_value_is_refused(tmp_path: Path, body: str, nested: str) -> None:
    """A served value, a qualifier or an annotated target holds text only; nested content is refused, not cut."""
    assert_refused(tmp_path, synthetic(body), 'C900001', nested)


def axiom_of(parts: str) -> str:
    return f'    <owl:Axiom>\n{parts}    </owl:Axiom>\n'


SOURCE_PART: Final = f'        <owl:annotatedSource rdf:resource="{NS}C900001"/>\n'
PROPERTY_PART: Final = f'        <owl:annotatedProperty rdf:resource="{NS}P90"/>\n'
TARGET_PART: Final = '        <owl:annotatedTarget>Synthetic Synonym</owl:annotatedTarget>\n'


@pytest.mark.parametrize(
    'parts',
    [
        SOURCE_PART + SOURCE_PART + PROPERTY_PART + TARGET_PART,
        SOURCE_PART + PROPERTY_PART + PROPERTY_PART + TARGET_PART,
        SOURCE_PART + PROPERTY_PART + TARGET_PART + TARGET_PART,
        PROPERTY_PART + TARGET_PART,
        SOURCE_PART + TARGET_PART,
        SOURCE_PART + PROPERTY_PART,
    ],
    ids=['two sources', 'two properties', 'two targets', 'no source', 'no property', 'no target'],
)
def test_an_axiom_has_exactly_one_source_one_property_and_one_target(tmp_path: Path, parts: str) -> None:
    assert_refused(tmp_path, synthetic(GOOD_CLASS + axiom_of(parts + '        <P384>NCI</P384>\n')), 'exactly one')


@pytest.mark.parametrize(
    'part',
    [
        f'        <owl:annotatedSource rdf:resource="{NS}C900001"><P383>hidden</P383></owl:annotatedSource>\n',
        f'        <owl:annotatedSource rdf:resource="{NS}C900001">hidden</owl:annotatedSource>\n',
        f'        <owl:annotatedProperty rdf:resource="{NS}P90"><P383>hidden</P383></owl:annotatedProperty>\n',
        f'        <owl:annotatedProperty rdf:resource="{NS}P90">hidden</owl:annotatedProperty>\n',
    ],
    ids=['element in the source', 'text in the source', 'element in the property', 'text in the property'],
)
def test_an_axiom_source_or_property_holds_nothing_but_its_resource(tmp_path: Path, part: str) -> None:
    """The source and the property name a resource; an element or text inside them would be dropped, so is refused."""
    parts = SOURCE_PART + PROPERTY_PART + TARGET_PART
    replaced = SOURCE_PART if 'annotatedSource' in part else PROPERTY_PART
    axiom = axiom_of(parts.replace(replaced, part) + '        <P384>NCI</P384>\n')
    assert_refused(tmp_path, synthetic(GOOD_CLASS + axiom), 'C900001', 'hidden' if '<P383>' not in part else 'P383')


@pytest.mark.parametrize(
    'body',
    [
        synthetic_class('C900001', 'stray text\n        <P108>Synthetic</P108>\n'),
        synthetic_class('C900001', '        <P108>Synthetic</P108>stray text\n'),
        synthetic_class(
            'C900001', f'        <rdfs:subClassOf rdf:resource="{NS}C900009">stray text</rdfs:subClassOf>\n'
        ),
        synthetic_class('C900001', f'        <A8 rdf:resource="{NS}C900006">stray text</A8>\n'),
        synthetic_class('C900001', '        <owl:equivalentClass>stray text<owl:Class/></owl:equivalentClass>\n'),
        GOOD_CLASS
        + axiom_of(SOURCE_PART + 'stray text\n' + PROPERTY_PART + TARGET_PART + '        <P384>NCI</P384>\n'),
        GOOD_CLASS + axiom_of(SOURCE_PART + PROPERTY_PART + TARGET_PART + '        <P384>NCI</P384>stray text\n'),
    ],
    ids=[
        'before-the-first-child',
        'after-a-child',
        'in-subClassOf',
        'in-a-link',
        'in-equivalentClass',
        'between-axiom-parts',
        'after-a-qualifier',
    ],
)
def test_text_between_elements_or_leading_an_ignored_one_is_refused(tmp_path: Path, body: str) -> None:
    """Only white space may sit between the elements of a class or an axiom, or before the first child of an ignored
    element; other text would be dropped, so the build stops. Text deeper in a class expression has its own test."""
    assert_refused(tmp_path, synthetic(body), 'C900001')


@pytest.mark.parametrize(
    ('opening', 'fragment'),
    [
        (f'<owl:Class rdf:about="{NS}C900001" xml:lang="en">', 'lang'),
        (f'<owl:Class rdf:about="{NS}C900001" rdf:ID="x">', 'ID'),
        ('<owl:Class rdf:about="{NS}C900001" rdf:nodeID="b0">'.replace('{NS}', NS), 'nodeID'),
    ],
    ids=['xml:lang', 'rdf:ID', 'rdf:nodeID'],
)
def test_an_attribute_on_a_class_other_than_about_is_refused(tmp_path: Path, opening: str, fragment: str) -> None:
    assert_refused(tmp_path, synthetic(synthetic_class('C900001', '', opening=opening)), 'C900001', fragment)


@pytest.mark.parametrize(
    ('attribute', 'fragment'),
    [('xml:lang="en"', 'lang'), ('rdf:ID="x"', 'ID'), (f'rdf:about="{NS}C900001"', 'about')],
    ids=['xml:lang', 'rdf:ID', 'rdf:about'],
)
def test_any_attribute_on_an_axiom_is_refused(tmp_path: Path, attribute: str, fragment: str) -> None:
    axiom = synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', ONE_QUALIFIER)
    axiom = axiom.replace('<owl:Axiom>', f'<owl:Axiom {attribute}>', 1)
    assert_refused(tmp_path, synthetic(GOOD_CLASS + axiom), 'C900001', fragment)


def test_an_element_nested_in_nhc0_is_refused(tmp_path: Path) -> None:
    """NHC0 holds the code as text only; an element inside it would be dropped."""
    text = synthetic(GOOD_CLASS.replace('<NHC0>C900001</NHC0>', '<NHC0>C900001<P90>hidden</P90></NHC0>'))
    assert_refused(tmp_path, text, 'C900001', 'P90')


def test_nhc0_as_an_axiom_qualifier_is_refused(tmp_path: Path) -> None:
    """NHC0 names a class's own code; as a qualifier it would be served under a type no property declares."""
    axiom = synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', '        <NHC0>C900001</NHC0>\n')
    assert_refused(tmp_path, synthetic(GOOD_CLASS + axiom), 'C900001', 'NHC0')


@pytest.mark.parametrize(
    'declaration',
    [
        '    <owl:AnnotationProperty>\n        <rdfs:label>Unnamed</rdfs:label>\n    </owl:AnnotationProperty>\n',
        '    <owl:ObjectProperty>\n        <rdfs:label>Unnamed</rdfs:label>\n    </owl:ObjectProperty>\n',
        '    <rdfs:Datatype>\n        <rdfs:label>Unnamed</rdfs:label>\n    </rdfs:Datatype>\n',
        '    <rdf:Description>\n        <P97>Unnamed</P97>\n    </rdf:Description>\n',
    ],
    ids=['annotation property', 'object property', 'datatype', 'description'],
)
def test_a_declaration_without_rdf_about_is_refused(tmp_path: Path, declaration: str) -> None:
    """A declaration names its subject; without one, its label would be served under '' and an axiom on the
    resource '' would be ignored."""
    tag = declaration.split('>', 1)[0].strip().removeprefix('<')
    assert_refused(tmp_path, synthetic(declaration + GOOD_CLASS), tag, 'rdf:about')


# --- classes: which concept they are --------------------------------------------------------------------------------


def test_two_classes_with_one_code_are_refused(tmp_path: Path) -> None:
    """A second class for the same code would replace the first."""
    second = synthetic_class('C900001', '        <P108>Other</P108>\n')
    assert_refused(tmp_path, synthetic(GOOD_CLASS + second), 'C900001', 'twice')


@pytest.mark.parametrize(
    ('class_text', 'fragments'),
    [
        (GOOD_CLASS.replace('<NHC0>C900001</NHC0>', '<NHC0>C900002</NHC0>'), ('C900001', 'C900002')),
        (GOOD_CLASS.replace('        <NHC0>C900001</NHC0>\n', ''), ('C900001', 'NHC0')),
        (GOOD_CLASS.replace('<NHC0>C900001</NHC0>', '<NHC0>C900001</NHC0><NHC0>C900001</NHC0>'), ('C900001', 'NHC0')),
        (synthetic_class('X900001', '        <P108>Odd</P108>\n'), ('X900001',)),
        (synthetic_class('Cabc', '        <P108>Odd</P108>\n'), ('Cabc',)),
        (synthetic_class('C900001x', '        <P108>Odd</P108>\n'), ('C900001x',)),
        (synthetic_class('C', '        <P108>Odd</P108>\n'), ('C',)),
        (synthetic_class('C0900001', '        <P108>Odd</P108>\n'), ('C0900001',)),
        (GOOD_CLASS.replace(f'rdf:about="{NS}C900001"', 'rdf:about="C900001"'), ('C900001',)),
        (GOOD_CLASS.replace(f'rdf:about="{NS}C900001"', 'rdf:about="http://example.org/ns#C900001"'), ('C900001',)),
        (GOOD_CLASS.replace(f' rdf:about="{NS}C900001"', ''), ('C900001',)),
    ],
    ids=[
        'code-disagrees-with-iri',
        'no-NHC0',
        'two-NHC0',
        'not-a-concept-code',
        'letters-after-C',
        'letters-after-the-digits',
        'C-alone',
        'leading-zero',
        'relative-iri',
        'another-namespace',
        'no-about',
    ],
)
def test_a_class_that_is_not_exactly_one_concept_code_is_refused(
    tmp_path: Path, class_text: str, fragments: Sequence[str]
) -> None:
    """The IRI is the namespace plus C and digits without a leading zero, and the one NHC0 says the same; otherwise
    the build stops. A4 orders its lists by the code's length, then its characters, which is its number only so."""
    assert_refused(tmp_path, synthetic(class_text), *fragments)


DEPRECATED_TRUE: Final = f'<owl:deprecated rdf:datatype="{XSD_BOOLEAN}">true</owl:deprecated>'


@pytest.mark.parametrize('written', ['false', 'False', 'yes'])
def test_an_owl_deprecated_that_is_not_true_is_refused_naming_the_value(tmp_path: Path, written: str) -> None:
    """Given the fixture with one `owl:deprecated` of the boolean datatype written as something other than `true`
    (26.09d never writes `false`, and what it would mean for a served concept is not established), when it is built,
    then the build is refused with a reason that names the value and says it is refused, and nothing usable is left."""
    text = FIXTURE_TEXT.replace(DEPRECATED_TRUE, DEPRECATED_TRUE.replace('true', written), 1)
    assert text != FIXTURE_TEXT

    assert_refused(tmp_path, text, written, 'refused')


def test_a_release_whose_status_list_holds_a_value_the_contract_does_not_list_is_refused(tmp_path: Path) -> None:
    """Given the fixture whose `Concept_Status-enum` lists `Fake_Concept` in place of an unused value, when it is
    built, then the build is refused naming the release and `Fake_Concept`: the contract's `ConceptStatus` is the list
    the service publishes, and a release with a value outside it must be added to the contract first. No class uses the
    value, so the per-class status check is not what refuses."""
    text = FIXTURE_TEXT.replace('<rdf:first>Deprecated_Concept</rdf:first>', '<rdf:first>Fake_Concept</rdf:first>', 1)
    assert text != FIXTURE_TEXT

    assert_refused(tmp_path, text, 'Fake_Concept', '26.09d')


@pytest.mark.parametrize(
    'written',
    [
        '<owl:deprecated>true</owl:deprecated>',
        '<owl:deprecated rdf:datatype="http://www.w3.org/2001/XMLSchema#string">true</owl:deprecated>',
    ],
    ids=['no datatype', 'the string datatype'],
)
def test_an_owl_deprecated_true_that_is_not_of_the_boolean_datatype_is_refused(tmp_path: Path, written: str) -> None:
    """Given the fixture with one `owl:deprecated` written `true` without the boolean datatype, when it is built, then
    the build is refused: only the boolean `true` that 26.09d writes is served."""
    text = FIXTURE_TEXT.replace(DEPRECATED_TRUE, written, 1)
    assert text != FIXTURE_TEXT

    assert_refused(tmp_path, text, 'owl:deprecated', 'refused')


# --- class expressions: parents, roles, associations ----------------------------------------------------------------


def named(code: str) -> str:
    """A named class as the release writes it inside a collection."""
    return f'<rdf:Description rdf:about="{NS}{code}"/>'


def restriction(role: str, target: str, *, iri: str | None = None) -> str:
    return (
        f'<owl:Restriction><owl:onProperty rdf:resource="{NS}{role}"/>'
        f'<owl:someValuesFrom rdf:resource="{iri or NS + target}"/></owl:Restriction>'
    )


def operator(kind: str, *items: str) -> str:
    """An `owl:Class` holding an `owl:intersectionOf` or `owl:unionOf` of `items`."""
    return f'<owl:Class><owl:{kind}Of rdf:parseType="Collection">{"".join(items)}</owl:{kind}Of></owl:Class>'


def top(kind: str, expression: str) -> str:
    """A top element of a class (`rdfs:subClassOf` or `owl:equivalentClass`) holding `expression`, as a line."""
    return f'        <{kind}>{expression}</{kind}>\n'


def role_row(role: str, target: str, kind: str, nesting: list[dict[str, Any]], expression: int = 0) -> Entry:
    return {
        'code': 'C900001',
        'role': role,
        'target': target,
        'in': kind,
        'expression': expression,
        'nesting': nesting,
    }


R1: Final = restriction('R1', 'C900002')
R2: Final = restriction('R2', 'C900003')
R3: Final = restriction('R3', 'C900004')
DEFINED: Final = named('C900009')
SUB: Final = 'subClassOf'
EQ: Final = 'equivalentClass'

# The ten shapes of 26.09d's restrictions (the advisor's count): the top element, its markup and the rows it gives.
SHAPES: Final[dict[str, tuple[str, str, list[Entry]]]] = {
    'sub': ('rdfs:subClassOf', R1, [role_row('R1', 'C900002', SUB, [])]),
    'sub>U': (
        'rdfs:subClassOf',
        operator('union', R1, R2),
        [role_row('R1', 'C900002', SUB, [union(0)]), role_row('R2', 'C900003', SUB, [union(1)])],
    ),
    'sub>I': (
        'rdfs:subClassOf',
        operator('intersection', R1, R2),
        [role_row('R1', 'C900002', SUB, [intersection(0)]), role_row('R2', 'C900003', SUB, [intersection(1)])],
    ),
    'sub>U>I': (
        'rdfs:subClassOf',
        operator('union', R3, operator('intersection', R1, R2)),
        [
            role_row('R3', 'C900004', SUB, [union(0)]),
            role_row('R1', 'C900002', SUB, [union(1), intersection(0)]),
            role_row('R2', 'C900003', SUB, [union(1), intersection(1)]),
        ],
    ),
    'sub>I>U': (
        'rdfs:subClassOf',
        operator('intersection', R3, operator('union', R1, R2)),
        [
            role_row('R3', 'C900004', SUB, [intersection(0)]),
            role_row('R1', 'C900002', SUB, [intersection(1), union(0)]),
            role_row('R2', 'C900003', SUB, [intersection(1), union(1)]),
        ],
    ),
    'eq>I': (
        'owl:equivalentClass',
        operator('intersection', DEFINED, R1),
        [role_row('R1', 'C900002', EQ, [intersection(1)])],
    ),
    'eq>I>I': (
        'owl:equivalentClass',
        operator('intersection', DEFINED, operator('intersection', R1, R2)),
        [
            role_row('R1', 'C900002', EQ, [intersection(1), intersection(0)]),
            role_row('R2', 'C900003', EQ, [intersection(1), intersection(1)]),
        ],
    ),
    'eq>I>U>I': (
        'owl:equivalentClass',
        operator('intersection', DEFINED, operator('union', R3, operator('intersection', R1, R2))),
        [
            role_row('R3', 'C900004', EQ, [intersection(1), union(0)]),
            role_row('R1', 'C900002', EQ, [intersection(1), union(1), intersection(0)]),
            role_row('R2', 'C900003', EQ, [intersection(1), union(1), intersection(1)]),
        ],
    ),
    'eq>I>I>I': (
        'owl:equivalentClass',
        operator('intersection', DEFINED, operator('intersection', R3, operator('intersection', R1))),
        [
            role_row('R3', 'C900004', EQ, [intersection(1), intersection(0)]),
            role_row('R1', 'C900002', EQ, [intersection(1), intersection(1), intersection(0)]),
        ],
    ),
    'eq>I>U': (
        'owl:equivalentClass',
        operator('intersection', DEFINED, operator('union', R1, R2)),
        [
            role_row('R1', 'C900002', EQ, [intersection(1), union(0)]),
            role_row('R2', 'C900003', EQ, [intersection(1), union(1)]),
        ],
    ),
}


@pytest.mark.parametrize('shape', SHAPES)
def test_a_restriction_is_a_role_row_with_its_place_in_the_class_expression(tmp_path: Path, shape: str) -> None:
    """Given a class whose one expression has this shape (sub: subClassOf, eq: equivalentClass, I: intersectionOf,
    U: unionOf), then roles.jsonl holds one row per restriction: where it stands, the expression's position and, from
    the top element down, each operator with the position of the member that holds the restriction."""
    kind, expression, expected = SHAPES[shape]

    state = build_text(tmp_path, synthetic(synthetic_class('C900001', top(kind, expression))))

    assert jsonl(state, 'roles.jsonl') == expected


def test_a_fourth_class_operator_between_the_top_element_and_a_restriction_is_refused(tmp_path: Path) -> None:
    """Given I>U>I>U under an equivalentClass (four operators), then the build fails naming the class."""
    deep = operator('intersection', operator('union', operator('intersection', operator('union', R1))))

    assert_refused(tmp_path, synthetic(synthetic_class('C900001', top('owl:equivalentClass', deep))), 'C900001')


def test_the_expression_number_counts_subclass_and_equivalent_class_elements_together(tmp_path: Path) -> None:
    """Given a class with a parent, a restriction under subClassOf, a disjointWith and a definition, then the
    restriction in the second `subClassOf` is expression 1 and the one in the definition is expression 2: one count
    for both kinds, in the file's order, and nothing else counts."""
    children = (
        f'        <rdfs:subClassOf rdf:resource="{NS}C900009"/>\n'
        + top('rdfs:subClassOf', R1)
        + f'        <owl:disjointWith rdf:resource="{NS}C900008"/>\n'
        + top('owl:equivalentClass', operator('intersection', DEFINED, R2))
    )

    state = build_text(tmp_path, synthetic(synthetic_class('C900001', children)))

    assert jsonl(state, 'roles.jsonl') == [
        role_row('R1', 'C900002', SUB, [], expression=1),
        role_row('R2', 'C900003', EQ, [intersection(1)], expression=2),
    ]


def test_parents_are_the_distinct_edges_by_code_number_then_the_files_order(tmp_path: Path) -> None:
    """Given C900010 written before C900002, with a `subClassOf`, a defining class, another `subClassOf` and the first
    `subClassOf` again, then parents.jsonl lists C900002 first and each edge once: subClassOf as not defining, a named
    class of the definition as defining, in the order the file has them."""
    ten = (
        f'        <rdfs:subClassOf rdf:resource="{NS}C900009"/>\n'
        + top('owl:equivalentClass', operator('intersection', named('C900005'), R1))
        + f'        <rdfs:subClassOf rdf:resource="{NS}C900003"/>\n'
        + f'        <rdfs:subClassOf rdf:resource="{NS}C900009"/>\n'
    )
    two = f'        <rdfs:subClassOf rdf:resource="{NS}C900001"/>\n'
    text = synthetic(synthetic_class('C900010', ten) + synthetic_class('C900002', two))

    parents = jsonl(build_text(tmp_path, text), 'parents.jsonl')

    assert parents == [
        {'code': 'C900002', 'parent': 'C900001', 'defining': False},
        {'code': 'C900010', 'parent': 'C900009', 'defining': False},
        {'code': 'C900010', 'parent': 'C900005', 'defining': True},
        {'code': 'C900010', 'parent': 'C900003', 'defining': False},
    ]


def test_associations_are_the_a_elements_of_a_concept_in_the_files_order(tmp_path: Path) -> None:
    """Given a class with A8 to C900006, A10 to C900003 and A8 to C900005, then associations.jsonl holds those three
    lines in that order."""
    links = (
        f'        <A8 rdf:resource="{NS}C900006"/>\n'
        f'        <A10 rdf:resource="{NS}C900003"/>\n'
        f'        <A8 rdf:resource="{NS}C900005"/>\n'
    )

    state = build_text(tmp_path, synthetic(synthetic_class('C900001', links)))

    assert jsonl(state, 'associations.jsonl') == [
        {'code': 'C900001', 'association': 'A8', 'target': 'C900006'},
        {'code': 'C900001', 'association': 'A10', 'target': 'C900003'},
        {'code': 'C900001', 'association': 'A8', 'target': 'C900005'},
    ]


def test_disjoint_with_is_ignored_while_the_other_links_of_the_class_are_read(tmp_path: Path) -> None:
    """Given the accepted class (subClassOf C900009, disjointWith C900008, a definition naming C900007, A8 C900006),
    then the three links are read and the code that only disjointWith names is in no file."""
    state = build_text(tmp_path, synthetic(ACCEPTED_CLASS))

    assert [(p['parent'], p['defining']) for p in jsonl(state, 'parents.jsonl')] == [
        ('C900009', False),
        ('C900007', True),
    ]
    assert [a['target'] for a in jsonl(state, 'associations.jsonl')] == ['C900006']
    assert sorted(p.name for p in state.iterdir()) == STATE_FILES
    for name in STATE_FILES:
        assert 'C900008' not in (state / name).read_text(encoding='utf-8')


def test_a_disjoint_with_holding_a_formatted_class_expression_is_ignored(tmp_path: Path) -> None:
    """Given an `owl:disjointWith` holding a class expression laid out over lines (whitespace between its elements,
    no text), then the class builds and the link is in no file."""
    disjoint = (
        '        <owl:disjointWith>\n            <owl:Class>\n'
        f'                <owl:unionOf rdf:parseType="Collection">{named("C900008")}{named("C900007")}'
        '</owl:unionOf>\n            </owl:Class>\n        </owl:disjointWith>\n'
    )

    state = build_text(tmp_path, synthetic(synthetic_class('C900001', disjoint)))

    assert concept_codes(state) == ['C900001']
    assert sorted(p.name for p in state.iterdir()) == STATE_FILES
    for name in STATE_FILES:
        assert 'C900008' not in (state / name).read_text(encoding='utf-8')


def test_the_closure_holds_every_ancestor_descendant_pair_once_at_its_shortest_depth(tmp_path: Path) -> None:
    """Given C1 with children C2, C10 and C4, C2's child C3 (by its definition) and C3's child C4, then closure.jsonl
    lists, ordered by ancestor number, depth and descendant number, each pair once, without a self pair: C4 is a
    child of C1 at depth 1, not 3, and C10 follows C4 although it sorts before it as text."""

    def sub(parent: str) -> str:
        return f'        <rdfs:subClassOf rdf:resource="{NS}{parent}"/>\n'

    classes = (
        synthetic_class('C1', '')
        + synthetic_class('C2', sub('C1'))
        + synthetic_class('C10', sub('C1'))
        + synthetic_class('C3', top('owl:equivalentClass', operator('intersection', named('C2'))))
        + synthetic_class('C4', sub('C3') + sub('C1'))
    )

    closure = jsonl(build_text(tmp_path, synthetic(classes)), 'closure.jsonl')

    assert [(row['ancestor'], row['depth'], row['descendant']) for row in closure] == [
        ('C1', 1, 'C2'),
        ('C1', 1, 'C4'),
        ('C1', 1, 'C10'),
        ('C1', 2, 'C3'),
        ('C2', 1, 'C3'),
        ('C2', 2, 'C4'),
        ('C3', 1, 'C4'),
    ]
    assert all(set(row) == {'ancestor', 'descendant', 'depth'} for row in closure)


@pytest.mark.parametrize(
    'edges',
    [[('C900001', 'C900002'), ('C900002', 'C900001')], [('C900001', 'C900001')]],
    ids=['two classes', 'a class that is its own parent'],
)
def test_a_cycle_of_parents_fails_the_build(tmp_path: Path, edges: list[tuple[str, str]]) -> None:
    classes = ''.join(
        synthetic_class(code, f'        <rdfs:subClassOf rdf:resource="{NS}{parent}"/>\n') for code, parent in edges
    )
    assert_refused(tmp_path, synthetic(classes), 'cycle')


# --- names ----------------------------------------------------------------------------------------------------------


def test_a_names_row_is_made_for_each_p108_and_p90_entry_with_its_words_and_position(tmp_path: Path) -> None:
    """Given P97, P108 'Müller-Bonn', P90 'Syn One', P107 and P90 '(+)', then names.jsonl has a row for the three
    names only, each with the index of its entry among the concept's annotations, its text as stored and its words,
    the last with no word (kept)."""
    children = (
        '        <P97>Definition</P97>\n        <P108>Müller-Bonn</P108>\n        <P90>Syn One</P90>\n'
        '        <P107>Display</P107>\n        <P90>(+)</P90>\n'
    )

    names = jsonl(build_text(tmp_path, synthetic(synthetic_class('C900001', children))), 'names.jsonl')

    assert names == [
        {'code': 'C900001', 'kind': 'P108', 'position': 1, 'text': 'Müller-Bonn', 'words': ['muller', 'bonn']},
        {'code': 'C900001', 'kind': 'P90', 'position': 2, 'text': 'Syn One', 'words': ['syn', 'one']},
        {'code': 'C900001', 'kind': 'P90', 'position': 4, 'text': '(+)', 'words': []},
    ]


def test_the_fixtures_names_are_its_p108_and_p90_entries(fixture_state: Path) -> None:
    """C9292's preferred name is at position 3 of its annotations (NHC0 is the first) and its five synonyms at 13 to 17;
    over the fixture, the rows are the P108 and P90 entries of concepts.jsonl, by code number then position."""
    names = jsonl(fixture_state, 'names.jsonl')

    assert [(n['kind'], n['position'], n['text']) for n in names if n['code'] == 'C9292'] == [
        ('P108', 3, 'Solid Neoplasm'),
        ('P90', 13, 'Solid Neoplasm'),
        ('P90', 14, 'Solid Tumor'),
        ('P90', 15, 'Solid Tumour'),
        ('P90', 16, 'Solid tumor, NOS'),
        ('P90', 17, 'solid tumor'),
    ]
    assert [n['words'] for n in names if n['code'] == 'C9292'][-1] == ['solid', 'tumor']
    stored = [
        (code, entry['code'], position, entry['value'])
        for code, concept in concepts(fixture_state).items()
        for position, entry in enumerate(concept['annotations'])
        if entry['code'] in ('P108', 'P90')
    ]
    assert [(n['code'], n['kind'], n['position'], n['text']) for n in names] == stored


# --- what the builder now reads or refuses --------------------------------------------------------------------------


def test_the_datatype_of_an_axiom_target_is_recorded_in_the_axiom(tmp_path: Path) -> None:
    """Given `rdf:datatype` on `owl:annotatedTarget`, then the datatype's IRI is in the axioms of that value."""
    axiom = synthetic_axiom('C900001', 'P90', 'Synthetic Synonym', '        <P384>NCI</P384>\n')
    typed = axiom.replace('<owl:annotatedTarget>', f'<owl:annotatedTarget rdf:datatype="{XSD_STRING}">')
    assert typed != axiom

    state = build_text(tmp_path, synthetic(GOOD_CLASS + typed))

    (synonym,) = entries(concepts(state)['C900001'], 'P90')
    assert XSD_STRING in json.dumps(synonym['axioms'])
    (qualifiers,) = synonym['axioms']
    assert qualifiers[-1] == {
        'code': 'owl:annotatedTarget',
        'type': 'annotatedTarget',
        'value': 'Synthetic Synonym',
        'datatype': XSD_STRING,
    }


# A `Semantic_Type-enum` datatype: the status list's markup under the other name, so its six values are the list.
_STATUSES: Final = PREFIX[PREFIX.index('    <rdfs:Datatype rdf:about=') :]
_END: Final = '\n    </rdfs:Datatype>\n'  # the top-level datatype's end, not that of the one inside it
SEMANTIC_PREFIX: Final = PREFIX + _STATUSES[: _STATUSES.index(_END) + len(_END)].replace(
    'Concept_Status-enum', 'Semantic_Type-enum'
)


def test_a_semantic_type_the_release_lists_builds(tmp_path: Path) -> None:
    """Given a `Semantic_Type-enum` datatype (here the six values of the status list), when a concept's P106 is one of
    them, then it builds."""
    assert 'Semantic_Type-enum">' in SEMANTIC_PREFIX
    text = synthetic(synthetic_class('C900001', '        <P106>Header_Concept</P106>\n'), prefix=SEMANTIC_PREFIX)

    state = build_text(tmp_path, text)

    assert concept_codes(state) == ['C900001']
    assert json.loads((state / 'release.json').read_text(encoding='utf-8'))['semanticTypesOutsideEnum'] == []


def test_a_semantic_type_the_release_does_not_list_is_built_and_named_in_the_record(tmp_path: Path) -> None:
    """Given a P106 that the release's own `Semantic_Type-enum` does not list (26.09d has 12, among them C17891's
    'Neuroreactive Substance or Biogenic Amine'), then the concept is built with its P106 as the file writes it, and
    release.json names the concept and the value."""
    text = synthetic(synthetic_class('C900001', '        <P106>Not Listed</P106>\n'), prefix=SEMANTIC_PREFIX)

    state = build_text(tmp_path, text)

    assert [entry['value'] for entry in entries(concepts(state)['C900001'], 'P106')] == ['Not Listed']
    release = json.loads((state / 'release.json').read_text(encoding='utf-8'))
    assert release['semanticTypesOutsideEnum'] == [{'code': 'C900001', 'value': 'Not Listed'}]


def test_a_semantic_type_before_the_enum_in_the_file_is_still_checked(tmp_path: Path) -> None:
    """Given a class with a P106 the enum lacks, written before the `Semantic_Type-enum` datatype, then release.json
    names it as it does when the enum comes first: the record does not depend on the file's order."""
    enum = SEMANTIC_PREFIX[SEMANTIC_PREFIX.index('    <rdfs:Datatype rdf:about="' + NS + 'Semantic_Type-enum">') :]
    enum = enum[: enum.index('\n    </rdfs:Datatype>\n') + len('\n    </rdfs:Datatype>\n')]
    late = synthetic(synthetic_class('C900003', '        <P106>Not Listed</P106>\n') + enum)

    state = build_text(tmp_path, late)

    release = json.loads((state / 'release.json').read_text(encoding='utf-8'))
    assert release['semanticTypesOutsideEnum'] == [{'code': 'C900003', 'value': 'Not Listed'}]


@pytest.mark.parametrize(
    'body',
    [
        GOOD_CLASS
        + f'    <rdf:Description rdf:about="{NS}C900001">\n        <P90>Extra</P90>\n    </rdf:Description>\n',
        f'    <rdf:Description rdf:about="{NS}C900001">\n        <P90>Extra</P90>\n    </rdf:Description>\n'
        + GOOD_CLASS,
        GOOD_CLASS
        + f'    <rdf:Description rdf:about="{NS}C900002">\n        <P108>One</P108>\n    </rdf:Description>\n'
        + f'    <rdf:Description rdf:about="{NS}C900002">\n        <P90>Two</P90>\n    </rdf:Description>\n',
    ],
    ids=['a description after the class', 'a description before the class', 'two descriptions of one subject'],
)
def test_a_concept_described_twice_is_refused_naming_it(tmp_path: Path, body: str) -> None:
    """A subject with both an owl:Class and an rdf:Description, or with two descriptions, would lose content or
    miscount it in the record, so the build fails naming the code."""
    code = 'C900002' if 'C900002' in body else 'C900001'
    assert_refused(tmp_path, synthetic(body), code)


def test_the_records_of_the_build_list_their_subjects_by_code_number(tmp_path: Path) -> None:
    """Given two semantic types outside the enum (on C900010 and C900002) and two undeclared described subjects
    (C900020 and C90003), then release.json lists each pair by code number, not by text or the file's order."""

    def described(code: str) -> str:
        return f'    <rdf:Description rdf:about="{NS}{code}">\n        <P108>Described</P108>\n    </rdf:Description>\n'

    classes = synthetic_class('C900010', '        <P106>Not Listed</P106>\n') + synthetic_class(
        'C900002', '        <P106>Also Not Listed</P106>\n'
    )
    state = build_text(
        tmp_path, synthetic(classes + described('C900020') + described('C90003'), prefix=SEMANTIC_PREFIX)
    )

    release = json.loads((state / 'release.json').read_text(encoding='utf-8'))
    assert [row['code'] for row in release['semanticTypesOutsideEnum']] == ['C900002', 'C900010']
    assert [row['subject'] for row in release['undeclaredSubjects']] == ['C90003', 'C900020']


def test_a_release_without_a_semantic_type_datatype_gets_no_check_of_p106(tmp_path: Path) -> None:
    """Given no `Semantic_Type-enum` (the fixture has none), then any P106 builds and release.json records that
    nothing was checked (null, not an empty list)."""
    assert 'Semantic_Type-enum">' not in PREFIX

    state = build_text(tmp_path, synthetic(synthetic_class('C900001', '        <P106>Anything</P106>\n')))

    assert concept_codes(state) == ['C900001']
    assert json.loads((state / 'release.json').read_text(encoding='utf-8'))['semanticTypesOutsideEnum'] is None


def test_an_annotation_property_about_the_empty_iri_is_refused(tmp_path: Path) -> None:
    """Given `<owl:AnnotationProperty rdf:about="">`, its label would be served for the property ''."""
    declaration = (
        '    <owl:AnnotationProperty rdf:about="">\n        <rdfs:label>Unnamed</rdfs:label>\n'
        '    </owl:AnnotationProperty>\n'
    )

    assert_refused(tmp_path, synthetic(declaration + GOOD_CLASS), 'AnnotationProperty', 'rdf:about')


def in_sub(expression: str) -> str:
    return f'<rdfs:subClassOf>{expression}</rdfs:subClassOf>'


def in_eq(expression: str) -> str:
    return f'<owl:equivalentClass>{expression}</owl:equivalentClass>'


STRAY: Final = 'stray text'
COLLECTION_EQ: Final = f'<owl:intersectionOf rdf:parseType="Collection">{DEFINED}{R1}</owl:intersectionOf>'
COLLECTION_SUB: Final = f'<owl:intersectionOf rdf:parseType="Collection">{R1}{R2}</owl:intersectionOf>'
LANG: Final = ' xml:lang="en"'


@pytest.mark.parametrize(
    'child',
    [
        in_sub(f'{R1}{STRAY}'),
        in_eq(f'<owl:Class>{STRAY}{COLLECTION_EQ}</owl:Class>'),
        in_sub(f'<owl:Class>{COLLECTION_SUB}{STRAY}</owl:Class>'),
        in_eq(
            f'<owl:Class><owl:intersectionOf rdf:parseType="Collection">{STRAY}{R1}</owl:intersectionOf></owl:Class>'
        ),
        in_sub(
            f'<owl:Class><owl:intersectionOf rdf:parseType="Collection">{R1}{STRAY}</owl:intersectionOf></owl:Class>'
        ),
        in_sub(R1.replace('<owl:Restriction>', f'<owl:Restriction>{STRAY}')),
        in_sub(R1.replace('</owl:Restriction>', f'{STRAY}</owl:Restriction>')),
        in_sub(R1.replace('R1"/>', f'R1">{STRAY}</owl:onProperty>')),
        f'<owl:disjointWith><owl:Class>{STRAY}</owl:Class></owl:disjointWith>',
    ],
    ids=[
        'tail after a child of subClassOf',
        'in Class',
        'tail after a child of Class',
        'before a member of intersectionOf',
        'tail after a member of intersectionOf',
        'before the first child of Restriction',
        'tail after a child of Restriction',
        'in onProperty',
        'deep inside an ignored disjointWith',
    ],
)
def test_text_anywhere_inside_a_class_expression_is_refused_naming_the_code(tmp_path: Path, child: str) -> None:
    """Text inside subClassOf, equivalentClass, Class, Restriction, intersectionOf or unionOf, also after a child,
    would be dropped, so the build fails naming the concept."""
    assert STRAY in child
    assert_refused(tmp_path, synthetic(synthetic_class('C900001', f'        {child}\n')), 'C900001', 'text')


FOREIGN: Final = 'http://example.org/ns#Other'
ALL_VALUES: Final = R1.replace('someValuesFrom', 'allValuesFrom')


@pytest.mark.parametrize(
    ('child', 'fragment'),
    [
        (in_sub(ALL_VALUES), 'allValuesFrom'),
        (in_eq(f'<owl:Class><owl:complementOf rdf:resource="{NS}C900002"/></owl:Class>'), 'complementOf'),
        (in_sub(restriction('P108', 'C900002')), 'P108'),
        (f'<rdfs:subClassOf rdf:resource="{FOREIGN}"/>', FOREIGN),
        (f'<rdfs:subClassOf rdf:resource="{NS}C0900002"/>', 'C0900002'),
        (in_eq(operator('intersection', f'<rdf:Description rdf:about="{FOREIGN}"/>')), FOREIGN),
        (in_sub(restriction('R1', '', iri=FOREIGN)), FOREIGN),
        (in_sub(R1.replace('<owl:Restriction>', '<owl:Restriction xml:lang="en">')), 'lang'),
        (in_sub(f'{R1}{R2}'), 'holds 2 elements'),
        (in_eq(R1), 'Restriction'),
        (in_sub('<owl:Thing/>'), 'Thing'),
        (in_eq(operator('union', DEFINED, R1)), 'unionOf'),
        (f'<rdfs:subClassOf rdf:resource="{NS}C900002"{LANG}/>', 'lang'),
        (in_sub(operator('intersection', named('C900002'), R1)), 'Description'),
        (in_eq(operator('intersection', DEFINED, operator('intersection', named('C900002'), R1))), 'Description'),
        (f'<owl:equivalentClass rdf:resource="{NS}C900002"/>', 'resource'),
        (f'<A8 rdf:resource="{FOREIGN}"/>', FOREIGN),
        (f'<owl:disjointWith rdf:resource="{NS}C900002"{LANG}/>', 'lang'),
        (in_eq(operator('intersection', DEFINED.replace('/>', f'{LANG}/>'), R1)), 'lang'),
        (in_eq(operator('intersection', DEFINED.replace('/>', '><P90>x</P90></rdf:Description>'), R1)), 'content'),
        (in_eq(f'<owl:Class{LANG}>{COLLECTION_EQ}</owl:Class>'), 'lang'),
        (
            in_eq(
                f'<owl:Class>{COLLECTION_EQ.replace("<owl:intersectionOf ", f"<owl:intersectionOf{LANG} ")}</owl:Class>'
            ),
            'lang',
        ),
        (in_sub(R1.replace('<owl:onProperty ', f'<owl:onProperty{LANG} ')), 'lang'),
    ],
    ids=[
        'allValuesFrom',
        'complementOf',
        'a restriction on a P-code',
        'a parent that is not a concept IRI',
        'a parent whose code has a leading zero',
        'a named class that is not a concept IRI',
        'a restriction target that is not a concept IRI',
        'an attribute on a Restriction',
        'two expressions in one top element',
        'a definition that is not a class',
        'an element that is neither a class nor a restriction',
        'a definition that is a union',
        'an attribute on a subClassOf parent',
        'a named class outside a definition',
        'a named class nested in a definition',
        'an equivalentClass naming a resource',
        'an association to a resource that is not a concept',
        'an attribute on disjointWith',
        'an attribute on a defining named class',
        'content in a defining named class',
        'an attribute on Class',
        'an attribute on intersectionOf besides parseType',
        'an attribute on onProperty',
    ],
)
def test_anything_else_inside_a_class_expression_is_refused_naming_it(
    tmp_path: Path, child: str, fragment: str
) -> None:
    assert_refused(tmp_path, synthetic(synthetic_class('C900001', f'        {child}\n')), 'C900001', fragment)


def test_a_release_without_a_concept_is_refused(tmp_path: Path) -> None:
    """Given a well-formed release that declares a property and holds no class, then no state is published: a state of
    it would answer that no concept exists."""
    assert_refused(tmp_path, synthetic(''), 'holds no concept')


@pytest.mark.parametrize('marked', [' rdf:parseType="Literal"', ''], ids=['as text', 'not at all'])
def test_a_list_of_parents_that_is_not_marked_as_a_list_is_refused(tmp_path: Path, marked: str) -> None:
    """Given a defining intersection whose XML is marked as a literal, or not marked, then the build fails naming the
    class: only a collection states parents."""
    text = document(klass('C900001') + klass('C900002', defining('C900001')))
    written = ' rdf:parseType="Collection"'
    assert text.count(written) == 1

    assert_refused(tmp_path, text.replace(written, marked), 'C900002', 'not Collection')


@pytest.mark.parametrize(
    'declared',
    [
        f'<owl:AnnotationProperty rdf:about="{NS}A\uff11"><rdfs:label>Has_Part</rdfs:label></owl:AnnotationProperty>',
        f'<rdf:Description rdf:about="{NS}C9\uff14"><rdfs:label>x</rdfs:label></rdf:Description>',
    ],
    ids=['an association', 'a described subject'],
)
def test_a_declaration_with_a_digit_of_another_script_is_refused(tmp_path: Path, declared: str) -> None:
    """Given a declared code with a fullwidth digit, then the build fails: it would else be read as a subject that is
    no code, and be left out without a word."""
    [code] = re.findall(r'(\w*[\uff11\uff14])"', declared)
    assert_refused(tmp_path, document(klass('C900001') + declared), code, 'other digits')


def test_a_code_with_a_digit_of_another_script_is_refused(tmp_path: Path) -> None:
    """Given a class whose code ends in a fullwidth digit, which no address of the service can name, then the build
    fails."""
    assert_refused(tmp_path, document(klass('C90000\uff14')), 'C90000\uff14')
