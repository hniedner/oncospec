# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the contract and the recordings are read from YAML and JSON: their values are untyped)
"""A2's full view against what EVS's live API answered for the same concepts (nci-sip-mcp's recordings, cut by
scripts/cut_recordings.py into tests/fixtures/recorded/evs-26.09d-concepts.json): field by field, as multisets.

The comparison maps A2's answer to EVS's shape by the rules the data shows (`to_evs`), and every remaining difference
is one entry of `EXPLAINED` with its reason. The test asserts the found differences equal that list exactly, so a
difference that is new, or one that goes away, fails; `test_each_difference_is_what_its_reason_says` checks the
reasons against the data. Fields a recording lacks are not compared (21 of the 31 recordings hold synonyms and
properties, 18 hold definitions).
"""

from collections import Counter
import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from xml.sax.saxutils import escape
from xml.sax.saxutils import quoteattr

from defusedxml import ElementTree
import pytest

from scripts.cut_fixture import NS
from scripts.cut_fixture import licensed_findings
from tests.service_support import ROOT
from tests.service_support import concept_path
from tests.service_support import stored_documents
from tests.store_support import build_state

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi.testclient import TestClient

    from oncospec.store import State
    from tests.store_support import Database

COMMITTED: Final = ROOT / 'tests' / 'fixtures' / 'recorded' / 'evs-26.09d-concepts.json'
FIXTURE_OWL: Final = ROOT / 'tests' / 'fixtures' / 'ncit' / 'ncit-26.09d-fixture.owl'
OWL: Final = '{http://www.w3.org/2002/07/owl#}'
RDF_ABOUT: Final = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about'

type Difference = tuple[str, str, str | None, str | None]  # field, side, the entry's code, the entry's type

# A synonym's axiom qualifiers as EVS names them; a definition's source; every other definition qualifier is listed.
SYNONYM_QUALIFIERS: Final = {'P383': 'termType', 'P384': 'source', 'P385': 'code', 'P386': 'subSource'}
DEFINITION_SOURCE: Final = 'P378'
COMPARED: Final = ('code', 'name', 'conceptStatus', 'active', 'synonyms', 'definitions', 'properties')
# Each difference found over the 31 recorded concepts, with how many, and why. Anything not here fails the test.
EXPLAINED: Final[dict[Difference, int]] = {
    # EVS lists the display name (P107) and the preferred name (P108) among the synonyms, which `to_evs` does, and
    # leaves them out of the properties; A2 keeps both in `properties` (the full view drops nothing, M7).
    ('properties', 'A2 only', 'P107', 'Display_Name'): 9,
    ('properties', 'A2 only', 'P108', 'Preferred_Name'): 21,
    # EVS leaves out the file's rdfs:label, which repeats the preferred name; A2 serves what the file holds.
    ('properties', 'A2 only', 'rdfs:label', 'label'): 21,
    # A field EVS's recordings lack: the file's NHC0, the concept's code, which the full view keeps as an entry.
    ('properties', 'A2 only', 'NHC0', 'code'): 21,
    # EVS writes ASCII quotation marks where the file's text has U+201D; the rest of the value is the same.
    ('properties', 'A2 only', 'P376', 'Term_Browser_Value_Set_Description'): 1,
    ('properties', 'EVS only', 'P376', 'Term_Browser_Value_Set_Description'): 1,
    # EVS derives a `Logical_Definition` property (no code, the value `true`) from a class's owl:equivalentClass; the
    # builder leaves class expressions to the hierarchy milestone (M0.3), so A2 holds nothing for it yet.
    ('properties', 'EVS only', None, 'Logical_Definition'): 5,
}


def recorded() -> dict[str, Any]:
    assert COMMITTED.is_file(), f'{COMMITTED} is not committed'
    return json.loads(COMMITTED.read_text(encoding='utf-8'))


def _rows(entry: dict[str, Any], typed: str | None = None) -> list[dict[str, Any]]:
    """One EVS synonym row per axiom on the entry (one row without qualifiers when it has none)."""
    base = {'name': entry['value'], 'type': typed or entry['type'], 'typeCode': entry['code']}
    return [base | {SYNONYM_QUALIFIERS[q['code']]: q['value'] for q in axiom} for axiom in entry.get('axioms') or [[]]]


def _definition_rows(entry: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for axiom in entry.get('axioms') or [[]]:
        row: dict[str, Any] = {'definition': entry['value'], 'code': entry['code'], 'type': entry['type']}
        for qualifier in axiom:
            if qualifier['code'] == DEFINITION_SOURCE:
                row['source'] = qualifier['value']
        others = [q for q in axiom if q['code'] != DEFINITION_SOURCE]
        if others:
            row['qualifiers'] = others
        rows.append(row)
    return rows


def to_evs(concept: dict[str, Any]) -> dict[str, Any]:
    """A2's full view in EVS's shape: P108 and P107 among the synonyms, one synonym and one definition row per axiom,
    `DEFAULT` for no status, `active` as a stage that is not `retired`, properties as code, type and value."""
    assert len(concept.get('status', [])) <= 1, 'EVS has one status; the file holds several'
    properties = concept['properties']
    return {
        'code': concept['code'],
        'name': concept['name'],
        'conceptStatus': concept['status'][0] if 'status' in concept else 'DEFAULT',
        'active': concept['stage'] != 'retired',
        'synonyms': [row for entry in concept['synonyms'] for row in _rows(entry)]
        + [row for entry in properties if entry['code'] in ('P107', 'P108') for row in _rows(entry)],
        'definitions': [row for entry in concept['definitions'] for row in _definition_rows(entry)],
        'properties': [{key: entry[key] for key in ('code', 'type', 'value')} for entry in properties],
    }


def _entry_of(row: dict[str, Any], field: str) -> tuple[str | None, str | None]:
    return (row.get('typeCode') if field == 'synonyms' else row.get('code')), row.get('type')


def _row_differences(field: str, ours: list[dict[str, Any]], theirs: list[dict[str, Any]]) -> Counter[Difference]:
    """The rows only one side holds, one each, by side, code and type (rows compared as multisets)."""
    ours_only = Counter(json.dumps(row, sort_keys=True) for row in ours)
    theirs_only = Counter(json.dumps(row, sort_keys=True) for row in theirs)
    found: Counter[Difference] = Counter()
    for side, rows in (('A2 only', ours_only - theirs_only), ('EVS only', theirs_only - ours_only)):
        for row in rows.elements():
            found[(field, side, *_entry_of(json.loads(row), field))] += 1
    return found


def found_differences(concept: dict[str, Any], evs: dict[str, Any]) -> Counter[Difference]:
    """Every field of the recorded body, compared with A2's mapped answer: a scalar that differs is one difference
    (field, `differs`); the rows of a list field that only one side holds are one each (`_row_differences`)."""
    mapped = to_evs(concept)
    found: Counter[Difference] = Counter()
    for field, value in evs.items():
        if field not in COMPARED:
            continue  # the hierarchy, roles and associations are compared below, from the state's own files
        if field in ('synonyms', 'definitions', 'properties'):
            found += _row_differences(field, mapped[field], value)
        elif mapped[field] != value:
            found[(field, 'differs', None, None)] += 1
    return found


def full_views(client: TestClient) -> dict[str, dict[str, Any]]:
    views: dict[str, dict[str, Any]] = {}
    for code in recorded()['concepts']:
        response = client.get(concept_path(code), params={'view': 'full'})
        assert response.status_code == 200, code
        assert 'concept' in response.json(), code
        views[code] = response.json()['concept']
    return views


def test_a2s_full_view_differs_from_evs_in_exactly_the_explained_ways(client: TestClient) -> None:
    """Given the 31 fixture concepts and EVS's recordings of them, when A2's full view is mapped to EVS's shape and
    compared field by field (code, name, conceptStatus, active, and synonyms, definitions and properties as
    multisets), then the differences found are exactly `EXPLAINED`, each with its count."""
    cut = recorded()
    assert len(cut['concepts']) == 31
    found: Counter[Difference] = Counter()

    for code, concept in full_views(client).items():
        found += found_differences(concept, cut['concepts'][code]['body'])

    assert dict(found) == EXPLAINED


def test_each_difference_is_what_its_reason_says(client: TestClient, database: Database, loaded: State) -> None:
    """Given the explained differences, then the data bears out each reason: the file's rdfs:label repeats the name;
    no recording holds an NHC0 property, and A2's holds the concept's code; the xRef rows carry the file's hasDbXref
    values; the P376 values differ only by U+201D against an ASCII quote;
    every concept with a Logical_Definition row has an owl:equivalentClass in the fixture, and the row is `true`."""
    cut = recorded()['concepts']
    views = full_views(client)
    stored = stored_documents(database, loaded)
    equivalent = {
        element.get(RDF_ABOUT, '').removeprefix(NS)
        for element in ElementTree.parse(FIXTURE_OWL).iter()
        if element.tag == f'{OWL}Class' and element.find(f'{OWL}equivalentClass') is not None
    }
    for code, view in views.items():
        body = cut[code]['body']
        entries = stored[code]['annotations']
        labels = [e['value'] for e in entries if e['code'] == 'rdfs:label']
        assert labels == [view['name']], code
        evs_properties = body.get('properties', [])
        if 'properties' not in body:
            continue
        assert [e['value'] for e in entries if e['code'] == 'NHC0'] == [code], code
        assert not [p for p in evs_properties if p.get('code') == 'NHC0'], code
        assert [e['value'] for e in entries if e['code'] == 'oboInOwl:hasDbXref'] == [
            p['value'] for p in evs_properties if p['type'] == 'xRef'
        ], code
        assert [e['value'].replace('\u201d', '"') for e in entries if e['code'] == 'P376'] == [
            p['value'] for p in evs_properties if p.get('code') == 'P376'
        ], code
        logical = [p for p in evs_properties if p['type'] == 'Logical_Definition']
        assert all(p['value'] == 'true' and 'code' not in p for p in logical), code
        assert not logical or code in equivalent, code


def by_code(lines: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for line in lines:
        grouped.setdefault(line['code'], []).append(line)
    return grouped


def test_the_states_parents_roles_and_associations_agree_with_evs_where_it_recorded_them(tmp_path: Path) -> None:
    """Given the fixture built and EVS's recordings of its 31 concepts, then for each concept whose recording holds
    the field: the parents are the recorded codes, each with EVS's `defining` flag (EVS leaves it out for false); the
    state's own roles (role, target) are among the recorded ones, which EVS completes with the ancestors'; and the
    associations are the recorded (code, target) pairs.

    Not compared here, because they need the full release: `children`, `leaf`, the inherited roles, `inverseRoles`
    and `inverseAssociations` (PR F's run over the full release compares them)."""
    state = build_state(tmp_path / 'state')
    ours = {
        field: by_code([json.loads(line) for line in (state / f'{field}.jsonl').read_text('utf-8').splitlines()])
        for field in ('parents', 'roles', 'associations')
    }
    compared = Counter()

    for code, concept in recorded()['concepts'].items():
        body = concept['body']
        if 'parents' in body:
            compared['parents'] += 1
            theirs = sorted((e['code'], e.get('defining', False)) for e in body['parents'])
            assert sorted((p['parent'], p['defining']) for p in ours['parents'].get(code, [])) == theirs, code
        if 'roles' in body:
            compared['roles'] += 1
            own = {(r['role'], r['target']) for r in ours['roles'].get(code, [])}
            assert own <= {(e['code'], e['relatedCode']) for e in body['roles']}, code
        if 'associations' in body:
            compared['associations'] += 1
            theirs = sorted((e['code'], e['relatedCode']) for e in body['associations'])
            assert sorted((a['association'], a['target']) for a in ours['associations'].get(code, [])) == theirs, code

    assert compared == {'parents': 21, 'roles': 10, 'associations': 14}


def test_the_recorded_statuses_differ_from_the_releases_in_exactly_deprecated_concept(
    tmp_path: Path,
) -> None:
    """Given the fixture release's `Concept_Status-enum` and the statuses EVS recorded, then the release lists
    `Deprecated_Concept` and EVS does not, and EVS lists nothing the release lacks."""
    state = build_state(tmp_path / 'state')
    release = set(json.loads((state / 'release.json').read_text(encoding='utf-8'))['conceptStatuses'])
    evs = set(recorded()['conceptStatuses'])

    assert release - evs == {'Deprecated_Concept'}
    assert evs - release == set()


def as_owl(cut: dict[str, Any]) -> str:
    """The cut's concepts as an OWL document in the release's shape, for `licensed_findings`: a class per concept with
    its contributing sources (P322) and ICD-O-3 codes (P334), and an axiom per synonym and definition row with its
    term source (P384), subsource (P386) and definition source (P378). It sees these places only, the ones the rules
    of `licensed_findings` read; it cannot see licensed text elsewhere in a value."""

    def element(tag: str, value: str) -> str:
        return f'<th:{tag}>{escape(value)}</th:{tag}>'

    parts: list[str] = []
    for code, concept in cut['concepts'].items():
        body = concept['body']
        about = quoteattr(f'{NS}{code}')
        classes = ''.join(
            element(row['code'], row['value'])
            for row in body.get('properties', [])
            if row.get('code') in ('P322', 'P334')
        )
        axioms = ''.join(
            element(tag, row[key])
            for field, tag, key in (
                ('synonyms', 'P384', 'source'),
                ('synonyms', 'P386', 'subSource'),
                ('definitions', 'P378', 'source'),
            )
            for row in body.get(field, [])
            if key in row
        )
        parts.append(f'<owl:Class rdf:about={about}>{classes}</owl:Class>')
        parts.append(f'<owl:Axiom><owl:annotatedSource rdf:resource={about}/>{axioms}</owl:Axiom>')
    return (
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        f'xmlns:owl="http://www.w3.org/2002/07/owl#" xmlns:th="{NS}">{"".join(parts)}</rdf:RDF>'
    )


def test_the_recordings_hold_no_licensed_content() -> None:
    """Given the committed recordings, when the fixture's licence rules run over them, then they find nothing."""
    assert licensed_findings(as_owl(recorded())) == []


@pytest.mark.parametrize(
    ('field', 'row'),
    [
        ('synonyms', {'name': 'x', 'source': 'MedDRA-FAKE'}),
        ('synonyms', {'name': 'x', 'source': 'NCI', 'subSource': 'ICD-FAKE'}),
        ('definitions', {'definition': 'x', 'source': 'SNOMED-FAKE'}),
        ('properties', {'code': 'P322', 'type': 'Contributing_Source', 'value': 'LOINC-FAKE'}),
        ('properties', {'code': 'P334', 'type': 'ICD-O-3_Code', 'value': 'FAKE'}),
    ],
)
def test_the_licence_check_over_the_recordings_finds_licensed_content_where_it_looks(
    field: str, row: dict[str, Any]
) -> None:
    """Given a recording with an obviously fake licensed source in a synonym, a definition or a property, then the
    check finds it: the check over the committed recordings can fail."""
    cut = {'concepts': {'C1': {'body': {field: [row]}}}}

    assert len(licensed_findings(as_owl(cut))) == 1
