"""compare_release and release_reader (#85, row 6): the release file read on its own, and the service compared.

The OWL snippets are written by hand from the OWL 2 RDF/XML mapping and the shape of Thesaurus.owl; the HTTP side
is a stub server in this process that answers what a test gives it.
"""

from __future__ import annotations

from collections import Counter
import copy
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
import json
import random
import socket
import threading
from typing import TYPE_CHECKING
from typing import ClassVar
from typing import NamedTuple
from typing import cast
from typing import final
from typing import override
import xml.etree.ElementTree as ET

import pytest

from scripts import compare_release as cr
from scripts import release_reader as rr

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

N = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
BOOLEAN = 'http://www.w3.org/2001/XMLSchema#boolean'
BASE = '/terminology/ncit@26.09d'
TOP = f'{BASE}/top-concepts'
STATE = {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}

HEAD = """<?xml version="1.0"?>
<rdf:RDF xmlns="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#"
     xml:base="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl"
     xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
     xmlns:owl="http://www.w3.org/2002/07/owl#"
     xmlns:oboInOwl="http://www.geneontology.org/formats/oboInOwl#"
     xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
     xmlns:dc="http://purl.org/dc/elements/1.1/">
    <owl:Ontology rdf:about="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl">
        <dc:date>September 28, 2026</dc:date>
        <owl:versionInfo>26.09d</owl:versionInfo>
    </owl:Ontology>
"""

DECLARATIONS = """
    <owl:AnnotationProperty rdf:about="#NHC0"><rdfs:label>code</rdfs:label></owl:AnnotationProperty>
    <owl:AnnotationProperty rdf:about="#P90"><rdfs:label>FULL_SYN</rdfs:label></owl:AnnotationProperty>
    <owl:AnnotationProperty rdf:about="#P97"><rdfs:label>DEFINITION</rdfs:label></owl:AnnotationProperty>
    <owl:AnnotationProperty rdf:about="#P106"><rdfs:label>Semantic_Type</rdfs:label></owl:AnnotationProperty>
    <owl:AnnotationProperty rdf:about="#P108"><rdfs:label>Preferred_Name</rdfs:label></owl:AnnotationProperty>
    <owl:AnnotationProperty rdf:about="#P310"><rdfs:label>Concept_Status</rdfs:label></owl:AnnotationProperty>
    <owl:AnnotationProperty rdf:about="#P383"><rdfs:label>term-group</rdfs:label></owl:AnnotationProperty>
    <owl:AnnotationProperty rdf:about="#P384"><rdfs:label>term-source</rdfs:label></owl:AnnotationProperty>
    <owl:AnnotationProperty rdf:about="#A8"><rdfs:label>Concept_In_Subset</rdfs:label></owl:AnnotationProperty>
    <owl:AnnotationProperty rdf:about="http://www.geneontology.org/formats/oboInOwl#hasDbXref">
        <rdfs:label>xRef</rdfs:label>
    </owl:AnnotationProperty>
    <rdf:Description rdf:about="http://www.w3.org/2000/01/rdf-schema#label"><rdfs:label>label</rdfs:label></rdf:Description>
    <owl:ObjectProperty rdf:about="#R100"><rdfs:label>Has_Site</rdfs:label></owl:ObjectProperty>
"""

# C1 a root with an empty, qualified annotation; C2 a child of C1 with a qualified synonym; C3 deprecated, in the
# subset C2; C4 with both parent edges to C2, stated ones to C1, C9 and C10 (named, never declared), and roles
# directly, in an intersection and in a union inside it (with C7, named nowhere else); C5 without a name below C4,
# with an intersection in its rdfs:subClassOf; C8 annotated by an rdf:Description but never declared.
CLASSES = """
    <owl:Class rdf:about="#C1">
        <NHC0>C1</NHC0>
        <P108>Root</P108>
        <P363/>
        <rdfs:label>Root</rdfs:label>
    </owl:Class>
    <owl:Axiom>
        <owl:annotatedSource rdf:resource="#C1"/>
        <owl:annotatedProperty rdf:resource="#P363"/>
        <owl:annotatedTarget></owl:annotatedTarget>
        <P383>X</P383>
    </owl:Axiom>
    <owl:Class rdf:about="#C2">
        <rdfs:subClassOf rdf:resource="#C1"/>
        <NHC0>C2</NHC0>
        <P108>Child</P108>
        <P310>Header_Concept</P310>
        <P90>Child</P90>
        <P90>Kid</P90>
        <P97>A concept below the root.</P97>
        <oboInOwl:hasDbXref>X:1</oboInOwl:hasDbXref>
    </owl:Class>
    <owl:Axiom>
        <owl:annotatedSource rdf:resource="#C2"/>
        <owl:annotatedProperty rdf:resource="#P90"/>
        <owl:annotatedTarget>Child</owl:annotatedTarget>
        <P383>PT</P383>
        <P384>NCI</P384>
    </owl:Axiom>
    <owl:Axiom>
        <owl:annotatedSource rdf:resource="#C2"/>
        <owl:annotatedProperty rdf:resource="#P90"/>
        <owl:annotatedTarget>Child</owl:annotatedTarget>
        <P383>SY</P383>
    </owl:Axiom>
    <owl:Class rdf:about="#C3">
        <rdfs:subClassOf rdf:resource="#C1"/>
        <owl:disjointWith rdf:resource="#C2"/>
        <owl:disjointWith rdf:resource="#C4"/>
        <A8 rdf:resource="#C2"/>
        <P108>Gone</P108>
        <P310>Retired_Concept</P310>
        <P310>Obsolete_Concept</P310>
        <owl:deprecated rdf:datatype="http://www.w3.org/2001/XMLSchema#boolean">true</owl:deprecated>
    </owl:Class>
    <owl:Class rdf:about="#C4">
        <rdfs:subClassOf rdf:resource="#C1"/>
        <owl:equivalentClass>
            <owl:Class>
                <owl:intersectionOf rdf:parseType="Collection">
                    <rdf:Description rdf:about="#C2"/>
                    <owl:Restriction>
                        <owl:onProperty rdf:resource="#R100"/>
                        <owl:someValuesFrom rdf:resource="#C3"/>
                    </owl:Restriction>
                    <owl:Class>
                        <owl:unionOf rdf:parseType="Collection">
                            <rdf:Description rdf:about="#C7"/>
                            <owl:Restriction>
                                <owl:onProperty rdf:resource="#R100"/>
                                <owl:someValuesFrom rdf:resource="#C1"/>
                            </owl:Restriction>
                        </owl:unionOf>
                    </owl:Class>
                </owl:intersectionOf>
            </owl:Class>
        </owl:equivalentClass>
        <rdfs:subClassOf rdf:resource="#C2"/>
        <rdfs:subClassOf>
            <owl:Restriction>
                <owl:onProperty rdf:resource="#R100"/>
                <owl:someValuesFrom rdf:resource="#C2"/>
            </owl:Restriction>
        </rdfs:subClassOf>
        <rdfs:subClassOf rdf:resource="#C9"/>
        <rdfs:subClassOf rdf:resource="#C10"/>
        <P108>Defined</P108>
    </owl:Class>
    <owl:Class rdf:about="#C5">
        <rdfs:subClassOf rdf:resource="#C4"/>
        <rdfs:subClassOf>
            <owl:Class>
                <owl:intersectionOf rdf:parseType="Collection">
                    <rdf:Description rdf:about="#C3"/>
                    <owl:Restriction>
                        <owl:onProperty rdf:resource="#R100"/>
                        <owl:someValuesFrom rdf:resource="#C1"/>
                    </owl:Restriction>
                </owl:intersectionOf>
            </owl:Class>
        </rdfs:subClassOf>
        <P90>Nameless</P90>
    </owl:Class>
    <rdf:Description rdf:about="#C8"><P90>Described only</P90></rdf:Description>
    <rdf:Description rdf:about="#C5"><P97>Added apart.</P97></rdf:Description>
    <rdf:Description rdf:about="#term-group"><P97>Not a concept.</P97></rdf:Description>
    <rdf:Description><rdfs:comment>Anonymous, so about nothing.</rdfs:comment></rdf:Description>
"""


def owl(tmp_path: Path, body: str, name: str = 'Thesaurus.owl') -> Path:
    path = tmp_path / name
    _ = path.write_text(f'{HEAD}{DECLARATIONS}{body}</rdf:RDF>\n', encoding='utf-8')
    return path


@pytest.fixture
def release(tmp_path: Path) -> rr.Release:
    return rr.read_release(owl(tmp_path, CLASSES))


# The release file, read on its own.


def test_the_release_names_its_version_and_date(release: rr.Release) -> None:
    assert (release.version, release.date) == ('26.09d', 'September 28, 2026')
    assert sorted(release.concepts, key=rr.order) == ['C1', 'C2', 'C3', 'C4', 'C5']


def test_a_concept_and_the_items_of_it_hold_its_semantic_types_in_file_order_with_repeats(tmp_path: Path) -> None:
    """Given a concept whose P106 values are in no alphabetical order, one of them twice, and one without a P106,
    then the view and the list item the reader gives hold `semanticTypes` as the file writes them for the first and no
    such member for the second (#159)."""
    types = ('Zeta Type', 'Alpha Type', 'Zeta Type')
    values = ''.join(f'<P106>{kind}</P106>' for kind in types)
    body = f'<owl:Class rdf:about="#C1">{values}</owl:Class><owl:Class rdf:about="#C2"/>'

    read = rr.read_release(owl(tmp_path, body))

    for held in (rr.concept_view(read, 'C1'), rr.item(read, 'C1')):
        assert held.get('semanticTypes') == list(types)
    assert 'semanticTypes' not in rr.concept_view(read, 'C2') | rr.item(read, 'C2')


def test_an_annotation_carries_each_axiom_on_it_as_a_list_of_qualifiers(release: rr.Release) -> None:
    view = rr.concept_view(release, 'C2')
    child = {'code': 'P90', 'type': 'FULL_SYN', 'value': 'Child'}
    pt = [
        {'code': 'P383', 'type': 'term-group', 'value': 'PT'},
        {'code': 'P384', 'type': 'term-source', 'value': 'NCI'},
    ]
    sy = [{'code': 'P383', 'type': 'term-group', 'value': 'SY'}]
    assert view['synonyms'] == [{**child, 'axioms': [pt, sy]}, {'code': 'P90', 'type': 'FULL_SYN', 'value': 'Kid'}]
    assert view['definitions'] == [{'code': 'P97', 'type': 'DEFINITION', 'value': 'A concept below the root.'}]


def test_every_other_annotation_is_a_property_named_by_its_code_and_label(release: rr.Release) -> None:
    view = rr.concept_view(release, 'C2')
    assert view['properties'] == [
        {'code': 'NHC0', 'type': 'code', 'value': 'C2'},
        {'code': 'P108', 'type': 'Preferred_Name', 'value': 'Child'},
        {'code': 'P310', 'type': 'Concept_Status', 'value': 'Header_Concept'},
        {'code': 'oboInOwl:hasDbXref', 'type': 'xRef', 'value': 'X:1'},
    ]
    assert {key: view[key] for key in ('code', 'name', 'status')} == {
        'code': 'C2',
        'name': 'Child',
        'status': ['Header_Concept'],
    }


def test_an_empty_annotation_has_an_empty_value_and_keeps_its_axiom(release: rr.Release) -> None:
    properties = cast('list[object]', rr.concept_view(release, 'C1')['properties'])
    qualifier = {'code': 'P383', 'type': 'term-group', 'value': 'X'}
    assert {'code': 'P363', 'type': 'P363', 'value': '', 'axioms': [[qualifier]]} in properties


def test_a_deprecated_class_is_deprecated_and_retired_and_keeps_the_entry(release: rr.Release) -> None:
    view = rr.concept_view(release, 'C3')
    assert view['deprecated'] is True
    assert view['stage'] == 'retired'
    assert view['status'] == ['Retired_Concept', 'Obsolete_Concept']
    deprecated = {'code': 'owl:deprecated', 'type': 'deprecated', 'value': 'true', 'datatype': BOOLEAN}
    assert deprecated in cast('list[object]', view['properties'])
    assert rr.item(release, 'C3') == {
        'code': 'C3',
        'name': 'Gone',
        'status': ['Retired_Concept', 'Obsolete_Concept'],
        'deprecated': True,
        'stage': 'retired',
    }
    assert rr.item(release, 'C1') == {'code': 'C1', 'name': 'Root', 'stage': 'active'}


@pytest.mark.parametrize(
    ('statuses', 'deprecated', 'expected'),
    [
        ([], False, 'active'),
        (['Header_Concept', 'Provisional_Concept'], False, 'active'),
        (['Deprecated_Concept'], False, 'deprecated'),
        (['Obsolete_Concept', 'Deprecated_Concept'], False, 'obsolete'),
        (['Obsolete_Concept', 'Retired_Concept'], False, 'retired'),
        (['Obsolete_Concept'], True, 'retired'),
    ],
)
def test_the_stage_is_the_furthest_the_mark_and_the_statuses_reach(
    statuses: list[str], deprecated: bool, expected: str
) -> None:
    assert rr.stage(statuses, deprecated=deprecated) == expected


def test_a_class_without_a_name_has_none_and_takes_a_description_s_annotations(release: rr.Release) -> None:
    view = rr.concept_view(release, 'C5')
    assert 'name' not in view
    assert view['definitions'] == [{'code': 'P97', 'type': 'DEFINITION', 'value': 'Added apart.'}]
    assert rr.item(release, 'C5') == {'code': 'C5', 'stage': 'active'}


def test_the_first_paths_go_through_each_parent_also_through_one_that_is_a_root(tmp_path: Path) -> None:
    """Given C1 below C2, which has two roots above it, and below the root C5, when its paths are read, then the first
    is through C2, the second is C5's, and the other through C2 comes last."""

    def below(code: str, *parents: str) -> str:
        named = ''.join(f'<rdfs:subClassOf rdf:resource="#{parent}"/>' for parent in parents)
        return f'<owl:Class rdf:about="#{code}">{named}</owl:Class>'

    body = below('C1', 'C2', 'C5') + below('C2', 'C3', 'C4') + ''.join(map(below, ('C3', 'C4', 'C5')))
    read = rr.read_release(owl(tmp_path, body))

    assert rr.paths(read, 'C1') == [['C1', 'C2', 'C3'], ['C1', 'C5'], ['C1', 'C2', 'C4']]


def test_parents_carry_the_stated_and_the_defining_edge_by_code_number(release: rr.Release) -> None:
    assert rr.related(release, rr.parents(release, 'C4')) == [
        {'code': 'C1', 'name': 'Root', 'stage': 'active', 'childCount': 3, 'edges': ['stated']},
        {
            **{'code': 'C2', 'name': 'Child', 'status': ['Header_Concept'], 'stage': 'active'},
            **{'childCount': 1, 'edges': ['stated', 'defining']},
        },
        {'code': 'C9', 'edges': ['stated']},
        {'code': 'C10', 'edges': ['stated']},
    ]
    children = rr.related(release, release.children['C2'])
    assert [(child['code'], child['edges']) for child in children] == [('C4', ['stated', 'defining'])]


def test_the_top_concepts_are_the_classes_without_a_parent_edge_by_code_number(tmp_path: Path) -> None:
    defined = '<owl:equivalentClass><owl:Class><owl:intersectionOf rdf:parseType="Collection">'
    defined += '<rdf:Description rdf:about="#C9"/></owl:intersectionOf></owl:Class></owl:equivalentClass>'
    classes = (
        '<owl:Class rdf:about="#C10"/><owl:Class rdf:about="#C9"/>'
        + '<owl:Class rdf:about="#C2"><rdfs:subClassOf rdf:resource="#C9"/></owl:Class>'
        + f'<owl:Class rdf:about="#C3">{defined}</owl:Class>'
        + '<owl:Class rdf:about="#C4"><rdfs:subClassOf rdf:resource="#C5"/></owl:Class>'
    )
    assert rr.top_concepts(rr.read_release(owl(tmp_path, classes))) == [
        {'code': 'C9', 'stage': 'active', 'childCount': 2},
        {'code': 'C10', 'stage': 'active', 'childCount': 0},
    ]


def test_a_named_class_inside_a_union_or_a_subclass_intersection_is_no_parent(release: rr.Release) -> None:
    assert 'C7' not in rr.parents(release, 'C4')
    assert rr.parents(release, 'C5') == {'C4': ['stated']}


def test_ancestors_and_descendants_stand_at_the_fewest_edges(release: rr.Release) -> None:
    ancestors = rr.reached(release, 'C5', None)
    assert [(a['code'], a['depth']) for a in ancestors] == [('C4', 1), ('C1', 2), ('C2', 2), ('C9', 2), ('C10', 2)]
    assert ancestors[3] == {'code': 'C9', 'depth': 2}
    descendants = rr.reached(release, 'C1', release.children)
    assert [(d['code'], d['depth']) for d in descendants] == [('C2', 1), ('C3', 1), ('C4', 1), ('C5', 2)]


def test_paths_reach_every_root_step_by_step_by_code_number(release: rr.Release) -> None:
    assert rr.paths(release, 'C5') == [
        ['C5', 'C4', 'C1'],
        ['C5', 'C4', 'C2', 'C1'],
        ['C5', 'C4', 'C9'],
        ['C5', 'C4', 'C10'],
    ]
    assert rr.paths(release, 'C1') == [['C1']]
    page = rr.path_concepts(release, [['C5', 'C4', 'C10']])
    assert [(concept['code'], concept.get('childCount')) for concept in page] == [('C4', 1), ('C5', 0), ('C10', None)]


def test_a_role_states_its_place_inside_an_intersection_and_a_union(release: rr.Release) -> None:
    outgoing = [row for row in rr.relationships(release, 'C4') if row['direction'] == 'outgoing']
    places = [
        (cast('rr.Item', row['concept'])['code'], row['in'], row['expression'], row['nesting']) for row in outgoing
    ]
    intersection = {'operator': 'intersectionOf', 'member': 1}
    union = [{'operator': 'intersectionOf', 'member': 2}, {'operator': 'unionOf', 'member': 1}]
    assert places == [
        ('C1', 'equivalentClass', 1, union),
        ('C2', 'subClassOf', 3, []),
        ('C3', 'equivalentClass', 1, [intersection]),
    ]
    assert cast('rr.Item', outgoing[0]['kind']) == {'code': 'R100', 'type': 'role'}


def test_relationships_list_outgoing_before_incoming_then_roles_before_associations(release: rr.Release) -> None:
    rows = rr.relationships(release, 'C2')
    summary = [
        (row['direction'], cast('rr.Item', row['kind'])['code'], cast('rr.Item', row['concept'])['code'])
        for row in rows
    ]
    assert summary == [('incoming', 'R100', 'C4'), ('incoming', 'A8', 'C3')]
    assert rows[1] == {
        'direction': 'incoming',
        'kind': {'code': 'A8', 'type': 'association'},
        'concept': rr.item(release, 'C3'),
    }
    c3 = [(row['direction'], cast('rr.Item', row['kind'])['code']) for row in rr.relationships(release, 'C3')]
    assert c3 == [('outgoing', 'A8'), ('incoming', 'R100')]


def test_codes_named_without_a_class_are_unknown_and_skipped_axioms_counted(release: rr.Release) -> None:
    assert rr.unknown_codes(release) == ['C8', 'C9', 'C10']
    assert release.skipped == {'owl:disjointWith': 2}


def test_roles_that_differ_only_in_nesting_follow_its_compact_json_text(tmp_path: Path) -> None:
    role = (
        '<owl:Restriction><owl:onProperty rdf:resource="#R100"/>'
        + '<owl:someValuesFrom rdf:resource="#C2"/></owl:Restriction>'
    )
    members = '<rdf:Description rdf:about="#C2"/>' + role * 11
    body = (
        '<owl:Class rdf:about="#C1"><owl:equivalentClass><owl:Class><owl:intersectionOf rdf:parseType="Collection">'
        + f'{members}</owl:intersectionOf></owl:Class></owl:equivalentClass></owl:Class><owl:Class rdf:about="#C2"/>'
    )
    rows = rr.relationships(rr.read_release(owl(tmp_path, body)), 'C1')
    members_served = [cast('list[rr.Item]', row['nesting'])[0]['member'] for row in rows]
    assert members_served == [10, 11, 1, 2, 3, 4, 5, 6, 7, 8, 9]  # `}` sorts after `0`


def test_an_external_entity_is_refused_and_never_fetched(tmp_path: Path) -> None:
    path = tmp_path / 'entity.owl'
    _ = path.write_text('<?xml version="1.0"?><!DOCTYPE r [<!ENTITY e SYSTEM "http://127.0.0.1:9/x">]><r>&e;</r>')
    with pytest.raises(ET.ParseError, match='undefined entity'):
        _ = rr.read_release(path)


@pytest.mark.parametrize(
    'body',
    [
        '<owl:Class rdf:about="#C1"><owl:equivalentClass rdf:resource="#C2"/></owl:Class>',
        '<owl:Class rdf:about="#C1"><rdfs:subClassOf><owl:Restriction><owl:onProperty rdf:resource="#R100"/>'
        + '<owl:allValuesFrom rdf:resource="#C2"/></owl:Restriction></rdfs:subClassOf></owl:Class>',
        '<owl:Class rdf:about="#C1"><rdfs:subClassOf><owl:Class><owl:complementOf rdf:resource="#C2"/>'
        + '</owl:Class></rdfs:subClassOf></owl:Class>',
    ],
)
def test_an_expression_the_reader_does_not_know_is_refused(tmp_path: Path, body: str) -> None:
    with pytest.raises(ValueError, match='not read'):
        _ = rr.read_release(owl(tmp_path, body))


def test_an_equivalent_union_has_roles_but_no_defining_parent(tmp_path: Path) -> None:
    union = (
        '<owl:Class rdf:about="#C1"><owl:equivalentClass><owl:Class><owl:unionOf rdf:parseType="Collection">'
        + '<rdf:Description rdf:about="#C2"/><owl:Restriction><owl:onProperty rdf:resource="#R100"/>'
        + '<owl:someValuesFrom rdf:resource="#C2"/></owl:Restriction></owl:unionOf></owl:Class></owl:equivalentClass>'
        + '</owl:Class><owl:Class rdf:about="#C2"/>'
    )
    release = rr.read_release(owl(tmp_path, union))
    assert rr.parents(release, 'C1') == {}
    [role] = [row for row in rr.relationships(release, 'C1') if row['direction'] == 'outgoing']
    assert role['nesting'] == [{'operator': 'unionOf', 'member': 1}]


def test_a_property_of_another_namespace_is_named_by_its_prefix_or_else_its_iri(tmp_path: Path) -> None:
    body = '<owl:Class rdf:about="#C1"><x:p xmlns:x="http://example.org/x#">v</x:p></owl:Class>'
    release = rr.read_release(owl(tmp_path, body))
    assert rr.concept_view(release, 'C1')['properties'] == [{'code': 'x:p', 'type': 'p', 'value': 'v'}]
    assert release.code_of('http://example.org/y#q') == 'http://example.org/y#q'


TWO = '<owl:Class rdf:about="#C1"><P90>One</P90></owl:Class><owl:Class rdf:about="#C2"/>'


def axiom(source: str, prop: str, target: str) -> str:
    value = (
        f'<owl:annotatedTarget rdf:resource="{target}"/>'
        if target.startswith('#')
        else (f'<owl:annotatedTarget>{target}</owl:annotatedTarget>')
    )
    return (
        f'<owl:Axiom><owl:annotatedSource rdf:resource="{source}"/>'
        + f'<owl:annotatedProperty rdf:resource="{prop}"/>{value}<P383>PT</P383></owl:Axiom>'
    )


@pytest.mark.parametrize(
    ('source', 'prop', 'target'),
    [('#C1', '#P90', 'Other'), ('#C1', '#P97', 'One'), ('#C2', '#P90', 'One'), ('#C7', '#P90', 'One')],
    ids=['another-value', 'another-property', 'another-class', 'no-such-source'],
)
def test_an_axiom_on_an_annotation_nothing_states_is_refused(
    tmp_path: Path, source: str, prop: str, target: str
) -> None:
    with pytest.raises(ValueError):
        _ = rr.read_release(owl(tmp_path, TWO + axiom(source, prop, target)))


@pytest.mark.parametrize(
    'body',
    [
        axiom('#C1', '#P90', 'One') + TWO,
        TWO + '<rdf:Description rdf:about="#C1"><P97>Apart.</P97></rdf:Description>' + axiom('#C1', '#P97', 'Apart.'),
        TWO + axiom('#C8', '#P90', 'Eight') + '<rdf:Description rdf:about="#C8"><P90>Eight</P90></rdf:Description>',
    ],
    ids=['before-its-class', 'on-what-a-description-adds', 'on-a-description-of-no-class'],
)
def test_an_axiom_on_a_stated_annotation_is_read_wherever_it_stands(tmp_path: Path, body: str) -> None:
    assert sorted(rr.read_release(owl(tmp_path, body)).concepts) == ['C1', 'C2']


@pytest.mark.parametrize(
    'association',
    [
        '<owl:Class rdf:about="#C1"><A8 rdf:resource="#C2"/></owl:Class><owl:Class rdf:about="#C2"/>',
        TWO + '<rdf:Description rdf:about="#C1"><A8 rdf:resource="#C2"/></rdf:Description>',
    ],
    ids=['of-the-class', 'of-a-description'],
)
def test_an_axiom_on_an_association_is_refused(tmp_path: Path, association: str) -> None:
    with pytest.raises(ValueError):
        _ = rr.read_release(owl(tmp_path, association + axiom('#C1', '#A8', '#C2')))


def test_an_axiom_on_no_concept_is_counted_as_skipped_not_refused(tmp_path: Path) -> None:
    body = TWO + axiom('#A8', '#P97', 'What the property means.') + axiom('#P90', '#P97', 'Another.')
    release = rr.read_release(owl(tmp_path, body))
    assert release.skipped == {'owl:Axiom on no concept': 2}
    assert sorted(release.concepts) == ['C1', 'C2']


def test_an_association_a_description_adds_to_a_class_is_a_relationship_of_both_ends(tmp_path: Path) -> None:
    body = TWO + '<rdf:Description rdf:about="#C1"><A8 rdf:resource="#C2"/></rdf:Description>'
    release = rr.read_release(owl(tmp_path, body))
    kind = {'code': 'A8', 'type': 'association'}
    assert rr.relationships(release, 'C1') == [
        {'direction': 'outgoing', 'kind': kind, 'concept': rr.item(release, 'C2')}
    ]
    assert rr.relationships(release, 'C2') == [
        {'direction': 'incoming', 'kind': kind, 'concept': rr.item(release, 'C1')}
    ]
    assert 'A8' not in [entry['code'] for entry in cast('list[rr.Item]', rr.concept_view(release, 'C1')['properties'])]


def test_a_description_in_another_namespace_is_not_the_class_s_of_that_code(tmp_path: Path) -> None:
    body = TWO + '<rdf:Description rdf:about="http://example.org/other#C1"><P97>Not ours.</P97></rdf:Description>'
    assert rr.concept_view(rr.read_release(owl(tmp_path, body)), 'C1')['definitions'] == []


def test_the_absent_codes_start_at_c1_and_a_file_without_a_class_has_none(tmp_path: Path) -> None:
    assert rr.absent_codes(rr.read_release(owl(tmp_path, '<owl:Class rdf:about="#C3"/>'))) == ['C1', 'C2']
    assert rr.absent_codes(rr.read_release(owl(tmp_path, ''))) == []


# The service compared, through a stub server.


@final
class Stub(BaseHTTPRequestHandler):
    """Answers each GET from `answers`, by path and query; 404 for any other."""

    protocol_version: str = 'HTTP/1.1'
    answers: ClassVar[dict[str, tuple[int, object]]] = {}
    drops: ClassVar[Counter[str]] = Counter()
    asked: ClassVar[Counter[str]] = Counter()
    clients: ClassVar[set[tuple[str, int]]] = set()

    def do_GET(self) -> None:
        self.asked[self.path] += 1
        self.clients.add(self.client_address)
        if self.drops[self.path] > 0:
            self.drops[self.path] -= 1
            self.close_connection = True
            return
        status, body = self.answers.get(self.path, (404, {'type': '/problems/unknown-route'}))
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        _ = self.wfile.write(data)

    @override
    def log_message(self, format: str, *args: object) -> None:
        del format, args


@pytest.fixture
def server() -> Iterator[str]:
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), Stub)
    # A short poll: `shutdown` waits for it, once per test.
    thread = threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{httpd.server_address[1]}'
    httpd.shutdown()
    httpd.server_close()
    Stub.answers = {}
    Stub.drops = Counter()
    Stub.asked = Counter()
    Stub.clients = set()


def paged(
    path: str, key: str, items: list[rr.Item], extra: dict[str, list[object]] | None = None, *, of: bool = True
) -> None:
    """The pages of one list, as X4 serves them: 100 at a time, `next` and `nextCursor` null on the last. `of`: the list
    is of a concept, which each page names."""
    chunks = [items[start : start + rr.PAGE] for start in range(0, len(items), rr.PAGE)] or [[]]
    for number, chunk in enumerate(chunks):
        cursor = f'p{number + 1}' if number + 1 < len(chunks) else None
        body: rr.Item = {'state': STATE, 'license': {}, key: chunk, 'total': len(items)}
        body |= {'code': path.split('/')[-2]} if of else {}
        body |= {'next': f'{path}?cursor={cursor}' if cursor else None, 'nextCursor': cursor}
        body |= {name: values[number] for name, values in (extra or {}).items()}
        Stub.answers[path if number == 0 else f'{path}?cursor=p{number}'] = (200, body)


def path_pages(release: rr.Release, paths: list[rr.Item]) -> list[object]:
    """Each paths page's `concepts`."""
    chunks = [paths[start : start + rr.PAGE] for start in range(0, len(paths), rr.PAGE)]
    return [rr.path_concepts(release, [cast('list[str]', path['codes']) for path in chunk]) for chunk in chunks]


def serve(release: rr.Release, prefix: str = '') -> None:
    """What a correct service answers for the release, built from the reader (the reader's own tests hold it)."""
    base = prefix + BASE
    for code in release.concepts:
        view = rr.concept_view(release, code)
        Stub.answers[f'{base}/concepts/{code}?view=full'] = (200, {'state': STATE, 'license': {}, 'concept': view})
        for route in cr.LIST_ROUTES:
            items = route.expected(release, code)
            extra = {'concepts': path_pages(release, items)} if route.name == 'paths' else None
            paged(f'{base}/concepts/{code}/{route.name}', route.name, items, extra)
    paged(f'{base}/top-concepts', 'topConcepts', rr.top_concepts(release), {}, of=False)
    named = [*release.concepts, *rr.unknown_codes(release)]
    for number in range(1, max(int(code[1:]) for code in named) + 1):
        if f'C{number}' not in release.concepts:
            Stub.answers[f'{base}/concepts/C{number}'] = (404, {'type': '/problems/unknown-concept'})


def compare(tmp_path: Path, server: str, *options: str) -> tuple[int, rr.Item]:
    report = tmp_path / 'report.json'
    code = cr.main([str(tmp_path / 'Thesaurus.owl'), server, str(report), *options])
    return code, cast('rr.Item', json.loads(report.read_text(encoding='utf-8')))


def differences(document: rr.Item) -> list[tuple[str, str, str]]:
    found = cast('list[rr.Item]', document['differences'])
    return [(str(d['route']), str(d['field']), str(d['code'])) for d in found]


def test_a_service_that_answers_as_the_file_reads_passes(tmp_path: Path, server: str, release: rr.Release) -> None:
    serve(release)
    exit_code, document = compare(tmp_path, server)
    assert (exit_code, differences(document)) == (0, [])
    routes = cast('dict[str, dict[str, dict[str, int]]]', document['routes'])
    assert routes['parents']['edges'] == {'compared': 5, 'equal': 5}
    assert routes['concept']['unknown'] == {'compared': 5, 'equal': 5}
    assert routes['paths']['response'] == {'compared': 5, 'equal': 5}
    assert routes['topConcepts']['response'] == {'compared': 1, 'equal': 1}
    assert set(routes) == set(FIELDS)
    assert document['sample'] is None
    assert document['notCompared']
    assert document['assumptions']


def test_a_parents_page_written_by_hand_is_equal(tmp_path: Path, server: str, release: rr.Release) -> None:
    serve(release)
    by_hand = {'code': 'C1', 'name': 'Root', 'stage': 'active', 'childCount': 3, 'edges': ['stated']}
    page = {'state': STATE, 'license': {}, 'code': 'C2', 'parents': [by_hand], 'total': 1}
    page |= {'next': None, 'nextCursor': None}
    Stub.answers[f'{BASE}/concepts/C2/parents'] = (200, page)
    assert compare(tmp_path, server)[0] == 0


def test_a_date_the_file_lacks_is_a_difference_in_the_state(tmp_path: Path, server: str) -> None:
    path = owl(tmp_path, '<owl:Class rdf:about="#C1"/>')
    _ = path.write_text(path.read_text(encoding='utf-8').replace('<dc:date>September 28, 2026</dc:date>', ''))
    release = rr.read_release(path)
    serve(release)
    exit_code, document = compare(tmp_path, server)
    assert (exit_code, release.date) == (1, None)
    assert ('concept', 'state', 'C1') in differences(document)
    found = cast('list[rr.Item]', document['differences'])[0]
    assert found['difference'] == {'expected': {'terminology': 'ncit', 'version': '26.09d'}, 'served': STATE}


def test_a_sample_is_a_seeded_draw_written_into_the_report(tmp_path: Path, server: str, release: rr.Release) -> None:
    serve(release)
    exit_code, document = compare(tmp_path, server, '--sample', '2', '--seed', '7')
    sample = cast('rr.Item', document['sample'])
    assert (exit_code, sample['size'], sample['seed']) == (0, 2, 7)
    codes = ['C1', 'C2', 'C3', 'C4', 'C5']
    assert sample['draw'] == sorted(random.Random(7).sample(codes, 2), key=rr.order)  # noqa: S311 - the seeded draw
    assert cr.draw(release, 99, 1) == codes


def answer(path: str) -> rr.Item:
    return cast('rr.Item', Stub.answers[path][1])


def first(path: str, key: str) -> rr.Item:
    return cast('list[rr.Item]', answer(path)[key])[0]


def _concept(code: str) -> rr.Item:
    return cast('rr.Item', answer(f'{BASE}/concepts/{code}?view=full')['concept'])


class Mutation(NamedTuple):
    """A change to a correct service's answers, and the difference it must be reported as.

    `members`: the change also invents or drops a member of an object, so it is reported under `members` too.
    """

    route: str
    field: str
    code: str
    mutate: Callable[[], object]
    members: bool = False


def _answer_of(code: str) -> rr.Item:
    return answer(f'{BASE}/concepts/{code}?view=full')


def _page(code: str, route: str) -> rr.Item:
    return answer(f'{BASE}/concepts/{code}/{route}')


def _item(code: str, route: str) -> rr.Item:
    return first(f'{BASE}/concepts/{code}/{route}', route)


MUTATIONS = [
    Mutation('concept', 'name', 'C2', lambda: _concept('C2').update(name='Other')),
    Mutation('concept', 'deprecated', 'C3', lambda: _concept('C3').pop('deprecated'), members=True),
    Mutation('concept', 'state', 'C1', lambda: answer(f'{BASE}/concepts/C1?view=full').update(state={})),
    Mutation('concept', 'synonyms', 'C2', lambda: cast('list[rr.Item]', _concept('C2')['synonyms'])[0].pop('axioms')),
    Mutation('concept', 'properties', 'C2', lambda: cast('list[object]', _concept('C2')['properties']).pop(0)),
    Mutation(
        'concept',
        'associations-in-properties',
        'C3',
        lambda: cast('list[object]', _concept('C3')['properties']).append(
            {'code': 'A8', 'type': 'Concept_In_Subset', 'value': N + 'C2'}
        ),
    ),
    Mutation(
        'parents', 'edges', 'C4', lambda: first(f'{BASE}/concepts/C4/parents', 'parents').update(edges=['defining'])
    ),
    Mutation(
        'children', 'stage', 'C1', lambda: first(f'{BASE}/concepts/C1/children', 'children').update(stage='retired')
    ),
    Mutation(
        'parents', 'stage', 'C2', lambda: first(f'{BASE}/concepts/C2/parents', 'parents').update(stage=['active'])
    ),
    Mutation(
        'children',
        'name',
        'C4',
        lambda: first(f'{BASE}/concepts/C4/children', 'children').update(name=None),
        members=True,
    ),
    Mutation('concept', 'name', 'C5', lambda: _concept('C5').update(name=None), members=True),
    Mutation('parents', 'state', 'C2', lambda: answer(f'{BASE}/concepts/C2/parents').update(state={})),
    Mutation('concept', 'synonyms', 'C5', lambda: _concept('C5').update(synonyms=['Nameless'])),
    Mutation('concept', 'unknown', 'C10', lambda: Stub.answers.update({f'{BASE}/concepts/C10': (404, b'')})),
    Mutation('ancestors', 'depth', 'C5', lambda: first(f'{BASE}/concepts/C5/ancestors', 'ancestors').update(depth=2)),
    Mutation('descendants', 'total', 'C1', lambda: answer(f'{BASE}/concepts/C1/descendants').update(total=3)),
    Mutation('paths', 'codes', 'C5', lambda: first(f'{BASE}/concepts/C5/paths', 'paths').update(codes=['C5'])),
    Mutation(
        'paths', 'concepts', 'C5', lambda: cast('list[object]', answer(f'{BASE}/concepts/C5/paths')['concepts']).pop()
    ),
    Mutation(
        'relationships',
        'nesting',
        'C4',
        lambda: first(f'{BASE}/concepts/C4/relationships', 'relationships').update(nesting=[]),
    ),
    Mutation(
        'relationships', 'paging', 'C4', lambda: answer(f'{BASE}/concepts/C4/relationships').update(next='elsewhere')
    ),
    Mutation(
        'relationships', 'response', 'C3', lambda: Stub.answers.update({f'{BASE}/concepts/C3/relationships': (503, {})})
    ),
    Mutation('concept', 'response', 'C5', lambda: Stub.answers.pop(f'{BASE}/concepts/C5?view=full')),
    Mutation('concept', 'response', 'C4', lambda: Stub.answers.update({f'{BASE}/concepts/C4?view=full': (200, b'')})),
    Mutation('concept', 'unknown', 'C9', lambda: Stub.answers.update({f'{BASE}/concepts/C9': (200, {})})),
    Mutation('concept', 'unknown', 'C6', lambda: Stub.answers.update({f'{BASE}/concepts/C6': (200, {})})),
    # An object with a member the file and the contract do not give it, or without one they do.
    Mutation('concept', 'members', 'C2', lambda: _answer_of('C2').update(total=1)),
    Mutation('concept', 'members', 'C2', lambda: _answer_of('C2').pop('license')),
    Mutation('concept', 'members', 'C2', lambda: _concept('C2').update(semanticType=[])),
    Mutation('concept', 'members', 'C2', lambda: _concept('C2').update(active=True)),
    Mutation('concept', 'code', 'C2', lambda: _concept('C2').pop('code'), members=True),
    Mutation('concept', 'name', 'C2', lambda: _concept('C2').pop('name'), members=True),
    Mutation('concept', 'synonyms', 'C2', lambda: _concept('C2').pop('synonyms'), members=True),
    Mutation('parents', 'members', 'C2', lambda: _page('C2', 'parents').update(concepts=[])),
    Mutation('children', 'members', 'C1', lambda: _page('C1', 'children').update(kind='A8')),
    Mutation('ancestors', 'members', 'C5', lambda: _page('C5', 'ancestors').update(maxDepth=1)),
    Mutation('descendants', 'members', 'C1', lambda: _page('C1', 'descendants').update(maxDepth=2)),
    Mutation('paths', 'members', 'C5', lambda: _page('C5', 'paths').update(direction='outgoing')),
    Mutation('relationships', 'members', 'C4', lambda: _page('C4', 'relationships').update(kind='R100')),
    Mutation('relationships', 'members', 'C4', lambda: _page('C4', 'relationships').update(direction='outgoing')),
    Mutation('parents', 'members', 'C2', lambda: _page('C2', 'parents').pop('license')),
    Mutation('parents', 'members', 'C2', lambda: _page('C2', 'parents').pop('next')),
    Mutation('parents', 'members', 'C2', lambda: _page('C2', 'parents').pop('nextCursor')),
    Mutation('parents', 'total', 'C2', lambda: _page('C2', 'parents').pop('total'), members=True),
    Mutation('parents', 'state', 'C2', lambda: _page('C2', 'parents').pop('state'), members=True),
    Mutation('parents', 'paging', 'C2', lambda: _page('C2', 'parents').pop('code'), members=True),
    Mutation('parents', 'members', 'C4', lambda: _item('C4', 'parents').update(depth=1)),
    Mutation('children', 'members', 'C1', lambda: _item('C1', 'children').update(note='x')),
    Mutation('ancestors', 'members', 'C5', lambda: _item('C5', 'ancestors').update(edges=['stated'])),
    Mutation('descendants', 'members', 'C1', lambda: _item('C1', 'descendants').update(note=None)),
    Mutation('paths', 'members', 'C5', lambda: _item('C5', 'paths').update(note='x')),
    Mutation('relationships', 'members', 'C4', lambda: _item('C4', 'relationships').update(note='x')),
    Mutation('parents', 'stage', 'C2', lambda: _item('C2', 'parents').pop('stage'), members=True),
]


def assert_reported(tmp_path: Path, server: str, case: Mutation) -> None:
    """Change the served answers as the case says; exactly its difference is reported."""
    _ = case.mutate()
    exit_code, document = compare(tmp_path, server)
    fields = [case.field, 'members'] if case.members else [case.field]
    assert (exit_code, sorted(differences(document))) == (1, sorted((case.route, f, case.code) for f in fields))
    for field in fields:
        count = cast('dict[str, dict[str, dict[str, int]]]', document['routes'])[case.route][field]
        assert count['compared'] - count['equal'] == 1
    for found in cast('list[rr.Item]', document['differences']):
        assert str(found['request']).startswith(f'{BASE}/concepts/{case.code}' if case.code else TOP)


@pytest.mark.parametrize('case', MUTATIONS, ids=[f'{m.route}-{m.field}-{m.code}' for m in MUTATIONS])
def test_each_field_that_differs_is_reported_with_its_code_and_request(
    tmp_path: Path, server: str, release: rr.Release, case: Mutation
) -> None:
    serve(release)
    assert_reported(tmp_path, server, case)


# C2 between C1 and C3, all three named, with a status and deprecated, so that every item of every list of C2 holds
# every member it can; C2 has a synonym, a definition and a role on C3.
TYPES = ['Zeta Type', 'Alpha Type', 'Zeta Type']
MARKS = (
    '<P310>Retired_Concept</P310>'
    + f'<owl:deprecated rdf:datatype="{BOOLEAN}">true</owl:deprecated>'
    + ''.join(f'<P106>{kind}</P106>' for kind in TYPES)
)
PINNED = (
    f'<owl:Class rdf:about="#C1"><P108>One</P108>{MARKS}</owl:Class>'
    + f'<owl:Class rdf:about="#C2"><rdfs:subClassOf rdf:resource="#C1"/><P108>Two</P108>{MARKS}'
    + '<P90>Two</P90><P97>Between.</P97><rdfs:subClassOf><owl:Restriction><owl:onProperty rdf:resource="#R100"/>'
    + '<owl:someValuesFrom rdf:resource="#C3"/></owl:Restriction></rdfs:subClassOf></owl:Class>'
    + f'<owl:Class rdf:about="#C3"><rdfs:subClassOf rdf:resource="#C2"/><P108>Three</P108>{MARKS}</owl:Class>'
)
SUMMARY = {
    'code': 'C9',
    'name': 'Other',
    'semanticTypes': ['Other'],
    'status': ['Other'],
    'deprecated': False,
    'stage': 'active',
}
ITEM_VALUES: dict[str, dict[str, object]] = {
    'parents': {**SUMMARY, 'childCount': 9, 'edges': ['defining']},
    'children': {**SUMMARY, 'childCount': 9, 'edges': ['defining']},
    'ancestors': {**SUMMARY, 'depth': 9},
    'descendants': {**SUMMARY, 'depth': 9},
    'paths': {'codes': ['C2']},
    'relationships': {
        'direction': 'incoming',
        'kind': {'code': 'R999', 'type': 'role'},
        'concept': {**SUMMARY, 'code': 'C3', 'deprecated': True, 'stage': 'obsolete'},
        'in': 'equivalentClass',
        'expression': 9,
        'nesting': [{'operator': 'unionOf', 'member': 0}],
    },
}


def _served_item(route: str, field: str) -> Mutation:
    return Mutation(route, field, 'C2', lambda: _item('C2', route).update({field: ITEM_VALUES[route][field]}))


def _served_entry(field: str) -> Mutation:
    entry = {'code': 'P999', 'type': 'other', 'value': 'other'}
    return Mutation('concept', field, 'C2', lambda: cast('list[object]', _concept('C2')[field]).append(entry))


def _served_concept(field: str) -> Mutation:
    return Mutation('concept', field, 'C2', lambda: _concept('C2').update({field: SUMMARY[field]}))


def _served_top(field: str, value: object) -> Mutation:
    return Mutation('topConcepts', field, '', lambda: first(TOP, 'topConcepts').update({field: value}))


def _served_page(route: str, field: str, member: str, value: object) -> Mutation:
    return Mutation(route, field, 'C2', lambda: _page('C2', route).update({member: value}))


PINS = [
    *[_served_concept(field) for field in ('code', 'name', 'semanticTypes', 'status', 'deprecated', 'stage')],
    *[_served_entry(field) for field in ('synonyms', 'definitions', 'properties')],
    *[_served_item(route, field) for route, values in ITEM_VALUES.items() for field in values],
    Mutation('paths', 'concepts', 'C2', lambda: first(f'{BASE}/concepts/C2/paths', 'concepts').update(name='Other')),
    Mutation('paths', 'concepts', 'C2', lambda: first(f'{BASE}/concepts/C2/paths', 'concepts').update(childCount=99)),
    Mutation(
        'paths',
        'concepts',
        'C2',
        lambda: first(f'{BASE}/concepts/C2/paths', 'concepts').update(semanticTypes=['Other']),
    ),
    *[_served_page(route, 'state', 'state', {}) for route in ITEM_VALUES],
    *[_served_page(route, 'total', 'total', 9) for route in ITEM_VALUES],
    *[_served_page(route, 'paging', 'next', 'elsewhere') for route in ITEM_VALUES],
    *[_served_top(field, value) for field, value in {**SUMMARY, 'childCount': 9}.items()],
    Mutation('topConcepts', 'state', '', lambda: answer(TOP).update(state={})),
    Mutation('topConcepts', 'total', '', lambda: answer(TOP).update(total=9)),
    Mutation('topConcepts', 'paging', '', lambda: answer(TOP).update(next='elsewhere')),
    Mutation('topConcepts', 'members', '', lambda: first(TOP, 'topConcepts').update(edges=[])),
    Mutation('topConcepts', 'response', '', lambda: Stub.answers.pop(TOP)),
]


@pytest.mark.parametrize('case', PINS, ids=[f'{number}-{m.route}-{m.field}' for number, m in enumerate(PINS)])
def test_every_compared_field_of_every_route_catches_a_wrong_value(tmp_path: Path, server: str, case: Mutation) -> None:
    serve(rr.read_release(owl(tmp_path, PINNED)))
    assert_reported(tmp_path, server, case)


def _types_holders() -> dict[str, tuple[str, rr.Item]]:
    """One summary of C2 in each shape an answer holds it, or of its parent C1: the route and the served object."""
    return {
        'concept': ('concept', _concept('C2')),
        'an item of a list': ('parents', _item('C2', 'parents')),
        'a top concept': ('topConcepts', first(TOP, 'topConcepts')),
    }


TYPE_FAULTS: dict[str, Callable[[rr.Item], object]] = {
    'left out': lambda held: held.pop('semanticTypes', None),
    'another order': lambda held: held.update(semanticTypes=sorted(TYPES)),
    'a repeat dropped': lambda held: held.update(semanticTypes=['Zeta Type', 'Alpha Type']),
}


@pytest.mark.parametrize('fault', TYPE_FAULTS)
@pytest.mark.parametrize('holder', ['concept', 'an item of a list', 'a top concept'])
def test_semantic_types_left_out_reordered_or_without_their_repeat_are_reported(
    tmp_path: Path, server: str, holder: str, fault: str
) -> None:
    """Given concepts that state a type twice, in no alphabetical order, when a served answer leaves `semanticTypes`
    out, orders it or drops the repeat, then exactly that field of that route is reported, with the list of members
    too where it is left out (#159)."""
    serve(rr.read_release(owl(tmp_path, PINNED)))
    route, held = _types_holders()[holder]
    _ = TYPE_FAULTS[fault](held)

    exit_code, document = compare(tmp_path, server)

    expected = ['semanticTypes', 'members'] if fault == 'left out' else ['semanticTypes']
    code = '' if route == 'topConcepts' else 'C2'
    assert (exit_code, sorted(differences(document))) == (1, sorted((route, field, code) for field in expected))


LISTED = ('response', 'paging', 'total', 'state', 'members')
ITEM_SUMMARY = ('code', 'name', 'semanticTypes', 'status', 'deprecated', 'stage')
FIELDS = {
    'concept': {
        *('response', 'state', 'members', 'code', 'name', 'semanticTypes', 'status', 'deprecated', 'stage', 'unknown'),
        *('synonyms', 'definitions', 'properties', 'associations-in-properties'),
    },
    'parents': {*LISTED, *ITEM_SUMMARY, 'childCount', 'edges'},
    'children': {*LISTED, *ITEM_SUMMARY, 'childCount', 'edges'},
    'topConcepts': {*LISTED, *ITEM_SUMMARY, 'childCount'},
    'ancestors': {*LISTED, *ITEM_SUMMARY, 'depth'},
    'descendants': {*LISTED, *ITEM_SUMMARY, 'depth'},
    'paths': {*LISTED, 'codes', 'concepts'},
    'relationships': {*LISTED, 'direction', 'kind', 'concept', 'in', 'expression', 'nesting'},
}


def test_the_report_counts_exactly_these_fields_of_each_route(tmp_path: Path, server: str, release: rr.Release) -> None:
    serve(release)
    _, document = compare(tmp_path, server)
    routes = cast('dict[str, dict[str, object]]', document['routes'])
    assert {route: set(fields) for route, fields in routes.items()} == FIELDS


def paging(document: rr.Item) -> object:
    [found] = [d for d in cast('list[rr.Item]', document['differences']) if d['field'] == 'paging']
    return cast('rr.Item', found['difference'])['served']


@pytest.mark.parametrize('value', [{}, None, 'none'], ids=['object', 'null', 'text'])
@pytest.mark.parametrize('route', ['parents', 'children', 'ancestors', 'descendants', 'relationships'])
def test_a_page_s_list_that_is_no_list_is_reported_where_the_file_expects_no_item(
    tmp_path: Path, server: str, route: str, value: object
) -> None:
    serve(rr.read_release(owl(tmp_path, '<owl:Class rdf:about="#C1"/>')))
    assert _page('C1', route)[route] == []
    _page('C1', route)[route] = value
    exit_code, document = compare(tmp_path, server)
    assert (exit_code, differences(document)) == (1, [(route, 'paging', 'C1')])
    assert paging(document) == [f'page 0: no list of `{route}`']


def test_a_page_without_its_list_is_reported_under_paging_and_members(
    tmp_path: Path, server: str, release: rr.Release
) -> None:
    serve(release)
    assert _page('C1', 'parents').pop('parents') == []
    exit_code, document = compare(tmp_path, server)
    found = sorted(differences(document))
    assert (exit_code, found) == (1, [('parents', 'members', 'C1'), ('parents', 'paging', 'C1')])
    assert paging(document) == ['page 0: no list of `parents`']


@pytest.mark.parametrize('value', [{}, None], ids=['object', 'null'])
def test_a_paths_page_s_concepts_that_are_no_list_are_named_in_paging(
    tmp_path: Path, server: str, release: rr.Release, value: object
) -> None:
    serve(release)
    _page('C5', 'paths')['concepts'] = value
    exit_code, document = compare(tmp_path, server)
    found = sorted(differences(document))
    assert (exit_code, found) == (1, [('paths', 'concepts', 'C5'), ('paths', 'paging', 'C5')])
    assert paging(document) == ['page 0: no list of `concepts`']


@pytest.mark.parametrize('value', [{}, None, 'none'], ids=['object', 'null', 'text'])
@pytest.mark.parametrize('empty', [('C1', 'synonyms'), ('C1', 'definitions'), ('C5', 'properties')], ids='-'.join)
def test_entries_that_are_no_list_are_reported_where_the_file_has_none(
    tmp_path: Path, server: str, release: rr.Release, empty: tuple[str, str], value: object
) -> None:
    code, field = empty
    serve(release)
    assert _concept(code)[field] == []
    _concept(code)[field] = value
    exit_code, document = compare(tmp_path, server)
    assert (exit_code, differences(document)) == (1, [('concept', field, code)])
    found = cast('list[rr.Item]', document['differences'])[0]
    assert found['difference'] == {'expected': 'a list', 'served': value}


def test_the_order_of_entries_axioms_and_keys_is_not_compared_but_their_content_is(
    tmp_path: Path, server: str, release: rr.Release
) -> None:
    serve(release)
    view = _concept('C2')
    synonyms = [
        dict(reversed(cast('rr.Item', entry).items())) for entry in reversed(cast('list[object]', view['synonyms']))
    ]
    axioms = cast('list[list[rr.Item]]', synonyms[1]['axioms'])
    axioms.reverse()
    axioms[1] = [dict(reversed(qualifier.items())) for qualifier in axioms[1]]
    view['synonyms'] = synonyms
    assert compare(tmp_path, server)[0] == 0
    cast('list[list[rr.Item]]', synonyms[1]['axioms'])[0][0]['value'] = 'PT'
    exit_code, document = compare(tmp_path, server)
    difference = cast('dict[str, list[str]]', cast('list[rr.Item]', document['differences'])[0]['difference'])
    assert (exit_code, differences(document)) == (1, [('concept', 'synonyms', 'C2')])
    assert [cast('rr.Item', json.loads(entry))['value'] for entry in difference['missing']] == ['Child']
    assert [cast('rr.Item', json.loads(entry))['value'] for entry in difference['extra']] == ['Child']


def test_an_empty_list_of_entries_may_be_absent(tmp_path: Path, server: str, release: rr.Release) -> None:
    serve(release)
    assert _concept('C1').pop('synonyms') == []
    assert _concept('C1').pop('definitions') == []
    assert _concept('C5').pop('properties') == []
    assert compare(tmp_path, server)[0] == 0


def test_an_answer_without_its_concept_and_state_is_reported_not_fatal(
    tmp_path: Path, server: str, release: rr.Release
) -> None:
    serve(release)
    Stub.answers[f'{BASE}/concepts/C1?view=full'] = (200, {})
    exit_code, document = compare(tmp_path, server)
    found = {(d['field'], json.dumps(d['difference'])) for d in cast('list[rr.Item]', document['differences'])}
    assert exit_code == 1
    assert ('state', json.dumps({'expected': STATE, 'served': cr.ABSENT})) in found
    assert ('code', json.dumps({'expected': 'C1', 'served': cr.ABSENT})) in found


def test_a_failed_request_names_its_status_and_what_it_answered(
    tmp_path: Path, server: str, release: rr.Release
) -> None:
    serve(release)
    _ = Stub.answers.pop(f'{BASE}/concepts/C1?view=full')
    Stub.answers[f'{BASE}/concepts/C2/children'] = (503, {})
    Stub.answers[f'{BASE}/concepts/C3?view=full'] = (200, [])
    _, document = compare(tmp_path, server)
    found = {(d['route'], d['code']): d['difference'] for d in cast('list[rr.Item]', document['differences'])}
    assert found[('concept', 'C1')] == {'expected': [200, 'a JSON object'], 'served': [404, 'a JSON object']}
    assert found[('concept', 'C3')] == {'expected': [200, 'a JSON object'], 'served': [200, 'list']}
    request = f'{BASE}/concepts/C2/children'
    assert found[('children', 'C2')] == {'expected': [200, None], 'served': [503, request]}


def test_a_list_difference_names_the_first_item_that_differs(tmp_path: Path, server: str, release: rr.Release) -> None:
    serve(release)
    parents = cast('list[rr.Item]', answer(f'{BASE}/concepts/C4/parents')['parents'])
    parents[1]['edges'] = ['stated']
    _ = parents.pop()
    _, document = compare(tmp_path, server)
    found = {d['field']: d['difference'] for d in cast('list[rr.Item]', document['differences'])}
    lengths = {'expectedLength': 4, 'servedLength': 3}
    assert found['edges'] == {'index': 1, 'expected': ['stated', 'defining'], 'served': ['stated'], **lengths}
    assert found['code'] == {'index': 3, 'expected': 'C10', 'served': cr.ABSENT, **lengths}


def test_the_report_names_the_release_the_service_and_the_counts(
    tmp_path: Path, server: str, release: rr.Release, capsys: pytest.CaptureFixture[str]
) -> None:
    serve(release)
    exit_code, document = compare(tmp_path, server, '--workers', '2')
    path = str(tmp_path / 'Thesaurus.owl')
    sha256 = hashlib.sha256((tmp_path / 'Thesaurus.owl').read_bytes()).hexdigest()
    assert document['release'] == {'file': path, 'version': '26.09d', 'date': 'September 28, 2026', 'sha256': sha256}
    assert (document['service'], document['concepts'], document['checked']) == ([server], 5, 5)
    assert document['skipped'] == {'owl:disjointWith': 2}
    assert capsys.readouterr().out == f'5 concepts checked, 0 differences: {tmp_path / "report.json"}\n'
    assert exit_code == 0


def asked(prefix: str, code: str) -> tuple[int, int]:
    """How often A2 was asked for the code under the prefix: the full view, and the bare code."""
    path = f'{prefix}{BASE}/concepts/{code}'
    return Stub.asked[f'{path}?view=full'], Stub.asked[path]


def test_every_code_number_without_a_class_is_asked_for_once(tmp_path: Path, server: str, release: rr.Release) -> None:
    serve(release)
    exit_code, document = compare(tmp_path, server)
    assert {f'C{n}': asked('', f'C{n}')[1] for n in range(6, 12)} == {
        **dict.fromkeys(('C6', 'C7', 'C8', 'C9', 'C10'), 1),
        'C11': 0,
    }
    assert exit_code == 0
    assert any('highest' in line for line in cast('list[str]', document['notCompared']))


def test_a_code_number_between_two_classes_must_be_unknown(tmp_path: Path, server: str) -> None:
    release = rr.read_release(owl(tmp_path, '<owl:Class rdf:about="#C1"/><owl:Class rdf:about="#C3"/>'))
    serve(release)
    Stub.answers[f'{BASE}/concepts/C2'] = (404, {'type': '/problems/unknown-route'})
    exit_code, document = compare(tmp_path, server)
    assert (exit_code, differences(document)) == (1, [('concept', 'unknown', 'C2')])


def test_a_sample_asks_only_for_the_codes_the_file_names_without_a_class(
    tmp_path: Path, server: str, release: rr.Release
) -> None:
    serve(release)
    exit_code, document = compare(tmp_path, server, '--sample', '2')
    routes = cast('dict[str, dict[str, dict[str, int]]]', document['routes'])
    assert (exit_code, routes['concept']['unknown']) == (0, {'compared': 3, 'equal': 3})
    assert (asked('', 'C6'), asked('', 'C7')) == ((0, 0), (0, 0))


def test_two_services_share_the_concepts_and_the_report_adds_their_parts(
    tmp_path: Path, server: str, release: rr.Release
) -> None:
    urls = [f'{server}/a', f'{server}/b']
    for prefix in ('/a', '/b'):
        serve(release, prefix)
        for code in release.concepts:
            answer(f'{prefix}{BASE}/concepts/{code}?view=full')['state'] = {}
        Stub.answers[f'{prefix}{BASE}/concepts/C6'] = (200, {})
    _, alone = compare(tmp_path, urls[0])
    Stub.asked.clear()
    report = tmp_path / 'two.json'
    exit_code = cr.main([str(tmp_path / 'Thesaurus.owl'), *urls, str(report)])
    both = cast('rr.Item', json.loads(report.read_text(encoding='utf-8')))
    wrong = [('concept', 'state', f'C{n}') for n in range(1, 6)] + [('concept', 'unknown', 'C6')]
    assert (exit_code, sorted(differences(both))) == (1, sorted(wrong))
    assert both['routes'] == alone['routes']
    assert (both['service'], both['concepts'], both['checked']) == (urls, 5, 5)
    for n in range(1, 11):
        full, bare = map(sum, zip(asked('/a', f'C{n}'), asked('/b', f'C{n}'), strict=True))
        assert (full, bare) == ((1, 0) if n <= 5 else (0, 1)), n
    assert all(any(asked(prefix, code)[0] for code in release.concepts) for prefix in ('/a', '/b'))


def test_a_part_adds_the_fields_that_the_first_part_never_reached() -> None:
    at = cr.At('concept', 'C1', '/a')
    first_part, second_part = cr.Report(), cr.Report()
    first_part.add([cr.Observation(at, 'response', 'failed')])
    second_part.add([cr.Observation(at, 'response'), cr.Observation(at, 'name'), cr.Observation(at, 'name', 'wrong')])
    first_part.merge(second_part)
    assert first_part.counts == {'concept': {'response': [2, 1], 'name': [2, 1]}}
    assert [found['difference'] for found in first_part.differences] == ['failed', 'wrong']
    whole = cr.Report()
    whole.merge(first_part)
    assert whole.counts == first_part.counts


def test_a_run_of_a_thousand_concepts_checks_every_one(server: str, release: rr.Release) -> None:
    """Given a thousand concepts to check, when the run passes the thousandth, then it goes on and counts them all."""
    serve(release)

    report = cr.run(release, cr.Client(server), ['C2'] * 1000, [], 8, top=False)

    assert report.counts['concept']['response'] == [1000, 1000]
    assert report.differences == []


def test_a_worker_keeps_one_connection_and_no_more_workers_run_than_asked_for(
    tmp_path: Path, server: str, release: rr.Release
) -> None:
    serve(release)
    assert compare(tmp_path, server, '--workers', '1')[0] == 0
    assert len(Stub.clients) == 1


def test_a_service_that_never_answers_ends_the_request_at_the_timeout() -> None:
    with socket.create_server(('127.0.0.1', 0)) as silent:
        port = cast('tuple[str, int]', silent.getsockname())[1]
        with pytest.raises(TimeoutError):
            _ = cr.Client(f'http://127.0.0.1:{port}', timeout=0.05).get('/')


def test_a_base_url_with_a_path_prefixes_every_request(tmp_path: Path, server: str, release: rr.Release) -> None:
    serve(release, '/x')
    assert compare(tmp_path, f'{server}/x/')[0] == 0


WIDE = '\n'.join(
    f'<owl:Class rdf:about="#C{n}"><rdfs:subClassOf rdf:resource="#C1"/></owl:Class>' for n in range(2, 104)
)


def test_a_list_is_walked_to_its_last_page(tmp_path: Path, server: str) -> None:
    release = rr.read_release(owl(tmp_path, f'<owl:Class rdf:about="#C1"/>{WIDE}'))
    serve(release)
    exit_code, document = compare(tmp_path, server)
    routes = cast('dict[str, dict[str, dict[str, int]]]', document['routes'])
    assert (exit_code, routes['children']['code']) == (0, {'compared': 103, 'equal': 103})
    assert answer(f'{BASE}/concepts/C1/children')['total'] == 102


def test_a_list_of_exactly_one_page_passes_and_concepts_are_drawn_by_number(tmp_path: Path, server: str) -> None:
    hundred = '\n'.join(
        f'<owl:Class rdf:about="#C{n}"><rdfs:subClassOf rdf:resource="#C1"/></owl:Class>' for n in range(2, 102)
    )
    release = rr.read_release(owl(tmp_path, f'<owl:Class rdf:about="#C1"/>{hundred}'))
    serve(release)
    exit_code, document = compare(tmp_path, server)
    routes = cast('dict[str, dict[str, dict[str, int]]]', document['routes'])
    assert (exit_code, routes['children']['paging']) == (0, {'compared': 101, 'equal': 101})
    codes = [f'C{n}' for n in range(1, 102)]
    assert cr.draw(release, None, 0) == codes
    draw = sorted(random.Random(0).sample(codes, 50), key=rr.order)  # noqa: S311 - the draw
    assert compare(tmp_path, server, '--sample', '50')[1]['sample'] == {'size': 50, 'seed': 0, 'draw': draw}


def test_a_page_of_the_wrong_size_or_without_its_cursor_breaks_the_paging(tmp_path: Path, server: str) -> None:
    release = rr.read_release(owl(tmp_path, f'<owl:Class rdf:about="#C1"/>{WIDE}'))
    serve(release)
    path = f'{BASE}/concepts/C1/children'
    first_page, second_page = answer(path), answer(f'{path}?cursor=p1')
    moved = cast('list[object]', first_page['children']).pop()
    cast('list[object]', second_page['children']).insert(0, moved)
    first_page['next'] = path
    second_page['total'] = 5
    exit_code, document = compare(tmp_path, server)
    found = [d for d in cast('list[rr.Item]', document['differences']) if d['field'] == 'paging']
    assert exit_code == 1
    assert cast('rr.Item', found[0]['difference'])['served'] == [
        'page 0: 99 items',
        'page 0: `next` is not the path of the next page',
        'the pages differ in `total` or `code`',
    ]


@pytest.mark.parametrize(
    'wrong',
    [
        '/terminology/ncit@current/concepts/C1/children?cursor=p1',
        f'{BASE}/concepts/C2/children?cursor=p1',
        f'{BASE}/concepts/C1/descendants?cursor=p1',
        f'{BASE}/concepts/C1/children?cursor=p1&kind=A8',
        f'{BASE}/concepts/C1/children?cursor=p12',
        f'http://elsewhere.invalid{BASE}/concepts/C1/children?cursor=p1',
    ],
    ids=['current', 'another-concept', 'another-list', 'another-parameter', 'another-cursor', 'another-host'],
)
def test_next_is_exactly_the_list_s_pinned_path_with_the_cursor(tmp_path: Path, server: str, wrong: str) -> None:
    serve(rr.read_release(owl(tmp_path, f'<owl:Class rdf:about="#C1"/>{WIDE}')))
    _page('C1', 'children')['next'] = wrong
    exit_code, document = compare(tmp_path, server)
    assert (exit_code, differences(document)) == (1, [('children', 'paging', 'C1')])
    assert paging(document) == ['page 0: `next` is not the path of the next page']


@pytest.mark.parametrize(
    ('member', 'value', 'field'),
    [('note', 'x', 'members'), ('children', None, 'paging')],
    ids=['members', 'no-list'],
)
def test_the_second_page_is_held_to_the_same_shape(
    tmp_path: Path, server: str, member: str, value: object, field: str
) -> None:
    serve(rr.read_release(owl(tmp_path, f'<owl:Class rdf:about="#C1"/>{WIDE}')))
    answer(f'{BASE}/concepts/C1/children?cursor=p1')[member] = value
    exit_code, document = compare(tmp_path, server)
    assert exit_code == 1
    assert ('children', field, 'C1') in differences(document)
    if field == 'paging':
        assert paging(document) == ['page 1: no list of `children`']


def test_a_walk_that_does_not_end_stops_and_is_reported(tmp_path: Path, server: str, release: rr.Release) -> None:
    serve(release)
    path = f'{BASE}/concepts/C2/parents'
    looping = copy.deepcopy(answer(path)) | {'nextCursor': 'again'}
    Stub.answers[path] = Stub.answers[f'{path}?cursor=again'] = (200, looping)
    exit_code, document = compare(tmp_path, server)
    found = {d['field']: d['difference'] for d in cast('list[rr.Item]', document['differences'])}
    assert exit_code == 1
    assert cast('rr.Item', found['paging'])['served'] == [
        'page 0: 1 items',
        'page 0: `next` is not the path of the next page',
        'the last page read holds more than a page, or names a next one',
    ]
    assert cast('rr.Item', found['code'])['servedLength'] == 2


def test_a_dropped_connection_is_tried_once_more(server: str, release: rr.Release) -> None:
    serve(release)
    path = f'{BASE}/concepts/C1?view=full'
    Stub.drops = Counter({path: 1})
    assert cr.Client(server).get(path)[0] == 200
    Stub.drops = Counter({path: 2})
    with pytest.raises(http.client.RemoteDisconnected):
        _ = cr.Client(server).get(path)
