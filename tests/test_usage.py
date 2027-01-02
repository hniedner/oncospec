# pyright: reportAny=false, reportExplicitAny=false
"""S4's join (#34, #230): the data element versions that use a concept, from `oncospec.usage` over two loaded states
and from `reference_queries.UsageReference` over their files.

Both are held to the hand-worked answers of `tests/usage_support.py` (which says why the usage lines are the tests'
own), then to each other on the caDSR fixture's usage lines moved onto concepts of the NCIt fixture, and on the two
fixtures unaltered.
"""

from dataclasses import replace
from itertools import product
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import Protocol

import pytest

from oncospec import usage
from oncospec.queries import QueryError
from oncospec.queries import UnlistedKeyError
from oncospec.store import ROLES
from oncospec.usage import Asked
from oncospec.usage import UsagePage
from scripts.reference_queries import Reference
from scripts.reference_queries import UsageReference
from tests.store_support import build_registry_state
from tests.store_support import build_state
from tests.usage_support import ALL
from tests.usage_support import CASES
from tests.usage_support import COMPOUND_CODE
from tests.usage_support import LINES
from tests.usage_support import PROPERTY
from tests.usage_support import UNKNOWN_CODE
from tests.usage_support import WHOLE
from tests.usage_support import build_usage_state
from tests.usage_support import load_state
from tests.usage_support import usage_lines
from tests.usage_support import use_line

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import asyncpg

    from oncospec.store import State
    from tests.store_support import Database


class Ask(Protocol):
    def __call__(  # noqa: PLR0913 - what a usage read takes
        self,
        code: str,
        *,
        descendants: bool,
        roles: frozenset[str] = ALL,
        after: tuple[str, str] | None = None,
        limit: int,
        most: int = 100,
    ) -> UsagePage: ...


def asking(read: Callable[..., UsagePage]) -> Ask:
    """`read`, a usage read that takes an `Asked`, asked in the tests' words."""

    def ask(code: str, *, descendants: bool, roles: frozenset[str] = ALL, most: int = 100, **page: Any) -> UsagePage:  # noqa: ANN401
        return read(Asked(code, descendants, roles), most=most, **page)

    return ask


@pytest.fixture
def states(database: Database, tmp_path: Path) -> tuple[State, State]:
    """The NCIt fixture and a registry state holding `LINES`, loaded."""
    terminology = load_state(database, build_state(tmp_path / 'ncit'))
    registry = load_state(database, build_usage_state(tmp_path / 'cadsr', LINES))
    return terminology, registry


def stored(database: Database, terminology: State, registry: State) -> Ask:
    def read(asked: Asked, **page: Any) -> UsagePage:  # noqa: ANN401
        return database.run(lambda connection: usage.usage(connection, terminology, registry, asked, **page))

    return asking(read)


@pytest.fixture(params=['store', 'reference'])
def side(request: pytest.FixtureRequest) -> str:
    return request.param


@pytest.fixture
def ask(side: str, request: pytest.FixtureRequest, tmp_path: Path) -> Ask:
    """`usage` over `LINES`, from the loaded store or from the files."""
    if side == 'store':
        database: Database = request.getfixturevalue('database')
        terminology, registry = request.getfixturevalue('states')
        return stored(database, terminology, registry)
    reference = Reference(build_state(tmp_path / 'ncit'))
    return asking(UsageReference(reference, build_usage_state(tmp_path / 'cadsr', LINES)).usage)


@pytest.mark.parametrize('name', CASES)
def test_usage_lists_the_data_elements_that_use_the_concept_each_with_its_matching_uses_in_order(
    ask: Ask, name: str
) -> None:
    """Given usage lines on the concept, on its descendants and on others, some not NCIt references and one repeated,
    when usage is asked, then it answers each data element version with a use in one of the roles asked, once, ids and
    versions ordered as decimal numbers, with each matching use once, by code number, role and item as numbers."""
    case = CASES[name]

    page = ask(case.code, descendants=case.descendants, roles=case.roles, limit=100)

    assert page == UsagePage(len(case.entries), case.entries, None)


@pytest.mark.parametrize('limit', [1, 2, 5, 6, 7])
def test_the_pages_of_a_usage_query_are_the_whole_answer_each_keyed_by_its_last_data_element(
    ask: Ask, limit: int
) -> None:
    """Given six data elements, when they are asked `limit` at a time, each page after the last one's key, then the
    pages in order are the whole answer, every page says 6, its key is its last data element and the last page's is
    None, also when that page is full."""
    pages: list[UsagePage] = []
    after = None
    while len(pages) <= len(WHOLE):
        page = ask('C4835', descendants=True, after=after, limit=limit)
        pages.append(page)
        after = page.after
        if after is None:
            break

    chunks = [WHOLE[start : start + limit] for start in range(0, len(WHOLE), limit)]
    keys = [chunk[-1].data_element for chunk in chunks[:-1]]
    assert pages == [UsagePage(6, chunk, key) for chunk, key in zip(chunks, [*keys, None], strict=True)]


@pytest.mark.parametrize('limit', [1, 2, 7])
def test_the_pages_of_the_versions_of_one_data_element_are_in_order_and_miss_none(
    database: Database, tmp_path: Path, limit: int
) -> None:
    """Given one data element in versions whose order as decimal numbers is not that of their texts, each number
    written in five ways, when they are asked `limit` at a time, then each comes once, by the number and then
    the text."""
    versions = [f'{number}{zeros}' for number in range(1, 31) for zeros in ('', '.0', '.00', '.000', '.0000')]
    lines = [use_line('C4835', PROPERTY, ('901', '1'), ('77', version)) for version in reversed(versions)]
    terminology = load_state(database, build_state(tmp_path / 'ncit'))
    registry = load_state(database, build_usage_state(tmp_path / 'cadsr', lines))

    async def ask(connection: asyncpg.Connection, after: tuple[str, str] | None) -> UsagePage:
        # Grouped by hashing, so that no order by text comes about by itself where the query asks for none.
        for order in ('sort', 'indexscan', 'indexonlyscan'):
            _ = await connection.execute(f'set enable_{order} = off')
        asked = Asked('C4835', descendants=False)
        return await usage.usage(connection, terminology, registry, asked, after=after, limit=limit, most=1)

    found: list[str] = []
    after = None
    for _ in range(len(versions) + 1):
        page = database.run(lambda connection, after=after: ask(connection, after))
        found += [entry.data_element[1] for entry in page.entries]
        after = page.after
        if after is None:
            break

    assert found == versions


def test_a_key_after_the_last_data_element_answers_an_empty_last_page_with_the_total(ask: Ask) -> None:
    page = ask('C4835', descendants=True, after=WHOLE[-1].data_element, limit=2)

    assert page == UsagePage(6, [], None)


def test_a_key_that_is_no_data_element_of_the_list_is_refused(ask: Ask) -> None:
    with pytest.raises(UnlistedKeyError):
        _ = ask('C4835', descendants=True, after=('100', '1'), limit=2)


def test_an_entry_shows_its_first_uses_and_says_how_many_there_are(ask: Ask) -> None:
    """Given a data element with seven uses, when at most three are asked for, then its entry holds the first three in
    order, which are of the concept asked for, and says seven."""
    [first] = ask('C4835', descendants=True, limit=1, most=3).entries

    assert (first.uses, first.total) == (WHOLE[0].uses[:3], 7)


REFUSED: Final[list[tuple[str, dict[str, Any], list[str]]]] = [
    ('C3262', {}, ['code', 'C3262']),  # its closure rows are in the state, but no concept
    (UNKNOWN_CODE, {}, ['code', UNKNOWN_CODE]),  # used as an NCIt reference, but the release lacks it
    (COMPOUND_CODE, {}, ['code', COMPOUND_CODE]),  # marked as an NCIt reference, compound, no concept
    ('C4835', {'limit': 0}, ['limit 0']),
    ('C4835', {'limit': -1}, ['limit -1']),
]


@pytest.mark.parametrize(
    ('code', 'options', 'named'),
    REFUSED,
    ids=['no concept', 'used but not in the release', 'compound and used', 'limit 0', 'limit -1'],
)
def test_usage_refuses_what_it_cannot_answer_naming_the_parameter_and_value(
    ask: Ask, code: str, options: dict[str, Any], named: list[str]
) -> None:
    asked: dict[str, Any] = {'descendants': True, 'limit': 10, **options}

    with pytest.raises(QueryError) as refused:
        _ = ask(code, **asked)

    assert [word for word in named if word not in str(refused.value)] == [], str(refused.value)


NAMED_ROLES: Final = 'object class, property, representation, value meaning'
ROLE_REFUSALS: Final = {
    'no role': (
        frozenset[str](),
        {
            'store': f'roles: none given; a usage query names at least one of {NAMED_ROLES}',
            'reference': f'roles []: a usage query names one or more roles of {NAMED_ROLES}',
        },
    ),
    'a role that is none': (
        frozenset({PROPERTY, 'unit'}),
        {
            'store': f"role 'unit': not one of {NAMED_ROLES}",
            'reference': f"roles ['property', 'unit']: a usage query names one or more roles of {NAMED_ROLES}",
        },
    ),
}


@pytest.mark.parametrize('case', ROLE_REFUSALS)
def test_usage_refuses_roles_it_does_not_have_saying_what_was_given_and_which_there_are(
    ask: Ask, side: str, case: str
) -> None:
    roles, reasons = ROLE_REFUSALS[case]

    with pytest.raises(QueryError) as refused:
        _ = ask('C4835', descendants=True, roles=roles, limit=10)

    assert str(refused.value) == reasons[side]


@pytest.mark.parametrize(('which', 'layout'), [('terminology', 1), ('registry', 2)])
def test_usage_refuses_a_state_of_another_table_layout_naming_it(
    database: Database, states: tuple[State, State], which: str, layout: int
) -> None:
    given: dict[str, State] = dict(zip(('terminology', 'registry'), states, strict=True))
    other = replace(given[which], layout=layout)
    given[which] = other
    ask = stored(database, given['terminology'], given['registry'])

    with pytest.raises(QueryError) as refused:
        _ = ask('C4835', descendants=True, limit=10)

    assert f'{other.source}@{other.version}' in str(refused.value)
    assert f'layout {layout}' in str(refused.value)


def test_the_reference_reads_the_usage_file_once(tmp_path: Path) -> None:
    """The check asks the reference for every page of the full registry: the file is read when it is made."""
    registry = build_usage_state(tmp_path / 'cadsr', LINES)
    reference = UsageReference(Reference(build_state(tmp_path / 'ncit')), registry)
    (registry / 'concept_usage.jsonl').unlink()

    assert reference.usage(Asked('C4835', descendants=True), limit=10, most=100) == UsagePage(6, WHOLE, None)


# --- the store against the reference ---

ROLE_SETS: Final = [ALL, *(frozenset({role}) for role in ROLES)]
PAGE_SIZES: Final = [1, 2, 1000]
MOST: Final = 2


async def differences(
    connection: asyncpg.Connection,
    states: tuple[State, State],
    reference: UsageReference,
    questions: list[Asked],
) -> tuple[list[tuple[Asked, object, object]], list[UsagePage]]:
    """Each page of each question walked to the end on the store, against the reference's: the differences, and the
    pages."""
    found: list[tuple[Asked, object, object]] = []
    pages: list[UsagePage] = []
    for asked, size in product(questions, PAGE_SIZES):
        after = None
        for _ in range(1000):
            ours = await usage.usage(connection, *states, asked, after=after, limit=size, most=MOST)
            theirs = reference.usage(asked, after=after, limit=size, most=MOST)
            pages.append(ours)
            if ours != theirs:
                found.append((asked, ours, theirs))
            after = ours.after
            if after is None:
                break
        assert after is None, f'{asked}: the pages do not end'
    return found, pages


@pytest.fixture
def moved(database: Database, tmp_path: Path) -> tuple[tuple[State, State], UsageReference, list[str]]:
    """The caDSR fixture with each code of its usage lines replaced by a concept of the NCIt fixture (the distinct codes
    in turn), so that its roles, items, data elements, values and `ncit` flags are the export's: loaded, and as the
    reference reads it, with the concepts."""
    ncit_dir = build_state(tmp_path / 'ncit')
    reference = Reference(ncit_dir)
    concepts = sorted(reference.concepts, key=lambda code: int(code[1:]))
    original = usage_lines(build_registry_state(tmp_path / 'original'))
    codes = sorted({line['code'] for line in original})
    given = {code: concepts[place % len(concepts)] for place, code in enumerate(codes)}
    cadsr_dir = build_usage_state(tmp_path / 'cadsr', [{**line, 'code': given[line['code']]} for line in original])
    states = load_state(database, ncit_dir), load_state(database, cadsr_dir)
    return states, UsageReference(reference, cadsr_dir), concepts


def test_store_and_reference_agree_on_the_cadsr_fixtures_usage_moved_onto_ncit_fixture_concepts(
    database: Database, moved: tuple[tuple[State, State], UsageReference, list[str]]
) -> None:
    """When every concept is asked with and without descendants, for all roles and each one, and for some statuses, in
    pages of 1, 2 and all, then the store and the reference give the same pages."""
    states, files, concepts = moved
    questions = [Asked(code, below, roles) for code in concepts for below in (True, False) for roles in ROLE_SETS]
    narrowed = [(('RELEASED',), ()), (('RELEASED', None), ('Standard',)), ((), ('Qualified', None))]
    questions += [Asked(code, True, ALL, *statuses) for code in concepts for statuses in narrowed]

    found, pages = database.run(lambda connection: differences(connection, states, files, questions))

    assert found[:3] == []
    entries = [entry for page in pages for entry in page.entries]
    assert max(page.total for page in pages) > 2, 'no query has more than two pages of one'
    assert any(entry.total > MOST for entry in entries), 'no entry has more uses than it shows'
    assert any(use.value for entry in entries for use in entry.uses), 'no use has a stored value'


def test_store_and_reference_agree_on_every_use_in_each_data_element(
    database: Database, moved: tuple[tuple[State, State], UsageReference, list[str]]
) -> None:
    """When the uses in each data element of each concept are read three at a time, then the store and the reference
    give the same, and together they are as many as the entry says."""
    states, files, concepts = moved
    asked = [Asked(code, descendants=True) for code in concepts]
    size = 3

    async def walks(connection: asyncpg.Connection) -> list[int]:
        totals: list[int] = []
        for one, entry in [(each, entry) for each in asked for entry in files.whole(each)]:
            held: list[usage.Use] = []
            while len(held) < entry.total:
                key = entry.data_element
                ours = await usage.element_uses(connection, *states, one, key, after=len(held), limit=size)
                assert ours is not None
                assert ours == files.element_uses(one, key, after=len(held), limit=size)
                held += ours.uses
            assert held == entry.uses
            totals.append(entry.total)
        return totals

    assert max(database.run(walks)) > size


def test_on_the_unaltered_fixtures_one_concept_is_used_and_every_code_the_release_lacks_is_refused_by_both(
    database: Database, tmp_path: Path
) -> None:
    """The two committed fixtures share one code, C2991, which 4337066@1.1 and 4337095@1.1 use: every NCIt fixture
    concept is answered alike by the store and the reference, no other has a use of its own, and each other NCIt code
    the caDSR fixture uses is refused as no concept of the release by both."""
    ncit_dir, cadsr_dir = build_state(tmp_path / 'ncit'), build_registry_state(tmp_path / 'cadsr')
    states = load_state(database, ncit_dir), load_state(database, cadsr_dir)
    reference = Reference(ncit_dir)
    files = UsageReference(reference, cadsr_dir)
    used = sorted({line['code'] for line in usage_lines(cadsr_dir) if line['ncit']} - set(reference.concepts))
    assert used, 'the caDSR fixture uses no NCIt code the release lacks'

    async def answers(connection: asyncpg.Connection) -> None:
        for code in sorted(reference.concepts):
            for below in (True, False):
                asked = Asked(code, below)
                ours = await usage.usage(connection, *states, asked, limit=9, most=9)
                assert ours == files.usage(asked, limit=9, most=9), code
            expected = [('4337066', '1.1'), ('4337095', '1.1')] if code == 'C2991' else []
            assert [entry.data_element for entry in ours.entries] == expected, code
        for code in used:
            with pytest.raises(QueryError):
                _ = await usage.usage(connection, *states, Asked(code, descendants=True), limit=1, most=1)
            with pytest.raises(QueryError):
                _ = files.usage(Asked(code, descendants=True), limit=1, most=1)

    database.run(answers)
