# pyright: reportAny=false, reportExplicitAny=false
"""The reference evaluation (`scripts/reference_queries.py`) gives the answers worked out by hand from the fixture.

It is the yardstick `tests/test_queries.py` and `scripts/check_d5.py` hold the store to, so it is held to the same
literal answers (`tests/queries_support.py`) that the store is; no database is needed. Refusals and the filters are
checked once here, since the store tests cannot show that the yardstick refuses alike.
"""

import json
from typing import TYPE_CHECKING
from typing import Any

import pytest

from oncospec.hierarchy import PathPage
from oncospec.hierarchy import Reached
from oncospec.hierarchy import ReachedPage
from oncospec.hierarchy import Related
from oncospec.hierarchy import RelatedPage
from oncospec.queries import QueryError
from oncospec.queries import Relationship
from oncospec.queries import RelationshipPage
from oncospec.queries import SearchKey
from scripts.reference_queries import Reference
from scripts.reference_queries import number
from tests.queries_support import CASES
from tests.queries_support import COMPLETIONS
from tests.queries_support import EWING_SARC
from tests.queries_support import MALIGNANT
from tests.queries_support import SUBSET_SOURCES
from tests.queries_support import Case
from tests.queries_support import codes_of
from tests.store_support import build_state

if TYPE_CHECKING:
    from pathlib import Path

BIG = 1000


@pytest.fixture
def reference(tmp_path: Path) -> Reference:
    return Reference(build_state(tmp_path / 'state'))


# In ASCII: tests/test_test_ids.py says why.
@pytest.mark.parametrize(
    'case', CASES, ids=lambda case: f'{case.match}-{case.text}'.encode('ascii', 'replace').decode()
)
def test_the_reference_search_returns_the_codes_worked_out_by_hand(reference: Reference, case: Case) -> None:
    page = reference.search(text=case.text, match=case.match, limit=BIG)
    assert codes_of(page.hits) == case.codes, case.why
    assert page.total == len(case.codes)


@pytest.mark.parametrize(('text', 'codes'), COMPLETIONS)
def test_the_reference_completion_returns_the_codes_worked_out_by_hand(
    reference: Reference, text: str, codes: list[str]
) -> None:
    assert codes_of(reference.complete(text, BIG)) == codes


def test_the_reference_names_the_best_row_and_pages_by_key(reference: Reference) -> None:
    page = reference.search(text='disease or disorder', match='exact', limit=BIG)
    assert [(h.code, h.name.kind, h.name.position) for h in page.hits if h.name] == [('C2991', 'P108', 3)]
    first = reference.search(text='ewing sarc', match='prefix', limit=4)
    assert (codes_of(first.hits), first.after) == (EWING_SARC[:4], SearchKey(3, 0, 4, 6621))
    last = reference.search(text='ewing sarc', match='prefix', limit=4, after=SearchKey(3, 0, 6, 27291))
    assert (codes_of(last.hits), last.after, last.total) == (EWING_SARC[8:], None, 9)


def test_the_reference_search_without_a_text_or_a_filter_lists_every_concept_by_code_number(
    reference: Reference, tmp_path: Path
) -> None:
    lines = (tmp_path / 'state' / 'concepts.jsonl').read_text(encoding='utf-8').splitlines()
    every = sorted((json.loads(line)['code'] for line in lines), key=number)

    page = reference.search(text=None, match='exact', limit=BIG)

    assert (codes_of(page.hits), page.total, page.after) == (every, len(every), None)


def test_the_reference_filters_by_status_property_and_value_set(reference: Reference) -> None:
    assert codes_of(reference.search(text=None, match='exact', status='Retired_Concept', limit=BIG).hits) == [
        'C13111',
        'C15368',
    ]
    assert (
        codes_of(reference.search(text=None, match='exact', prop='P363', value='Malignant', limit=BIG).hits)
        == MALIGNANT
    )
    assert codes_of(reference.search(text=None, match='exact', value_set='*', limit=BIG).hits) == SUBSET_SOURCES
    assert codes_of(reference.search(text=None, match='exact', value_set='C156952', limit=BIG).hits) == [
        'C3264',
        'C9292',
    ]


@pytest.mark.parametrize(
    ('arguments', 'named'),
    [
        ({'status': 'Nope'}, "status 'Nope'"),
        ({'prop': 'P999', 'value': 'x'}, "prop 'P999'"),
        ({'prop': 'A8', 'value': 'x'}, "prop 'A8'"),
        ({'prop': 'P363'}, "prop 'P363'"),
        ({'value': 'x'}, "value 'x'"),
        ({'value_set': 'C116977'}, "value_set 'C116977'"),
    ],
)
def test_the_reference_refuses_what_the_state_lacks_naming_parameter_and_value(
    reference: Reference, arguments: dict[str, Any], named: str
) -> None:
    """`QueryError`'s contract, which the reference raises: the message names the parameter and the value; for a
    property filter given by half, the half that was given."""
    with pytest.raises(QueryError, match=named):
        _ = reference.search(text=None, match='exact', limit=BIG, **arguments)


def _document(state_dir: Path, code: str) -> dict[str, Any]:
    """The concept's line in the state's `concepts.jsonl`, parsed."""
    with (state_dir / 'concepts.jsonl').open(encoding='utf-8') as lines:
        return next(concept for concept in map(json.loads, lines) if concept['code'] == code)


def test_the_reference_parents_are_ordered_by_code_number_with_their_documents(
    reference: Reference, tmp_path: Path
) -> None:
    state = tmp_path / 'state'
    # C4835's three defining parents are none of them in the fixture; C35871 sorts first by text, last by number.
    assert reference.parents('C4835', limit=BIG) == RelatedPage(
        3,
        [
            Related('C4817', ('defining',), None, None),
            Related('C9312', ('defining',), None, None),
            Related('C35871', ('defining',), None, None),
        ],
        None,
    )
    assert reference.parents('C3810', limit=BIG) == RelatedPage(
        2,
        [Related('C3263', ('defining',), _document(state, 'C3263'), 1), Related('C27574', ('defining',), None, None)],
        None,
    )
    assert reference.parents('C36779', limit=BIG) == RelatedPage(
        2, [Related('C12917', ('stated',), None, None), Related('C36807', ('stated',), None, None)], None
    )


def test_the_reference_children_name_the_concepts_with_the_code_as_parent(reference: Reference, tmp_path: Path) -> None:
    state = tmp_path / 'state'
    assert reference.children('C4835', limit=BIG) == RelatedPage(
        2,
        [
            Related('C6621', ('defining',), _document(state, 'C6621'), 0),
            Related('C6622', ('defining',), _document(state, 'C6622'), 0),
        ],
        None,
    )
    assert reference.children('C3263', limit=BIG) == RelatedPage(
        1, [Related('C3810', ('defining',), _document(state, 'C3810'), 0)], None
    )
    assert reference.children('C27291', limit=BIG) == RelatedPage(0, [], None)


def test_the_reference_pages_parents_after_a_code_by_number(reference: Reference) -> None:
    first = reference.parents('C4835', limit=2)
    assert ([r.code for r in first.related], first.after, first.total) == (['C4817', 'C9312'], 'C9312', 3)
    middle = reference.parents('C4835', after='C4817', limit=1)
    assert ([r.code for r in middle.related], middle.after) == (['C9312'], 'C9312')
    last = reference.parents('C4835', after='C9312', limit=2)
    assert ([r.code for r in last.related], last.after, last.total) == (['C35871'], None, 3)
    assert reference.parents('C4835', limit=3).after is None
    assert reference.parents('C4835', after='C35871', limit=2) == RelatedPage(3, [], None)


def test_the_reference_lists_a_pair_with_both_kinds_of_edge_once(tmp_path: Path) -> None:
    # Synthetic: C27291, whose equivalentClass intersection names C3264, is also made rdfs:subClassOf C3264.
    about = '<owl:Class rdf:about="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C27291">'
    stated = '<rdfs:subClassOf rdf:resource="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C3264"/>'
    state = build_state(tmp_path / 'state', replace=(about, f'{about}\n        {stated}'))
    reference = Reference(state)
    assert reference.parents('C27291', limit=BIG) == RelatedPage(
        1, [Related('C3264', ('stated', 'defining'), _document(state, 'C3264'), 1)], None
    )
    assert reference.children('C3264', limit=BIG) == RelatedPage(
        1, [Related('C27291', ('stated', 'defining'), _document(state, 'C27291'), 0)], None
    )


def test_the_reference_descendants_are_ordered_by_depth_then_code_number_with_their_documents(
    reference: Reference, tmp_path: Path
) -> None:
    state = tmp_path / 'state'
    assert reference.descendants('C4835', limit=BIG) == ReachedPage(
        2, [Reached('C6621', 1, _document(state, 'C6621')), Reached('C6622', 1, _document(state, 'C6622'))], None
    )
    assert reference.descendants('C4835', max_depth=1, limit=BIG).total == 2
    assert reference.descendants('C4835', max_depth=0, limit=BIG) == ReachedPage(0, [], None)
    assert reference.descendants('C3810', limit=BIG) == ReachedPage(0, [], None)


def test_the_reference_orders_descendants_by_number_within_a_depth_and_cuts_at_the_depth(tmp_path: Path) -> None:
    # Synthetic: C3263 is made rdfs:subClassOf C3264, so C3264 reaches C3263 and C27291 at depth 1, C3810 at 2.
    about = '<owl:Class rdf:about="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C3263">'
    stated = '<rdfs:subClassOf rdf:resource="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C3264"/>'
    state = build_state(tmp_path / 'state', replace=(about, f'{about}\n        {stated}'))
    reference = Reference(state)
    # By text C27291 would come first, and C3810 before C27291; by depth, then number, it is this.
    assert reference.descendants('C3264', limit=BIG) == ReachedPage(
        3,
        [
            Reached('C3263', 1, _document(state, 'C3263')),
            Reached('C27291', 1, _document(state, 'C27291')),
            Reached('C3810', 2, _document(state, 'C3810')),
        ],
        None,
    )
    within = reference.descendants('C3264', max_depth=1, limit=1)
    assert ([r.code for r in within.reached], within.after, within.total) == (['C3263'], (1, 'C3263'), 2)
    rest = reference.descendants('C3264', max_depth=1, after=(1, 'C3263'), limit=1)
    assert ([r.code for r in rest.reached], rest.after, rest.total) == (['C27291'], None, 2)
    deeper = reference.descendants('C3264', after=(1, 'C27291'), limit=BIG)
    assert ([r.code for r in deeper.reached], deeper.after, deeper.total) == (['C3810'], None, 3)


def test_the_reference_ancestors_are_ordered_by_depth_then_code_number_with_their_documents(
    reference: Reference, tmp_path: Path
) -> None:
    state = tmp_path / 'state'
    # C6621's parents C4835, C7807 and C153073; C4835's parents C4817, C9312 and C35871 at depth 2. Only C4835 is a
    # concept of the fixture. By text C153073 would lead depth 1 and C35871 depth 2.
    assert reference.ancestors('C6621', limit=BIG) == ReachedPage(
        6,
        [
            Reached('C4835', 1, _document(state, 'C4835')),
            Reached('C7807', 1, None),
            Reached('C153073', 1, None),
            Reached('C4817', 2, None),
            Reached('C9312', 2, None),
            Reached('C35871', 2, None),
        ],
        None,
    )
    # C3810's parents C3263 (a concept) and C27574, and C3263's parent C3262.
    assert reference.ancestors('C3810', limit=BIG) == ReachedPage(
        3,
        [Reached('C3263', 1, _document(state, 'C3263')), Reached('C27574', 1, None), Reached('C3262', 2, None)],
        None,
    )
    assert reference.ancestors('C3264', limit=BIG) == ReachedPage(1, [Reached('C7062', 1, None)], None)


def test_the_reference_pages_ancestors_after_a_depth_and_code_by_number(reference: Reference) -> None:
    first = reference.ancestors('C6621', limit=2)
    assert ([r.code for r in first.reached], first.after, first.total) == (['C4835', 'C7807'], (1, 'C7807'), 6)
    # After C4835 by number come C7807 and C153073; by text C153073 would be skipped.
    middle = reference.ancestors('C6621', after=(1, 'C4835'), limit=2)
    assert ([r.code for r in middle.reached], middle.after) == (['C7807', 'C153073'], (1, 'C153073'))
    # Depth before number: after (1, C153073) comes depth 2's lowest number, C4817.
    last = reference.ancestors('C6621', after=(1, 'C153073'), limit=3)
    assert ([r.code for r in last.reached], last.after, last.total) == (['C4817', 'C9312', 'C35871'], None, 6)
    assert reference.ancestors('C6621', limit=6).after is None
    assert reference.ancestors('C6621', after=(2, 'C35871'), limit=2) == ReachedPage(6, [], None)


C6621_PATHS = [
    ('C6621', 'C4835', 'C4817'),
    ('C6621', 'C7807'),
    ('C6621', 'C153073'),
    ('C6621', 'C4835', 'C9312'),
    ('C6621', 'C4835', 'C35871'),
]
"""The first through each parent, then the others. C6621's parents are C4835, C7807 and C153073, and C4835's are C4817,
C9312 and C35871; only C6621 and C4835 are concepts of the fixture, so each other parent ends a path. By text C153073
would lead the first step and C35871 the second."""


def test_the_reference_paths_go_up_by_code_number_to_a_parent_without_a_concept(
    reference: Reference, tmp_path: Path
) -> None:
    state = tmp_path / 'state'
    absent = dict.fromkeys(('C4817', 'C9312', 'C35871', 'C7807', 'C153073'))
    assert reference.paths('C6621', limit=BIG) == PathPage(
        5,
        C6621_PATHS,
        {'C6621': _document(state, 'C6621'), 'C4835': _document(state, 'C4835'), **absent},
        None,
        {'C6621': 0, 'C4835': 2},
    )
    # C3810's parents C3263 (a concept, whose parent C3262 is not) and C27574.
    assert reference.paths('C3810', limit=BIG) == PathPage(
        2,
        [('C3810', 'C3263', 'C3262'), ('C3810', 'C27574')],
        {'C3810': _document(state, 'C3810'), 'C3263': _document(state, 'C3263'), 'C3262': None, 'C27574': None},
        None,
        {'C3810': 0, 'C3263': 1},
    )


def test_the_reference_paths_of_a_root_are_the_root_alone_and_a_path_ends_at_one(tmp_path: Path) -> None:
    # Synthetic: C3263's one parent, C3262, is taken away, so C3263 is a root.
    stated = '<rdfs:subClassOf rdf:resource="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C3262"/>'
    state = build_state(tmp_path / 'state', replace=(stated, ''))
    reference = Reference(state)
    assert 'C3263' in reference.roots
    assert reference.paths('C3263', limit=BIG) == PathPage(
        1, [('C3263',)], {'C3263': _document(state, 'C3263')}, None, {'C3263': 1}
    )
    assert reference.paths('C3263', offset=1, limit=BIG) == PathPage(1, [], {}, None, {})
    assert reference.paths('C3810', limit=BIG).paths == [('C3810', 'C3263'), ('C3810', 'C27574')]


def test_the_reference_paths_take_a_pair_with_both_kinds_of_edge_as_one_step(tmp_path: Path) -> None:
    # Synthetic: C27291, whose equivalentClass intersection names C3264, is also made rdfs:subClassOf C3264.
    about = '<owl:Class rdf:about="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C27291">'
    stated = '<rdfs:subClassOf rdf:resource="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C3264"/>'
    state = build_state(tmp_path / 'state', replace=(about, f'{about}\n        {stated}'))
    assert Reference(state).paths('C27291', limit=BIG) == PathPage(
        1,
        [('C27291', 'C3264', 'C7062')],
        {'C27291': _document(state, 'C27291'), 'C3264': _document(state, 'C3264'), 'C7062': None},
        None,
        {'C27291': 0, 'C3264': 1},
    )


def test_the_reference_pages_paths_by_offset(reference: Reference, tmp_path: Path) -> None:
    first = reference.paths('C6621', limit=2)
    assert (first.paths, first.after, first.total) == (C6621_PATHS[:2], 2, 5)
    middle = reference.paths('C6621', offset=2, limit=2)
    assert (middle.paths, middle.after) == (C6621_PATHS[2:4], 4)
    within = reference.paths('C6621', offset=1, limit=1)
    assert (within.paths, within.after) == ([C6621_PATHS[1]], 2)
    # The last two of C4835's three paths: the page holds only its own codes' documents, and, full, has no after.
    last = reference.paths('C6621', offset=3, limit=2)
    assert last == PathPage(
        5,
        C6621_PATHS[3:],
        {
            'C6621': _document(tmp_path / 'state', 'C6621'),
            'C4835': _document(tmp_path / 'state', 'C4835'),
            'C9312': None,
            'C35871': None,
        },
        None,
        {'C6621': 0, 'C4835': 2},
    )
    assert reference.paths('C6621', offset=4, limit=2).paths == C6621_PATHS[4:]
    assert reference.paths('C6621', offset=5, limit=2) == PathPage(5, [], {}, None, {})
    assert reference.paths('C6621', offset=9, limit=2) == PathPage(5, [], {}, None, {})


@pytest.mark.parametrize(
    ('relation', 'code', 'limit', 'named'),
    [
        ('parents', 'C3262', BIG, 'C3262'),
        ('children', 'C7135', BIG, 'C7135'),
        ('ancestors', 'C3262', BIG, 'C3262'),
        ('descendants', 'C7135', BIG, 'C7135'),
        ('parents', 'C4835', 0, 'limit 0'),
        ('children', 'C4835', 0, 'limit 0'),
        ('ancestors', 'C6621', 0, 'limit 0'),
        ('descendants', 'C4835', 0, 'limit 0'),
        ('relationships', 'C3262', BIG, 'C3262'),
        ('relationships', 'C186676', 0, 'limit 0'),
        ('paths', 'C3262', BIG, 'C3262'),
        ('paths', 'C6621', 0, 'limit 0'),
    ],
)
def test_the_reference_refuses_a_code_without_a_concept_and_an_empty_page_naming_it(
    reference: Reference, relation: str, code: str, limit: int, named: str
) -> None:
    query = getattr(reference, relation)
    with pytest.raises(QueryError, match=named):
        _ = query(code, limit=limit)


def _role(member: int) -> dict[str, object]:
    """The place of a role at `member` of the intersection of the class's equivalentClass."""
    return {'in': 'equivalentClass', 'expression': 0, 'nesting': [{'operator': 'intersectionOf', 'member': member}]}


def _kinds(page: RelationshipPage) -> list[tuple[str, str, str, str]]:
    return [(r.direction, r.type, r.kind, r.other) for r in page.relationships]


def test_the_reference_relationships_of_a_concept_are_its_rows_from_both_tables_and_both_ends(
    reference: Reference, tmp_path: Path
) -> None:
    state = tmp_path / 'state'
    # C186676 states R37 C20737 (subClassOf, its second element) and three A8s; C179848 states R177 C186676.
    assert reference.relationships('C186676', limit=BIG) == RelationshipPage(
        5,
        [
            Relationship(
                'outgoing', 'R37', 'role', 'C20737', None, {'in': 'subClassOf', 'expression': 1, 'nesting': []}
            ),
            Relationship('outgoing', 'A8', 'association', 'C116977', None, None),
            Relationship('outgoing', 'A8', 'association', 'C142799', None, None),
            Relationship('outgoing', 'A8', 'association', 'C142800', None, None),
            Relationship(
                'incoming',
                'R177',
                'role',
                'C179848',
                _document(state, 'C179848'),
                {'in': 'subClassOf', 'expression': 1, 'nesting': []},
            ),
        ],
        None,
    )
    assert reference.relationships('C6621', limit=BIG) == RelationshipPage(0, [], None)


def test_the_reference_orders_relationships_by_direction_type_kind_number_and_other_number(
    reference: Reference, tmp_path: Path
) -> None:
    state = tmp_path / 'state'
    page = reference.relationships('C9292', limit=BIG)
    # By text C190106 would come before C36182, C102905 before C54450, and incoming before outgoing.
    assert _kinds(page) == [
        ('outgoing', 'role', 'R108', 'C36182'),
        ('outgoing', 'role', 'R108', 'C190106'),
        ('outgoing', 'role', 'R112', 'C12555'),
        ('outgoing', 'role', 'R112', 'C12578'),
        ('outgoing', 'role', 'R137', 'C41168'),
        ('outgoing', 'role', 'R138', 'C32725'),
        *(
            ('outgoing', 'association', 'A8', other)
            for other in (
                'C54450',
                'C102905',
                'C103095',
                'C116977',
                'C118168',
                'C138188',
                'C138190',
                'C156952',
                'C156966',
                'C158520',
                'C175324',
            )
        ),
        ('incoming', 'association', 'A14', 'C3264'),
    ]
    assert (page.total, page.after) == (18, None)
    assert page.relationships[0].place == _role(2)
    assert page.relationships[3] == Relationship(
        'outgoing', 'R112', 'role', 'C12578', _document(state, 'C12578'), _role(4)
    )
    assert page.relationships[-1] == Relationship(
        'incoming', 'A14', 'association', 'C3264', _document(state, 'C3264'), None
    )
    # The kind by number: R89 before R103, R176 last, though by text R89 would be last and R176 before R89.
    outgoing = reference.relationships('C27291', direction='outgoing', kind=None, limit=BIG)
    roles = [r.kind for r in outgoing.relationships if r.type == 'role']
    assert roles == [
        *['R89'] * 6,
        'R103',
        'R105',
        'R107',
        'R113',
        *['R114'] * 7,
        *['R115'] * 4,
        'R116',
        *['R140'] * 3,
        'R141',
        *['R176'] * 7,
    ]


def test_the_reference_filters_relationships_by_kind_and_direction(reference: Reference, tmp_path: Path) -> None:
    assert reference.relationships('C12578', direction='incoming', limit=BIG) == RelationshipPage(
        1, [Relationship('incoming', 'R112', 'role', 'C9292', _document(tmp_path / 'state', 'C9292'), _role(4))], None
    )
    outgoing = reference.relationships('C12578', direction='outgoing', limit=BIG)
    assert _kinds(outgoing) == [
        ('outgoing', 'role', 'R82', 'C45714'),
        ('outgoing', 'association', 'A8', 'C61410'),
        ('outgoing', 'association', 'A8', 'C66830'),
        ('outgoing', 'association', 'A8', 'C78734'),
    ]
    # A kind keeps its rows in either direction; C12578 is the target of an R112 and states none.
    assert _kinds(reference.relationships('C12578', kind='R112', limit=BIG)) == [('incoming', 'role', 'R112', 'C9292')]
    by_kind = reference.relationships('C138188', kind='A8', direction='incoming', limit=BIG)
    assert (_kinds(by_kind), by_kind.total) == (
        [('incoming', 'association', 'A8', code) for code in ('C2991', 'C3264', 'C9292')],
        3,
    )
    assert _kinds(reference.relationships('C138188', kind='A8', direction='outgoing', limit=BIG)) == [
        ('outgoing', 'association', 'A8', 'C143048')
    ]
    assert reference.relationships('C12578', kind='R999', limit=BIG) == RelationshipPage(0, [], None)


def test_the_reference_pages_relationships_by_their_key_in_order_not_as_text(reference: Reference) -> None:
    first = reference.relationships('C186676', limit=2)
    assert (_kinds(first), first.total) == (
        [('outgoing', 'role', 'R37', 'C20737'), ('outgoing', 'association', 'A8', 'C116977')],
        5,
    )
    assert first.after == ('outgoing', 'association', 'A8', 'C116977', '')
    middle = reference.relationships('C186676', after=first.after, limit=2)
    assert (_kinds(middle), middle.after) == (
        [('outgoing', 'association', 'A8', 'C142799'), ('outgoing', 'association', 'A8', 'C142800')],
        ('outgoing', 'association', 'A8', 'C142800', ''),
    )
    last = reference.relationships('C186676', after=middle.after, limit=2)
    assert (_kinds(last), last.after, last.total) == ([('incoming', 'role', 'R177', 'C179848')], None, 5)
    assert reference.relationships('C186676', limit=5).after is None
    place = '{"expression":1,"in":"subClassOf","nesting":[]}'
    after_role = reference.relationships('C186676', after=('outgoing', 'role', 'R37', 'C20737', place), limit=1)
    assert (_kinds(after_role), after_role.after) == (
        [('outgoing', 'association', 'A8', 'C116977')],
        ('outgoing', 'association', 'A8', 'C116977', ''),
    )
    # A role's after holds its place text; C36182 is followed by C190106 by number, which comes first by text.
    member_2 = '{"expression":0,"in":"equivalentClass","nesting":[{"member":2,"operator":"intersectionOf"}]}'
    by_number = reference.relationships('C9292', after=('outgoing', 'role', 'R108', 'C36182', member_2), limit=1)
    member_1 = '{"expression":0,"in":"equivalentClass","nesting":[{"member":1,"operator":"intersectionOf"}]}'
    assert by_number.after == ('outgoing', 'role', 'R108', 'C190106', member_1)
    # After the last outgoing row comes the incoming one, though 'incoming' is before 'outgoing' as text.
    turned = reference.relationships('C9292', after=('outgoing', 'association', 'A8', 'C175324', ''), limit=BIG)
    assert (_kinds(turned), turned.after, turned.total) == ([('incoming', 'association', 'A14', 'C3264')], None, 18)
    assert reference.relationships('C9292', after=('incoming', 'association', 'A14', 'C3264', ''), limit=1) == (
        RelationshipPage(18, [], None)
    )


def test_the_reference_lists_a_restriction_held_twice_once_per_place(tmp_path: Path) -> None:
    # Synthetic: C186676's R37 C20737 is stated again as its first subClassOf element, so it is held at elements 0 and
    # 2 (the named parent C21295 is element 1).
    about = '<owl:Class rdf:about="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C186676">'
    again = (
        '<rdfs:subClassOf><owl:Restriction>'
        '<owl:onProperty rdf:resource="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#R37"/>'
        '<owl:someValuesFrom rdf:resource="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C20737"/>'
        '</owl:Restriction></rdfs:subClassOf>'
    )
    reference = Reference(build_state(tmp_path / 'state', replace=(about, f'{about}\n        {again}')))
    roles = reference.relationships('C186676', direction='outgoing', kind='R37', limit=BIG)
    assert roles == RelationshipPage(
        2,
        [
            Relationship(
                'outgoing', 'R37', 'role', 'C20737', None, {'in': 'subClassOf', 'expression': 0, 'nesting': []}
            ),
            Relationship(
                'outgoing', 'R37', 'role', 'C20737', None, {'in': 'subClassOf', 'expression': 2, 'nesting': []}
            ),
        ],
        None,
    )
    first = reference.relationships('C186676', direction='outgoing', kind='R37', limit=1)
    assert first.after == ('outgoing', 'role', 'R37', 'C20737', '{"expression":0,"in":"subClassOf","nesting":[]}')
    rest = reference.relationships('C186676', direction='outgoing', kind='R37', after=first.after, limit=1)
    assert ([r.place for r in rest.relationships], rest.after, rest.total) == (
        [{'in': 'subClassOf', 'expression': 2, 'nesting': []}],
        None,
        2,
    )
    assert reference.own_roles('C186676') == {('R37', 'C20737')}


def test_the_reference_inherited_roles_add_the_ancestors_own_roles(reference: Reference) -> None:
    own = reference.own_roles('C27291')
    assert len(own) == 33
    assert {('R89', 'C37224'), ('R176', 'C99211'), ('R141', 'C165668')} <= own
    # C3264, C27291's parent, states R103 C12950, R104 C13054 and R137 C54105; its associations are not roles.
    assert reference.inherited_roles('C27291') == own | {('R103', 'C12950'), ('R104', 'C13054'), ('R137', 'C54105')}
    # C3264's one ancestor, C7062, is not a concept of the fixture; C6621 and its ancestors state no role.
    assert (
        reference.inherited_roles('C3264')
        == reference.own_roles('C3264')
        == {
            ('R103', 'C12950'),
            ('R104', 'C13054'),
            ('R137', 'C54105'),
        }
    )
    assert reference.inherited_roles('C6621') == reference.own_roles('C6621') == frozenset()
    # Incoming roles are not the concept's: C12578 is R112's target from C9292 and states only R82 C45714.
    assert reference.own_roles('C12578') == {('R82', 'C45714')}


def test_the_reference_inherited_roles_reach_a_grandparents_own_roles(tmp_path: Path) -> None:
    # Synthetic: C6621, which states no role, is made rdfs:subClassOf C27291, so C3264 is its grandparent.
    about = '<owl:Class rdf:about="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C6621">'
    stated = '<rdfs:subClassOf rdf:resource="http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#C27291"/>'
    reference = Reference(build_state(tmp_path / 'state', replace=(about, f'{about}\n        {stated}')))
    of_grandparent = {('R103', 'C12950'), ('R104', 'C13054'), ('R137', 'C54105')}
    parent_own = reference.own_roles('C27291')
    assert reference.own_roles('C6621') == frozenset()
    assert not of_grandparent & parent_own

    assert reference.inherited_roles('C6621') == parent_own | of_grandparent


@pytest.mark.parametrize('query', ['own_roles', 'inherited_roles'])
def test_the_reference_refuses_the_roles_of_a_code_without_a_concept(reference: Reference, query: str) -> None:
    with pytest.raises(QueryError):
        _ = getattr(reference, query)('C3262')
