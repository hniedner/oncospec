# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of the built state's annotation entries (#40): every annotation of a class is kept, NHC0 too, `type` is the
label the release declares for the property, and readers find an entry by its `code`, whatever its `type` says. The
release is synthetic: it declares each property with a label unlike its local name."""

import functools
import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from fastapi.testclient import TestClient
import pytest

from oncospec import queries
from oncospec.ncit import build
from oncospec.service import create_app
from oncospec.states import BuildError
from tests.ncit_support import DEPRECATED
from tests.ncit_support import NS
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import link
from tests.ncit_support import parent
from tests.ncit_support import write_history
from tests.service_support import concept_path
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    import asyncpg

    from tests.service_support import Reader
    from tests.store_support import Database

RDFS_LABEL: Final = 'http://www.w3.org/2000/01/rdf-schema#label'
RDFS_COMMENT: Final = 'http://www.w3.org/2000/01/rdf-schema#comment'
OWL_DEPRECATED: Final = 'http://www.w3.org/2002/07/owl#deprecated'
XREF: Final = 'http://www.geneontology.org/formats/oboInOwl#hasDbXref'
RETIRED: Final = 'C900001'
ROOT_CODE: Final = 'C900002'

# Each property's IRI (or local name) and the label it is declared with, none of them the name its code suggests.
LABELS: Final = {
    'NHC0': 'code',
    'P90': 'Label_of_P90',
    'P97': 'Label_of_P97',
    'P108': 'Label_of_P108',
    'P310': 'Label_of_P310',
    XREF: 'xRef',
    RDFS_LABEL: 'Name',
    RDFS_COMMENT: 'Note',
    OWL_DEPRECATED: 'Obsolete',
}
ENUM: Final = (
    f'    <rdfs:Datatype rdf:about="{NS}Concept_Status-enum"><owl:equivalentClass><rdfs:Datatype><owl:oneOf>'
    '<rdf:Description><rdf:type rdf:resource="http://www.w3.org/1999/02/22-rdf-syntax-ns#List"/>'
    '<rdf:first>Retired_Concept</rdf:first>'
    '<rdf:rest rdf:resource="http://www.w3.org/1999/02/22-rdf-syntax-ns#nil"/></rdf:Description>'
    '</owl:oneOf></rdfs:Datatype></owl:equivalentClass></rdfs:Datatype>\n'
)
ANNOTATIONS: Final = (
    '<P108>Retired Thing</P108><P90>Old Gadget</P90><P97>A thing.</P97><P310>Retired_Concept</P310>'
    '<oboInOwl:hasDbXref xmlns:oboInOwl="http://www.geneontology.org/formats/oboInOwl#">X:1</oboInOwl:hasDbXref>'
    f'<rdfs:comment>Kept.</rdfs:comment><rdfs:label>Retired Thing</rdfs:label>{DEPRECATED}'
)


def _release(labels: dict[str, str]) -> str:
    """A release declaring `labels` (and A8), with a retired, deprecated concept below a root, holding one annotation
    of each property and an A8 to the root."""
    declared = ''.join(declaration('owl:AnnotationProperty', about, label) for about, label in labels.items())
    declared += declaration('owl:AnnotationProperty', 'A8', 'Label_of_A8')
    classes = klass(RETIRED, parent(ROOT_CODE), link('A8', ROOT_CODE), ANNOTATIONS)
    return document(declared + ENUM + classes + klass(ROOT_CODE, '<P108>Root Thing</P108>'))


def _entries(state: Path, code: str) -> list[dict[str, Any]]:
    lines = (state / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()
    return next(row['annotations'] for row in map(json.loads, lines) if row['code'] == code)


def test_every_entry_is_typed_by_the_label_its_property_is_declared_with_nhc0_too(tmp_path: Path) -> None:
    """Given each property declared with a label, NHC0 and the non-P ones too, then the concept's entries are all its
    annotations but the A-links, in the file's order, NHC0 with the concept's code, each `type` the declared label."""
    state = build_document(tmp_path, _release(LABELS))

    assert [(e['code'], e['type'], e['value']) for e in _entries(state, RETIRED)] == [
        ('P108', 'Label_of_P108', 'Retired Thing'),
        ('P90', 'Label_of_P90', 'Old Gadget'),
        ('P97', 'Label_of_P97', 'A thing.'),
        ('P310', 'Label_of_P310', 'Retired_Concept'),
        ('oboInOwl:hasDbXref', 'xRef', 'X:1'),
        ('rdfs:comment', 'Note', 'Kept.'),
        ('rdfs:label', 'Name', 'Retired Thing'),
        ('owl:deprecated', 'Obsolete', 'true'),
        ('NHC0', 'code', RETIRED),
    ]


def test_a_property_the_release_does_not_declare_is_typed_by_its_local_name(tmp_path: Path) -> None:
    """Given hasDbXref, rdfs:comment, rdfs:label, owl:deprecated and NHC0 without a declaration, then each entry's
    `type` is the property's local name."""
    undeclared = {XREF, RDFS_LABEL, RDFS_COMMENT, OWL_DEPRECATED, 'NHC0'}
    state = build_document(tmp_path, _release({k: v for k, v in LABELS.items() if k not in undeclared}))

    types = {e['code']: e['type'] for e in _entries(state, RETIRED)}

    assert [types[c] for c in ('oboInOwl:hasDbXref', 'rdfs:comment', 'rdfs:label', 'owl:deprecated', 'NHC0')] == [
        'hasDbXref',
        'comment',
        'label',
        'deprecated',
        'NHC0',
    ]


@pytest.mark.parametrize('about', ['P108', 'NHC0', XREF, RDFS_LABEL, OWL_DEPRECATED])
def test_an_annotation_property_declared_with_two_labels_fails_the_build(tmp_path: Path, about: str) -> None:
    """Given a property declared with two labels, then the build fails naming it: neither is picked."""
    body = declaration('owl:AnnotationProperty', about, 'one', 'two') + klass(ROOT_CODE)
    source = tmp_path / 'source.owl'
    _ = source.write_text(document(body), encoding='utf-8')

    with pytest.raises(BuildError) as refusal:
        build(source, tmp_path / 'state', history=None)

    assert about.rsplit('#', 1)[-1] in str(refusal.value)
    assert 'label' in str(refusal.value)


def test_a_deprecation_under_another_label_is_still_read_by_the_build(tmp_path: Path) -> None:
    """Given owl:deprecated declared as `Obsolete` and a deprecated code merged into another, then the build does not
    count it as active, and names are still those of P108 and P90."""
    history = write_history(tmp_path, f'{RETIRED}|merge|30-Nov-20|{ROOT_CODE}')

    state = build_document(tmp_path, _release(LABELS), history=history)

    release = json.loads((state / 'release.json').read_text(encoding='utf-8'))
    assert release.get('history', {}).get('activeWithMerge') == []
    names = [json.loads(line) for line in (state / 'names.jsonl').read_text(encoding='utf-8').splitlines()]
    assert [(n['code'], n['kind'], n['text']) for n in names] == [
        (RETIRED, 'P108', 'Retired Thing'),
        (RETIRED, 'P90', 'Old Gadget'),
        (ROOT_CODE, 'P108', 'Root Thing'),
    ]


@pytest.fixture
def relabelled(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the release declaring `LABELS`."""
    del reader
    _ = load_current(database, build_document(tmp_path, _release(LABELS)))
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def _get(client: TestClient, path: str, **params: str) -> dict[str, Any]:
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_full_view_lists_the_nhc0_entry_among_the_properties(relabelled: TestClient) -> None:
    concept = _get(relabelled, concept_path(RETIRED), view='full')['concept']

    assert {'code': 'NHC0', 'type': 'code', 'value': RETIRED} in concept['properties']


def test_the_summary_and_the_grouping_go_by_code_whatever_the_types_say(relabelled: TestClient) -> None:
    """Given odd labels, then the summary is the code, the P108 name, the P310 status and `deprecated` alone (NHC0 adds
    nothing to it), and the full view's synonyms are P90 and its definitions P97."""
    summary = _get(relabelled, concept_path(RETIRED))['concept']
    full = _get(relabelled, concept_path(RETIRED), view='full')['concept']

    assert summary == {'code': RETIRED, 'name': 'Retired Thing', 'status': ['Retired_Concept'], 'deprecated': True}
    assert [e['code'] for e in full['synonyms']] == ['P90']
    assert [e['code'] for e in full['definitions']] == ['P97']


def test_lists_state_a_relabelled_deprecation_as_inactive(relabelled: TestClient) -> None:
    """Given the deprecated concept as a child (A4) of the root and as the source of an A8 to it (A5), then both items
    carry its name, and A4's says it is not active."""
    (child,) = _get(relabelled, f'{concept_path(ROOT_CODE)}/children')['children']
    (related,) = _get(relabelled, f'{concept_path(ROOT_CODE)}/relationships')['relationships']

    assert (child['code'], child['name'], child['active']) == (RETIRED, 'Retired Thing', False)
    assert (related['concept']['code'], related['concept']['name']) == (RETIRED, 'Retired Thing')
    assert related['concept']['deprecated'] is True


def test_search_and_its_filters_go_by_code_whatever_the_types_say(database: Database, tmp_path: Path) -> None:
    """Given odd labels, then A8's read still matches the synonym, and filters by status (P310), by property code and
    value, and by value set (A8)."""
    state = load_current(database, build_document(tmp_path, _release(LABELS)))

    async def found(connection: asyncpg.Connection) -> list[list[str]]:
        search = functools.partial(queries.search, connection, state, text='gadget', match='prefix', limit=10)
        pages = [
            await search(),
            await search(status='Retired_Concept'),
            await search(prop='P97', value='A thing.'),
            await search(value_set=ROOT_CODE),
        ]
        return [[hit.code for hit in page.hits] for page in pages]

    assert database.run(found) == [[RETIRED]] * 4


def test_the_nhc0_entry_keeps_the_datatype_the_file_writes(tmp_path: Path) -> None:
    """Given NHC0 written with an rdf:datatype, then its entry holds that datatype, as every other entry does."""
    string = 'http://www.w3.org/2001/XMLSchema#string'
    text = _release(LABELS).replace(f'<NHC0>{RETIRED}</NHC0>', f'<NHC0 rdf:datatype="{string}">{RETIRED}</NHC0>')
    assert f'rdf:datatype="{string}">{RETIRED}</NHC0>' in text
    state = build_document(tmp_path, text)

    assert [e.get('datatype') for e in _entries(state, RETIRED) if e['code'] == 'NHC0'] == [string]
