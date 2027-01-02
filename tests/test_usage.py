# pyright: reportAny=false, reportExplicitAny=false
"""S4's join (#34): the data element versions that use a concept, from `queries.usage` over two loaded states and from
`reference_queries.UsageReference` over their files.

Both are held to the hand-worked answers of `tests/usage_support.py` (which says why the usage lines are the tests'
own), then to each other on the caDSR fixture's usage lines moved onto concepts of the NCIt fixture, and on the two
fixtures unaltered.
"""

from dataclasses import replace
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import Protocol

import pytest

from oncospec import queries
from oncospec import store
from oncospec.queries import QueryError
from oncospec.queries import UsagePage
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
    from pathlib import Path

    import asyncpg

    from oncospec.store import State
    from tests.store_support import Database


class Ask(Protocol):
    def __call__(
        self,
        code: str,
        *,
        descendants: bool,
        roles: frozenset[str] = ALL,
        after: tuple[str, str] | None = None,
        limit: int,
    ) -> UsagePage: ...


@pytest.fixture
def states(database: Database, tmp_path: Path) -> tuple[State, State]:
    """The NCIt fixture and a registry state holding `LINES`, loaded."""
    terminology = load_state(database, build_state(tmp_path / 'ncit'))
    registry = load_state(database, build_usage_state(tmp_path / 'cadsr', LINES))
    return terminology, registry


def stored(database: Database, terminology: State, registry: State) -> Ask:
    def ask(code: str, **options: Any) -> UsagePage:  # noqa: ANN401
        return database.run(lambda connection: queries.usage(connection, terminology, registry, code, **options))

    return ask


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
    return UsageReference(reference, build_usage_state(tmp_path / 'cadsr', LINES)).usage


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
        return await queries.usage(
            connection, terminology, registry, 'C4835', descendants=False, after=after, limit=limit
        )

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

    assert reference.usage('C4835', descendants=True, limit=10) == UsagePage(6, WHOLE, None)


# --- the store against the reference ---

ROLE_SETS: Final = [ALL, *(frozenset({role}) for role in store.ROLES)]
PAGE_SIZES: Final = [1, 2, 1000]

type Query = tuple[str, bool, frozenset[str], int]


async def differences(  # noqa: PLR0913 - both sides and what to ask them
    connection: asyncpg.Connection,
    states: tuple[State, State],
    reference: UsageReference,
    codes: list[str],
    *,
    role_sets: list[frozenset[str]],
    sizes: list[int],
) -> tuple[list[tuple[Query, object, object]], list[UsagePage]]:
    """Each page of each query walked to the end on the store, against the reference's: the differences, and the
    pages."""
    found: list[tuple[Query, object, object]] = []
    pages: list[UsagePage] = []
    queries_asked = [
        (code, below, roles, size) for code in codes for below in (True, False) for roles in role_sets for size in sizes
    ]
    for query in queries_asked:
        code, below, roles, size = query
        after = None
        for _ in range(1000):
            options: dict[str, Any] = {'descendants': below, 'roles': roles, 'after': after, 'limit': size}
            ours = await queries.usage(connection, *states, code, **options)
            theirs = reference.usage(code, **options)
            pages.append(ours)
            if ours != theirs:
                found.append((query, ours, theirs))
            after = ours.after
            if after is None:
                break
        assert after is None, f'{query}: the pages do not end'
    return found, pages


def test_store_and_reference_agree_on_the_cadsr_fixtures_usage_moved_onto_ncit_fixture_concepts(
    database: Database, tmp_path: Path
) -> None:
    """Given every usage line of the caDSR fixture with its code replaced by a concept of the NCIt fixture (the
    distinct codes in turn), so its roles, items, data elements, versions and `ncit` flags are the export's, when every
    concept is asked with and without descendants, for all roles and each one, in pages of 1, 2 and all, then the store
    and the reference give the same pages."""
    ncit_dir = build_state(tmp_path / 'ncit')
    reference = Reference(ncit_dir)
    concepts = sorted(reference.concepts, key=lambda code: int(code[1:]))
    original = usage_lines(build_registry_state(tmp_path / 'original'))
    codes = sorted({line['code'] for line in original})
    moved = {code: concepts[place % len(concepts)] for place, code in enumerate(codes)}
    cadsr_dir = build_usage_state(tmp_path / 'cadsr', [{**line, 'code': moved[line['code']]} for line in original])
    states = load_state(database, ncit_dir), load_state(database, cadsr_dir)
    files = UsageReference(reference, cadsr_dir)

    found, pages = database.run(
        lambda connection: differences(connection, states, files, concepts, role_sets=ROLE_SETS, sizes=PAGE_SIZES)
    )

    assert found[:3] == []
    assert max(page.total for page in pages) > 2, 'no query has more than two pages of one'
    assert any(len(entry.uses) > 1 for page in pages for entry in page.entries), 'no entry has two uses to order'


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
            ours = await queries.usage(connection, *states, code, descendants=True, limit=9)
            assert ours == files.usage(code, descendants=True, limit=9), code
            own = await queries.usage(connection, *states, code, descendants=False, limit=9)
            expected = [('4337066', '1.1'), ('4337095', '1.1')] if code == 'C2991' else []
            assert [entry.data_element for entry in own.entries] == expected, code
        for code in used:
            with pytest.raises(QueryError):
                _ = await queries.usage(connection, *states, code, descendants=True, limit=1)
            with pytest.raises(QueryError):
                _ = files.usage(code, descendants=True, limit=1)

    database.run(answers)
