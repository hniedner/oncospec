# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of the read store's queries (`oncospec.queries`): completion (A15), search (A8) and descendants (A4) over
the committed fixture, loaded as a state in a database of the test's own.

Three kinds of check: literal expected codes worked out by hand from the fixture's names (`tests/queries_support.py`),
which tell the match types apart; the reference evaluation (`scripts/reference_queries.py`) on a fixed list of inputs;
and paging. No test asserts a time.
"""

from dataclasses import replace
from typing import TYPE_CHECKING
from typing import Any
from typing import final

import pytest

from oncospec import hierarchy
from oncospec import kinds
from oncospec import queries
from oncospec.closed_lists import closed_lists
from oncospec.history import history
from oncospec.queries import SearchKey
from scripts.reference_queries import Reference
from tests.queries_support import CASES
from tests.queries_support import COMPLETIONS
from tests.queries_support import EWING_SARC
from tests.queries_support import MALIGNANT
from tests.queries_support import SUBSET_SOURCES
from tests.queries_support import codes_of
from tests.queries_support import loaded_fixture

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from pathlib import Path

    import asyncpg

    from oncospec.hierarchy import PathPage
    from oncospec.hierarchy import ReachedPage
    from oncospec.hierarchy import RelatedPage
    from oncospec.queries import Hit
    from oncospec.queries import Match
    from oncospec.queries import RelationshipPage
    from oncospec.queries import SearchPage
    from oncospec.store import State
    from tests.store_support import Database

BIG = 1000


@final
class Store:
    """The store's functions on the loaded fixture, one connection each call, and the reference over the same
    state's files."""

    def __init__(self, database: Database, state: State, reference: Reference) -> None:
        self._database: Database = database
        self._state: State = state
        self.reference: Reference = reference

    def search(  # noqa: PLR0913 - the parameters of `queries.search`
        self,
        text: str | None,
        match: Match = 'prefix',
        *,
        status: str | None = None,
        prop: str | None = None,
        value: str | None = None,
        value_set: str | None = None,
        after: SearchKey | None = None,
        limit: int = BIG,
    ) -> SearchPage:
        return self._database.run(
            lambda connection: queries.search(
                connection,
                self._state,
                text=text,
                match=match,
                status=status,
                prop=prop,
                value=value,
                value_set=value_set,
                after=after,
                limit=limit,
            )
        )

    def complete(self, text: str, limit: int = BIG) -> list[Hit]:
        return self._database.run(lambda connection: queries.complete(connection, self._state, text, limit))

    def descendants(
        self, code: str, *, max_depth: int | None = None, after: tuple[int, str] | None = None, limit: int = BIG
    ) -> ReachedPage:
        return self._database.run(
            lambda connection: hierarchy.descendants(
                connection, self._state, code, max_depth=max_depth, after=after, limit=limit
            )
        )

    def ancestors(self, code: str, *, after: tuple[int, str] | None = None, limit: int = BIG) -> ReachedPage:
        return self._database.run(
            lambda connection: hierarchy.ancestors(connection, self._state, code, after=after, limit=limit)
        )

    def parents(self, code: str, *, after: str | None = None, limit: int = BIG) -> RelatedPage:
        return self._database.run(
            lambda connection: hierarchy.parents(connection, self._state, code, after=after, limit=limit)
        )

    def children(self, code: str, *, after: str | None = None, limit: int = BIG) -> RelatedPage:
        return self._database.run(
            lambda connection: hierarchy.children(connection, self._state, code, after=after, limit=limit)
        )

    def paths(self, code: str, *, limit: int = BIG) -> PathPage:
        return self._database.run(lambda connection: hierarchy.paths(connection, self._state, code, limit=limit))

    def relationships(self, code: str, *, limit: int = BIG) -> RelationshipPage:
        return self._database.run(lambda connection: queries.relationships(connection, self._state, code, limit=limit))


@pytest.fixture
def store(database: Database, tmp_path: Path) -> Store:
    state, state_dir = loaded_fixture(database, tmp_path)
    return Store(database, state, Reference(state_dir))


# --- search by text: literal codes per match type ---


@pytest.mark.parametrize('match', ['exact', 'phrase', 'words', 'prefix'])
def test_each_match_type_returns_the_codes_worked_out_by_hand_and_no_others(store: Store, match: Match) -> None:
    """Given the fixture's names, when searching by each match type, then exactly the concepts a person reading the
    names finds come back, in search order, and the total counts them: a row that matches `words` but not `phrase`,
    `phrase` but not `exact`, a prefix that is not a whole word, another word order, case and marks all tell the types
    apart."""
    for case in (c for c in CASES if c.match == match):
        page = store.search(case.text, case.match)
        assert codes_of(page.hits) == case.codes, f'{case.text!r} by {case.match}: {case.why}'
        assert page.total == len(case.codes), f'{case.text!r} by {case.match}: total'
        assert page.after is None, f'{case.text!r} by {case.match}: one page holds them all'


def test_a_looser_match_type_includes_the_stricter_ones(store: Store) -> None:
    """exact ⊂ phrase ⊂ words ⊂ prefix, for the same text (the codes of each are in `CASES`)."""
    found = {
        m: set(codes_of(store.search('bone ewing sarcoma', m).hits)) for m in ('exact', 'phrase', 'words', 'prefix')
    }
    assert found['exact'] < found['phrase'] <= found['words'] <= found['prefix']


def test_a_concept_with_two_matching_rows_is_returned_once_with_its_preferred_row(store: Store) -> None:
    """C2991 has 'Disease or Disorder' as its P108 (position 3) and again as a P90 (position 17)."""
    page = store.search('disease or disorder', 'exact')
    assert [(h.code, h.name) for h in page.hits] == [('C2991', queries.Name('P108', 3, 'Disease or Disorder'))]
    assert page.total == 1


def test_of_two_rows_of_one_kind_the_earlier_position_is_the_best_row(store: Store) -> None:
    """C9292's P90 'Solid Tumor' (position 14) and 'solid tumor' (position 17) are the same words."""
    page = store.search('solid tumor', 'exact')
    assert [(h.code, h.name) for h in page.hits] == [('C9292', queries.Name('P90', 14, 'Solid Tumor'))]


def test_a_p90_only_match_names_its_synonym(store: Store) -> None:
    """C9292's P108 is 'Solid Neoplasm'; only its synonym 'Solid Tumour' matches."""
    page = store.search('solid tumour', 'exact')
    assert [(h.code, h.name) for h in page.hits] == [('C9292', queries.Name('P90', 15, 'Solid Tumour'))]


def test_the_best_row_is_the_strongest_before_it_is_the_preferred_name(store: Store) -> None:
    """C99211's P108 'EWSR1/ERG Fusion Gene' matches 'ewsr1 erg' as a phrase; its P90 'EWSR1-ERG' is exact, and wins
    although it is a synonym, even when the search asks only for a prefix match."""
    page = store.search('ewsr1 erg', 'prefix')
    assert [(h.code, h.name) for h in page.hits] == [('C99211', queries.Name('P90', 13, 'EWSR1-ERG'))]
    assert store.search('ewsr1 erg', 'exact').total == 1


def test_a_phrase_row_beats_a_words_row_when_the_words_stand_in_order_in_a_synonym(store: Store) -> None:
    """'erg ewsr1' is a phrase of the P90 'ERG-EWSR1 Fusion Gene' (position 7); the P108 only has both words in the
    other order; no row is exact."""
    page = store.search('erg ewsr1', 'phrase')
    assert [(h.code, h.name) for h in page.hits] == [('C99211', queries.Name('P90', 7, 'ERG-EWSR1 Fusion Gene'))]
    assert store.search('erg ewsr1', 'exact').total == 0


def test_results_are_ordered_by_preferred_name_then_fewer_words_then_the_code_number(store: Store) -> None:
    """Prefix 'ewing sarc': strength 3 for all; P108 hits before the P90-only C165667 (whose P90 is shorter than
    C27291's P108, yet comes later); 3 words, 4 words, 6 words; the code number inside a size, so C172634 follows
    C4835."""
    page = store.search('ewing sarc', 'prefix')
    assert codes_of(page.hits) == EWING_SARC
    assert [(h.name.kind, h.name.position) for h in page.hits if h.name and h.code in {'C27291', 'C165667'}] == [
        ('P108', 3),
        ('P90', 11),
    ]


def test_the_code_number_orders_codes_not_the_code_text(store: Store) -> None:
    """Prefix 'e': C3264, C12578 and C45714 all have a two-word P108; as text C12578 would come first."""
    page = store.search('e', 'prefix', limit=3)
    assert codes_of(page.hits) == ['C3264', 'C12578', 'C45714']
    assert page.after == SearchKey(3, 0, 2, 45714)


# --- search: filters ---


def test_without_a_text_every_concept_the_filters_keep_comes_back_by_code_number_and_match_is_ignored(
    store: Store,
) -> None:
    for match in ('exact', 'prefix'):
        page = store.search(None, match, value_set='*')
        assert codes_of(page.hits) == SUBSET_SOURCES, match
        assert page.total == len(SUBSET_SOURCES)
        assert all(hit.name is None for hit in page.hits)


def test_the_population_is_every_concept_including_the_retired(store: Store) -> None:
    assert codes_of(store.search(None, status='Retired_Concept').hits) == ['C13111', 'C15368']
    assert codes_of(store.search('retired anatomy', 'words').hits) == ['C13111']  # P310 Retired_Concept, still found
    assert codes_of(store.search('therapy', 'exact').hits) == ['C15368']  # as is this retired one
    assert store.search(None).total == 31


def test_status_keeps_the_concepts_with_that_p310_and_a_status_the_release_lists_but_no_concept_has_is_empty(
    store: Store,
) -> None:
    assert codes_of(store.search(None, status='Header_Concept').hits) == ['C3263']
    page = store.search(None, status='Provisional_Concept')
    assert (page.total, page.hits) == (0, [])


def test_prop_and_value_keep_the_concepts_with_an_annotation_of_exactly_that_value(store: Store) -> None:
    page = store.search(None, prop='P363', value='Malignant')
    assert codes_of(page.hits) == MALIGNANT
    assert page.total == len(MALIGNANT)
    assert store.search(None, prop='P363', value='malignant').total == 0  # exactly: case counts
    assert store.search(None, prop='P363', value='Malign').total == 0  # and the whole value


def test_value_set_keeps_the_concepts_that_are_a8_sources_of_that_concept(store: Store) -> None:
    assert codes_of(store.search(None, value_set='C138188').hits) == ['C2991', 'C3264', 'C9292']
    assert codes_of(store.search(None, value_set='C156952').hits) == ['C3264', 'C9292']
    page = store.search(None, value_set='C6621')  # a concept of the state that no association targets
    assert (page.total, page.hits) == (0, [])


# A variant of the fixture in which C12578 'Epithelial Cell' holds each filter's value in the wrong place: the status
# text and the property value under properties other than the ones asked, and a link to C138188 by an association that
# is not A8. A filter that matched on the value alone, or on any association, would keep it.
_MISPLACED = """
update {schema}.concepts set document = jsonb_set(document, '{{annotations}}', document->'annotations'
    || '[{{"code": "P363", "value": "Header_Concept"}}, {{"code": "P106", "value": "Malignant"}}]'::jsonb)
where code = 'C12578';
insert into {schema}.associations (document) values ('{{"code": "C12578", "association": "A1", "target": "C138188"}}');
"""


@pytest.fixture
def misplaced(database: Database, tmp_path: Path) -> Store:
    state, state_dir = loaded_fixture(database, tmp_path)

    async def misplace(connection: asyncpg.Connection) -> None:
        _ = await connection.execute(_MISPLACED.format(schema=f'"{state.schema}"'))

    database.run(misplace)
    return Store(database, state, Reference(state_dir))


def test_status_reads_the_status_property_alone_not_the_same_text_under_another(misplaced: Store) -> None:
    assert codes_of(misplaced.search(None, status='Header_Concept').hits) == ['C3263']


def test_prop_and_value_read_that_property_alone_not_the_same_value_under_another(misplaced: Store) -> None:
    assert codes_of(misplaced.search(None, prop='P363', value='Malignant').hits) == MALIGNANT


def test_value_set_reads_a8_links_alone_not_a_link_by_another_association(misplaced: Store) -> None:
    assert codes_of(misplaced.search(None, value_set='C138188').hits) == ['C2991', 'C3264', 'C9292']


def test_filters_narrow_the_text_search_and_combine_by_and(store: Store) -> None:
    assert codes_of(store.search('tumor', 'words').hits) == ['C27291', 'C3264', 'C9292', 'C4835', 'C3810', 'C156952']
    assert codes_of(store.search('tumor', 'words', prop='P363', value='Malignant').hits) == ['C27291', 'C4835']
    assert codes_of(store.search('neoplasm', 'words', value_set='C138188').hits) == ['C3264', 'C9292']
    both = store.search('neoplasm', 'words', value_set='C138188', prop='P363', value='Undetermined')
    assert codes_of(both.hits) == ['C3264', 'C9292']
    none = store.search('neoplasm', 'words', value_set='C138188', status='Header_Concept')
    assert none.total == 0


@pytest.mark.parametrize(
    ('arguments', 'named'),
    [
        ({'status': 'Not_A_Status'}, ('status', 'Not_A_Status')),
        ({'prop': 'P999', 'value': 'x'}, ('prop', 'P999')),
        ({'prop': 'A8', 'value': 'x'}, ('prop', 'A8')),
        ({'value_set': 'C116977'}, ('value_set', 'C116977')),
        ({'value_set': 'C999999999'}, ('value_set', 'C999999999')),
    ],
)
def test_a_filter_naming_what_the_state_lacks_is_refused_naming_parameter_and_value(
    store: Store, arguments: dict[str, Any], named: tuple[str, str]
) -> None:
    """C116977 is the target of A8 associations but no concept of the state; A8 is a real code but not a P-code."""
    with pytest.raises(queries.QueryError) as error:
        _ = store.search(None, **arguments)
    assert all(part in str(error.value) for part in named)


def test_prop_without_value_and_value_without_prop_are_refused_naming_what_was_given(store: Store) -> None:
    """The reference refuses them alike (the check compares the two sides' refusals)."""
    asked: list[tuple[dict[str, Any], str]] = [({'prop': 'P363'}, 'P363'), ({'value': 'Malignant'}, 'Malignant')]
    for arguments, named in asked:
        with pytest.raises(queries.QueryError, match=named):
            _ = store.search(None, **arguments)
        with pytest.raises(queries.QueryError):
            _ = store.reference.search(text=None, match='exact', limit=BIG, **arguments)


# --- search: paging ---


def test_search_pages_joined_by_after_are_the_one_large_page(store: Store) -> None:
    """'ewing sarc' by prefix, four a page: [C4835..C6621], [C6622..C27291], [C165667]; each page's `after` is the key
    of its last hit; `total` is the same on every page."""
    first = store.search('ewing sarc', 'prefix', limit=4)
    assert codes_of(first.hits) == EWING_SARC[:4]
    assert first.after == SearchKey(3, 0, 4, 6621)
    second = store.search('ewing sarc', 'prefix', limit=4, after=first.after)
    assert codes_of(second.hits) == EWING_SARC[4:8]
    assert second.after == SearchKey(3, 0, 6, 27291)
    third = store.search('ewing sarc', 'prefix', limit=4, after=second.after)
    assert codes_of(third.hits) == EWING_SARC[8:]
    assert third.after is None
    assert (first.total, second.total, third.total) == (9, 9, 9)


def test_a_page_that_holds_the_last_hit_has_no_after_and_one_short_of_it_has(store: Store) -> None:
    exact = store.search(None, value_set='*', limit=len(SUBSET_SOURCES))
    assert (len(exact.hits), exact.after) == (17, None)
    short = store.search(None, value_set='*', limit=len(SUBSET_SOURCES) - 1)
    assert len(short.hits) == 16
    assert short.after == SearchKey(0, 0, 0, 179848)


def test_pages_of_a_search_without_text_join_to_the_whole_with_no_code_twice(store: Store) -> None:
    seen: list[str] = []
    after: SearchKey | None = None
    totals: set[int] = set()
    while True:
        page = store.search(None, value_set='*', limit=5, after=after)
        seen += codes_of(page.hits)
        totals.add(page.total)
        after = page.after
        if after is None:
            break
    assert seen == SUBSET_SOURCES
    assert totals == {17}


def test_descendants_pages_joined_by_after_are_the_one_large_page(store: Store) -> None:
    first = store.descendants('C4835', limit=1)
    assert [(d.code, d.depth) for d in first.reached] == [('C6621', 1)]
    assert first.after == (1, 'C6621')
    second = store.descendants('C4835', limit=1, after=first.after)
    assert [(d.code, d.depth) for d in second.reached] == [('C6622', 1)]
    assert second.after is None
    assert (first.total, second.total) == (2, 2)


# --- descendants: literal ---


def test_descendants_are_the_closure_rows_below_the_code_without_the_code_itself(store: Store) -> None:
    page = store.descendants('C4835')
    assert [(d.code, d.depth) for d in page.reached] == [('C6621', 1), ('C6622', 1)]
    assert (page.total, page.after) == (2, None)
    below = store.descendants('C3263')
    assert [(d.code, d.depth) for d in below.reached] == [('C3810', 1)]


def test_a_leaf_has_no_descendants(store: Store) -> None:
    page = store.descendants('C3810')
    assert (page.total, page.reached, page.after) == (0, [], None)


def test_max_depth_bounds_the_depth_and_the_total(store: Store) -> None:
    assert store.descendants('C4835', max_depth=1).total == 2
    page = store.descendants('C4835', max_depth=0)
    assert (page.total, page.reached) == (0, [])


@pytest.mark.parametrize('code', ['C3262', 'C999999999', 'not-a-code'])
def test_a_code_that_is_not_a_concept_of_the_state_is_refused_naming_it(store: Store, code: str) -> None:
    """C3262 is an ancestor in the closure file but not a concept of the fixture."""
    with pytest.raises(queries.QueryError) as error:
        _ = store.descendants(code)
    assert code in str(error.value)


# --- completion: literal ---


@pytest.mark.parametrize(('text', 'codes'), COMPLETIONS)
def test_completion_returns_the_codes_worked_out_by_hand_in_order(store: Store, text: str, codes: list[str]) -> None:
    """'tumor': C3810's P90 'Tumor of Skeletal and Soft Tissue' begins with the word whole (ordered, whole); C27291's
    "Tumors of Ewing's Family" begins with it but is not whole; C3264, C9292, C4835, C156952 have it
    whole but not first, by words of the row."""
    assert codes_of(store.complete(text)) == codes


def test_completion_names_each_concepts_best_row(store: Store) -> None:
    hits = store.complete('ewing sarc')
    names = {h.code: (h.name.kind, h.name.position, h.name.text) for h in hits if h.name}
    assert names['C27291'] == ('P108', 3, 'Ewing Sarcoma/Peripheral Primitive Neuroectodermal Tumor')
    assert names['C4835'] == ('P90', 10, 'Ewing Sarcoma of Bone')  # the only ordered row; its P108 is not
    assert names['C165667'] == ('P90', 10, 'Ewing Sarcoma Breakpoint Region 1 Gene Rearrangement')
    assert names['C172634'] == ('P108', 2, 'Skin Ewing Sarcoma')
    other = {h.code: (h.name.kind, h.name.position) for h in store.complete('tumor') if h.name}
    assert other['C27291'] == ('P90', 20)  # ordered beats the whole-word P108


def test_completion_returns_at_most_limit_hits_the_first_of_the_order(store: Store) -> None:
    assert codes_of(store.complete('ewing sarc', 3)) == ['C27291', 'C4835', 'C165667']
    assert codes_of(store.complete('e', 3)) == ['C3264', 'C12578', 'C45714']  # by code number, not code text


# --- the reference evaluation ---

SEARCHES: list[dict[str, Any]] = [
    *({'text': c.text, 'match': c.match} for c in CASES),
    *(
        {'text': t, 'match': m}
        for t in ('ewing', 'sarcoma', 'neoplasm', 'terminology', 'fet', 'ewing s')
        for m in ('exact', 'phrase', 'words', 'prefix')
    ),
    {'text': 'tissue', 'match': 'prefix', 'status': 'Retired_Concept'},
    {'text': 'neoplasm', 'match': 'words', 'value_set': '*'},
    {'text': 'e', 'match': 'prefix', 'prop': 'P363', 'value': 'Malignant'},
    {'text': None, 'match': 'exact', 'status': 'Header_Concept'},
    {'text': None, 'match': 'exact', 'status': 'Provisional_Concept'},  # listed by the release, no concept has it
    {'text': None, 'match': 'exact', 'value_set': 'C6621'},  # a concept that no association targets
    {'text': None, 'match': 'exact', 'prop': 'P106', 'value': 'Neoplastic Process'},
    {'text': None, 'match': 'exact', 'value_set': 'C126659'},
    {'text': 'ewing', 'match': 'prefix', 'prop': 'P363', 'value': 'Malignant', 'value_set': '*'},
]


def _differences(found: SearchPage, expected: SearchPage) -> str | None:
    """The first way `found` differs from `expected`: the set of codes, then their order, then the total, then the
    rest (names, `after`)."""
    if set(codes_of(found.hits)) != set(codes_of(expected.hits)):
        return f'codes {sorted(set(codes_of(found.hits)) ^ set(codes_of(expected.hits)))} are in one answer only'
    if codes_of(found.hits) != codes_of(expected.hits):
        return f'order {codes_of(found.hits)} != {codes_of(expected.hits)}'
    if found.total != expected.total:
        return f'total {found.total} != {expected.total}'
    return None if found == expected else f'{found} != {expected}'


def test_search_equals_the_reference_on_a_fixed_list_of_inputs(store: Store) -> None:
    """Set equality first, then order, then total, then the names and `after` (a whole page and a page of three)."""
    for arguments in SEARCHES:
        for limit in (BIG, 3):
            found = store.search(limit=limit, **arguments)
            expected = store.reference.search(limit=limit, **arguments)
            assert _differences(found, expected) is None, f'{arguments} limit {limit}: {_differences(found, expected)}'


def test_completion_equals_the_reference_on_a_fixed_list_of_inputs(store: Store) -> None:
    for text in (
        'ewing sarc',
        'sarc ewing',
        'tumor',
        'neoplasm',
        'e',
        'ter',
        'disease',
        'disease or disorder',  # every typed word is a whole word of a row: not a partial match
        'epithelial cel',
        'fet fam',
        '%',
    ):
        for limit in (BIG, 4):
            found = store.complete(text, limit)
            expected = store.reference.complete(text, limit)
            assert set(codes_of(found)) == set(codes_of(expected)), f'{text!r} limit {limit}: codes'
            assert codes_of(found) == codes_of(expected), f'{text!r} limit {limit}: order'
            assert found == expected, f'{text!r} limit {limit}: names'


def test_descendants_equal_the_reference_for_every_concept_of_the_state(store: Store) -> None:
    for code in sorted(store.reference.concepts):
        for max_depth in (None, 1):
            found = store.descendants(code, max_depth=max_depth)
            expected = store.reference.descendants(code, max_depth=max_depth, limit=BIG)
            assert found == expected, f'{code} to depth {max_depth}'


# --- what no query answers ---


@pytest.mark.parametrize('limit', [0, -1])
def test_a_limit_below_one_is_refused_by_every_query(store: Store, limit: int) -> None:
    """A page holds at least one result: a smaller limit would have no last hit to key the next page by."""
    for ask in (
        lambda: store.complete('ewing', limit),
        lambda: store.search('ewing', match='words', limit=limit),
        lambda: store.descendants('C4835', limit=limit),
        lambda: store.ancestors('C4835', limit=limit),
        lambda: store.parents('C4835', limit=limit),
        lambda: store.children('C4835', limit=limit),
        lambda: store.paths('C4835', limit=limit),
        lambda: store.relationships('C4835', limit=limit),
    ):
        with pytest.raises(queries.QueryError, match=f'limit {limit}'):
            _ = ask()


def test_a_state_of_another_table_layout_is_refused_by_every_query(database: Database, tmp_path: Path) -> None:
    """The queries read layout 5 (`store.TERMINOLOGY_LAYOUT`); a state of layout 2 lacks its tables."""
    state, _ = loaded_fixture(database, tmp_path)
    old = replace(state, layout=2)
    asks: list[Callable[[asyncpg.Connection], Awaitable[object]]] = [
        lambda connection: queries.complete(connection, old, 'ewing', 10),
        lambda connection: queries.search(connection, old, text='ewing', match='words', limit=10),
        lambda connection: hierarchy.descendants(connection, old, 'C4835', limit=10),
        lambda connection: hierarchy.ancestors(connection, old, 'C4835', limit=10),
        lambda connection: hierarchy.parents(connection, old, 'C4835', limit=10),
        lambda connection: hierarchy.children(connection, old, 'C4835', limit=10),
        lambda connection: hierarchy.paths(connection, old, 'C4835', limit=10),
        lambda connection: queries.relationships(connection, old, 'C4835', limit=10),
        lambda connection: history(connection, old, 'C4835'),
        lambda connection: kinds.kinds(connection, old),
        lambda connection: kinds.declared(connection, old, 'R101'),
        lambda connection: closed_lists(connection, old),
    ]
    for ask in asks:
        with pytest.raises(queries.QueryError, match='layout 2'):
            _ = database.run(ask)
